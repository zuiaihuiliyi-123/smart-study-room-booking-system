"""add seat layout positions

Revision ID: a1b2c3d4e5f6
Revises: f5a6b7c8d9e0
Create Date: 2026-12-17

管理端座位布局编辑（在自习室区间内右键新增 / 移动 / 改属性）：
- ``seats`` 新增 ``pos_x / pos_y``（0 起的 12×10 网格坐标，可空）；
- 同一自习室内布局坐标唯一（``uq_seat_room_position``，NULL 可重复）；
- 迁移时为存量座位按「自习室 → 分区 → 座位号」顺序回填默认网格坐标，
  避免前端画布出现无坐标座位。
"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "a1b2c3d4e5f6"
down_revision: str | None = "f5a6b7c8d9e0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

LAYOUT_COLS = 12
LAYOUT_ROWS = 10


def _backfill_positions() -> None:
    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT id, room_id FROM seats "
            "ORDER BY room_id, (area_id IS NULL), area_id, seat_no, id"
        )
    ).fetchall()
    if not rows:
        return
    per_room: dict[int, int] = {}
    payload: list[dict[str, int]] = []
    for seat_id, room_id in rows:
        index = per_room.get(room_id, 0)
        per_room[room_id] = index + 1
        x = index % LAYOUT_COLS
        y = index // LAYOUT_COLS
        if y >= LAYOUT_ROWS:
            # 超出 12×10 画布容量的历史座位保持空坐标，由前端兜底排列
            continue
        payload.append({"id": seat_id, "pos_x": x, "pos_y": y})
    if payload:
        bind.execute(
            sa.text("UPDATE seats SET pos_x = :pos_x, pos_y = :pos_y WHERE id = :id"),
            payload,
        )


def upgrade() -> None:
    op.add_column(
        "seats",
        sa.Column("pos_x", sa.Integer(), nullable=True, comment="布局列（0 起，12 列画布）"),
    )
    op.add_column(
        "seats",
        sa.Column("pos_y", sa.Integer(), nullable=True, comment="布局行（0 起，10 行画布）"),
    )
    _backfill_positions()
    op.create_unique_constraint(
        "uq_seat_room_position", "seats", ["room_id", "pos_x", "pos_y"]
    )
    op.create_check_constraint(
        "ck_seat_pos_x", "seats", "pos_x IS NULL OR (pos_x >= 0 AND pos_x < 12)"
    )
    op.create_check_constraint(
        "ck_seat_pos_y", "seats", "pos_y IS NULL OR (pos_y >= 0 AND pos_y < 10)"
    )


def downgrade() -> None:
    op.drop_constraint("ck_seat_pos_y", "seats", type_="check")
    op.drop_constraint("ck_seat_pos_x", "seats", type_="check")
    op.drop_constraint("uq_seat_room_position", "seats", type_="unique")
    op.drop_column("seats", "pos_y")
    op.drop_column("seats", "pos_x")
