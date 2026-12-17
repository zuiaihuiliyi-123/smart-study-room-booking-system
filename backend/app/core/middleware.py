"""请求上下文中间件：X-Request-ID 透传/生成与访问日志。

- 请求头带合法 ``X-Request-ID``（1～64 位 ASCII 字母/数字/``-``/``_``）时透传，
  否则生成一个 uuid；响应头回写 ``X-Request-ID``；
- 每个请求写一条结构化访问日志（logger ``app.access``），字段：
  method / path / status / duration_ms / request_id / user_id；
- ``/health*`` 探活请求降为 DEBUG，避免健康检查刷屏；
- 耗时超过 ``slow_request_threshold_ms`` 记为 WARNING；
- 未捕获异常先记 500 访问日志再抛出，由全局 500 处理器返回统一 JSON。
"""

from __future__ import annotations

import logging
import re
import time
import uuid

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from app.core.config import settings
from app.core.logging import request_id_ctx

ACCESS_LOGGER = logging.getLogger("app.access")
_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_HEALTH_PATH_PREFIX = "/health"


def resolve_request_id(incoming: str | None) -> str:
    """合法的入站 X-Request-ID 直接透传；缺失或非法时生成新 id。"""
    if incoming and _REQUEST_ID_PATTERN.fullmatch(incoming):
        return incoming
    return uuid.uuid4().hex


def _elapsed_ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        request_id = resolve_request_id(request.headers.get("x-request-id"))
        token = request_id_ctx.set(request_id)
        request.state.request_id = request_id
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            _log_access(
                request,
                status_code=500,
                duration_ms=_elapsed_ms(started),
                request_id=request_id,
                exc_info=True,
            )
            raise
        finally:
            request_id_ctx.reset(token)

        duration_ms = _elapsed_ms(started)
        response.headers["X-Request-ID"] = request_id
        _log_access(
            request,
            status_code=response.status_code,
            duration_ms=duration_ms,
            request_id=request_id,
        )
        return response


def _log_access(
    request: Request,
    *,
    status_code: int,
    duration_ms: int,
    request_id: str,
    exc_info: bool = False,
) -> None:
    # BaseHTTPMiddleware 的 call_next 在子任务中执行，下游写入的 ContextVar 不会回传，
    # 因此 user_id 从同一 scope 共享的 request.state 读取（由 get_current_user 写入）。
    state = request.scope.get("state")
    user_id = state.get("user_id") if isinstance(state, dict) else None
    path = request.url.path
    fields = {
        "method": request.method,
        "path": path,
        "status": status_code,
        "duration_ms": duration_ms,
        "request_id": request_id,
        "user_id": user_id,
    }
    message = "%s %s -> %s (%sms)"
    args = (request.method, path, status_code, duration_ms)
    if exc_info:
        ACCESS_LOGGER.error("访问异常 " + message, *args, extra=fields, exc_info=True)
    elif path.startswith(_HEALTH_PATH_PREFIX):
        ACCESS_LOGGER.debug("access " + message, *args, extra=fields)
    elif duration_ms > settings.slow_request_threshold_ms:
        ACCESS_LOGGER.warning("慢请求 " + message, *args, extra=fields)
    else:
        ACCESS_LOGGER.info("access " + message, *args, extra=fields)
