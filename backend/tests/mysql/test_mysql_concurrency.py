"""MySQL 并发一致性用例（``pytest -m mysql``，需设置 MYSQL_TEST_DATABASE_URL）。

验证真实 MySQL 行锁 + 唯一约束下的预约并发语义：
1. 20 个用户并发抢同一座位同一时段：恰好 1 条成功，其余为业务冲突（非 500），
   reservation_slots 无重复 (seat_id, slot_start)；
2. 同一用户并发抢两个不同座位同一时段：仅 1 条成功（BR-005 用户时段不重叠）；
3. 同一幂等键并发提交：返回同一预约单，不重复落库。
"""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time

import pytest

from app.core.exceptions import BusinessError
from app.core.security import hash_password
from app.models.enums import AccountStatus, Role, SeatStatus
from app.models.reservation import Reservation
from app.models.reservation_slot import ReservationSlot
from app.models.room import Room
from app.models.seat import Seat
from app.models.user import User
from app.schemas.reservation import ReservationCreate
from app.services import notification_service, reservation_service
from app.utils import time_utils

pytestmark = pytest.mark.mysql

FIXED_NOW = datetime(2026, 12, 17, 10, 0)  # 周四
D1 = FIXED_NOW.date().replace(day=18)  # 周五，次日 14:00-15:00
BARRIER_TIMEOUT = 15


@pytest.fixture(autouse=True)
def _freeze_now_and_silence(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(time_utils, "now", lambda: FIXED_NOW)
    monkeypatch.setattr(notification_service, "notify_safe", lambda **kwargs: None)


def _seed(factory, *, users: int = 1, seats: int = 1):
    """建 1 间自习室 + 若干可用座位 + 若干正常学生，返回 (seat_ids, user_ids)。"""
    with factory() as db:
        room = Room(name="MySQL 并发自习室", location="测试")
        db.add(room)
        db.flush()
        seat_ids: list[int] = []
        for index in range(seats):
            seat = Seat(
                room_id=room.id,
                seat_no=f"MY-{index + 1:02d}",
                seat_type="普通",
                status=SeatStatus.AVAILABLE.value,
            )
            db.add(seat)
            db.flush()
            seat_ids.append(seat.id)
        user_ids: list[int] = []
        for index in range(users):
            user = User(
                name=f"并发学生{index}",
                student_no=f"MYC{index:03d}",
                password_hash=hash_password("Ss123456"),
                role=Role.STUDENT.value,
                account_status=AccountStatus.NORMAL.value,
            )
            db.add(user)
            db.flush()
            user_ids.append(user.id)
        db.commit()
        return seat_ids, user_ids


def _payload(seat_id: int, key: str, start: time = time(14, 0), end: time = time(15, 0)):
    return ReservationCreate(
        seat_id=seat_id,
        reserve_date=D1,
        start_time=start,
        end_time=end,
        idempotency_key=key,
    )


def test_20_concurrent_users_same_seat_only_one_succeeds(
    mysql_session_factory,
) -> None:
    seat_ids, user_ids = _seed(mysql_session_factory, users=20, seats=1)
    seat_id = seat_ids[0]
    barrier = threading.Barrier(len(user_ids), timeout=BARRIER_TIMEOUT)

    def attempt(user_id: int) -> tuple[str, str]:
        with mysql_session_factory() as db:
            user = db.get(User, user_id)
            barrier.wait()
            try:
                reservation_service.create_reservation(
                    db, user, _payload(seat_id, f"mysql-conc-{user_id:03d}")
                )
                return "success", ""
            except BusinessError as exc:
                return "conflict", exc.code
            except Exception as exc:  # noqa: BLE001 - 任何非业务冲突都算失败
                return "error", f"{type(exc).__name__}: {exc}"

    with ThreadPoolExecutor(max_workers=len(user_ids)) as pool:
        futures = [pool.submit(attempt, uid) for uid in user_ids]
        outcomes = [future.result() for future in futures]

    successes = [item for item in outcomes if item[0] == "success"]
    errors = [item for item in outcomes if item[0] == "error"]
    assert not errors, f"并发抢座出现非业务异常：{errors}"
    assert len(successes) == 1, f"期望恰好 1 条成功，实际 {len(successes)}：{outcomes}"

    with mysql_session_factory() as db:
        assert db.query(Reservation).count() == 1
        slots = db.query(ReservationSlot).filter_by(seat_id=seat_id).all()
        # 14:00-15:00 按 5 分钟粒度 = 12 个 slot，且 (seat_id, slot_start) 无重复
        assert len(slots) == 12
        assert len({(row.seat_id, row.slot_start) for row in slots}) == 12


def test_same_user_concurrent_two_seats_only_one_succeeds(
    mysql_session_factory,
) -> None:
    seat_ids, user_ids = _seed(mysql_session_factory, users=1, seats=2)
    user_id = user_ids[0]
    barrier = threading.Barrier(len(seat_ids), timeout=BARRIER_TIMEOUT)

    def attempt(seat_id: int) -> tuple[str, str]:
        with mysql_session_factory() as db:
            user = db.get(User, user_id)
            barrier.wait()
            try:
                reservation_service.create_reservation(
                    db, user, _payload(seat_id, f"mysql-user-{seat_id}")
                )
                return "success", ""
            except BusinessError as exc:
                return "conflict", exc.code
            except Exception as exc:  # noqa: BLE001
                return "error", f"{type(exc).__name__}: {exc}"

    with ThreadPoolExecutor(max_workers=len(seat_ids)) as pool:
        outcomes = [future.result() for future in [pool.submit(attempt, sid) for sid in seat_ids]]

    assert all(item[0] != "error" for item in outcomes), outcomes
    assert len([item for item in outcomes if item[0] == "success"]) == 1, outcomes

    with mysql_session_factory() as db:
        assert db.query(Reservation).count() == 1


def test_concurrent_same_idempotency_key_creates_one_reservation(
    mysql_session_factory,
) -> None:
    seat_ids, user_ids = _seed(mysql_session_factory, users=1, seats=1)
    seat_id, user_id = seat_ids[0], user_ids[0]
    workers = 5
    barrier = threading.Barrier(workers, timeout=BARRIER_TIMEOUT)

    def attempt(_: int) -> tuple[str, object]:
        with mysql_session_factory() as db:
            user = db.get(User, user_id)
            barrier.wait()
            try:
                reservation = reservation_service.create_reservation(
                    db, user, _payload(seat_id, "mysql-idem-key-01")
                )
                return "ok", reservation.id
            except Exception as exc:  # noqa: BLE001
                return "error", f"{type(exc).__name__}: {exc}"

    with ThreadPoolExecutor(max_workers=workers) as pool:
        outcomes = [future.result() for future in [pool.submit(attempt, i) for i in range(workers)]]

    assert all(item[0] == "ok" for item in outcomes), outcomes
    ids = {item[1] for item in outcomes}
    assert len(ids) == 1, f"同一幂等键应返回同一预约单，实际 {ids}"
    with mysql_session_factory() as db:
        assert db.query(Reservation).count() == 1
