"""就绪检查（/health/ready）的具体检查项：数据库、迁移版本、调度心跳。

每个检查自行捕获异常，详情只写服务端日志；响应体不含连接串、堆栈等内部信息。
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import func, text
from sqlalchemy.engine import Engine

from app.core.config import settings
from app.core.database import SessionLocal, engine
from app.models.task_execution import TaskExecution
from app.utils import time_utils

logger = logging.getLogger(__name__)

#: backend/ 目录（app/core/health.py 上溯三级）；不依赖启动时的工作目录。
_BACKEND_DIR = Path(__file__).resolve().parents[2]


def check_database(db_engine: Engine | None = None) -> dict[str, Any]:
    """数据库连通性：执行 SELECT 1。"""
    target = db_engine or engine
    try:
        with target.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"ok": True}
    except Exception:
        logger.exception("就绪检查失败：数据库不可用")
        return {"ok": False, "error": "database_unavailable"}


def _expected_heads() -> list[str]:
    config = Config(str(_BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(_BACKEND_DIR / "alembic"))
    return sorted(ScriptDirectory.from_config(config).get_heads())


def check_migrations(db_engine: Engine | None = None) -> dict[str, Any]:
    """数据库当前迁移版本与代码内 Alembic 单链 head 是否一致。"""
    target = db_engine or engine
    try:
        expected = _expected_heads()
        with target.connect() as conn:
            current = sorted(MigrationContext.configure(conn).get_current_heads())
        ok = bool(expected) and current == expected
        if not ok:
            logger.warning(
                "就绪检查：数据库迁移版本与代码不一致 current=%s head=%s", current, expected
            )
        return {"ok": ok, "current": current, "head": expected}
    except Exception:
        logger.exception("就绪检查失败：无法读取数据库迁移版本")
        return {"ok": False, "error": "migration_check_failed"}


def check_scheduler_heartbeat(
    timeout_seconds: int | None = None,
) -> dict[str, Any]:
    """调度心跳：task_executions 最近一次任务执行（或启动心跳）是否在超时窗口内。

    ``ok`` 如实反映心跳是否新鲜；是否把心跳作为就绪条件由
    ``settings.health_require_scheduler`` 决定（见 ``readiness_report``）。
    """
    required = settings.health_require_scheduler
    timeout = timeout_seconds or settings.scheduler_heartbeat_timeout_seconds
    now = time_utils.now()
    try:
        with SessionLocal() as db:
            last = db.query(func.max(TaskExecution.started_at)).scalar()
    except Exception:
        logger.exception("就绪检查失败：无法读取调度心跳")
        return {"ok": False, "required": required, "error": "heartbeat_unavailable"}

    age_seconds = None if last is None else max(0, int((now - last).total_seconds()))
    ok = age_seconds is not None and age_seconds <= timeout
    return {
        "ok": ok,
        "required": required,
        "last_heartbeat_at": last.isoformat(timespec="seconds") if last else None,
        "age_seconds": age_seconds,
        "timeout_seconds": timeout,
    }


def readiness_report() -> dict[str, Any]:
    """汇总三项就绪检查；仅当所有必需项通过时 status=ready。"""
    checks = {
        "database": check_database(),
        "migrations": check_migrations(),
        "scheduler": check_scheduler_heartbeat(),
    }
    scheduler_ok = bool(checks["scheduler"].get("ok")) or not settings.health_require_scheduler
    ready = bool(
        checks["database"].get("ok")
        and checks["migrations"].get("ok")
        and scheduler_ok
    )
    return {"status": "ready" if ready else "not_ready", "checks": checks}
