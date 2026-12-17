"""merge seat layout and waitlist heads

Revision ID: c1d2e3f4a5b6
Revises: a4b5c6d7e8f9, b2c3d4e5f6a7
Create Date: 2026-12-17

合并两条并行的迁移链，保持 Alembic 单 head：
- ``a4b5c6d7e8f9``：远程候补排队 / 规则参数 / 违约申诉迁移链的汇合点；
- ``b2c3d4e5f6a7``：座位布局坐标（``pos_x / pos_y``）与自由拖动坐标（``layout_x / layout_y``）。
两者都基于 ``f5a6b7c8d9e0``，互不依赖表结构，仅需合并 revision 节点。
"""

from collections.abc import Sequence

revision: str = "c1d2e3f4a5b6"
down_revision: str | Sequence[str] | None = ("a4b5c6d7e8f9", "b2c3d4e5f6a7")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
