"""merge waitlist entries and system configs heads

Revision ID: f9a1b2c3d4e5
Revises: b8e4c2d9f1a3, c7d8e9f0a1b2
Create Date: 2026-12-17 16:30:00.000000

合并 v0.2.0 两条并行迁移链：
- ``b8e4c2d9f1a3``：工作线 B 候补排队 ``waitlist_entries``（接 ``697420c344bd``）；
- ``c7d8e9f0a1b2``：线 C X1 规则参数中心 ``system_configs``（接 ``697420c344bd``）。
本迁移只收敛 head，不改变任何表结构；降级时回退到 ``b8e4c2d9f1a3``（再分别降级两条链）。
"""

from collections.abc import Sequence

revision: str = "f9a1b2c3d4e5"
down_revision: tuple[str, ...] | None = ("b8e4c2d9f1a3", "c7d8e9f0a1b2")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
