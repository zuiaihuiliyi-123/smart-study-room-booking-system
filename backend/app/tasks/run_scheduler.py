"""独立调度器进程入口：``python -m app.tasks.run_scheduler``。

- Web 进程设 ``SCHEDULER_ENABLED=false``，由本进程单独运行 APScheduler，
  这样 uvicorn 才能安全地开多 worker / 多实例；
- MySQL 上用会话级咨询锁 ``GET_LOCK`` 保证多实例部署时只有一个调度器真正执行任务
  （持锁连接保持打开直到进程退出；SQLite 等非 MySQL 方言跳过加锁）；
- 启动后写入一条心跳记录，``/health/ready`` 据此判断调度器是否存活；
- 收到 SIGINT / SIGTERM 时优雅停止并释放锁。
"""

from __future__ import annotations

import logging
import signal
import threading
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.core.config import settings
from app.core.database import engine
from app.core.logging import configure_logging
from app.services.event_subscribers import register_subscribers
from app.tasks.runtime import touch_scheduler_heartbeat
from app.tasks.scheduler import shutdown_scheduler, start_scheduler

logger = logging.getLogger(__name__)


def _is_mysql(target: Engine) -> bool:
    return target.dialect.name == "mysql"


def acquire_scheduler_lock(target: Engine | None = None) -> tuple[Any | None, bool]:
    """尝试获取 MySQL 会话级咨询锁，返回 ``(持锁连接, 是否成功)``。

    非 MySQL（例如测试用 SQLite）不做互斥，直接返回 ``(None, True)``。
    成功后必须保持该连接打开，锁才有效；释放请调用 ``release_scheduler_lock``。
    """
    db_engine = target or engine
    if not _is_mysql(db_engine):
        return None, True
    conn = db_engine.connect()
    try:
        acquired = conn.execute(
            text("SELECT GET_LOCK(:name, 0)"), {"name": settings.scheduler_lock_name}
        ).scalar()
    except Exception:
        conn.close()
        raise
    if acquired != 1:
        conn.close()
        return None, False
    return conn, True


def release_scheduler_lock(conn: Any | None) -> None:
    """释放会话级咨询锁并关闭持锁连接（未持锁时为空操作）。"""
    if conn is None:
        return
    try:
        conn.execute(
            text("SELECT RELEASE_LOCK(:name)"), {"name": settings.scheduler_lock_name}
        )
    finally:
        conn.close()


def run() -> int:
    """启动独立调度器并阻塞直到收到退出信号；返回进程退出码（0 成功 / 1 未能启动）。"""
    configure_logging()
    # X2：独立调度进程也要注册领域事件订阅者（如候补递补），与 API 进程保持一致
    register_subscribers()
    # 独立进程以本进程为准：不受 Web 侧 SCHEDULER_ENABLED=false 影响
    settings.scheduler_enabled = True

    try:
        lock_conn, acquired = acquire_scheduler_lock()
    except Exception:
        logger.exception("调度器启动失败：无法连接数据库获取调度锁")
        return 1
    if not acquired:
        logger.error(
            "调度器未启动：已有另一个调度器实例持有锁 %s", settings.scheduler_lock_name
        )
        return 1

    try:
        if not start_scheduler():
            logger.error("调度器启动失败")
            return 1
        touch_scheduler_heartbeat("独立调度器已启动")
        stop_event = threading.Event()

        def _handle_stop(signum: int, _frame: Any) -> None:
            logger.info("收到退出信号 %s，准备停止调度器", signum)
            stop_event.set()

        signal.signal(signal.SIGINT, _handle_stop)
        if hasattr(signal, "SIGTERM"):
            signal.signal(signal.SIGTERM, _handle_stop)

        lock_state = settings.scheduler_lock_name if lock_conn is not None else "未使用（非 MySQL）"
        logger.info("独立调度器已启动（调度锁=%s）", lock_state)
        while not stop_event.wait(1.0):
            pass
        shutdown_scheduler()
        logger.info("独立调度器已停止")
        return 0
    finally:
        release_scheduler_lock(lock_conn)


def main() -> None:
    raise SystemExit(run())


if __name__ == "__main__":
    main()
