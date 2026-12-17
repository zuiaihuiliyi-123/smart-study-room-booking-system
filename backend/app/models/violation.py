from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.enums import AppealStatus, ViolationType
from app.utils import time_utils


class ViolationRecord(Base):
    """违约记录（DR-005）。

    自动违约与预约单一对一；手动违约允许一对多。
    自动违约的幂等由“预约单 + 违约类型”在服务层去重（FR-022）。

    FR-024：申诉通过后记录被撤销（``revoked_at`` 非空），不再计入
    ``user.violation_count`` 与看板统计；撤销不物理删除记录，保留审计追溯。
    """

    __tablename__ = "violation_records"
    __table_args__ = (
        UniqueConstraint(
            "reservation_id", "type", name="uq_violation_reservation_type"
        ),
        Index("ix_violation_user_time", "user_id", "created_at"),
        Index("ix_violation_user_revoked", "user_id", "revoked_at"),
        Index("ix_violation_reservation_type", "reservation_id", "type"),
        CheckConstraint(
            "type IN ('自动违约', '手动违约')", name="ck_violation_type"
        ),
        CheckConstraint(
            "revoked_at IS NULL OR revoke_reason IS NOT NULL",
            name="ck_violation_revoke_reason",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    reservation_id: Mapped[int] = mapped_column(
        ForeignKey("reservations.id"), index=True
    )
    type: Mapped[str] = mapped_column(String(20), default=ViolationType.AUTO.value)
    reason: Mapped[str] = mapped_column(String(255))
    operator_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), nullable=True, comment="手动登记的操作人"
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=time_utils.now)
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, comment="撤销时间（申诉通过）；为空表示有效违约"
    )
    revoked_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), nullable=True, comment="撤销操作人（审核通过的管理员）"
    )
    revoke_reason: Mapped[str | None] = mapped_column(
        String(500), nullable=True, comment="撤销依据（申诉审核说明）"
    )


class ViolationAppeal(Base):
    """违约申诉（FR-024）。

    - 学生本人只能在违约记录产生后 7 天内申诉 1 次；
    - ``violation_id`` 唯一约束保证同一违约记录不会出现第二条申诉（并发闸门）；
    - 管理员审核为「已通过」时撤销对应违约记录并重算累计有效违约次数；
      审核为「已驳回」时不改动违约记录。
    """

    __tablename__ = "violation_appeals"
    __table_args__ = (
        UniqueConstraint("violation_id", name="uq_violation_appeal_violation"),
        Index("ix_violation_appeal_user_status", "user_id", "status"),
        Index("ix_violation_appeal_status_created", "status", "created_at"),
        CheckConstraint(
            "status IN ('待审核', '已通过', '已驳回')",
            name="ck_violation_appeal_status",
        ),
        CheckConstraint(
            "handled_at IS NULL OR (handler_id IS NOT NULL AND handle_note IS NOT NULL)",
            name="ck_violation_appeal_handled",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    violation_id: Mapped[int] = mapped_column(ForeignKey("violation_records.id"))
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"), comment="申诉学生"
    )
    reason: Mapped[str] = mapped_column(String(500), comment="申诉理由")
    status: Mapped[str] = mapped_column(
        String(20), default=AppealStatus.PENDING.value
    )
    handler_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), nullable=True, comment="审核管理员"
    )
    handle_note: Mapped[str | None] = mapped_column(
        String(500), nullable=True, comment="审核说明 / 驳回理由"
    )
    handled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=time_utils.now)
