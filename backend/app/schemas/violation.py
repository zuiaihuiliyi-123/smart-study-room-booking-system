from datetime import datetime

from pydantic import BaseModel, Field

from app.models.enums import AppealStatus
from app.schemas.common import ORMModel


class ManualViolationCreate(BaseModel):
    reservation_id: int
    reason: str = Field(min_length=1, max_length=255)


class ViolationRead(ORMModel):
    id: int
    user_id: int
    reservation_id: int
    type: str
    reason: str
    operator_id: int | None = None
    created_at: datetime
    # FR-024：撤销信息（revoked_at 为空表示有效违约）
    revoked_at: datetime | None = None
    revoked_by: int | None = None
    revoke_reason: str | None = None
    # FR-024：该违约记录的唯一申诉（由服务层批量回填）
    appeal_id: int | None = None
    appeal_status: str | None = None


class ViolationAppealCreate(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


class ViolationAppealHandle(BaseModel):
    status: AppealStatus
    handle_note: str = Field(min_length=1, max_length=500)


class ViolationAppealRead(ORMModel):
    id: int
    violation_id: int
    user_id: int
    reason: str
    status: str
    handler_id: int | None = None
    handle_note: str | None = None
    handled_at: datetime | None = None
    created_at: datetime
    # 违约记录快照（列表展示用，由服务层填充）
    violation_type: str | None = None
    violation_reason: str | None = None
    violation_created_at: datetime | None = None
    reservation_id: int | None = None
