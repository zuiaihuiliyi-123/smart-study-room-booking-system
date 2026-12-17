"""FR-024 违约申诉闭环。

业务链路：
1. 学生本人对**有效**违约记录，在记录产生后 7 天内提交申诉，每条记录限 1 次；
2. 管理员审核「已通过 / 已驳回」（审核说明必填，同步给申诉人并记入审计）；
3. 通过时撤销违约（``revoked_at`` / ``revoked_by`` / ``revoke_reason``），
   显式重算 ``user.violation_count``（只计有效违约），低于阈值 3 时解除自动限制；
4. 驳回时不改动违约记录与违约次数；
5. 全程写入审计日志，并通过站内消息通知学生。
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import policy
from app.core.exceptions import BusinessError
from app.models.enums import AccountStatus, AppealStatus, MessageType
from app.models.user import User
from app.models.violation import ViolationAppeal, ViolationRecord
from app.schemas.common import PageResult
from app.schemas.violation import (
    ViolationAppealCreate,
    ViolationAppealHandle,
    ViolationAppealRead,
)
from app.services import (
    audit_service,
    blacklist_service,
    notification_service,
)
from app.utils import time_utils
from app.utils.pagination import to_offset


def _status_value(value: AppealStatus | str) -> str:
    return value.value if isinstance(value, AppealStatus) else value


def _to_read(
    appeal: ViolationAppeal, violation: ViolationRecord | None = None
) -> ViolationAppealRead:
    read = ViolationAppealRead.model_validate(appeal)
    if violation is None:
        return read
    return read.model_copy(
        update={
            "violation_type": violation.type,
            "violation_reason": violation.reason,
            "violation_created_at": violation.created_at,
            "reservation_id": violation.reservation_id,
        }
    )


def _page_appeals(
    db: Session, conditions: list, page: int, page_size: int
) -> PageResult[ViolationAppealRead]:
    total = (
        db.scalar(
            select(func.count()).select_from(ViolationAppeal).where(*conditions)
        )
        or 0
    )
    rows = list(
        db.scalars(
            select(ViolationAppeal)
            .where(*conditions)
            .order_by(
                ViolationAppeal.created_at.desc(), ViolationAppeal.id.desc()
            )
            .offset(to_offset(page, page_size))
            .limit(page_size)
        ).all()
    )
    violation_ids = {row.violation_id for row in rows}
    violations: dict[int, ViolationRecord] = {}
    if violation_ids:
        violations = {
            item.id: item
            for item in db.scalars(
                select(ViolationRecord).where(
                    ViolationRecord.id.in_(violation_ids)
                )
            ).all()
        }
    return PageResult[ViolationAppealRead](
        items=[_to_read(row, violations.get(row.violation_id)) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


def list_my_appeals(
    db: Session, user_id: int, page: int, page_size: int
) -> PageResult[ViolationAppealRead]:
    """FR-024：学生查看本人提交的违约申诉及处理结果。"""
    return _page_appeals(
        db, [ViolationAppeal.user_id == user_id], page, page_size
    )


def list_all_appeals(
    db: Session,
    page: int,
    page_size: int,
    *,
    status: str | None = None,
    student_no: str | None = None,
    created_from: date | None = None,
    created_to: date | None = None,
) -> PageResult[ViolationAppealRead]:
    """FR-024：管理员查询全部违约申诉（按提交时间倒序）。"""
    conditions: list = []
    if status:
        conditions.append(ViolationAppeal.status == status)
    if student_no:
        conditions.append(
            ViolationAppeal.user_id.in_(
                select(User.id).where(User.student_no == student_no)
            )
        )
    if created_from is not None:
        conditions.append(
            ViolationAppeal.created_at
            >= datetime.combine(created_from, datetime.min.time())
        )
    if created_to is not None:
        conditions.append(
            ViolationAppeal.created_at
            < datetime.combine(created_to, datetime.min.time())
            + timedelta(days=1)
        )
    return _page_appeals(db, conditions, page, page_size)


def create_appeal(
    db: Session, user: User, violation_id: int, payload: ViolationAppealCreate
) -> ViolationAppealRead:
    """FR-024：学生提交违约申诉。

    校验：违约记录存在且属于本人、记录有效（未撤销）、在 7 天申诉窗口内、
    该记录此前未申诉过（每条记录限 1 次，驳回后不可再次申诉）。
    """
    reason = (payload.reason or "").strip()
    if not reason:
        raise BusinessError(
            "请填写申诉理由", code="APPEAL_REASON_REQUIRED", status_code=422
        )

    violation = db.get(ViolationRecord, violation_id)
    if violation is None:
        raise BusinessError(
            "违约记录不存在", code="VIOLATION_NOT_FOUND", status_code=404
        )
    if violation.user_id != user.id:
        raise BusinessError(
            "只能对本人的违约记录提交申诉",
            code="VIOLATION_NOT_OWNER",
            status_code=403,
        )
    if violation.revoked_at is not None:
        raise BusinessError(
            "该违约记录已被撤销，无需申诉",
            code="VIOLATION_ALREADY_REVOKED",
            status_code=409,
        )

    now = time_utils.now()
    appeal_window_days = policy.get(db, "appeal_window_days")
    deadline = violation.created_at + timedelta(days=appeal_window_days)
    if now > deadline:
        raise BusinessError(
            f"申诉期限已过：违约记录产生后 {appeal_window_days} 天内可申诉",
            code="APPEAL_WINDOW_EXPIRED",
            status_code=409,
            details={"deadline": deadline.isoformat()},
        )

    existing = db.scalar(
        select(ViolationAppeal).where(
            ViolationAppeal.violation_id == violation.id
        )
    )
    if existing is not None:
        raise BusinessError(
            "该违约记录已申诉过，每条记录仅可申诉 1 次",
            code="APPEAL_ALREADY_EXISTS",
            status_code=409,
            details={"appeal_id": existing.id, "status": existing.status},
        )

    appeal = ViolationAppeal(
        violation_id=violation.id,
        user_id=user.id,
        reason=reason,
        status=AppealStatus.PENDING.value,
        created_at=now,
    )
    try:
        # violation_id 唯一约束是并发闸门：同一记录并发提交时只有一条能成功
        with db.begin_nested():
            db.add(appeal)
            db.flush()
    except IntegrityError:
        raise BusinessError(
            "该违约记录已申诉过，每条记录仅可申诉 1 次",
            code="APPEAL_ALREADY_EXISTS",
            status_code=409,
        ) from None

    audit_service.record(
        db,
        operator_id=user.id,
        action_type="VIOLATION_APPEAL_SUBMIT",
        target_type="VIOLATION_APPEAL",
        target_id=appeal.id,
        reason=reason,
        before_value=None,
        after_value=str(
            {
                "appeal_status": appeal.status,
                "violation_id": violation.id,
                "violation_count": user.violation_count,
            }
        ),
    )
    db.commit()
    db.refresh(appeal)
    return _to_read(appeal, violation)


def handle_appeal(
    db: Session, admin: User, appeal_id: int, payload: ViolationAppealHandle
) -> ViolationAppealRead:
    """FR-024：管理员审核违约申诉（通过 / 驳回）。

    - 通过：撤销违约记录 → 显式重算有效违约次数 → 低于阈值时解除自动限制；
    - 驳回：不改动违约记录与违约次数；
    - 两种结果都必填审核说明、写入审计日志并向申诉人发送站内消息。
    """
    appeal = db.get(ViolationAppeal, appeal_id)
    if appeal is None:
        raise BusinessError(
            "申诉记录不存在", code="APPEAL_NOT_FOUND", status_code=404
        )

    decision = _status_value(payload.status)
    if decision not in {
        AppealStatus.APPROVED.value,
        AppealStatus.REJECTED.value,
    }:
        raise BusinessError(
            "审核结果只能为「已通过」或「已驳回」",
            code="APPEAL_DECISION_INVALID",
            status_code=422,
        )

    note = (payload.handle_note or "").strip()
    if not note:
        raise BusinessError(
            "请填写审核说明", code="APPEAL_NOTE_REQUIRED", status_code=422
        )
    if appeal.status != AppealStatus.PENDING.value:
        raise BusinessError(
            f"该申诉已处理（当前状态：{appeal.status}），不能重复审核",
            code="APPEAL_ALREADY_HANDLED",
            status_code=409,
            details={"status": appeal.status},
        )

    violation = db.get(ViolationRecord, appeal.violation_id)
    if violation is None:  # pragma: no cover - 外键保证
        raise BusinessError(
            "申诉对应的违约记录不存在",
            code="VIOLATION_NOT_FOUND",
            status_code=404,
        )
    user = db.get(User, violation.user_id)
    if user is None:  # pragma: no cover - 外键保证
        raise BusinessError(
            "违约记录对应的用户不存在", code="USER_NOT_FOUND", status_code=404
        )

    now = time_utils.now()
    before = {
        "appeal_status": appeal.status,
        "violation_revoked": violation.revoked_at is not None,
        "violation_count": user.violation_count,
        "account_status": user.account_status,
    }

    appeal.status = decision
    appeal.handler_id = admin.id
    appeal.handle_note = note
    appeal.handled_at = now

    released_entries = []
    if decision == AppealStatus.APPROVED.value:
        if violation.revoked_at is None:
            violation.revoked_at = now
            violation.revoked_by = admin.id
            violation.revoke_reason = note
        db.flush()

        # 显式重算：只统计未撤销的有效违约记录（撤销后计数可回退）
        violation_count = blacklist_service.recalculate_violation_count(
            db, user.id, now=now
        )
        violation_threshold = policy.get(db, "violation_threshold")
        if violation_count < violation_threshold:
            released_entries = blacklist_service.release_auto_for_appeal(
                db,
                user,
                operator_id=admin.id,
                reason=(
                    f"违约申诉通过：撤销违约后累计有效违约 {violation_count} 次，"
                    f"低于阈值 {violation_threshold} 次，系统解除自动限制（FR-024）"
                ),
                now=now,
            )
        db.flush()

        after = {
            "appeal_status": appeal.status,
            "violation_id": violation.id,
            "violation_revoked": True,
            "violation_count": user.violation_count,
            "account_status": user.account_status,
            "released_blacklist_ids": [entry.id for entry in released_entries],
        }

        audit_service.record(
            db,
            operator_id=admin.id,
            action_type="VIOLATION_REVOKE",
            target_type="VIOLATION",
            target_id=violation.id,
            reason=note,
            before_value=str(
                {
                    "revoked": False,
                    "violation_count": before["violation_count"],
                    "account_status": before["account_status"],
                }
            ),
            after_value=str(
                {
                    "revoked": True,
                    "violation_count": user.violation_count,
                    "account_status": user.account_status,
                    "released_blacklist_ids": after["released_blacklist_ids"],
                }
            ),
        )
        audit_service.record(
            db,
            operator_id=admin.id,
            action_type="VIOLATION_APPEAL_APPROVE",
            target_type="VIOLATION_APPEAL",
            target_id=appeal.id,
            reason=note,
            before_value=str(before),
            after_value=str(after),
        )
    else:
        audit_service.record(
            db,
            operator_id=admin.id,
            action_type="VIOLATION_APPEAL_REJECT",
            target_type="VIOLATION_APPEAL",
            target_id=appeal.id,
            reason=note,
            before_value=str(before),
            after_value=str(
                {
                    "appeal_status": appeal.status,
                    "violation_id": violation.id,
                    "violation_revoked": False,
                    "violation_count": user.violation_count,
                    "account_status": user.account_status,
                }
            ),
        )

    db.commit()
    db.refresh(appeal)
    db.refresh(violation)
    db.refresh(user)

    if decision == AppealStatus.APPROVED.value:
        content = (
            f"你对违约记录 #{violation.id} 的申诉已通过，该条违约已撤销。"
            f"累计有效违约次数已重算为 {user.violation_count} 次。"
        )
        if released_entries:
            content += "有效违约次数已低于阈值，账户限制已解除。"
        elif user.account_status == AccountStatus.RESTRICTED.value:
            content += "当前仍存在有效限制，账户保持受限状态。"
        notification_service.notify_safe(
            user_id=user.id,
            message_type=MessageType.VIOLATION,
            title="违约申诉已通过",
            content=content,
            related_type="违约记录",
            related_id=violation.id,
        )
        for entry in released_entries:
            notification_service.notify_safe(
                user_id=user.id,
                message_type=MessageType.SYSTEM,
                title="账户限制已解除（违约申诉）",
                content=(
                    f"因违约申诉通过并撤销违约，你的自动限制（{entry.reason}）"
                    f"已提前解除，当前账户状态：{user.account_status}。"
                ),
                related_type="黑名单",
                related_id=entry.id,
            )
    else:
        notification_service.notify_safe(
            user_id=user.id,
            message_type=MessageType.VIOLATION,
            title="违约申诉已驳回",
            content=(
                f"你对违约记录 #{violation.id} 的申诉已被驳回。审核说明：{note}。"
                f"该违约记录保持有效，累计有效违约次数为 {user.violation_count} 次。"
            ),
            related_type="违约记录",
            related_id=violation.id,
        )

    return _to_read(appeal, violation)
