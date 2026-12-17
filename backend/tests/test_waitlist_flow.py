"""候补排队 MVP（v0.2.0 工作线 B）回归测试。

覆盖：开关关闭即不可用、仅满员可候补、FIFO 授予、他人选座/提交 409、
持有人下单兑现、过期顺延下一位、取消候补立即顺延、场地关闭不授予、
以及 HTTP 接口契约。
"""

from datetime import datetime, time, timedelta

import pytest
from sqlalchemy import func, select

from app.core.config import settings
from app.core.exceptions import BusinessError
from app.core.security import hash_password
from app.models.enums import ReservationStatus, Role, WaitlistStatus
from app.models.reservation import Reservation
from app.models.waitlist_entry import WaitlistEntry
from app.schemas.reservation import CancelRequest, ReservationCreate
from app.schemas.room import RoomCloseRequest
from app.schemas.waitlist import WaitlistJoinRequest
from app.services import (
    availability_service,
    notification_service,
    reservation_service,
    room_service,
    waitlist_service,
)
from app.tasks import waitlist_expiry
from app.utils import time_utils

NOW = datetime(2026, 12, 18, 10, 0)
DAY = datetime(2026, 12, 19).date()
START = time(14, 0)
END = time(16, 0)


@pytest.fixture()
def env(monkeypatch):
    """开启候补开关、冻结时间并捕获站内通知。"""
    clock = {"now": NOW}
    messages: list[dict] = []
    monkeypatch.setattr(settings, "waitlist_enabled", True)
    monkeypatch.setattr(time_utils, "now", lambda: clock["now"])
    monkeypatch.setattr(
        notification_service,
        "notify_safe",
        lambda **kwargs: messages.append(kwargs),
    )
    return {"clock": clock, "messages": messages}


def _join_payload(room_id: int, **overrides) -> WaitlistJoinRequest:
    values = {
        "room_id": room_id,
        "reserve_date": DAY,
        "start_time": START,
        "end_time": END,
    }
    values.update(overrides)
    return WaitlistJoinRequest(**values)


def _res_payload(seat_id: int, key: str, **overrides) -> ReservationCreate:
    values = {
        "seat_id": seat_id,
        "reserve_date": DAY,
        "start_time": START,
        "end_time": END,
        "idempotency_key": key,
    }
    values.update(overrides)
    return ReservationCreate(**values)


def _assert_code(exc_info, code: str) -> None:
    assert exc_info.value.code == code


def test_flag_off_rejects_waitlist_and_keeps_booking_behavior(
    db, make_user, make_room, make_seat, monkeypatch, env
) -> None:
    monkeypatch.setattr(settings, "waitlist_enabled", False)
    owner = make_user(student_no="WLOFF1")
    room = make_room()
    seat = make_seat(room.id)
    reservation_service.create_reservation(
        db, owner, _res_payload(seat.id, "off-owner-0001")
    )

    with pytest.raises(BusinessError) as exc:
        waitlist_service.join_waitlist(
            db, make_user(student_no="WLOFF2"), _join_payload(room.id)
        )
    _assert_code(exc, "WAITLIST_DISABLED")

    # 基线行为不变：无候补优先资格，他人抢已被占座位仍按冲突 409 拒绝
    with pytest.raises(BusinessError) as exc2:
        reservation_service.create_reservation(
            db, make_user(student_no="WLOFF3"), _res_payload(seat.id, "off-other-0001")
        )
    assert exc2.value.status_code == 409
    assert waitlist_service.expire_and_promote(db) == []


def test_join_requires_full_room_and_dedups(db, make_user, make_room, make_seat, env):
    owner = make_user(student_no="WLF001")
    room = make_room()
    seat = make_seat(room.id)
    other = make_user(student_no="WLF002")

    # 仍有余座时不能候补
    with pytest.raises(BusinessError) as exc:
        waitlist_service.join_waitlist(db, other, _join_payload(room.id))
    _assert_code(exc, "WAITLIST_NOT_FULL")

    reservation_service.create_reservation(
        db, owner, _res_payload(seat.id, "full-owner-0001")
    )
    first = waitlist_service.join_waitlist(db, other, _join_payload(room.id))
    again = waitlist_service.join_waitlist(db, other, _join_payload(room.id))
    assert first.id == again.id
    assert first.status == WaitlistStatus.QUEUED.value
    assert first.position == 1

    third = make_user(student_no="WLF003")
    second = waitlist_service.join_waitlist(db, third, _join_payload(room.id))
    assert second.position == 2
    assert (
        db.scalar(
            select(func.count())
            .select_from(WaitlistEntry)
            .where(WaitlistEntry.room_id == room.id)
        )
        == 2
    )


