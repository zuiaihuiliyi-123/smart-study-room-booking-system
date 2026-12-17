from datetime import date, datetime, time, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.audit_log import AuditLog
from app.schemas.audit import AuditLogRead
from app.schemas.common import PageResult

#: 与 AuditLog.reason 列宽（VARCHAR(255)）一致；用户填写的审核说明 / 驳回理由
#: 允许更长（如申诉 / 投诉的 500 字），写入审计前在此统一截断，避免 MySQL
#: 严格模式下因超长触发 DataError 使业务操作失败。
REASON_MAX_LENGTH = 255


def _clip(value: str | None, limit: int) -> str | None:
    if value is None or len(value) <= limit:
        return value
    return value[: limit - 1] + "…"


def record(
    db: Session,
    *,
    operator_id: int | None,
    action_type: str,
    target_type: str,
    target_id: int | None = None,
    reason: str | None = None,
    before_value: str | None = None,
    after_value: str | None = None,
) -> AuditLog:
    """NFR-009：记录管理员关键操作与越权尝试（只追加）。"""
    log = AuditLog(
        operator_id=operator_id,
        action_type=action_type,
        target_type=target_type,
        target_id=target_id,
        reason=_clip(reason, REASON_MAX_LENGTH),
        before_value=before_value,
        after_value=after_value,
    )
    db.add(log)
    return log


def list_logs(
    db: Session,
    *,
    action_type: str | None,
    operator_id: int | None,
    target_type: str | None = None,
    created_from: date | None = None,
    created_to: date | None = None,
    page: int,
    page_size: int,
) -> PageResult[AuditLogRead]:
    """NFR-009：管理员查询审计日志（只读）。

    支持操作类型、操作人、目标类型与时间区间筛选；时间区间含起止自然日。
    不提供修改 / 删除 / 导出（FR-033 已排除）。
    """
    conditions = []
    if action_type:
        conditions.append(AuditLog.action_type == action_type)
    if operator_id is not None:
        conditions.append(AuditLog.operator_id == operator_id)
    if target_type:
        conditions.append(AuditLog.target_type == target_type)
    if created_from is not None:
        conditions.append(
            AuditLog.created_at >= datetime.combine(created_from, time.min)
        )
    if created_to is not None:
        conditions.append(
            AuditLog.created_at
            < datetime.combine(created_to + timedelta(days=1), time.min)
        )

    total = (
        db.scalar(
            select(func.count()).select_from(AuditLog).where(*conditions)
        )
        or 0
    )
    rows = list(
        db.scalars(
            select(AuditLog)
            .where(*conditions)
            .order_by(AuditLog.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return PageResult[AuditLogRead](
        items=[AuditLogRead.model_validate(row) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
    )
