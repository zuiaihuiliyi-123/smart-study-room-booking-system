from apscheduler.schedulers.background import BackgroundScheduler

from app.core.config import settings
from app.tasks.registry import TASKS
from app.tasks.runtime import run_scheduled_task

scheduler = BackgroundScheduler(timezone=settings.app_timezone)


def _job(task_name: str, operation):
    return lambda: run_scheduled_task(task_name, operation)


def start_scheduler() -> bool:
    """按 X3 任务注册表启动调度器；返回调度器当前是否在运行（被禁用时返回 False）。"""
    if not settings.scheduler_enabled:
        return False
    if scheduler.running:
        return True
    common_options = {
        "max_instances": 1,
        "coalesce": True,
        "misfire_grace_time": settings.scheduler_misfire_grace_seconds,
        "replace_existing": True,
    }
    # 新增定时任务只需在 app/tasks/registry.py 的 TASKS 追加 1 行，本文件无需改动
    for spec in TASKS:
        scheduler.add_job(
            _job(spec.id, spec.operation),
            spec.trigger,
            id=spec.id,
            name=spec.name,
            **spec.trigger_kwargs,
            **common_options,
        )
    scheduler.start()
    return True


def shutdown_scheduler() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)
