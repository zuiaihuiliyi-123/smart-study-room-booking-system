"""单元测试：预约状态的条件更新语义（app/services/reservation_state.py）。

重点验证：
- 状态匹配时才写入，返回值反映是否命中；
- 状态不匹配时整行保持不变（调用方据此返回 409，而不是覆盖终态）；
- 同一意图第二次流转会失败（并发请求里只有一个能成功）；
- 函数本身不提交事务，由调用方统一提交/回滚。
"""

from datetime import datetime

from sqlalchemy import select

from app.models.enums import ReservationStatus
from app.models.reservation import Reservation
from app.services.reservation_state import transition_if_status


def _make_pending(
    db, make_user, make_room, make_seat, make_reservation, *, status: str
) -> Reservation:
    user = make_user(student_no="S9001")
    room = make_room()
    seat = make_seat(room.id)
    return make_reservation(user.id, seat.id, status=status)


def test_transition_applies_values_when_status_matches(
    db, make_user, make_room, make_seat, make_reservation
) -> None:
    reservation = _make_pending(
        db,
        make_user,
        make_room,
        make_seat,
        make_reservation,
        status=ReservationStatus.PENDING.value,
    )
    cancel_time = datetime(2026, 11, 25, 10, 0)

    changed = transition_if_status(
        db,
        reservation.id,
        ReservationStatus.PENDING.value,
        status=ReservationStatus.CANCELLED.value,
        cancel_time=cancel_time,
        cancel_reason="临时有事",
    )

    assert changed is True
    db.expire_all()
    row = db.get(Reservation, reservation.id)
    assert row is not None
    assert row.status == ReservationStatus.CANCELLED.value
    assert row.cancel_time == cancel_time
    assert row.cancel_reason == "临时有事"


def test_transition_returns_false_and_keeps_row_on_status_mismatch(
    db, make_user, make_room, make_seat, make_reservation
) -> None:
    """已完成的预约不能再被取消，且不会写入任何字段。"""
    reservation = _make_pending(
        db,
        make_user,
        make_room,
        make_seat,
        make_reservation,
        status=ReservationStatus.COMPLETED.value,
    )

    changed = transition_if_status(
        db,
        reservation.id,
        ReservationStatus.PENDING.value,
        status=ReservationStatus.CANCELLED.value,
        cancel_reason="不应写入",
    )

    assert changed is False
    db.expire_all()
    row = db.get(Reservation, reservation.id)
    assert row is not None
    assert row.status == ReservationStatus.COMPLETED.value
    assert row.cancel_reason is None


def test_second_transition_is_rejected(
    db, make_user, make_room, make_seat, make_reservation
) -> None:
    """同一个「待使用 → 已取消」意图只有第一次命中，模拟并发下的重复请求。"""
    reservation = _make_pending(
        db,
        make_user,
        make_room,
        make_seat,
        make_reservation,
        status=ReservationStatus.PENDING.value,
    )

    first = transition_if_status(
        db,
        reservation.id,
        ReservationStatus.PENDING.value,
        status=ReservationStatus.CANCELLED.value,
        cancel_reason="第一次",
    )
    second = transition_if_status(
        db,
        reservation.id,
        ReservationStatus.PENDING.value,
        status=ReservationStatus.CANCELLED.value,
        cancel_reason="第二次",
    )

    assert (first, second) == (True, False)
    db.expire_all()
    row = db.get(Reservation, reservation.id)
    assert row is not None
    assert row.cancel_reason == "第一次"


def test_transition_does_not_commit_transaction(
    db, make_user, make_room, make_seat, make_reservation
) -> None:
    """函数内不提交：回滚后状态回到调用前，由调用方决定事务边界。"""
    reservation = _make_pending(
        db,
        make_user,
        make_room,
        make_seat,
        make_reservation,
        status=ReservationStatus.PENDING.value,
    )

    changed = transition_if_status(
        db,
        reservation.id,
        ReservationStatus.PENDING.value,
        status=ReservationStatus.CANCELLED.value,
        cancel_reason="未提交",
    )
    assert changed is True
    inside = db.scalar(
        select(Reservation.status).where(Reservation.id == reservation.id)
    )
    assert inside == ReservationStatus.CANCELLED.value

    db.rollback()
    db.expire_all()

    row = db.get(Reservation, reservation.id)
    assert row is not None
    assert row.status == ReservationStatus.PENDING.value
    assert row.cancel_reason is None
