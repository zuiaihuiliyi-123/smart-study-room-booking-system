"""候补排队 MVP 服务（v0.2.0 工作线 B）。

业务口径：
- 一条候补 = 「自习室 + 日期 + 开始时间 + 结束时间」队列中的一位用户；
- 仅当该自习室该时段**满员**（可预约座位数为 0）时才允许加入候补；
- 预约被取消并释放时段后，队列中按 FIFO（``created_at, id``）取第一位
  「排队中」用户，授予「被释放座位 + 该时段」的 10 分钟优先预约资格；
- 资格期内其他用户查询该时段可约座位 / 向该座位提交预约 → 409；
- 资格到期未下单 → 标「已过期」并顺延下一位；
- 系统**不自动代下单**，只写站内通知，持有人须自行选座提交；
- ``settings.waitlist_enabled`` 关闭时全部逻辑不生效。

事务约定：命令函数自己开启 ``transaction(db)``；``on_reservation_released``
由取消流程在既有事务内调用（调用前后由取消命令负责提交与通知）。
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core import policy
from app.core.config import settings
from app.core.exceptions import BusinessError
from app.core.transactions import transaction
from app.models.enums import (
    AccountStatus,
    MessageType,
    SeatStatus,
    WaitlistStatus,
)
from app.models.reservation import Reservation
from app.models.room import Room, RoomClosure
from app.models.seat import Seat
from app.models.user import User
from app.models.waitlist_entry import WaitlistEntry
from app.schemas.common import PageResult
from app.schemas.waitlist import (
    WaitlistEntryRead,
    WaitlistJoinRequest,
    WaitlistSlotStatus,
)
from app.services import availability_service, notification_service
from app.utils import time_utils
from app.utils.pagination import to_offset

#: 仍在队列中（可被授予资格）的状态
QUEUE_STATUSES = (WaitlistStatus.QUEUED.value, WaitlistStatus.PRIORITY.value)


def _require_enabled() -> None:
    if not settings.waitlist_enabled:
        raise BusinessError(
            "候补功能未开启", code="WAITLIST_DISABLED", status_code=404
        )


def _hhmm(value: time) -> str:
    return value.strftime("%H:%M")


def _queue_conditions(
    *,
    room_id: int,
    reserve_date: date,
    start_time: time,
    end_time: time,
) -> tuple:
    return (
        WaitlistEntry.room_id == room_id,
        WaitlistEntry.reserve_date == reserve_date,
        WaitlistEntry.start_time == start_time,
        WaitlistEntry.end_time == end_time,
    )


def _active_holds(
    db: Session,
    *,
    now: datetime,
    reserve_date: date,
    start_time: time,
    end_time: time,
    room_id: int | None = None,
    seat_id: int | None = None,
) -> list[WaitlistEntry]:
    """当前仍有效的优先资格（未过期，且时段与查询区间重叠）。"""
    stmt = select(WaitlistEntry).where(
        WaitlistEntry.status == WaitlistStatus.PRIORITY.value,
        WaitlistEntry.reserve_date == reserve_date,
        WaitlistEntry.start_time < end_time,
        WaitlistEntry.end_time > start_time,
        WaitlistEntry.expires_at.is_not(None),
        WaitlistEntry.expires_at > now,
    )
    if room_id is not None:
        stmt = stmt.where(WaitlistEntry.room_id == room_id)
    if seat_id is not None:
        stmt = stmt.where(WaitlistEntry.granted_seat_id == seat_id)
    return list(db.scalars(stmt.order_by(WaitlistEntry.id)).all())


def _active_hold_on_seat(
    db: Session,
    *,
    reserve_date: date,
    start_time: time,
    end_time: time,
    seat_id: int,
    now: datetime,
) -> WaitlistEntry | None:
    """该座位在给定区间内是否已被某个有效优先资格占用（按重叠判断）。"""
    stmt = (
        select(WaitlistEntry)
        .where(
            WaitlistEntry.status == WaitlistStatus.PRIORITY.value,
            WaitlistEntry.reserve_date == reserve_date,
            WaitlistEntry.start_time < end_time,
            WaitlistEntry.end_time > start_time,
            WaitlistEntry.granted_seat_id == seat_id,
            WaitlistEntry.expires_at.is_not(None),
            WaitlistEntry.expires_at > now,
        )
        .order_by(WaitlistEntry.id)
        .limit(1)
    )
    return db.scalar(stmt)


def _my_active_entry(
    db: Session,
    user_id: int,
    *,
    room_id: int,
    reserve_date: date,
    start_time: time,
    end_time: time,
) -> WaitlistEntry | None:
    stmt = (
        select(WaitlistEntry)
        .where(
            WaitlistEntry.user_id == user_id,
            WaitlistEntry.status.in_(QUEUE_STATUSES),
            *_queue_conditions(
                room_id=room_id,
                reserve_date=reserve_date,
                start_time=start_time,
                end_time=end_time,
            ),
        )
        .order_by(WaitlistEntry.id.desc())
        .limit(1)
    )
    return db.scalar(stmt)


def _position_of(db: Session, entry: WaitlistEntry) -> int | None:
    """排队中条目的实时排位（同队列中排在它前面的排队中条目数 + 1）。"""
    if entry.status != WaitlistStatus.QUEUED.value:
        return None
    ahead = (
        db.scalar(
            select(func.count())
            .select_from(WaitlistEntry)
            .where(
                *_queue_conditions(
                    room_id=entry.room_id,
                    reserve_date=entry.reserve_date,
                    start_time=entry.start_time,
                    end_time=entry.end_time,
                ),
                WaitlistEntry.status == WaitlistStatus.QUEUED.value,
                or_(
                    WaitlistEntry.created_at < entry.created_at,
                    (WaitlistEntry.created_at == entry.created_at)
                    & (WaitlistEntry.id < entry.id),
                ),
            )
        )
        or 0
    )
    return int(ahead) + 1


def _to_read(
    db: Session,
    entry: WaitlistEntry,
    now: datetime,
    *,
    rooms: dict[int, Room] | None = None,
    seats: dict[int, Seat] | None = None,
) -> WaitlistEntryRead:
    if rooms is not None:
        room = rooms.get(entry.room_id)
    else:
        room = db.get(Room, entry.room_id)
    seat = None
    if entry.granted_seat_id is not None:
        if seats is not None:
            seat = seats.get(entry.granted_seat_id)
        else:
            seat = db.get(Seat, entry.granted_seat_id)
    remaining: int | None = None
    if (
        entry.status == WaitlistStatus.PRIORITY.value
        and entry.expires_at is not None
    ):
        remaining = max(0, int((entry.expires_at - now).total_seconds()))
    return WaitlistEntryRead(
        id=entry.id,
        room_id=entry.room_id,
        room_name=room.name if room is not None else None,
        reserve_date=entry.reserve_date,
        start_time=entry.start_time,
        end_time=entry.end_time,
        status=entry.status,
        position=_position_of(db, entry),
        granted_seat_id=entry.granted_seat_id,
        granted_seat_no=seat.seat_no if seat is not None else None,
        granted_at=entry.granted_at,
        expires_at=entry.expires_at,
        remaining_seconds=remaining,
        created_at=entry.created_at,
    )


# ---------------------------------------------------------------------------
# 通知
# ---------------------------------------------------------------------------


def _granted_notification(db: Session, entry: WaitlistEntry) -> dict:
    room = db.get(Room, entry.room_id)
    seat = (
        db.get(Seat, entry.granted_seat_id)
        if entry.granted_seat_id is not None
        else None
    )
    room_name = room.name if room is not None else f"自习室 #{entry.room_id}"
    seat_text = (
        seat.seat_no if seat is not None else f"座位 #{entry.granted_seat_id}"
    )
    deadline = (
        entry.expires_at.strftime("%H:%M") if entry.expires_at is not None else ""
    )
    return dict(
        user_id=entry.user_id,
        message_type=MessageType.RESERVATION,
        title="候补优先资格已生效",
        content=(
            f"{room_name} {entry.reserve_date} {_hhmm(entry.start_time)}-"
            f"{_hhmm(entry.end_time)} 的座位 {seat_text} 已释放，"
            f"你获得 {policy.get(db, 'waitlist_offer_minutes')} 分钟优先预约资格，"
            f"请在 {deadline} 前自行选座并提交预约（系统不会自动下单）。"
        ),
        related_type="候补",
        related_id=entry.id,
    )


def _expired_notification(entry: WaitlistEntry) -> dict:
    return dict(
        user_id=entry.user_id,
        message_type=MessageType.SYSTEM,
        title="候补优先资格已过期",
        content=(
            f"你在 {entry.reserve_date} {_hhmm(entry.start_time)}-"
            f"{_hhmm(entry.end_time)} 的候补优先资格已过期，"
            "资格已顺延给下一位候补用户。"
        ),
        related_type="候补",
        related_id=entry.id,
    )


def send_notifications(notifications: list[dict]) -> None:
    """事务提交后逐条写入站内通知：失败只记日志，不回滚业务。"""
    for item in notifications:
        notification_service.notify_safe(**item)


# ---------------------------------------------------------------------------
# 并发锁与资格授予
# ---------------------------------------------------------------------------

Scope = tuple[int, date] | None


def _lock_room(db: Session, room_id: int) -> None:
    db.execute(select(Room.id).where(Room.id == room_id).with_for_update())


def _lock_seat(db: Session, seat_id: int) -> None:
    db.execute(select(Seat.id).where(Seat.id == seat_id).with_for_update())


def _overdue_query(now: datetime, scope: Scope):
    stmt = select(WaitlistEntry).where(
        WaitlistEntry.status == WaitlistStatus.PRIORITY.value,
        WaitlistEntry.expires_at.is_not(None),
        WaitlistEntry.expires_at <= now,
    )
    if scope is not None:
        room_id, reserve_date = scope
        stmt = stmt.where(
            WaitlistEntry.room_id == room_id,
            WaitlistEntry.reserve_date == reserve_date,
        )
    return stmt


def _has_overdue(db: Session, now: datetime, scope: Scope) -> bool:
    stmt = _overdue_query(now, scope).with_only_columns(WaitlistEntry.id).limit(1)
    return db.scalar(stmt) is not None


def _seat_bookable(
    db: Session,
    *,
    seat: Seat,
    room: Room,
    reserve_date: date,
    start_time: time,
    end_time: time,
    now: datetime,
) -> bool:
    """释放的座位在该时段是否仍可被授予优先资格。"""
    if seat.status != SeatStatus.AVAILABLE.value or not room.enabled:
        return False
    slot_start = datetime.combine(reserve_date, start_time)
    if slot_start <= now:
        return False
    slot_end = datetime.combine(reserve_date, end_time)
    closures = db.scalars(
        select(RoomClosure).where(
            RoomClosure.room_id == room.id,
            RoomClosure.start_at < slot_end,
            RoomClosure.end_at > slot_start,
        )
    ).all()
    for closure in closures:
        if closure.area_id is None or closure.area_id == seat.area_id:
            return False
    conflicts = availability_service._active_overlaps(
        db,
        seat_id=seat.id,
        reserve_date=reserve_date,
        start_time=start_time,
        end_time=end_time,
    )
    return not conflicts


def _grant_next(
    db: Session,
    *,
    room_id: int,
    reserve_date: date,
    start_time: time,
    end_time: time,
    seat_id: int,
    now: datetime,
) -> WaitlistEntry | None:
    """按 FIFO 把「被释放座位」的优先资格授予候补时段与其重叠的下一位排队用户。

    ``start_time/end_time`` 为触发窗口（被取消预约的时段，或过期条目的原时段）。
    候选条目仍保留自己的候补时段：逐个确认该座位在候选时段内确实可约后才授予，
    持有人按原候补时段提交预约即可（无需与释放预约起止时间完全一致）。
    调用方必须已持有 Room → Seat 行锁（MySQL）并处于事务中。
    """
    seat = db.get(Seat, seat_id)
    room = db.get(Room, room_id)
    if seat is None or room is None or seat.room_id != room_id:
        return None
    if seat.status != SeatStatus.AVAILABLE.value or not room.enabled:
        return None

    stmt = (
        select(WaitlistEntry)
        .where(
            WaitlistEntry.status == WaitlistStatus.QUEUED.value,
            WaitlistEntry.room_id == room_id,
            WaitlistEntry.reserve_date == reserve_date,
            WaitlistEntry.start_time < end_time,
            WaitlistEntry.end_time > start_time,
        )
        .order_by(WaitlistEntry.created_at, WaitlistEntry.id)
        .with_for_update()
    )
    for entry in db.scalars(stmt).all():
        # 同一用户同时只保留一个有效优先资格，避免一人占多个释放座位
        elsewhere = db.scalar(
            select(WaitlistEntry.id)
            .where(
                WaitlistEntry.user_id == entry.user_id,
                WaitlistEntry.status == WaitlistStatus.PRIORITY.value,
                WaitlistEntry.expires_at.is_not(None),
                WaitlistEntry.expires_at > now,
            )
            .limit(1)
        )
        if elsewhere is not None:
            continue
        # 该座位必须在「候补者自己的时段」内完整可约（未关闭、未被其他预约占用）
        if not _seat_bookable(
            db,
            seat=seat,
            room=room,
            reserve_date=entry.reserve_date,
            start_time=entry.start_time,
            end_time=entry.end_time,
            now=now,
        ):
            continue
        if (
            _active_hold_on_seat(
                db,
                reserve_date=entry.reserve_date,
                start_time=entry.start_time,
                end_time=entry.end_time,
                seat_id=seat_id,
                now=now,
            )
            is not None
        ):
            continue
        entry.status = WaitlistStatus.PRIORITY.value
        entry.granted_seat_id = seat_id
        entry.granted_at = now
        entry.expires_at = now + timedelta(
            minutes=policy.get(db, "waitlist_offer_minutes")
        )
        entry.updated_at = now
        db.flush()
        return entry
    return None


def _process_expiry_in_tx(
    db: Session, now: datetime, scope: Scope = None
) -> list[dict]:
    """在当前事务内把到期的优先资格标为已过期，并顺延给下一位。"""
    overdue = list(
        db.scalars(_overdue_query(now, scope).with_for_update()).all()
    )
    if not overdue:
        return []
    notifications: list[dict] = []
    groups: dict[tuple[int, date, time, time, int], None] = {}
    for entry in overdue:
        entry.status = WaitlistStatus.EXPIRED.value
        entry.updated_at = now
        notifications.append(_expired_notification(entry))
        if entry.granted_seat_id is not None:
            groups[
                (
                    entry.room_id,
                    entry.reserve_date,
                    entry.start_time,
                    entry.end_time,
                    entry.granted_seat_id,
                )
            ] = None
    db.flush()

    for room_id, reserve_date, start_time, end_time, seat_id in groups:
        # 固定加锁顺序：Room → Seat（与取消授予、创建预约的座位锁顺序一致）
        _lock_room(db, room_id)
        _lock_seat(db, seat_id)
        granted = _grant_next(
            db,
            room_id=room_id,
            reserve_date=reserve_date,
            start_time=start_time,
            end_time=end_time,
            seat_id=seat_id,
            now=now,
        )
        if granted is not None:
            notifications.append(_granted_notification(db, granted))
    db.flush()
    return notifications


def expire_and_promote(
    db: Session,
    *,
    room_id: int | None = None,
    reserve_date: date | None = None,
    start_time: time | None = None,
    end_time: time | None = None,
) -> list[dict]:
    """惰性过期 + 顺延：管理独立事务，提交后发送站内通知。

    可带 scope 精确到某个自习室与日期；无 scope 时处理全部（定时任务用）。
    开关关闭或无到期条目时立即返回，不改动任何数据。
    """
    if not settings.waitlist_enabled:
        return []
    now = time_utils.now()
    scope: Scope = None
    if room_id is not None and reserve_date is not None:
        # 过期按「自习室 + 日期」范围处理：资格释放按重叠匹配，不能再限定起止时间完全一致
        scope = (room_id, reserve_date)
    if not _has_overdue(db, now, scope):
        return []
    with transaction(db):
        notifications = _process_expiry_in_tx(db, now, scope)
    send_notifications(notifications)
    return notifications


def lock_release_scope(db: Session, reservation: Reservation) -> None:
    """取消流程在 ``release_slots`` 之前调用：锁住释放涉及的 Room 与 Seat 行。

    与 ``_create_once`` 的 Seat 行锁串行化，避免取消提交与并发抢座之间出现
    「先被别人抢走、优先资格还没授出」的窗口。
    """
    if not settings.waitlist_enabled:
        return
    seat = db.get(Seat, reservation.seat_id)
    if seat is None:
        return
    _lock_room(db, seat.room_id)
    _lock_seat(db, seat.id)


def on_reservation_released(
    db: Session, reservation: Reservation
) -> list[dict]:
    """取消释放时段后在既有事务内按 FIFO 授予优先资格。

    释放的是「该座位 + 该预约时段」：在同一自习室、同一日期下，候补时段与该预约时段
    重叠的排队条目按 FIFO 依次检查，授予第一位该座位在其候补时段内确实可约的用户；
    返回待发送的站内通知（由调用方在提交后 ``send_notifications``）。
    """
    if not settings.waitlist_enabled:
        return []
    now = time_utils.now()
    seat = db.get(Seat, reservation.seat_id)
    if seat is None:
        return []
    room_id = seat.room_id
    _lock_room(db, room_id)
    _lock_seat(db, seat.id)
    scope: Scope = (room_id, reservation.reserve_date)
    notifications = _process_expiry_in_tx(db, now, scope)
    granted = _grant_next(
        db,
        room_id=room_id,
        reserve_date=reservation.reserve_date,
        start_time=reservation.start_time,
        end_time=reservation.end_time,
        seat_id=seat.id,
        now=now,
    )
    if granted is not None:
        notifications.append(_granted_notification(db, granted))
    db.flush()
    return notifications


# ---------------------------------------------------------------------------
# 预约链路接入：选座查询 / 提交预约
# ---------------------------------------------------------------------------


def _hold_conflict_error(hold: WaitlistEntry) -> BusinessError:
    remaining = max(
        0,
        int((hold.expires_at - time_utils.now()).total_seconds())
        if hold.expires_at is not None
        else 0,
    )
    return BusinessError(
        "该时段有候补用户享有优先预约资格，请稍后再试",
        code="WAITLIST_PRIORITY_HOLD",
        status_code=409,
        details={
            "reason": "waitlist_priority_hold",
            "waitlist_id": hold.id,
            "seat_id": hold.granted_seat_id,
            "expires_at": hold.expires_at.isoformat() if hold.expires_at else None,
            "remaining_seconds": remaining,
        },
    )


def hidden_seat_ids_for_others(
    db: Session,
    *,
    user_id: int,
    room_id: int,
    reserve_date: date,
    start_time: time,
    end_time: time,
    now: datetime,
) -> set[int]:
    """选座查询用：存在他人有效优先资格时对他人返回 409，对持有人隐藏他人占用的资格座位。

    无有效资格时返回空集合；调用方只读，不写库。
    """
    if not settings.waitlist_enabled:
        return set()
    holds = _active_holds(
        db,
        now=now,
        reserve_date=reserve_date,
        start_time=start_time,
        end_time=end_time,
        room_id=room_id,
    )
    if not holds:
        return set()
    mine = [hold for hold in holds if hold.user_id == user_id]
    if not mine:
        raise _hold_conflict_error(holds[0])
    return {
        hold.granted_seat_id
        for hold in holds
        if hold.user_id != user_id and hold.granted_seat_id is not None
    }


def check_create_hold_conflict(
    db: Session,
    *,
    user_id: int,
    seat_id: int,
    reserve_date: date,
    start_time: time,
    end_time: time,
    now: datetime,
) -> None:
    """提交预约用：目标座位时段被他人持有有效优先资格时返回 409；持有人放行。"""
    if not settings.waitlist_enabled:
        return
    holds = _active_holds(
        db,
        now=now,
        reserve_date=reserve_date,
        start_time=start_time,
        end_time=end_time,
        seat_id=seat_id,
    )
    for hold in holds:
        if hold.user_id != user_id:
            raise _hold_conflict_error(hold)


def consume_hold_on_booking(
    db: Session,
    *,
    user_id: int,
    seat_id: int,
    reserve_date: date,
    start_time: time,
    end_time: time,
    now: datetime,
) -> None:
    """持有人成功下单后把对应优先资格标为「已兑现」（同一事务内调用）。"""
    if not settings.waitlist_enabled:
        return
    holds = _active_holds(
        db,
        now=now,
        reserve_date=reserve_date,
        start_time=start_time,
        end_time=end_time,
        seat_id=seat_id,
    )
    for hold in holds:
        if hold.user_id == user_id:
            hold.status = WaitlistStatus.FULFILLED.value
            hold.updated_at = now
    db.flush()


# ---------------------------------------------------------------------------
# 候补命令与查询
# ---------------------------------------------------------------------------


def _validate_join_slot(
    db: Session,
    user: User,
    payload: WaitlistJoinRequest,
    now: datetime,
) -> Room:
    valid, detail = availability_service._validate_interval(
        db, payload.reserve_date, payload.start_time, payload.end_time, now
    )
    if not valid:
        rule = (detail or {}).get("rule", "BR-020")
        raise BusinessError(
            availability_service._RULE_MESSAGES.get(rule, "候补时段不合法"),
            code=f"C6_{rule}",
            status_code=422,
            details=detail,
        )

    account = db.get(User, user.id)
    if account is None or account.account_status != AccountStatus.NORMAL.value:
        raise BusinessError(
            "账户当前不可用，不能加入候补", code="ST-047", status_code=403
        )

    room = db.get(Room, payload.room_id)
    if room is None:
        raise BusinessError("自习室不存在", code="ROOM_NOT_FOUND", status_code=404)
    if not room.enabled:
        raise BusinessError(
            "该自习室已停用，当前不可候补", code="C2", status_code=409
        )
    open_time = availability_service._parse_room_time(room.open_time)
    close_time = availability_service._parse_room_time(room.close_time)
    if not (open_time <= payload.start_time and payload.end_time <= close_time):
        raise BusinessError(
            "候补时段超出自习室开放时间", code="C2", status_code=409
        )

    slot_start = datetime.combine(payload.reserve_date, payload.start_time)
    slot_end = datetime.combine(payload.reserve_date, payload.end_time)
    blanket = db.scalar(
        select(RoomClosure.id)
        .where(
            RoomClosure.room_id == room.id,
            RoomClosure.area_id.is_(None),
            RoomClosure.start_at < slot_end,
            RoomClosure.end_at > slot_start,
        )
        .limit(1)
    )
    if blanket is not None:
        raise BusinessError(
            "该时段场地临时关闭，不能候补", code="ROOM_CLOSED", status_code=409
        )

    conflicts = availability_service._active_overlaps(
        db,
        user_id=user.id,
        reserve_date=payload.reserve_date,
        start_time=payload.start_time,
        end_time=payload.end_time,
    )
    if conflicts:
        raise BusinessError(
            "你在该时段已有其他有效预约",
            code="C4_BR-005",
            status_code=409,
            details={
                "condition": "C4",
                "rule": "BR-005",
                "params": {
                    "conflicts": [
                        {"reservation_id": item.id} for item in conflicts
                    ]
                },
            },
        )
    return room


def _is_full(
    db: Session, user_id: int, payload: WaitlistJoinRequest
) -> bool:
    """该自习室该时段可预约座位数是否为 0（满员）。"""
    try:
        seats = availability_service.list_available_seats(
            db,
            payload.room_id,
            payload.reserve_date,
            payload.start_time,
            payload.end_time,
            user_id=user_id,
            include_user_conflict=True,
        )
    except BusinessError as exc:
        if exc.code == "WAITLIST_PRIORITY_HOLD":
            return True
        raise
    return len(seats) == 0


def join_waitlist(
    db: Session, user: User, payload: WaitlistJoinRequest
) -> WaitlistEntryRead:
    """加入候补：仅满员可入队；同一用户同一队列重复加入返回既有条目。"""
    _require_enabled()
    now = time_utils.now()
    existing = _my_active_entry(
        db,
        user.id,
        room_id=payload.room_id,
        reserve_date=payload.reserve_date,
        start_time=payload.start_time,
        end_time=payload.end_time,
    )
    if existing is not None:
        return _to_read(db, existing, now)

    _validate_join_slot(db, user, payload, now)
    max_active = policy.get(db, "waitlist_max_active")
    active_count = (
        db.scalar(
            select(func.count())
            .select_from(WaitlistEntry)
            .where(
                WaitlistEntry.user_id == user.id,
                WaitlistEntry.status.in_(QUEUE_STATUSES),
            )
        )
        or 0
    )
    if active_count >= max_active:
        raise BusinessError(
            f"同时活跃的候补数量已达上限（{max_active} 条），请先退出其他候补",
            code="WAITLIST_MAX_ACTIVE",
            status_code=409,
            details={
                "max_active": max_active,
                "current_count": int(active_count),
            },
        )
    if not _is_full(db, user.id, payload):
        raise BusinessError(
            "当前时段仍有余座，无需候补，请直接预约",
            code="WAITLIST_NOT_FULL",
            status_code=409,
        )

    with transaction(db):
        db.execute(select(User.id).where(User.id == user.id).with_for_update())
        existing = _my_active_entry(
            db,
            user.id,
            room_id=payload.room_id,
            reserve_date=payload.reserve_date,
            start_time=payload.start_time,
            end_time=payload.end_time,
        )
        if existing is not None:
            entry = existing
        else:
            entry = WaitlistEntry(
                user_id=user.id,
                room_id=payload.room_id,
                reserve_date=payload.reserve_date,
                start_time=payload.start_time,
                end_time=payload.end_time,
                status=WaitlistStatus.QUEUED.value,
            )
            db.add(entry)
            db.flush()
    return _to_read(db, entry, now)


def list_my_waitlist(
    db: Session,
    user_id: int,
    *,
    status: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> PageResult[WaitlistEntryRead]:
    _require_enabled()
    valid_statuses = {item.value for item in WaitlistStatus}
    if status is not None and status not in valid_statuses:
        raise BusinessError(
            f"未知的候补状态：{status}", code="INVALID_STATUS", status_code=422
        )
    # 惰性过期：保证列表里的「优先中 / 已过期」状态是最新的（无到期条目时零写入）
    expire_and_promote(db)
    now = time_utils.now()

    base = select(WaitlistEntry).where(WaitlistEntry.user_id == user_id)
    if status is not None:
        base = base.where(WaitlistEntry.status == status)
    total = (
        db.scalar(select(func.count()).select_from(base.subquery())) or 0
    )
    rows = list(
        db.scalars(
            base.order_by(WaitlistEntry.id.desc())
            .offset(to_offset(page, page_size))
            .limit(page_size)
        ).all()
    )
    room_ids = {row.room_id for row in rows}
    rooms = (
        {
            room.id: room
            for room in db.scalars(
                select(Room).where(Room.id.in_(room_ids))
            ).all()
        }
        if room_ids
        else {}
    )
    seat_ids = {
        row.granted_seat_id for row in rows if row.granted_seat_id is not None
    }
    seats = (
        {
            seat.id: seat
            for seat in db.scalars(
                select(Seat).where(Seat.id.in_(seat_ids))
            ).all()
        }
        if seat_ids
        else {}
    )
    items = [
        _to_read(db, row, now, rooms=rooms, seats=seats) for row in rows
    ]
    return PageResult[WaitlistEntryRead](
        items=items, total=int(total), page=page, page_size=page_size
    )


def cancel_my_waitlist(db: Session, user_id: int, entry_id: int) -> None:
    """退出候补；若正持有优先资格则立即顺延给下一位排队用户。"""
    _require_enabled()
    entry = db.get(WaitlistEntry, entry_id)
    if entry is None or entry.user_id != user_id:
        raise BusinessError(
            "候补记录不存在", code="WAITLIST_ENTRY_NOT_FOUND", status_code=404
        )
    now = time_utils.now()
    notifications: list[dict] = []
    with transaction(db):
        locked = db.scalar(
            select(WaitlistEntry)
            .where(WaitlistEntry.id == entry_id)
            .with_for_update()
        )
        if locked is None or locked.user_id != user_id:
            raise BusinessError(
                "候补记录不存在",
                code="WAITLIST_ENTRY_NOT_FOUND",
                status_code=404,
            )
        if locked.status not in QUEUE_STATUSES:
            raise BusinessError(
                "该候补记录已结束，不能取消",
                code="WAITLIST_NOT_ACTIVE",
                status_code=409,
                details={"status": locked.status},
            )
        was_priority = locked.status == WaitlistStatus.PRIORITY.value
        room_id = locked.room_id
        seat_id = locked.granted_seat_id
        reserve_date = locked.reserve_date
        start_time = locked.start_time
        end_time = locked.end_time
        locked.status = WaitlistStatus.CANCELLED.value
        locked.updated_at = now
        db.flush()
        if was_priority and seat_id is not None:
            _lock_room(db, room_id)
            _lock_seat(db, seat_id)
            granted = _grant_next(
                db,
                room_id=room_id,
                reserve_date=reserve_date,
                start_time=start_time,
                end_time=end_time,
                seat_id=seat_id,
                now=now,
            )
            if granted is not None:
                notifications.append(_granted_notification(db, granted))
        db.flush()
    send_notifications(notifications)


def get_slot_status(
    db: Session,
    user_id: int,
    *,
    room_id: int,
    reserve_date: date,
    start_time: time,
    end_time: time,
) -> WaitlistSlotStatus:
    """选座页用：是否开启候补、是否满员、队列长度与本人候补条目。"""
    if not settings.waitlist_enabled:
        return WaitlistSlotStatus(enabled=False, full=False)
    expire_and_promote(
        db,
        room_id=room_id,
        reserve_date=reserve_date,
        start_time=start_time,
        end_time=end_time,
    )
    now = time_utils.now()
    try:
        seats = availability_service.list_available_seats(
            db,
            room_id,
            reserve_date,
            start_time,
            end_time,
            user_id=user_id,
            include_user_conflict=True,
        )
        full = len(seats) == 0
    except BusinessError as exc:
        if exc.code == "WAITLIST_PRIORITY_HOLD":
            full = True
        else:
            raise
    queue_length = (
        db.scalar(
            select(func.count())
            .select_from(WaitlistEntry)
            .where(
                *_queue_conditions(
                    room_id=room_id,
                    reserve_date=reserve_date,
                    start_time=start_time,
                    end_time=end_time,
                ),
                WaitlistEntry.status.in_(QUEUE_STATUSES),
            )
        )
        or 0
    )
    mine = _my_active_entry(
        db,
        user_id,
        room_id=room_id,
        reserve_date=reserve_date,
        start_time=start_time,
        end_time=end_time,
    )
    return WaitlistSlotStatus(
        enabled=True,
        full=full,
        queue_length=int(queue_length),
        my_entry=_to_read(db, mine, now) if mine is not None else None,
    )
