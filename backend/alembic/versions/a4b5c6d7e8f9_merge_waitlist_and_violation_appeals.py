"""merge waitlist and violation appeals heads

Revision ID: a4b5c6d7e8f9
Revises: f9a1b2c3d4e5, f5a6b7c8d9e0
Create Date: 2026-12-17 17:00:00.000000

合并 v0.2.0 并行迁移链的最终节点（无表结构变化，仅收敛 head）：
- ``f9a1b2c3d4e5``：候补排队 ``waitlist_entries`` + 规则参数中心 ``system_configs``；
- ``f5a6b7c8d9e0``：``system_configs`` + 违约申诉（``violation_appeals`` / 违约撤销字段）。
"""

from collections.abc import Sequence

revision: str = "a4b5c6d7e8f9"
down_revision: str | Sequence[str] | None = ("f9a1b2c3d4e5", "f5a6b7c8d9e0")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
