"""系统规则参数配置 API（X1 / FR-064）。

全部端点仅系统管理员 R-04 可访问（``require_system_admin``：非 R-04 返回 403 并写越权审计）。
"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dependencies import require_system_admin
from app.models.user import User
from app.schemas.system import (
    SystemConfigGroup,
    SystemConfigItem,
    SystemConfigList,
    SystemConfigUpdate,
)
from app.services import system_config_service

router = APIRouter(prefix="/system", tags=["系统参数配置（系统管理员）"])


@router.get("/configs", response_model=SystemConfigList, summary="系统规则参数列表（系统管理员）")
def list_system_configs(
    db: Session = Depends(get_db),
    _: User = Depends(require_system_admin),
) -> SystemConfigList:
    groups = system_config_service.list_configs(db)
    return SystemConfigList(groups=[SystemConfigGroup(**group) for group in groups])


@router.put(
    "/configs/{key}",
    response_model=SystemConfigItem,
    summary="修改系统规则参数（系统管理员）",
)
def update_system_config(
    key: str,
    payload: SystemConfigUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_system_admin),
) -> SystemConfigItem:
    item = system_config_service.update_config(
        db, admin, key, value=payload.value, version=payload.version
    )
    return SystemConfigItem(**item)


@router.post(
    "/configs/{key}/reset",
    response_model=SystemConfigItem,
    summary="恢复系统规则参数默认值（系统管理员）",
)
def reset_system_config(
    key: str,
    db: Session = Depends(get_db),
    admin: User = Depends(require_system_admin),
) -> SystemConfigItem:
    item = system_config_service.reset_config(db, admin, key)
    return SystemConfigItem(**item)