def test_cancel_releases_priority_fifo_without_auto_booking(
    db, make_user, make_room, make_seat, env
):
    owner = make_user(student_no="WLG001")
    head = make_user(student_no="WLG002")
    tail = make_user(student_no="WLG003")
    room = make_room()
    seat = make_seat(room.id)
    reservation = reservation_service.create_reservation(
        db, owner, _res_payload(seat.id, "grant-owner-0001")
    )
    waitlist_service.join_waitlist(db, head, _join_payload(room.id))
    waitlist_service.join_waitlist(db, tail, _join_payload(room.id))
    env["messages"].clear()

    reservation_service.cancel_my_reservation(
        db, owner.id, reservation.id, CancelRequest(reason="测试释放")
    )
    db.expire_all()
    entries = {item.user_id: item for item in db.scalars(select(WaitlistEntry)).all()}
    assert entries[head.id].status == WaitlistStatus.PRIORITY.value
    assert entries[head.id].granted_seat_id == seat.id
    assert entries[head.id].expires_at == NOW + timedelta(minutes=10)
    assert entries[tail.id].status == WaitlistStatus.QUEUED.value

    # 不自动代下单：预约表只有原来那条已取消的预约，持有人没有任何新预约
    assert db.scalar(select(func.count()).select_from(Reservation)) == 1
    assert (
        db.scalar(
            select(func.count())
            .select_from(Reservation)
            .where(Reservation.user_id == head.id)
        )
        == 0
    )

    granted = [m for m in env["messages"] if m["title"] == "候补优先资格已生效"]
    assert len(granted) == 1
    assert granted[0]["user_id"] == head.id
    assert granted[0]["related_type"] == "候补"


def test_priority_hold_blocks_others_but_allows_holder(
    db, make_user, make_room, make_seat, env
):
    owner = make_user(student_no="WLH001")
    head = make_user(student_no="WLH002")
    outsider = make_user(student_no="WLH003")
    room = make_room()
    seat = make_seat(room.id)
    reservation = reservation_service.create_reservation(
        db, owner, _res_payload(seat.id, "hold-owner-0001")
    )
    waitlist_service.join_waitlist(db, head, _join_payload(room.id))
    reservation_service.cancel_my_reservation(
        db, owner.id, reservation.id, CancelRequest(reason="释放")
    )

    # 他人选座查询 → 409
    with pytest.raises(BusinessError) as exc:
        availability_service.list_available_seats(
            db,
            room.id,
            DAY,
            START,
            END,
            user_id=outsider.id,
            include_user_conflict=True,
        )
    _assert_code(exc, "WAITLIST_PRIORITY_HOLD")

    # 他人提交 → 409
    with pytest.raises(BusinessError) as exc2:
        reservation_service.create_reservation(
            db, outsider, _res_payload(seat.id, "hold-outsider-0001")
        )
    _assert_code(exc2, "WAITLIST_PRIORITY_HOLD")

    # 持有人可以正常选座并提交
    visible = availability_service.list_available_seats(
        db, room.id, DAY, START, END, user_id=head.id, include_user_conflict=True
    )
    assert [item.id for item in visible] == [seat.id]
    booked = reservation_service.create_reservation(
        db, head, _res_payload(seat.id, "hold-holder-0001")
    )
    assert booked.status == ReservationStatus.PENDING.value

    db.expire_all()
    entry = db.scalar(select(WaitlistEntry).where(WaitlistEntry.user_id == head.id))
    assert entry.status == WaitlistStatus.FULFILLED.value

    # 兑现后优先资格消失：座位已被持有人占用，他人查询恢复为「无可约座位」
    assert (
        availability_service.list_available_seats(
            db,
            room.id,
            DAY,
            START,
            END,
            user_id=outsider.id,
            include_user_conflict=True,
        )
        == []
    )


class _SessionCtx:
    def __init__(self, session):
        self.session = session

    def __enter__(self):
        return self.session

    def __exit__(self, *args):
        return False


