from datetime import date, datetime, time, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import policy
from app.core.config import settings
from app.core.exceptions import BusinessError
from app.models.blacklist import BlacklistEntry
from app.models.enums import (
    AccountStatus,
    BlacklistMode,
    ReservationStatus,
    SeatStatus,
)
from app.models.reservation import Reservation
from app.models.room import Room, RoomClosure
from app.models.seat import Seat
from app.models.user import User
from app.utils import time_utils

#: 「有效预约」= 待使用 / 使用中；已取消、已完成、已违约不占用时段（TM-18）
ACTIVE_STATUSES = (
    ReservationStatus.PENDING.value,
    ReservationStatus.IN_USE.value,
)


def _active_overlaps(
    db: Session,
    *,
    user_id: int | None = None,
    seat_id: int | None = None,
    reserve_date: date,
    start_time: time,
    end_time: time,
) -> list[Reservation]:
    """左闭右开重叠判定：s1 < e2 且 s2 < e1（BR-020）。"""
    stmt = select(Reservation).where(
        Reservation.status.in_(ACTIVE_STATUSES),
        Reservation.reserve_date == reserve_date,
        Reservation.start_time < end_time,
        Reservation.end_time > start_time,
    )
    if user_id is not None:
        stmt = stmt.where(Reservation.user_id == user_id)
    if seat_id is not None:
        stmt = stmt.where(Reservation.seat_id == seat_id)
    return list(db.scalars(stmt.order_by(Reservation.start_time)).all())


def _parse_room_time(value: str) -> time:
    try:
        return time.fromisoformat(value)
    except ValueError as exc:  # 防御：脏数据不应导致 500
        raise BusinessError(
            f"自习室开放时间配置不合法：{value}",
            code="ROOM_TIME_INVALID",
            status_code=500,
        ) from exc


def _blocking_closure(
    db: Session,
    seat: Seat,
    reserve_date: date,
    start_time: time,
    end_time: time,
) -> RoomClosure | None:
    """返回与目标时段重叠、且覆盖该座位的临时关闭记录（无则 None）。"""
    start_at = datetime.combine(reserve_date, start_time)
    end_at = datetime.combine(reserve_date, end_time)
    stmt = (
        select(RoomClosure)
        .where(
            RoomClosure.room_id == seat.room_id,
            RoomClosure.start_at < end_at,
            RoomClosure.end_at > start_at,
        )
        .order_by(RoomClosure.start_at)
    )
    for closure in db.scalars(stmt).all():
        if closure.area_id is None or closure.area_id == seat.area_id:
            return closure
    return None


def _details(
    condition: str, rule: str, params: dict | None = None
) -> dict:
    detail: dict = {"condition": condition, "rule": rule}
    if params:
        detail["params"] = params
    return detail


def _validate_interval(
    db: Session,
    reserve_date: date,
    start_time: time,
    end_time: time,
    now,
) -> tuple[bool, dict | None]:
    """C6 的参数类校验；返回 (是否通过, 未通过明细)。

    顺序：区间合法性 → 粒度 → 时长 → 提前天数 → 是否已过开始时间。
    可在线调整的规则参数（时长上限、提前天数）从 X1 参数中心读取当前生效值。
    """
    granularity = settings.reservation_granularity_minutes
    max_hours = policy.get(db, "max_reservation_hours")
    advance_days = policy.get(db, "advance_booking_days")

    if end_time <= start_time:
        return False, _details(
            "C6",
            "BR-020",
            {"start_time": start_time.isoformat(), "end_time": end_time.isoformat()},
        )

    if not (
        time_utils.is_aligned(start_time, granularity)
        and time_utils.is_aligned(end_time, granularity)
    ):
        return False, _details(
            "C6", "BR-001", {"granularity_minutes": granularity}
        )

    length = time_utils.duration(reserve_date, start_time, end_time)
    if length > timedelta(hours=max_hours):
        return False, _details(
            "C6",
            "BR-003",
            {
                "max_hours": max_hours,
                "requested_hours": length.total_seconds() / 3600,
            },
        )

    today = now.date()
    latest = today + timedelta(days=advance_days)
    if reserve_date < today or reserve_date > latest:
        return False, _details(
            "C6",
            "BR-002",
            {
                "advance_days": advance_days,
                "allowed_from": today.isoformat(),
                "allowed_to": latest.isoformat(),
                "requested_date": reserve_date.isoformat(),
            },
        )

    if time_utils.start_at(reserve_date, start_time) <= now:
        return False, _details(
            "C6", "BR-002", {"reason": "开始时间必须晚于当前时间"}
        )

    return True, None


