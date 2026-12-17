"""add violation appeals (FR-024)

Revision ID: e3a7c9d1b5f2
Revises: 697420c344bd
Create Date: 2026-12-17

FR-024 违约申诉闭环：
- `violation_records` 新增撤销字段（revoked_at / revoked_by / revoke_reason），
  撤销采用逻辑标记而非物理删除，保留记录供审计追溯；
- 新增 `violation_appeals`：学生 7 天内可对本人违约记录申诉 1 次
  （violation_id 唯一约束），管理员审核通过/驳回。
"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "e3a7c9d1b5f2"
down_revision: str | None = "697420c344bd"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "violation_records",
        sa.Column("revoked_at", sa.DateTime(), nullable=True, comment="撤销时间"),
    )
    op.add_column(
        "violation_records",
        sa.Column("revoked_by", sa.Integer(), nullable=True, comment="撤销操作人"),
    )
    op.add_column(
        "violation_records",
        sa.Column(
            "revoke_reason",
            sa.String(length=500),
            nullable=True,
            comment="撤销依据（申诉审核说明）",
        ),
    )
    op.create_foreign_key(
        "fk_violation_revoked_by",
        "violation_records",
        "users",
        ["revoked_by"],
        ["id"],
    )
    op.create_check_constraint(
        "ck_violation_revoke_reason",
        "violation_records",
        "revoked_at IS NULL OR revoke_reason IS NOT NULL",
    )
    op.create_index(
        "ix_violation_user_revoked",
        "violation_records",
        ["user_id", "revoked_at"],
        unique=False,
    )

    op.create_table(
        "violation_appeals",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("violation_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=False),
        sa.Column(
            "status", sa.String(length=20), nullable=False, server_default="待审核"
        ),
        sa.Column("handler_id", sa.Integer(), nullable=True),
        sa.Column("handle_note", sa.String(length=500), nullable=True),
        sa.Column("handled_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "status IN ('待审核', '已通过', '已驳回')",
            name="ck_violation_appeal_status",
        ),
        sa.CheckConstraint(
            "handled_at IS NULL OR (handler_id IS NOT NULL AND handle_note IS NOT NULL)",
            name="ck_violation_appeal_handled",
        ),
        sa.ForeignKeyConstraint(
            ["violation_id"], ["violation_records.id"]
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["handler_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("violation_id", name="uq_violation_appeal_violation"),
    )
    op.create_index(
        "ix_violation_appeal_user_status",
        "violation_appeals",
        ["user_id", "status"],
        unique=False,
    )
    op.create_index(
        "ix_violation_appeal_status_created",
        "violation_appeals",
        ["status", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_violation_appeal_status_created", table_name="violation_appeals"
    )
    op.drop_index(
        "ix_violation_appeal_user_status", table_name="violation_appeals"
    )
    op.drop_table("violation_appeals")

    op.drop_index("ix_violation_user_revoked", table_name="violation_records")
    op.drop_constraint(
        "ck_violation_revoke_reason", "violation_records", type_="check"
    )
    op.drop_constraint(
        "fk_violation_revoked_by", "violation_records", type_="foreignkey"
    )
    op.drop_column("violation_records", "revoke_reason")
    op.drop_column("violation_records", "revoked_by")
    op.drop_column("violation_records", "revoked_at")