def test_expired_priority_passes_to_next_holder(
    db, make_user, make_room, make_seat, env, monkeypatch
):
    owner = make_user(student_no="WLI001")
    first = make_user(student_no="WLI002")
    second = make_user(student_no="WLI003")
    room = make_room()
    seat = make_seat(room.id)
    reservation = reservation_service.create_reservation(
        db, owner, _res_payload(seat.id, "exp-owner-0001")
    )
    waitlist_service.join_waitlist(db, first, _join_payload(room.id))
    waitlist_service.join_waitlist(db, second, _join_payload(room.id))
    reservation_service.cancel_my_reservation(
        db, owner.id, reservation.id, CancelRequest(reason="释放")
    )
    env["messages"].clear()

    # 资格期内：排第二的用户仍被 409 拦截
    with pytest.raises(BusinessError) as exc:
        reservation_service.create_reservation(
            db, second, _res_payload(seat.id, "exp-second-0001")
        )
    _assert_code(exc, "WAITLIST_PRIORITY_HOLD")

    # 推进到过期之后：定时任务把资格顺延给下一位
    env["clock"]["now"] = NOW + timedelta(minutes=11)
    monkeypatch.setattr(waitlist_expiry, "SessionLocal", lambda: _SessionCtx(db))
    result = waitlist_expiry.expire_waitlist_priorities()
    assert "过期 1 条" in result and "顺延 1 条" in result

    db.expire_all()
    entries = {item.user_id: item for item in db.scalars(select(WaitlistEntry)).all()}
    assert entries[first.id].status == WaitlistStatus.EXPIRED.value
    assert entries[second.id].status == WaitlistStatus.PRIORITY.value
    assert entries[second.id].granted_seat_id == seat.id
    assert entries[second.id].expires_at == NOW + timedelta(minutes=21)
    titles = {(m["user_id"], m["title"]) for m in env["messages"]}
    assert (first.id, "候补优先资格已过期") in titles
    assert (second.id, "候补优先资格已生效") in titles

    # 顺延后第二人可下单并兑现
    booked = reservation_service.create_reservation(
        db, second, _res_payload(seat.id, "exp-second-0002")
    )
    assert booked.status == ReservationStatus.PENDING.value


def test_overlapping_waitlist_interval_gets_priority_on_release(
    db, make_user, make_room, make_seat, env
):
    """候补时段与释放预约时段只需重叠，不要求起止时间完全一致。"""
    owner = make_user(student_no="WLO001")
    waiter = make_user(student_no="WLO002")
    room = make_room()
    seat = make_seat(room.id)
    reservation = reservation_service.create_reservation(
        db,
        owner,
        _res_payload(
            seat.id,
            "ov-owner-0001",
            start_time=time(14, 30),
            end_time=time(15, 30),
        ),
    )
    waitlist_service.join_waitlist(db, waiter, _join_payload(room.id))
    reservation_service.cancel_my_reservation(
        db, owner.id, reservation.id, CancelRequest(reason="释放")
    )

    db.expire_all()
    entry = db.scalar(select(WaitlistEntry).where(WaitlistEntry.user_id == waiter.id))
    assert entry.status == WaitlistStatus.PRIORITY.value
    assert entry.granted_seat_id == seat.id
    # 持有人按自己原候补时段（14:00–16:00）提交即可（系统不自动下单）
    booked = reservation_service.create_reservation(
        db, waiter, _res_payload(seat.id, "ov-waiter-0001")
    )
    assert booked.status == ReservationStatus.PENDING.value
    assert booked.start_time == START
    assert booked.end_time == END


def test_cancel_priority_entry_passes_to_next(db, make_user, make_room, make_seat, env):
    owner = make_user(student_no="WLJ001")
    head = make_user(student_no="WLJ002")
    tail = make_user(student_no="WLJ003")
    room = make_room()
    seat = make_seat(room.id)
    reservation = reservation_service.create_reservation(
        db, owner, _res_payload(seat.id, "cancel-owner-0001")
    )
    waitlist_service.join_waitlist(db, head, _join_payload(room.id))
    waitlist_service.join_waitlist(db, tail, _join_payload(room.id))
    reservation_service.cancel_my_reservation(
        db, owner.id, reservation.id, CancelRequest(reason="释放")
    )

    head_entry = db.scalar(select(WaitlistEntry).where(WaitlistEntry.user_id == head.id))
    assert head_entry.status == WaitlistStatus.PRIORITY.value
    waitlist_service.cancel_my_waitlist(db, head.id, head_entry.id)
    db.expire_all()
    entries = {item.user_id: item for item in db.scalars(select(WaitlistEntry)).all()}
    assert entries[head.id].status == WaitlistStatus.CANCELLED.value
    assert entries[tail.id].status == WaitlistStatus.PRIORITY.value
    assert entries[tail.id].granted_seat_id == seat.id


