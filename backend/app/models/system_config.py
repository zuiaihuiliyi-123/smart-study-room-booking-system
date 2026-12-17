from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.utils import time_utils


class SystemConfig(Base):
    """系统规则参数覆盖值（X1 参数中心 / FR-064）。

    不预置种子行：无行即回落 Settings 默认值；首次修改才落行，恢复默认即删除该行。
    ``version`` 用于乐观并发控制（PUT 时与当前版本比对，不一致返回 409）。
    """

    __tablename__ = "system_configs"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    config_key: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    value: Mapped[str] = mapped_column(String(255), nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    updated_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=time_utils.now, onupdate=time_utils.now
    )
