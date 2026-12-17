from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.enums import MessageType
from app.utils import time_utils


class StationMessage(Base):
    """站内通知（FR-060）：不接短信/邮件/微信，失败不得回滚业务。"""

    __tablename__ = "station_messages"
    __table_args__ = (
        Index("ix_message_user_read", "user_id", "is_read"),
        CheckConstraint(
            "type IN ('预约通知', '违约通知', '投诉反馈', '系统通知')",
            name="ck_message_type",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    type: Mapped[str] = mapped_column(
        String(20), default=MessageType.SYSTEM.value
    )
    title: Mapped[str] = mapped_column(String(100))
    content: Mapped[str] = mapped_column(String(500))
    related_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    related_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=time_utils.now)