def _rule_message(rule: str, db: Session) -> str:
    """C6 规则校验失败的中文提示（动态读取当前生效的参数值）。"""
    if rule == "BR-020":
        return "结束时间必须晚于开始时间，且一次预约不得跨日（TB-11）"
    if rule == "BR-001":
        granularity = settings.reservation_granularity_minutes
        return f"预约时间须按 {granularity} 分钟粒度对齐，系统不做自动取整"
    if rule == "BR-003":
        return f"单次预约时长不得超过 {policy.get(db, 'max_reservation_hours')} 小时"
    if rule == "BR-002":
        return f"只能预约今天起未来 {policy.get(db, 'advance_booking_days')} 天内的时段"
    return "预约时段不合法"


def check_reservation_rules(
    db: Session,
    *,
    user_id: int,
    seat_id: int,
    reserve_date: date,
    start_time: time,
    end_time: time,
    now=None,
) -> None:
    """M2 / FR-012：按 C1～C6 校验；失败时抛出带具体判定项的业务异常。

    拒绝顺序遵循 AD-01：C5 账户 → C1/C2 资源 → C6 规则 → C3/C4 冲突。
    """
    now = now or time_utils.now()

    valid, detail = _validate_interval(db, reserve_date, start_time, end_time, now)
    if not valid:
        rule = (detail or {}).get("rule", "BR-020")
        raise BusinessError(
            _rule_message(rule, db),
            code=f"C6_{rule}",
            status_code=422,
            details=detail,
        )

    # C5 用户资格
    user = db.get(User, user_id)
    if user is None:
        raise BusinessError("用户不存在", code="USER_NOT_FOUND", status_code=404)
    if user.account_status != AccountStatus.NORMAL.value:
        entry = db.scalar(
            select(BlacklistEntry)
            .where(
                BlacklistEntry.user_id == user_id,
                BlacklistEntry.released_at.is_(None),
            )
            .order_by(BlacklistEntry.id.desc())
        )
        params = {
            "account_status": user.account_status,
            "violation_count": user.violation_count,
        }
        if entry is not None:
            params["reason"] = entry.reason
            if entry.mode == BlacklistMode.AUTO.value and entry.expire_at is not None:
                # 只有自动限制有“预计解除时间”；手动限制须由管理员解除（BR-010 / ST-042）
                params["limit_until"] = entry.expire_at.isoformat()
            elif entry.mode == BlacklistMode.MANUAL.value:
                params["manual_restriction"] = True
        message = (
            "账户当前为「受限」，暂不能创建预约"
            if user.account_status == AccountStatus.RESTRICTED.value
            else "账户已停用，不能创建预约"
        )
        raise BusinessError(
            message,
            code="ST-047",
            status_code=403,
            details=_details("C5", "ST-047", params),
        )

    # C1 座位资源状态
    seat = db.get(Seat, seat_id)
    if seat is None:
        raise BusinessError("座位不存在", code="SEAT_NOT_FOUND", status_code=404)
    if seat.status != SeatStatus.AVAILABLE.value:
        raise BusinessError(
            f"座位当前为「{seat.status}」，不可预约",
            code="C1_BR-017",
            status_code=409,
            details=_details(
                "C1", "BR-017", {"seat_id": seat.id, "seat_status": seat.status}
            ),
        )

    # C2 自习室启用 + 开放时间
    room = db.get(Room, seat.room_id)
    if room is None or not room.enabled:
        raise BusinessError(
            "所属自习室已停用，不可预约",
            code="C2",
            status_code=409,
            details=_details("C2", "BR-017", {"room_id": seat.room_id}),
        )
    open_time = _parse_room_time(room.open_time)
    close_time = _parse_room_time(room.close_time)
    if not (open_time <= start_time and end_time <= close_time):
        raise BusinessError(
            "预约时段超出自习室开放时间",
            code="C2",
            status_code=409,
            details=_details(
                "C2",
                "BR-017",
                {
                    "open_time": room.open_time,
                    "close_time": room.close_time,
                },
            ),
        )

    # C2b 场地临时关闭（按时间窗生效，过期自动失效）
    closure = _blocking_closure(
        db, seat, reserve_date, start_time, end_time
    )
    if closure is not None:
        raise BusinessError(
            f"该时段场地临时关闭（原因：{closure.reason}），请另选时段",
            code="ROOM_CLOSED",
            status_code=409,
            details=_details(
                "C2",
                "BR-019",
                {
                    "closure_id": closure.id,
                    "start_at": closure.start_at.isoformat(),
                    "end_at": closure.end_at.isoformat(),
                },
            ),
        )

    # C6 每日次数上限
    daily_count = (
        db.scalar(
            select(func.count())
            .select_from(Reservation)
            .where(
                Reservation.user_id == user_id,
                Reservation.reserve_date == reserve_date,
                Reservation.status.in_(ACTIVE_STATUSES),
            )
        )
        or 0
    )
    daily_limit = policy.get(db, "daily_reservation_limit")
    if daily_count >= daily_limit:
        raise BusinessError(
            f"已超出每日预约次数上限（{daily_limit} 条/日）",
            code="C6_BR-004",
            status_code=422,
            details=_details(
                "C6",
                "BR-004",
                {
                    "max_per_day": daily_limit,
                    "current_count": daily_count,
                },
            ),
        )

    # C3 座位时段独占
    seat_conflicts = _active_overlaps(
        db,
        seat_id=seat_id,
        reserve_date=reserve_date,
        start_time=start_time,
        end_time=end_time,
    )
    if seat_conflicts:
        raise BusinessError(
            "该座位在所选时段已被占用",
            code="C3_BR-006",
            status_code=409,
            details=_details(
                "C3",
                "BR-006",
                {
                    "conflicts": [
                        {
                            "reservation_id": item.id,
                            "start_time": item.start_time.isoformat(),
                            "end_time": item.end_time.isoformat(),
                        }
                        for item in seat_conflicts
                    ]
                },
            ),
        )

    # C4 用户时段不重叠
    user_conflicts = _active_overlaps(
        db,
        user_id=user_id,
        reserve_date=reserve_date,
        start_time=start_time,
        end_time=end_time,
    )
    if user_conflicts:
        raise BusinessError(
            "你在该时段已有其他有效预约",
            code="C4_BR-005",
            status_code=409,
            details=_details(
                "C4",
                "BR-005",
                {
                    "conflicts": [
                        {
                            "reservation_id": item.id,
                            "start_time": item.start_time.isoformat(),
                            "end_time": item.end_time.isoformat(),
                        }
                        for item in user_conflicts
                    ]
                },
            ),
        )


