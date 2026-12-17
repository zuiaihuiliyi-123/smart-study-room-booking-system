from datetime import date, datetime, time

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    String,
    Time,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.enums import WaitlistStatus
from app.utils import time_utils


class WaitlistEntry(Base):
    """候补排队条目（v0.2.0 工作线 B · 候补排队 MVP）。

    一条候补 = 「自习室 + 日期 + 开始时间 + 结束时间」队列中的一位用户；
    FIFO 依据 ``created_at, id``。取消释放时段后队首进入「优先中」，
    在 ``expires_at`` 前对 ``granted_seat_id`` 享有优先预约资格；
    系统不自动代下单。
    """

    __tablename__ = "waitlist_entries"
    __table_args__ = (
        Index(
            "ix_waitlist_queue",
            "room_id",
            "reserve_date",
            "start_time",
            "end_time",
            "status",
        ),
        Index("ix_waitlist_user_status", "user_id", "status"),
        Index("ix_waitlist_granted_seat", "granted_seat_id", "status"),
        CheckConstraint("start_time < end_time", name="ck_waitlist_time_order"),
        CheckConstraint(
            "status IN ('排队中', '优先中', '已兑现', '已过期', '已取消')",
            name="ck_waitlist_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    room_id: Mapped[int] = mapped_column(ForeignKey("rooms.id"), index=True)
    reserve_date: Mapped[date] = mapped_column(Date)
    start_time: Mapped[time] = mapped_column(Time)
    end_time: Mapped[time] = mapped_column(Time)
    status: Mapped[str] = mapped_column(
        String(20), default=WaitlistStatus.QUEUED.value, index=True
    )
    granted_seat_id: Mapped[int | None] = mapped_column(
        ForeignKey("seats.id"), nullable=True, comment="优先资格对应的释放座位"
    )
    granted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, comment="优先资格截止时间"
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=time_utils.now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=time_utils.now, onupdate=time_utils.now
    )
