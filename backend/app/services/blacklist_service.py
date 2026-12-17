"""M5 黑名单与账户受限（FR-044，BR-009/BR-010，SM-03 的 ST-040～ST-043/ST-047）。"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import policy
from app.core.exceptions import BusinessError
from app.models.blacklist import BlacklistEntry
from app.models.enums import AccountStatus, BlacklistMode, MessageType, Role
from app.models.user import User
from app.models.violation import ViolationRecord
from app.schemas.blacklist import BlacklistCreate, BlacklistRead
from app.schemas.common import PageResult
from app.services import audit_service, notification_service
from app.utils import time_utils
from app.utils.pagination import to_offset


def _active_entries(db: Session, user_id: int, now: datetime) -> list[BlacklistEntry]:
    """有效限制：未解除，且仍对账户生效。

    - 管理员手动加入的限制：到期后**不得由系统自动解除**（BR-010 / ST-042），
      因此在管理员显式解除前始终生效；
    - 自动限制：到期后由定时任务解除，到期前生效；
    - 无期限的记录视为永久有效。
    """
    stmt = select(BlacklistEntry).where(
        BlacklistEntry.user_id == user_id,
        BlacklistEntry.released_at.is_(None),
        or_(
            BlacklistEntry.mode == BlacklistMode.MANUAL.value,
            BlacklistEntry.expire_at.is_(None),
            BlacklistEntry.expire_at > now,
        ),
    )
    return list(db.scalars(stmt))


def _clear_stale_auto_keys(db: Session, user_id: int, now: datetime) -> None:
    """释放“已到期但定时任务尚未处理”的自动限制唯一标记。

    这些记录在业务上已不生效（``_active_entries`` 会排除），但 active_user_id
    仍占用唯一约束；先置空，允许用户获得新的限制记录。
    """
    stale_exists = db.scalar(
        select(BlacklistEntry.id)
        .where(
            BlacklistEntry.user_id == user_id,
            BlacklistEntry.active_user_id.is_not(None),
            BlacklistEntry.mode == BlacklistMode.AUTO.value,
            BlacklistEntry.expire_at.is_not(None),
            BlacklistEntry.expire_at <= now,
        )
        .limit(1)
    )
    if stale_exists is None:
        return
    db.execute(
        update(BlacklistEntry)
        .where(
            BlacklistEntry.user_id == user_id,
            BlacklistEntry.active_user_id.is_not(None),
            BlacklistEntry.mode == BlacklistMode.AUTO.value,
            BlacklistEntry.expire_at.is_not(None),
            BlacklistEntry.expire_at <= now,
        )
        .values(active_user_id=None)
    )


def _last_auto_release(db: Session, user_id: int) -> datetime | None:
    """最近一次自动限制**期满**解除时间，作为违约计数清零的重置点。

    只有期限届满的解除（ST-042）才清零计数；FR-024 申诉通过导致的提前
    解除（released_at < expire_at）或管理员提前解除不构成计数重置点，
    否则尚未清零的有效违约记录会被错误排除在阈值判定之外。
    """
    return db.scalar(
        select(func.max(BlacklistEntry.released_at)).where(
            BlacklistEntry.user_id == user_id,
            BlacklistEntry.mode == BlacklistMode.AUTO.value,
            BlacklistEntry.released_at.is_not(None),
            BlacklistEntry.expire_at.is_not(None),
            BlacklistEntry.released_at >= BlacklistEntry.expire_at,
        )
    )


def _sync_account_status(db: Session, user: User, now: datetime) -> str:
    """按“是否仍有有效限制”同步账户状态。

    - 仍有限制 → 受限（ST-040/ST-041）；
    - 无限制 → 由“受限”恢复为“正常”（ST-042/ST-043）；
    - “停用”不经由黑名单改变（ST-044/ST-046 由管理员显式操作）。
    """
    # 会话为 autoflush=False：先落盘本事务内的新增/变更，确保下面的查询看得到
    db.flush()
    still_restricted = bool(_active_entries(db, user.id, now))
    if still_restricted:
        if user.account_status == AccountStatus.NORMAL.value:
            user.account_status = AccountStatus.RESTRICTED.value
    elif user.account_status == AccountStatus.RESTRICTED.value:
        user.account_status = AccountStatus.NORMAL.value
    return user.account_status


def list_entries(
    db: Session,
    page: int,
    page_size: int,
    *,
    state: str | None = None,
    mode: str | None = None,
    user_id: int | None = None,
    now: datetime | None = None,
) -> PageResult[BlacklistRead]:
    """M5 / FR-044：管理员查询黑名单记录（含历史记录，按开始时间倒序）。"""
    current = now or time_utils.now()
    conditions: list = []
    if state == "生效中":
        conditions.append(BlacklistEntry.released_at.is_(None))
        conditions.append(
            or_(
                BlacklistEntry.mode == BlacklistMode.MANUAL.value,
                BlacklistEntry.expire_at.is_(None),
                BlacklistEntry.expire_at > current,
            )
        )
    elif state == "已解除":
        conditions.append(BlacklistEntry.released_at.is_not(None))
    elif state == "已过期":
        # 只有自动限制会“到期失效”；手动限制到期后仍需管理员解除，
        # 在解除前仍属生效中，因此不计入“已过期”。
        conditions.append(BlacklistEntry.released_at.is_(None))
        conditions.append(BlacklistEntry.mode == BlacklistMode.AUTO.value)
        conditions.append(BlacklistEntry.expire_at.is_not(None))
        conditions.append(BlacklistEntry.expire_at <= current)
    if mode:
        conditions.append(BlacklistEntry.mode == mode)
    if user_id is not None:
        conditions.append(BlacklistEntry.user_id == user_id)

    total = (
        db.scalar(
            select(func.count())
            .select_from(BlacklistEntry)
            .where(*conditions)
        )
        or 0
    )
    rows = db.scalars(
        select(BlacklistEntry)
        .where(*conditions)
        .order_by(BlacklistEntry.start_at.desc(), BlacklistEntry.id.desc())
        .offset(to_offset(page, page_size))
        .limit(page_size)
    )
    return PageResult[BlacklistRead](
        items=[BlacklistRead.model_validate(row) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


def add_entry(db: Session, admin: User, payload: BlacklistCreate) -> BlacklistEntry:
    """M5 / FR-044：管理员手动加入黑名单（必须记录原因与期限）。

    - 手动记录到期后**不得由系统自动解除**（BR-010），只能由管理员 ST-043 解除；
    - 同一用户不允许存在两条并行的有效限制。
    """
    reason = payload.reason.strip()
    if not reason:
        raise BusinessError(
            "请填写限制原因",
            code="BLACKLIST_REASON_REQUIRED",
            status_code=422,
        )

    now = time_utils.now()
    user = db.get(User, payload.user_id)
    if user is None:
        raise BusinessError("用户不存在", code="USER_NOT_FOUND", status_code=404)

    # BR-018：黑名单只约束学生账户。管理员/系统管理员账号由信息中心或
    # 系统管理员维护，不能通过业务端黑名单把管理员变为「受限」。
    if user.id == admin.id:
        raise BusinessError(
            "不能限制自己的账户",
            code="SELF_OPERATION_FORBIDDEN",
            status_code=403,
        )
    if user.role != Role.STUDENT.value:
        raise BusinessError(
            "管理员账号不参与黑名单限制，由信息中心/系统管理员维护",
            code="BLACKLIST_TARGET_NOT_STUDENT",
            status_code=403,
        )

    _clear_stale_auto_keys(db, user.id, now)
    if _active_entries(db, user.id, now):
        raise BusinessError(
            "该用户已存在有效的限制记录", code="BLACKLIST_ALREADY_ACTIVE", status_code=409
        )

    if payload.expire_at is not None and payload.expire_at <= now:
        raise BusinessError(
            "限制期限必须晚于当前时间", code="BLACKLIST_EXPIRE_INVALID", status_code=422
        )

    entry = BlacklistEntry(
        user_id=user.id,
        reason=reason,
        mode=BlacklistMode.MANUAL.value,
        start_at=now,
        expire_at=payload.expire_at,
        operator_id=admin.id,
        active_user_id=user.id,
    )
    try:
        # active_user_id 唯一约束是并发闸门：两个请求同时通过上面的查询时，
        # 只有一个能插入成功，另一个转为 409。
        with db.begin_nested():
            db.add(entry)
            db.flush()
    except IntegrityError:
        raise BusinessError(
            "该用户已存在有效的限制记录",
            code="BLACKLIST_ALREADY_ACTIVE",
            status_code=409,
        ) from None
    _sync_account_status(db, user, now)

    audit_service.record(
        db,
        operator_id=admin.id,
        action_type="BLACKLIST_ADD",
        target_type="USER",
        target_id=user.id,
        reason=reason,
        before_value=AccountStatus.NORMAL.value,
        after_value=AccountStatus.RESTRICTED.value,
    )
    db.commit()
    db.refresh(entry)

    expire_text = (
        f"计划解除时间 {entry.expire_at:%Y-%m-%d %H:%M}，到期后仍须管理员解除"
        if entry.expire_at is not None
        else "该限制不设期限，须由管理员解除"
    )
    notification_service.notify_safe(
        user_id=user.id,
        message_type=MessageType.SYSTEM,
        title="账户已被限制",
        content=(
            f"你的账户已被管理员限制：{entry.reason}，{expire_text}。"
            "受限期间不能创建新预约，已有预约保持原状。"
        ),
        related_type="黑名单",
        related_id=entry.id,
    )
    return entry


def release_entry(
    db: Session, admin: User, entry_id: int, reason: str
) -> BlacklistEntry:
    """M5 / FR-044 / ST-043：管理员手动解除黑名单。

    - 必须填写解除原因（DR-008 的 release_reason，库层有 CHECK 约束）；
    - 解除后若该用户已无其它有效限制，账户由“受限”恢复为“正常”。
    """
    cleaned_reason = (reason or "").strip()
    if not cleaned_reason:
        raise BusinessError(
            "解除黑名单必须填写原因",
            code="BLACKLIST_RELEASE_REASON_REQUIRED",
            status_code=422,
        )

    now = time_utils.now()
    entry = db.get(BlacklistEntry, entry_id)
    if entry is None:
        raise BusinessError(
            "黑名单记录不存在", code="BLACKLIST_NOT_FOUND", status_code=404
        )
    if entry.released_at is not None:
        raise BusinessError(
            "该限制已解除，无需重复操作",
            code="BLACKLIST_ALREADY_RELEASED",
            status_code=409,
        )

    entry.released_at = now
    entry.release_reason = cleaned_reason
    entry.active_user_id = None
    user = db.get(User, entry.user_id)
    if user is not None:
        _sync_account_status(db, user, now)
        audit_service.record(
            db,
            operator_id=admin.id,
            action_type="BLACKLIST_RELEASE",
            target_type="USER",
            target_id=user.id,
            reason=cleaned_reason,
            before_value=AccountStatus.RESTRICTED.value,
            after_value=user.account_status,
        )
    db.commit()
    db.refresh(entry)

    if user is not None:
        notification_service.notify_safe(
            user_id=user.id,
            message_type=MessageType.SYSTEM,
            title="账户限制已解除",
            content=(
                f"你的账户限制已被管理员解除（原因：{cleaned_reason}）。"
                "如账户状态仍为「受限」，说明还存在其它生效中的限制。"
            ),
            related_type="黑名单",
            related_id=entry.id,
        )
    return entry


def recalculate_violation_count(
    db: Session, user_id: int, *, now: datetime | None = None
) -> int:
    """FR-024：按**有效**违约记录显式重算 ``user.violation_count``。

    - 有效违约 = 未撤销（``revoked_at IS NULL``）的违约记录；
    - 遵循与 ``restrict_if_threshold`` 一致的重置口径：只统计最近一次
      自动限制**期满**解除之后的记录（申诉提前解除不重置计数）；
    - 与 ``max(旧计数, 记录数)`` 不同，这里是真正的重算：撤销违约后计数
      必须能够回退，因此直接以有效记录数为准。

    调用方负责事务提交；这里只 flush 使重算结果在当前事务内可见。
    """
    user = db.get(User, user_id)
    if user is None:
        return 0
    last_reset = _last_auto_release(db, user_id)
    stmt = (
        select(func.count())
        .select_from(ViolationRecord)
        .where(
            ViolationRecord.user_id == user_id,
            ViolationRecord.revoked_at.is_(None),
        )
    )
    if last_reset is not None:
        stmt = stmt.where(ViolationRecord.created_at > last_reset)
    count = int(db.scalar(stmt) or 0)
    user.violation_count = count
    db.flush()
    return count


def release_auto_for_appeal(
    db: Session,
    user: User,
    *,
    operator_id: int,
    reason: str,
    now: datetime | None = None,
) -> list[BlacklistEntry]:
    """FR-024：申诉通过、有效违约低于阈值时解除**自动**限制。

    只解除 ``mode=自动`` 的生效中记录；管理员手动加入的限制（ST-041）
    源于独立的管理决定，不因违约申诉而自动解除。解除后若已无其它有效
    限制，账户由「受限」恢复为「正常」；否则（仍存在手动限制）保持受限。
    返回本次解除的自动限制记录（调用方在事务提交后发送站内消息）。
    """
    current = now or time_utils.now()
    # 会话 autoflush=False：先落盘本事务内违约撤销 / 计数重算的变更
    db.flush()
    active = _active_entries(db, user.id, current)
    auto_entries = [
        entry for entry in active if entry.mode == BlacklistMode.AUTO.value
    ]
    if not auto_entries:
        # 没有自动限制时仍同步一次账户状态，避免遗留的受限状态与有效限制不一致
        _sync_account_status(db, user, current)
        db.flush()
        return []

    before_status = user.account_status
    for entry in auto_entries:
        entry.released_at = current
        entry.release_reason = reason
        entry.active_user_id = None
    released_status = _sync_account_status(db, user, current)

    audit_service.record(
        db,
        operator_id=operator_id,
        action_type="BLACKLIST_RELEASE",
        target_type="USER",
        target_id=user.id,
        reason=reason,
        before_value=before_status,
        after_value=released_status,
    )
    db.flush()
    return auto_entries


def restrict_if_threshold(
    db: Session, user_id: int, now: datetime | None = None, *, commit: bool = True
) -> BlacklistEntry | None:
    """BR-009 / BR-010 / ST-040：有效违约次数达到阈值时自动限制。

    由自动违约任务调用；幂等——已有有效限制时不重复创建，返回 None。

    ``commit=False`` 时只 flush 不提交，供 ``violation_service._apply`` 在同一
    事务内调用——保证「违约记录 + 黑名单 + 黑名单审计 + 违约审计」原子落盘，
    避免黑名单先提交而违约审计日志后提交导致的不一致（调用方负责统一 commit）。
    """
    now = now or time_utils.now()
    user = db.get(User, user_id)
    if user is None:
        return None

    # 违约累计与自动限制只针对学生；管理员账号不参与学生违约/黑名单体系。
    if user.role != Role.STUDENT.value:
        return None

    # 以有效违约记录数回写累计次数，保证计数与记录一致（ST-034 幂等）。
    # FR-024：已被申诉撤销的违约记录（revoked_at 非空）不计入有效违约。
    # 自动限制到期解除后计数清零（裁决 D1），因此只统计最近一次期满解除之后的记录。
    threshold = policy.get(db, "violation_threshold")
    restriction_days = policy.get(db, "restriction_days")
    last_reset = _last_auto_release(db, user_id)
    record_stmt = (
        select(func.count())
        .select_from(ViolationRecord)
        .where(
            ViolationRecord.user_id == user_id,
            ViolationRecord.revoked_at.is_(None),
        )
    )
    if last_reset is not None:
        record_stmt = record_stmt.where(ViolationRecord.created_at > last_reset)
    record_count = db.scalar(record_stmt) or 0
    # 计数与明细取较大值：历史数据可能已回写计数但明细尚未补齐
    count = max(user.violation_count, record_count)
    user.violation_count = count

    if count < threshold:
        if not commit:
            # 计数回写仍需在调用方事务中可见
            db.flush()
        return None
    _clear_stale_auto_keys(db, user.id, now)
    if _active_entries(db, user.id, now):
        if not commit:
            db.flush()
        return None

    entry = BlacklistEntry(
        user_id=user.id,
        reason=f"累计有效违约达到 {threshold} 次（BR-009）",
        mode=BlacklistMode.AUTO.value,
        start_at=now,
        expire_at=now + timedelta(days=restriction_days),
        operator_id=None,
        active_user_id=user.id,
    )
    try:
        with db.begin_nested():
            db.add(entry)
            db.flush()
    except IntegrityError:
        # 并发下已由另一事务创建了有效限制：视为已限制，不重复创建
        return None
    _sync_account_status(db, user, now)

    audit_service.record(
        db,
        operator_id=None,
        action_type="BLACKLIST_AUTO_RESTRICT",
        target_type="USER",
        target_id=user.id,
        reason=entry.reason,
        before_value=AccountStatus.NORMAL.value,
        after_value=AccountStatus.RESTRICTED.value,
    )
    if commit:
        db.commit()
        db.refresh(entry)
    else:
        # 只 flush 让调用方事务统一提交；不 refresh（未提交），entry 仍可被调用方使用
        db.flush()

    expire_text = (
        f"，预计 {entry.expire_at:%Y-%m-%d %H:%M} 解除"
        if entry.expire_at is not None
        else ""
    )
    notification_service.notify_safe(
        user_id=user.id,
        message_type=MessageType.SYSTEM,
        title="账户已被自动限制",
        content=(
            f"你因累计有效违约达到 {threshold} 次，"
            f"账户已被自动限制{expire_text}。"
        ),
        related_type="黑名单",
        related_id=entry.id,
    )
    return entry


def release_expired(db: Session, now: datetime | None = None) -> int:
    """ST-042：自动限制到期后解除账户受限。

    只处理 mode=自动 的记录；管理员手动加入的限制到期后**不自动解除**（BR-010），
    必须由管理员按 ST-043 显式解除。返回本次解除的记录数。
    """
    current = now or time_utils.now()
    stmt = select(BlacklistEntry).where(
        BlacklistEntry.mode == BlacklistMode.AUTO.value,
        BlacklistEntry.released_at.is_(None),
        BlacklistEntry.expire_at.is_not(None),
        BlacklistEntry.expire_at <= current,
    )
    entries = list(db.scalars(stmt))
    if not entries:
        return 0

    touched: set[int] = set()
    for entry in entries:
        entry.released_at = current
        entry.release_reason = "自动限制期限届满，系统自动解除（ST-042）"
        entry.active_user_id = None
        touched.add(entry.user_id)

    for user_id in touched:
        user = db.get(User, user_id)
        if user is not None:
            # 裁决 D1：自动限制到期解除后，累计违约次数清零，重新计算阈值
            user.violation_count = 0
            _sync_account_status(db, user, current)

    db.commit()

    for entry in entries:
        notification_service.notify_safe(
            user_id=entry.user_id,
            message_type=MessageType.SYSTEM,
            title="账户限制已自动解除",
            content=(
                "你的账户自动限制期限已届满，系统已解除该条限制。"
                "若账户仍显示「受限」，说明还存在其它生效中的限制。"
            ),
            related_type="黑名单",
            related_id=entry.id,
        )
    return len(entries)

