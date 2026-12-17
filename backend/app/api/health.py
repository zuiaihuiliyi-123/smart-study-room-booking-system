"""健康检查路由（无需认证，供负载均衡 / 容器 healthcheck / 运维探活使用）。

- ``/health``：兼容原有探活端点，固定返回 ``{"status": "ok"}``；
- ``/health/live``：进程存活检查，不访问任何外部依赖；
- ``/health/ready``：就绪检查（数据库连通、Alembic 迁移一致、调度心跳），
  任一项不满足返回 503。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Response, status

from app.core.health import readiness_report

router = APIRouter(tags=["系统"])


@router.get("/health", summary="健康检查")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/health/live", summary="存活检查")
def health_live() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/health/ready", summary="就绪检查")
def health_ready(response: Response) -> dict[str, Any]:
    report = readiness_report()
    if report["status"] != "ready":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return report
