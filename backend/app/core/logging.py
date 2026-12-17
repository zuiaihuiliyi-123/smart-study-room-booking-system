"""结构化日志与请求上下文（request_id / user_id）。

- request_id / user_id 通过 ContextVar 绑定到当前请求，``RequestContextFilter``
  把它们注入每条日志记录；
- ``LOG_JSON=true`` 时把应用日志输出为单行 JSON（容器 / 生产环境），默认文本格式；
- ``configure_logging`` 幂等，只管理自己创建的 handler，不会移除 pytest caplog
  等其他库挂在 root 上的 handler。
"""

from __future__ import annotations

import json
import logging
import sys
from contextvars import ContextVar
from datetime import datetime
from typing import Any

from app.core.config import settings

request_id_ctx: ContextVar[str | None] = ContextVar("request_id", default=None)
user_id_ctx: ContextVar[int | None] = ContextVar("user_id", default=None)

#: 挂在自建 handler 上的标记，便于幂等识别与清理。
_MANAGED_HANDLER_MARK = "_ssr_managed"

#: LogRecord 固有属性；JsonFormatter 会把其余属性当作业务扩展字段输出。
_STANDARD_RECORD_KEYS = frozenset(
    logging.LogRecord("", 0, "", 0, "", (), None).__dict__.keys()
) | {"message", "asctime", "taskName"}

_TEXT_FORMAT = "%(asctime)s %(levelname)s [%(request_id)s] %(name)s: %(message)s"


def get_request_id() -> str | None:
    """当前请求的 request_id（非请求上下文时为 None）。"""
    return request_id_ctx.get()


class RequestContextFilter(logging.Filter):
    """给日志记录补上当前请求的 request_id / user_id（已有显式值时不覆盖）。"""

    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "request_id"):
            record.request_id = request_id_ctx.get()
        if not hasattr(record, "user_id"):
            record.user_id = user_id_ctx.get()
        return True


class TextFormatter(logging.Formatter):
    """开发环境文本格式：无请求上下文时 request_id 显示为 ``-``。"""

    def format(self, record: logging.LogRecord) -> str:
        if getattr(record, "request_id", None) is None:
            record.request_id = "-"
        return super().format(record)


class JsonFormatter(logging.Formatter):
    """单行 JSON 日志：time / level / logger / message + request_id / user_id + 扩展字段。"""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "time": datetime.fromtimestamp(record.created)
            .astimezone()
            .isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": getattr(record, "request_id", None),
            "user_id": getattr(record, "user_id", None),
        }
        for key, value in record.__dict__.items():
            if key in _STANDARD_RECORD_KEYS or key in payload:
                continue
            payload[key] = value
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


def _build_handler(json_output: bool) -> logging.Handler:
    handler = logging.StreamHandler(sys.stdout)
    setattr(handler, _MANAGED_HANDLER_MARK, True)
    handler.addFilter(RequestContextFilter())
    if json_output:
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(TextFormatter(_TEXT_FORMAT))
    return handler


def _is_pytest_handler(handler: logging.Handler) -> bool:
    """pytest 的日志捕获器（caplog）挂在 root 上，任何情况下都不能移除。"""
    return type(handler).__module__.startswith("_pytest")


def configure_logging() -> None:
    """按 LOG_LEVEL / LOG_JSON 配置根日志；可重复调用（幂等）。"""
    level = getattr(logging, str(settings.log_level).upper(), logging.INFO)
    root = logging.getLogger()
    root.setLevel(level)

    if settings.log_json:
        if any(getattr(h, _MANAGED_HANDLER_MARK, False) for h in root.handlers):
            return
        # 生产/容器：移除其他库挂在 root 的普通 handler（保留 pytest caplog），避免重复输出
        for handler in list(root.handlers):
            if not _is_pytest_handler(handler):
                root.removeHandler(handler)
        root.addHandler(_build_handler(json_output=True))
        return

    # 开发/测试：已有 handler（uvicorn 或 pytest）时不重复挂载、不覆盖
    if root.handlers:
        return
    root.addHandler(_build_handler(json_output=False))