def list_available_seats(
    db: Session,
    room_id: int,
    reserve_date: date,
    start_time: time,
    end_time: time,
    *,
    user_id: int,
    include_user_conflict: bool = False,
) -> list[Seat]:
    """M2 / FR-013：查询某时段可预约的座位。

    只读查询，按 C1（资源状态）、C3（座位占用）过滤；
    C5/C6 在创建预约时强制校验。返回的座位**不包含**“已预约/使用中”状态，
    座位资源状态始终保持原值（第 10.0 节 MD-01）。

    C4（本人时段冲突）默认仍会把结果清空——预约接口本身依旧拒绝冲突；
    `include_user_conflict=True` 时保留座位明细，只用于界面展示占用情况
    （本人已有预约时也要能看到别的座位是否被占）。"""
    if end_time <= start_time:
        raise BusinessError(
            "结束时间必须晚于开始时间，且一次预约不得跨日",
            code="C6_BR-020",
            status_code=422,
            details=_details(
                "C6",
                "BR-020",
                {
                    "start_time": start_time.isoformat(),
                    "end_time": end_time.isoformat(),
                },
            ),
        )

    granularity = settings.reservation_granularity_minutes
    if not (
        time_utils.is_aligned(start_time, granularity)
        and time_utils.is_aligned(end_time, granularity)
    ):
        raise BusinessError(
            f"时间必须按 {granularity} 分钟对齐",
            code="C6_BR-001",
            status_code=422,
            details=_details("C6", "BR-001", {"granularity_minutes": granularity}),
        )

    now = time_utils.now()
    today = now.date()
    advance_days = policy.get(db, "advance_booking_days")
    latest = today + timedelta(days=advance_days)
    if reserve_date < today or reserve_date > latest:
        raise BusinessError(
            f"只能查询 {today.isoformat()} 至 {latest.isoformat()} 的座位",
            code="C6_BR-002",
            status_code=422,
            details=_details(
                "C6",
                "BR-002",
                {
                    "advance_days": advance_days,
                    "allowed_from": today.isoformat(),
                    "allowed_to": latest.isoformat(),
                    "requested_date": reserve_date.isoformat(),
                },
            ),
        )

    room = db.get(Room, room_id)
    if room is None:
        raise BusinessError("自习室不存在", code="ROOM_NOT_FOUND", status_code=404)
    if not room.enabled:
        raise BusinessError(
            "该自习室已停用，当前不可预约",
            code="C2",
            status_code=409,
            details=_details("C2", "BR-017", {"room_id": room.id}),
        )
    open_time = _parse_room_time(room.open_time)
    close_time = _parse_room_time(room.close_time)
    if not (open_time <= start_time and end_time <= close_time):
        raise BusinessError(
            "查询时段超出自习室开放时间",
            code="C2",
            status_code=409,
            details=_details(
                "C2",
                "BR-017",
                {"open_time": room.open_time, "close_time": room.close_time},
            ),
        )

    # 候补排队（v0.2.0 工作线 B）：先惰性处理到期的优先资格；开关关闭时为空操作。
    # 局部导入避免 availability_service 与 waitlist_service 的循环依赖。
    from app.services import waitlist_service

    waitlist_service.expire_and_promote(
        db,
        room_id=room_id,
        reserve_date=reserve_date,
        start_time=start_time,
        end_time=end_time,
    )
    # 该时段有他人有效优先资格 → 409；持有人本人查询则隐藏他人持有的资格座位
    hidden_seat_ids = waitlist_service.hidden_seat_ids_for_others(
        db,
        user_id=user_id,
        room_id=room_id,
        reserve_date=reserve_date,
        start_time=start_time,
        end_time=end_time,
        now=now,
    )

    seats = list(
        db.scalars(
            select(Seat)
            .where(
                Seat.room_id == room_id,
                Seat.status == SeatStatus.AVAILABLE.value,
            )
            .order_by(Seat.seat_no)
        ).all()
    )

    occupied_seat_ids = {
        item.seat_id
        for item in _active_overlaps(
            db,
            reserve_date=reserve_date,
            start_time=start_time,
            end_time=end_time,
        )
    }

    # 场地临时关闭：窗口内的座位不进入可约集合（窗口结束后自动恢复）
    start_at = datetime.combine(reserve_date, start_time)
    end_at = datetime.combine(reserve_date, end_time)
    closures = list(
        db.scalars(
            select(RoomClosure).where(
                RoomClosure.room_id == room_id,
                RoomClosure.start_at < end_at,
                RoomClosure.end_at > start_at,
            )
        ).all()
    )
    closed_area_ids = {item.area_id for item in closures if item.area_id is not None}
    room_closed = any(item.area_id is None for item in closures)

    # C4：当前用户在该时段已有有效预约时，默认任何座位都会与其冲突；
    # 界面需要展示占用明细时（include_user_conflict）照常返回，预约接口仍会拒绝。
    user_conflict = bool(
        _active_overlaps(
            db,
            user_id=user_id,
            reserve_date=reserve_date,
            start_time=start_time,
            end_time=end_time,
        )
    )
    if user_conflict and not include_user_conflict:
        return []

    if room_closed:
        return []

    return [
        seat
        for seat in seats
        if seat.id not in occupied_seat_ids
        and seat.area_id not in closed_area_ids
        and seat.id not in hidden_seat_ids
    ]
