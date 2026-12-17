"""add waitlist entries (v0.2.0 work line B)

Revision ID: b8e4c2d9f1a3
Revises: 697420c344bd
Create Date: 2026-12-17 10:00:00.000000

候补排队 MVP：新增 waitlist_entries 表。表结构变更需先在已有库执行
``alembic upgrade head``；不修改任何既有表与数据。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b8e4c2d9f1a3"
down_revision: str | None = "697420c344bd"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "waitlist_entries",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("room_id", sa.Integer(), nullable=False),
        sa.Column("reserve_date", sa.Date(), nullable=False),
        sa.Column("start_time", sa.Time(), nullable=False),
        sa.Column("end_time", sa.Time(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("granted_seat_id", sa.Integer(), nullable=True),
        sa.Column("granted_at", sa.DateTime(), nullable=True),
        sa.Column("expires_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["room_id"], ["rooms.id"]),
        sa.ForeignKeyConstraint(["granted_seat_id"], ["seats.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "start_time < end_time", name="ck_waitlist_time_order"
        ),
        sa.CheckConstraint(
            "status IN ('排队中', '优先中', '已兑现', '已过期', '已取消')",
            name="ck_waitlist_status",
        ),
    )
    op.create_index(
        op.f("ix_waitlist_entries_user_id"), "waitlist_entries", ["user_id"]
    )
    op.create_index(
        op.f("ix_waitlist_entries_room_id"), "waitlist_entries", ["room_id"]
    )
    op.create_index(
        op.f("ix_waitlist_entries_status"), "waitlist_entries", ["status"]
    )
    op.create_index(
        "ix_waitlist_queue",
        "waitlist_entries",
        ["room_id", "reserve_date", "start_time", "end_time", "status"],
    )
    op.create_index(
        "ix_waitlist_user_status", "waitlist_entries", ["user_id", "status"]
    )
    op.create_index(
        "ix_waitlist_granted_seat",
        "waitlist_entries",
        ["granted_seat_id", "status"],
    )


def downgrade() -> None:
    op.drop_index("ix_waitlist_granted_seat", table_name="waitlist_entries")
    op.drop_index("ix_waitlist_user_status", table_name="waitlist_entries")
    op.drop_index("ix_waitlist_queue", table_name="waitlist_entries")
    op.drop_index(op.f("ix_waitlist_entries_status"), table_name="waitlist_entries")
    op.drop_index(op.f("ix_waitlist_entries_room_id"), table_name="waitlist_entries")
    op.drop_index(op.f("ix_waitlist_entries_user_id"), table_name="waitlist_entries")
    op.drop_table("waitlist_entries")
