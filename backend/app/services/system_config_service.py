"""系统规则参数配置服务（X1 / FR-064；仅系统管理员 R-04 可读写）。

- 列表：按分类返回注册表全部参数（当前值、默认值、是否自定义、范围/单位、最近修改人）；
- 修改：类型/范围校验 → 乐观并发（version）校验 → 落库并写审计 → 本进程缓存立即失效；
- 恢复默认：删除覆盖行（幂等），写审计。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import policy
from app.core.exceptions import BusinessError
from app.core.transactions import transaction
from app.models.system_config import SystemConfig
from app.models.user import User
from app.services import audit_service
from app.utils import time_utils

TARGET_TYPE = "SYSTEM_CONFIG"


def _require_spec(key: str) -> policy.PolicySpec:
    spec = policy.POLICY_REGISTRY.get(key)
    if spec is None:
        raise BusinessError("未知的系统参数", code="CONFIG_NOT_FOUND", status_code=404)
    return spec


def _get_row(db: Session, key: str, *, lock: bool = False) -> SystemConfig | None:
    stmt = select(SystemConfig).where(SystemConfig.config_key == key)
    if lock and db.get_bind().dialect.name == "mysql":
        stmt = stmt.with_for_update()
    return db.scalar(stmt)


def _effective_row_value(spec: policy.PolicySpec, row: SystemConfig | None) -> int:
    if row is None:
        return policy.default_value(spec)
    try:
        return policy.validate_value(spec, row.value)
    except ValueError:
        return policy.default_value(spec)


def _serialize(
    spec: policy.PolicySpec,
    row: SystemConfig | None,
    operator_names: dict[int, str],
) -> dict[str, Any]:
    default = policy.default_value(spec)
    return {
        "key": spec.key,
        "category": spec.category,
        "label": spec.label,
        "description": spec.description,
        "value_type": spec.value_type,
        "unit": spec.unit,
        "min": spec.min_value,
        "max": spec.max_value,
        "editable": spec.editable,
        "default": default,
        "value": _effective_row_value(spec, row),
        "customized": row is not None,
        "version": row.version if row is not None else 0,
        "updated_by_id": row.updated_by_id if row is not None else None,
        "updated_by_name": (
            operator_names.get(row.updated_by_id)
            if row is not None and row.updated_by_id is not None
            else None
        ),
        "updated_at": row.updated_at if row is not None else None,
    }


def list_configs(db: Session) -> list[dict[str, Any]]:
    """按注册表分类顺序返回全部参数当前状态。"""
    rows = {row.config_key: row for row in db.scalars(select(SystemConfig)).all()}
    user_ids = {row.updated_by_id for row in rows.values() if row.updated_by_id is not None}
    names: dict[int, str] = {}
    if user_ids:
        names = {
            user.id: user.name
            for user in db.scalars(select(User).where(User.id.in_(user_ids))).all()
        }
    groups: dict[str, list[dict[str, Any]]] = {}
    for spec in policy.POLICY_REGISTRY.values():
        item = _serialize(spec, rows.get(spec.key), names)
        groups.setdefault(spec.category, []).append(item)
    return [{"category": category, "items": items} for category, items in groups.items()]


def update_config(
    db: Session, admin: User, key: str, *, value: Any, version: int
) -> dict[str, Any]:
    """修改一个参数：校验范围 → version 比对（409）→ 落库 + 审计 + 失效缓存。"""
    spec = _require_spec(key)
    try:
        new_value = policy.validate_value(spec, value)
    except ValueError as exc:
        raise BusinessError(str(exc), code="CONFIG_VALUE_INVALID", status_code=422) from None

    with transaction(db):
        row = _get_row(db, key, lock=True)
        current_version = row.version if row is not None else 0
        if version != current_version:
            raise BusinessError(
                "该参数已被他人修改，请刷新后重试",
                code="CONFIG_VERSION_CONFLICT",
                status_code=409,
            )
        old_value = policy.get(db, key)
        if row is None:
            row = SystemConfig(
                config_key=key,
                value=str(new_value),
                version=1,
                updated_by_id=admin.id,
                updated_at=time_utils.now(),
            )
            db.add(row)
        else:
            row.value = str(new_value)
            row.version = row.version + 1
            row.updated_by_id = admin.id
            row.updated_at = time_utils.now()
        db.flush()
        audit_service.record(
            db,
            operator_id=admin.id,
            action_type="SYSTEM_CONFIG_UPDATE",
            target_type=TARGET_TYPE,
            target_id=row.id,
            reason=None,
            before_value=f"{key}={old_value}",
            after_value=f"{key}={new_value}",
        )
    policy.invalidate_cache(db)
    db.refresh(row)
    return _serialize(spec, row, {admin.id: admin.name})


def reset_config(db: Session, admin: User, key: str) -> dict[str, Any]:
    """删除覆盖行、回落 Settings 默认值；已为默认值时幂等返回且不重复写审计。"""
    spec = _require_spec(key)
    with transaction(db):
        row = _get_row(db, key, lock=True)
        if row is not None:
            row_id = row.id
            old_value = policy.get(db, key)
            db.delete(row)
            audit_service.record(
                db,
                operator_id=admin.id,
                action_type="SYSTEM_CONFIG_RESET",
                target_type=TARGET_TYPE,
                target_id=row_id,
                reason=None,
                before_value=f"{key}={old_value}",
                after_value=f"{key}={policy.default_value(spec)}",
            )
            policy.invalidate_cache(db)
    return _serialize(spec, None, {})
