from pydantic import BaseModel, Field

from app.models.enums import SeatStatus
from app.schemas.common import ORMModel
from app.schemas.reservation import ReservationRead

#: 座位布局画布尺寸（管理端「编辑布局」与后端校验共用的唯一口径）
SEAT_LAYOUT_COLS = 12
SEAT_LAYOUT_ROWS = 10


class SeatCreate(BaseModel):
    room_id: int
    area_id: int | None = None
    seat_no: str = Field(min_length=1, max_length=20)
    seat_type: str = "普通"
    has_power: bool = False
    near_window: bool = False
    pos_x: int | None = Field(default=None, ge=0, lt=SEAT_LAYOUT_COLS)
    pos_y: int | None = Field(default=None, ge=0, lt=SEAT_LAYOUT_ROWS)
    layout_x: float | None = Field(default=None, ge=0, le=1)
    layout_y: float | None = Field(default=None, ge=0, le=1)


class SeatUpdate(BaseModel):
    """座位布局编辑：修改编号 / 分区 / 属性 / 坐标（未提供的字段保持不变）。"""

    seat_no: str | None = Field(default=None, min_length=1, max_length=20)
    area_id: int | None = None
    seat_type: str | None = Field(default=None, max_length=20)
    has_power: bool | None = None
    near_window: bool | None = None
    pos_x: int | None = Field(default=None, ge=0, lt=SEAT_LAYOUT_COLS)
    pos_y: int | None = Field(default=None, ge=0, lt=SEAT_LAYOUT_ROWS)
    layout_x: float | None = Field(default=None, ge=0, le=1)
    layout_y: float | None = Field(default=None, ge=0, le=1)
    reason: str | None = Field(default=None, max_length=255)


class SeatStatusUpdate(BaseModel):
    status: SeatStatus
    reason: str | None = Field(default=None, max_length=255)


class SeatRead(ORMModel):
    id: int
    room_id: int
    area_id: int | None = None
    seat_no: str
    seat_type: str
    has_power: bool
    near_window: bool
    status: str
    pos_x: int | None = None
    pos_y: int | None = None
    layout_x: float | None = None
    layout_y: float | None = None


class SeatOccupancyRead(BaseModel):
    """资源状态与「该时段占用」两个维度分别返回（FR-003 / FR-031）。"""

    seat: SeatRead
    occupied: bool
    reservation: ReservationRead | None = None


class SeatStatusBatchUpdate(BaseModel):
    seat_ids: list[int] = Field(min_length=1)
    status: SeatStatus
    reason: str = Field(min_length=1, max_length=255)


class SeatStatusBatchResult(BaseModel):
    updated: list[SeatRead]
    conflicts: list[ReservationRead] = Field(default_factory=list)
