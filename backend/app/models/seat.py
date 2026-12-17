from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.enums import SeatStatus
from app.utils import time_utils


class Seat(Base):
    """座位（DR-003）。

    只在库中保存资源状态；不存储“是否被预约”，
    可预约性由可用性服务根据预约单实时计算（§10.4.2）。
    """

    __tablename__ = "seats"
    __table_args__ = (
        UniqueConstraint("room_id", "seat_no", name="uq_seat_room_no"),
        UniqueConstraint(
            "room_id", "pos_x", "pos_y", name="uq_seat_room_position"
        ),
        Index("ix_seat_room_status", "room_id", "status"),
        CheckConstraint(
            "status IN ('可用', '维修中', '停用')", name="ck_seat_status"
        ),
        CheckConstraint(
            "pos_x IS NULL OR (pos_x >= 0 AND pos_x < 12)",
            name="ck_seat_pos_x",
        ),
        CheckConstraint(
            "pos_y IS NULL OR (pos_y >= 0 AND pos_y < 10)",
            name="ck_seat_pos_y",
        ),
        CheckConstraint(
            "layout_x IS NULL OR (layout_x >= 0 AND layout_x <= 1)",
            name="ck_seat_layout_x",
        ),
        CheckConstraint(
            "layout_y IS NULL OR (layout_y >= 0 AND layout_y <= 1)",
            name="ck_seat_layout_y",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    room_id: Mapped[int] = mapped_column(
        ForeignKey("rooms.id", ondelete="RESTRICT"), index=True
    )
    area_id: Mapped[int | None] = mapped_column(
        ForeignKey("areas.id", ondelete="SET NULL"), nullable=True, index=True
    )
    seat_no: Mapped[str] = mapped_column(String(20), comment="自习室内唯一编号")
    seat_type: Mapped[str] = mapped_column(String(20), default="普通")
    has_power: Mapped[bool] = mapped_column(Boolean, default=False)
    near_window: Mapped[bool] = mapped_column(
        Boolean, default=False, comment="是否靠窗"
    )
    status: Mapped[str] = mapped_column(
        String(20), default=SeatStatus.AVAILABLE.value, index=True
    )
    pos_x: Mapped[int | None] = mapped_column(
        Integer, nullable=True, comment="布局列（0 起，12 列画布）"
    )
    pos_y: Mapped[int | None] = mapped_column(
        Integer, nullable=True, comment="布局行（0 起，10 行画布）"
    )
    # 自由拖动位置：相对地图宽高的归一化中心坐标（0～1）；为空表示按分区自动排布
    layout_x: Mapped[float | None] = mapped_column(
        Float, nullable=True, comment="自由布局 X（0～1 归一化）"
    )
    layout_y: Mapped[float | None] = mapped_column(
        Float, nullable=True, comment="自由布局 Y（0～1 归一化）"
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=time_utils.now)
