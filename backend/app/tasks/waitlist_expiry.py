"""候补优先资格到期顺延任务（v0.2.0 工作线 B）。

每分钟扫描「优先中且已过期」的候补条目：标为已过期，并把同一释放座位的
优先资格顺延给队列下一位「排队中」用户；不自动代下单。
"""

from app.core.config import settings
from app.core.database import SessionLocal
from app.services import waitlist_service


def expire_waitlist_priorities() -> str:
    if not settings.waitlist_enabled:
        return "候补功能未开启，跳过"
    with SessionLocal() as db:
        notifications = waitlist_service.expire_and_promote(db)
    granted = sum(
        1 for item in notifications if item.get("title") == "候补优先资格已生效"
    )
    expired = sum(
        1 for item in notifications if item.get("title") == "候补优先资格已过期"
    )
    return f"过期 {expired} 条，顺延 {granted} 条"
