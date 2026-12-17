"""merge system_configs and violation_appeals heads

Revision ID: f5a6b7c8d9e0
Revises: c7d8e9f0a1b2, e3a7c9d1b5f2
Create Date: 2026-12-17

合并两条并行的迁移链，保持 Alembic 单 head：
- ``c7d8e9f0a1b2``：远程新增的 X1 规则参数中心（``system_configs`` 表）；
- ``e3a7c9d1b5f2``：FR-024 违约申诉（``violation_records`` 撤销字段 + ``violation_appeals`` 表）。
两者都基于 ``697420c344bd``，互不依赖表结构，仅需合并 revision 节点。
"""

from collections.abc import Sequence

revision: str = "f5a6b7c8d9e0"
down_revision: str | Sequence[str] | None = ("c7d8e9f0a1b2", "e3a7c9d1b5f2")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
