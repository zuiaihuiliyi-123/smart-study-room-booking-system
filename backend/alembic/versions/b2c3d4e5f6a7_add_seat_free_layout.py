"""add seat free layout coordinates

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-12-17

管理端座位布局编辑支持自由拖动：
- ``seats`` 新增 ``layout_x / layout_y``（相对地图宽高的归一化中心坐标，0～1，可空）；
- 为空表示按分区自动排布（兼容既有数据）；提供时地图优先按该坐标渲染座位。
"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "b2c3d4e5f6a7"
down_revision: str | None = "a1b2c3d4e5f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "seats",
        sa.Column(
            "layout_x",
            sa.Float(),
            nullable=True,
            comment="自由布局 X（0～1 归一化）",
        ),
    )
    op.add_column(
        "seats",
        sa.Column(
            "layout_y",
            sa.Float(),
            nullable=True,
            comment="自由布局 Y（0～1 归一化）",
        ),
    )
    op.create_check_constraint(
        "ck_seat_layout_x",
        "seats",
        "layout_x IS NULL OR (layout_x >= 0 AND layout_x <= 1)",
    )
    op.create_check_constraint(
        "ck_seat_layout_y",
        "seats",
        "layout_y IS NULL OR (layout_y >= 0 AND layout_y <= 1)",
    )


def downgrade() -> None:
    op.drop_constraint("ck_seat_layout_y", "seats", type_="check")
    op.drop_constraint("ck_seat_layout_x", "seats", type_="check")
    op.drop_column("seats", "layout_y")
    op.drop_column("seats", "layout_x")
