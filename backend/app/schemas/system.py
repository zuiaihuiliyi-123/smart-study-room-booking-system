from datetime import datetime

from pydantic import BaseModel, Field


class SystemConfigItem(BaseModel):
    """单个系统规则参数（当前生效值 + 默认值 + 元信息）。"""

    key: str
    category: str
    label: str
    description: str
    value_type: str
    unit: str
    min: int
    max: int
    editable: bool
    default: int
    value: int
    customized: bool
    version: int
    updated_by_id: int | None = None
    updated_by_name: str | None = None
    updated_at: datetime | None = None


class SystemConfigGroup(BaseModel):
    category: str
    items: list[SystemConfigItem]


class SystemConfigList(BaseModel):
    groups: list[SystemConfigGroup]


class SystemConfigUpdate(BaseModel):
    value: int = Field(description="新的参数值（整数）")
    version: int = Field(
        ge=0,
        description="当前版本号：未自定义时为 0；与他人并发修改不一致时返回 409",
    )
