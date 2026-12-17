from datetime import date, datetime, time

from pydantic import BaseModel

from app.schemas.common import ORMModel


class WaitlistJoinRequest(BaseModel):
    """加入候补：自习室 + 日期 + 时段（起止时间需与一次预约完全一致）。"""

    room_id: int
    reserve_date: date
    start_time: time
    end_time: time


class WaitlistEntryRead(ORMModel):
    id: int
    room_id: int
    room_name: str | None = None
    reserve_date: date
    start_time: time
    end_time: time
    status: str
    position: int | None = None
    granted_seat_id: int | None = None
    granted_seat_no: str | None = None
    granted_at: datetime | None = None
    expires_at: datetime | None = None
    remaining_seconds: int | None = None
    created_at: datetime


class WaitlistSlotStatus(BaseModel):
    """选座页的候补状态：是否开启、是否满员、队列长度与本人条目。"""

    enabled: bool
    full: bool
    queue_length: int = 0
    my_entry: WaitlistEntryRead | None = None
