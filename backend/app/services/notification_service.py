import logging

from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.models.enums import MessageType
from app.models.message import StationMessage

logger = logging.getLogger(__name__)

#: 与 StationMessage 列宽一致（title 100 / content 500 / related_type 50）。
#: 业务文案可能拼接用户填写的较长审核说明；统一在此截断，避免 MySQL 严格模式
#: 抛出 DataError 导致站内通知静默丢失（通知失败不回滚业务，但学生收不到结果）。
TITLE_MAX_LENGTH = 100
CONTENT_MAX_LENGTH = 500
RELATED_TYPE_MAX_LENGTH = 50


def _clip(value: str, limit: int) -> str:
    if len(value) <= limit:
        return value
    return value[: limit - 1] + "…"


def notify(
    db: Session,
    *,
    user_id: int,
    message_type: MessageType,
    title: str,
    content: str,
    related_type: str | None = None,
    related_id: int | None = None,
) -> None:
    """M7 / FR-060：写入站内通知（不接短信/邮件/微信）。"""
    db.add(
        StationMessage(
            user_id=user_id,
            type=message_type.value,
            title=_clip(title, TITLE_MAX_LENGTH),
            content=_clip(content, CONTENT_MAX_LENGTH),
            related_type=(
                _clip(related_type, RELATED_TYPE_MAX_LENGTH)
                if related_type is not None
                else None
            ),
            related_id=related_id,
        )
    )
    db.flush()


def notify_safe(**kwargs) -> None:
    """独立会话写入通知：失败只记日志，不回滚、不阻塞业务结果。"""
    try:
        with SessionLocal() as db:
            notify(db, **kwargs)
            db.commit()
    except Exception:  # pragma: no cover - 通知属非关键路径
        logger.exception("站内通知写入失败：%s", kwargs.get("title"))
