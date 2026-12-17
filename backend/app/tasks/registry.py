"""X3 定时任务注册表（注册式调度）。

新增一个定时任务 = 新增任务模块（含纯函数业务入口）+ 在 ``TASKS`` 追加 1 行；
``scheduler.py`` 不再需要改动。任务 id / name / 触发频率与注册表一一对应，
``start_scheduler`` 遍历注册表调用 ``add_job``，公共调度参数（max_instances、
coalesce、misfire_grace_time、replace_existing）保持不变。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from app.tasks.auto_end_reservation import finish_expired_reservations
from app.tasks.auto_violation import scan_auto_violations
from app.tasks.blacklist_expiry import release_expired_restrictions
from app.tasks.complaint_auto_close import close_stale_complaints
from app.tasks.login_attempt_cleanup import cleanup_login_attempts
from app.tasks.waitlist_expiry import expire_waitlist_priorities


@dataclass(frozen=True)
class TaskSpec:
    """一个定时任务的注册项。"""

    id: str
    name: str
    trigger: str
    trigger_kwargs: dict[str, Any]
    operation: Callable[[], Any]
    description: str


TASKS: list[TaskSpec] = [
    TaskSpec(
        id="auto_violation",
        name="自动违约扫描",
        trigger="interval",
        trigger_kwargs={"minutes": 1},
        operation=scan_auto_violations,
        description="每分钟扫描超时未签到的待使用预约并登记自动违约",
    ),
    TaskSpec(
        id="auto_end_reservation",
        name="自动结束预约",
        trigger="interval",
        trigger_kwargs={"minutes": 1},
        operation=finish_expired_reservations,
        description="每分钟把已到结束时间的使用中预约自动结束",
    ),
    TaskSpec(
        id="blacklist_expiry",
        name="黑名单到期解除",
        trigger="interval",
        trigger_kwargs={"minutes": 10},
        operation=release_expired_restrictions,
        description="每 10 分钟解除已到期的自动限制并恢复账户状态",
    ),
    TaskSpec(
        id="complaint_auto_close",
        name="投诉超时关闭",
        trigger="interval",
        trigger_kwargs={"hours": 1},
        operation=close_stale_complaints,
        description="每小时关闭已处理超过期限仍未关闭的投诉",
    ),
    TaskSpec(
        id="login_attempt_cleanup",
        name="登录失败计数清理",
        trigger="cron",
        trigger_kwargs={"hour": 3, "minute": 30},
        operation=cleanup_login_attempts,
        description="每天凌晨 03:30 清理过期的登录失败计数记录",
    ),
    TaskSpec(
        id="waitlist_offer_expiry",
        name="候补优先资格过期顺延",
        trigger="interval",
        trigger_kwargs={"minutes": 1},
        operation=expire_waitlist_priorities,
        description="每分钟把过期的候补优先资格标为已过期并顺延给下一位候补用户（WAITLIST_ENABLED=false 时跳过）",
    ),
]
