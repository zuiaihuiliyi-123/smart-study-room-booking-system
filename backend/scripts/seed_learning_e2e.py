"""为 F05 真实接口 E2E 生成隔离的 SQLite 测试库（不接触 MySQL / 真实业务数据）。

用法（在 backend 目录）::

    python -m scripts.seed_learning_e2e --db-path ../frontend/.tmp/f05_e2e.sqlite

脚本只接受 ``sqlite://`` 文件库；每次都会重建该文件中的表并写入固定样例：
「今天及前 6 天」内 2 条主动签退完成（70+50=120 分钟）、1 条自动结束、
1 条已违约、1 条已取消、1 条使用中、1 条区间外完成，以及另一名学生 1 条完成记录。
与 docs/F05-个人学习数据中心开发任务书.md §6 的可手算样例一致。
"""

from __future__ import annotations

import argparse
from datetime import date, datetime, time, timedelta
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

import app.models  # noqa: F401  注册全部 ORM 模型
from app.core.database import Base
from app.core.security import hash_password
from app.models.enums import AccountStatus, ReservationStatus, Role, SeatStatus
from app.models.reservation import Reservation
from app.models.room import Room
from app.models.seat import Seat
from app.models.user import User
from app.utils import time_utils

E2E_STUDENT_NO = "e2e_student"
E2E_PASSWORD = "e2e_pass1234"
E2E_OTHER_NO = "e2e_other"


def _at(day: date, hour: int, minute: int) -> datetime:
    return datetime.combine(day, time(hour, minute))


def _student(db: Session, student_no: str, name: str) -> User:
    user = User(
        name=name,
        student_no=student_no,
        password_hash=hash_password(E2E_PASSWORD),
        role=Role.STUDENT.value,
        account_status=AccountStatus.NORMAL.value,
        violation_count=0,
    )
    db.add(user)
    db.flush()
    return user


def _reservation(
    db: Session,
    *,
    user: User,
    seat: Seat,
    day: date,
    start: time,
    end: time,
    status: ReservationStatus,
    key: str,
    check_in: datetime | None = None,
    check_out: datetime | None = None,
    auto_completed: bool = False,
    cancel_time: datetime | None = None,
) -> Reservation:
    reservation = Reservation(
        user_id=user.id,
        seat_id=seat.id,
        reserve_date=day,
        start_time=start,
        end_time=end,
        status=status.value,
        check_in_time=check_in,
        check_out_time=check_out,
        cancel_time=cancel_time,
        auto_completed=auto_completed,
        idempotency_key=key,
        created_at=time_utils.now(),
    )
    db.add(reservation)
    db.flush()
    return reservation


def seed(db_path: Path) -> None:
    db_path = db_path.resolve()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    today = time_utils.now().date()
    with session_factory() as db:
        target = _student(db, E2E_STUDENT_NO, "E2E 学生")
        other = _student(db, E2E_OTHER_NO, "另一名学生")

        room_a = Room(name="学习数据自习室 A", location="图书馆 3 楼", capacity=10)
        room_b = Room(name="学习数据自习室 B", location="图书馆 2 楼", capacity=10)
        db.add_all([room_a, room_b])
        db.flush()
        seat_a = Seat(room_id=room_a.id, seat_no="A-01", status=SeatStatus.AVAILABLE.value)
        seat_b = Seat(room_id=room_b.id, seat_no="B-01", status=SeatStatus.AVAILABLE.value)
        db.add_all([seat_a, seat_b])
        db.flush()

        day_6 = today - timedelta(days=6)
        # 12-11（今天-6 天）A：主动签到 08:55，签退 10:05，70 分钟
        _reservation(
            db,
            user=target,
            seat=seat_a,
            day=day_6,
            start=time(9, 0),
            end=time(10, 0),
            status=ReservationStatus.COMPLETED,
            key="f05-e2e-a-manual-1",
            check_in=_at(day_6, 8, 55),
            check_out=_at(day_6, 10, 5),
        )
        # 同一天 B：主动签到 14:00，签退 14:50，50 分钟
        _reservation(
            db,
            user=target,
            seat=seat_b,
            day=day_6,
            start=time(14, 0),
            end=time(15, 0),
            status=ReservationStatus.COMPLETED,
            key="f05-e2e-b-manual-2",
            check_in=_at(day_6, 14, 0),
            check_out=_at(day_6, 14, 50),
        )
        # 今天-4 天 A：系统自动结束（09:00 签到，10:00 自动结束）
        day_4 = today - timedelta(days=4)
        _reservation(
            db,
            user=target,
            seat=seat_a,
            day=day_4,
            start=time(9, 0),
            end=time(10, 0),
            status=ReservationStatus.COMPLETED,
            key="f05-e2e-a-auto",
            check_in=_at(day_4, 9, 0),
            check_out=_at(day_4, 10, 0),
            auto_completed=True,
        )
        # 今天-3 天 B：已违约
        day_3 = today - timedelta(days=3)
        _reservation(
            db,
            user=target,
            seat=seat_b,
            day=day_3,
            start=time(9, 0),
            end=time(10, 0),
            status=ReservationStatus.VIOLATED,
            key="f05-e2e-b-violated",
        )
        # 今天-2 天 B：已取消（不计入任何指标）
        day_2 = today - timedelta(days=2)
        _reservation(
            db,
            user=target,
            seat=seat_b,
            day=day_2,
            start=time(9, 0),
            end=time(10, 0),
            status=ReservationStatus.CANCELLED,
            key="f05-e2e-b-cancelled",
            cancel_time=_at(day_2, 8, 0),
        )
        # 今天 A：使用中（不计入任何指标）
        _reservation(
            db,
            user=target,
            seat=seat_a,
            day=today,
            start=time(9, 0),
            end=time(10, 0),
            status=ReservationStatus.IN_USE,
            key="f05-e2e-a-in-use",
            check_in=_at(today, 9, 0),
        )
        # 今天-7 天 A：已完成，位于默认 7 天区间之外
        day_7 = today - timedelta(days=7)
        _reservation(
            db,
            user=target,
            seat=seat_a,
            day=day_7,
            start=time(9, 0),
            end=time(10, 0),
            status=ReservationStatus.COMPLETED,
            key="f05-e2e-a-outside",
            check_in=_at(day_7, 9, 0),
            check_out=_at(day_7, 9, 40),
        )
        # 另一名学生区间内完成记录：不应出现在目标学生的统计中
        day_5 = today - timedelta(days=5)
        _reservation(
            db,
            user=other,
            seat=seat_a,
            day=day_5,
            start=time(10, 0),
            end=time(11, 0),
            status=ReservationStatus.COMPLETED,
            key="f05-e2e-other-completed",
            check_in=_at(day_5, 10, 0),
            check_out=_at(day_5, 11, 0),
        )
        db.commit()
    engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="生成 F05 真实接口 E2E 的隔离 SQLite 测试库")
    parser.add_argument("--db-path", required=True, help="SQLite 文件路径（如 ../frontend/.tmp/f05_e2e.sqlite）")
    args = parser.parse_args()
    db_path = Path(args.db_path)
    if db_path.suffix != ".sqlite":
        raise SystemExit("为降低误操作风险，--db-path 必须是 .sqlite 文件")
    seed(db_path)
    print(f"已生成隔离测试库：{db_path.resolve()}")
    print(f"E2E 学生账号：{E2E_STUDENT_NO} / {E2E_PASSWORD}（仅用于该临时 SQLite 库）")


if __name__ == "__main__":
    main()