def test_room_closure_cancel_does_not_grant_priority(
    db, make_user, make_room, make_seat, env
):
    owner = make_user(student_no="WLK001")
    waiter = make_user(student_no="WLK002")
    admin = make_user(student_no="WLKADM", role=Role.ADMIN.value)
    room = make_room()
    seat = make_seat(room.id)
    reservation = reservation_service.create_reservation(
        db, owner, _res_payload(seat.id, "close-owner-0001")
    )
    waitlist_service.join_waitlist(db, waiter, _join_payload(room.id))

    payload = RoomCloseRequest(
        start_at=datetime(DAY.year, DAY.month, DAY.day, 13, 0),
        end_at=datetime(DAY.year, DAY.month, DAY.day, 17, 0),
        reason="考试占用",
        cancel_affected=True,
        expected_reservation_ids=[reservation.id],
    )
    room_service.close_room(db, room.id, payload, admin.id)

    db.expire_all()
    entry = db.scalar(select(WaitlistEntry).where(WaitlistEntry.user_id == waiter.id))
    assert entry.status == WaitlistStatus.QUEUED.value
    assert entry.granted_seat_id is None


def _login(api_client, student_no: str, password: str) -> dict[str, str]:
    response = api_client.post(
        "/api/v1/auth/login",
        json={"student_no": student_no, "password": password},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_waitlist_http_endpoints(
    api_client, db, make_user, make_room, make_seat, env
) -> None:
    owner = make_user(
        student_no="WLH101",
        name="占座者",
        password_hash=hash_password("student123"),
    )
    make_user(
        student_no="WLH102",
        name="候补者",
        password_hash=hash_password("student123"),
    )
    room = make_room()
    seat = make_seat(room.id)
    reservation_service.create_reservation(
        db, owner, _res_payload(seat.id, "http-owner-0001")
    )
    headers = _login(api_client, "WLH102", "student123")
    params = {
        "room_id": room.id,
        "reserve_date": DAY.isoformat(),
        "start_time": "14:00",
        "end_time": "16:00",
    }

    status = api_client.get("/api/v1/waitlist/slot", params=params, headers=headers)
    assert status.status_code == 200, status.text
    body = status.json()
    assert body["enabled"] is True
    assert body["full"] is True
    assert body["my_entry"] is None

    joined = api_client.post("/api/v1/waitlist", headers=headers, json=params)
    assert joined.status_code == 200, joined.text
    created = joined.json()
    assert created["status"] == "排队中"
    assert created["position"] == 1

    mine = api_client.get("/api/v1/waitlist/me", headers=headers)
    assert mine.status_code == 200, mine.text
    assert mine.json()["total"] == 1

    cancelled = api_client.post(
        f"/api/v1/waitlist/{created['id']}/cancel", headers=headers
    )
    assert cancelled.status_code == 200, cancelled.text


def test_waitlist_http_disabled_returns_switch_off(
    api_client, db, make_user, make_room, make_seat, env, monkeypatch
) -> None:
    monkeypatch.setattr(settings, "waitlist_enabled", False)
    make_user(
        student_no="WLH201",
        name="学生",
        password_hash=hash_password("student123"),
    )
    room = make_room()
    make_seat(room.id)
    headers = _login(api_client, "WLH201", "student123")
    params = {
        "room_id": room.id,
        "reserve_date": DAY.isoformat(),
        "start_time": "14:00",
        "end_time": "16:00",
    }
    status = api_client.get("/api/v1/waitlist/slot", params=params, headers=headers)
    assert status.status_code == 200, status.text
    assert status.json() == {
        "enabled": False,
        "full": False,
        "queue_length": 0,
        "my_entry": None,
    }
    joined = api_client.post("/api/v1/waitlist", headers=headers, json=params)
    assert joined.status_code == 404, joined.text
    assert joined.json()["code"] == "WAITLIST_DISABLED"
