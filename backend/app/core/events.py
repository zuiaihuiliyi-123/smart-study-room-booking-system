"""X2 领域事件总线（进程内、事务提交后派发）。

- ``publish(db, event_name, **payload)``：把事件挂到当前 SQLAlchemy Session 的
  ``db.info`` 待发队列，不立即执行；
- Session ``after_commit`` 时统一派发；``after_rollback`` 时清空队列——回滚不发事件；
- 订阅者用 ``@subscribe(event_name, priority=100)`` 注册，按 priority 升序执行
  （同优先级按注册顺序）；单个订阅者异常只记日志（含 request_id），不影响其他
  订阅者与主业务；
- 订阅者应使用独立 ``SessionLocal()``（与 notify_safe 同口径），不共享业务事务；
- 链式派发用 ContextVar 记录深度，超过 ``MAX_DISPATCH_DEPTH``（默认 3）记错误并停止。
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Mapping
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from sqlalchemy import event as sa_event
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

MAX_DISPATCH_DEPTH = 3
_PENDING_KEY = "_ssr_pending_events"
_dispatch_depth: ContextVar[int] = ContextVar("ssr_event_dispatch_depth", default=0)
_lock = threading.Lock()


@dataclass(frozen=True)
class DomainEvent:
    """一次领域事件：事件名 + 只读 payload（publish 时已深拷贝，调用方后续修改不影响派发）。"""

    name: str
    payload: Mapping[str, Any]


@dataclass
class _Subscriber:
    priority: int
    handler: Callable[[DomainEvent], Any]
    order: int


_subscribers: dict[str, list[_Subscriber]] = {}
_order_counter = 0


def subscribe(
    event_name: str, *, priority: int = 100
) -> Callable[[Callable[[DomainEvent], Any]], Callable[[DomainEvent], Any]]:
    """装饰器：注册事件订阅者。priority 越小越先执行。"""

    def decorator(handler: Callable[[DomainEvent], Any]) -> Callable[[DomainEvent], Any]:
        global _order_counter
        with _lock:
            _order_counter += 1
            _subscribers.setdefault(event_name, []).append(
                _Subscriber(priority=priority, handler=handler, order=_order_counter)
            )
        return handler

    return decorator


def unsubscribe(event_name: str, handler: Callable[[DomainEvent], Any]) -> None:
    """取消订阅（测试 / 插件卸载用）。"""
    with _lock:
        entries = _subscribers.get(event_name)
        if not entries:
            return
        remaining = [item for item in entries if item.handler is not handler]
        if remaining:
            _subscribers[event_name] = remaining
        else:
            _subscribers.pop(event_name, None)


def clear_subscribers() -> None:
    """清空全部订阅者（仅供测试使用）。"""
    with _lock:
        _subscribers.clear()


def subscriber_count(event_name: str) -> int:
    with _lock:
        return len(_subscribers.get(event_name, []))


def publish(db: Session, event_name: str, **payload: Any) -> None:
    """把领域事件挂到当前事务的待发队列；提交后由 after_commit 监听统一派发。"""
    db.info.setdefault(_PENDING_KEY, []).append(
        DomainEvent(name=event_name, payload=deepcopy(payload))
    )


def dispatch(event: DomainEvent) -> int:
    """同步派发一个事件给全部订阅者；返回成功执行的订阅者数量。"""
    depth = _dispatch_depth.get()
    if depth >= MAX_DISPATCH_DEPTH:
        logger.error(
            "事件链深度超过上限 %s，已停止派发：event=%s", MAX_DISPATCH_DEPTH, event.name
        )
        return 0
    with _lock:
        targets = sorted(
            _subscribers.get(event.name, []), key=lambda item: (item.priority, item.order)
        )
    token = _dispatch_depth.set(depth + 1)
    executed = 0
    try:
        for subscriber in targets:
            try:
                subscriber.handler(event)
                executed += 1
            except Exception:
                logger.exception(
                    "事件订阅者执行失败：event=%s handler=%s",
                    event.name,
                    getattr(subscriber.handler, "__qualname__", repr(subscriber.handler)),
                )
    finally:
        _dispatch_depth.reset(token)
    return executed


def _on_after_commit(session: Session) -> None:
    pending = session.info.pop(_PENDING_KEY, None) or []
    for domain_event in pending:
        dispatch(domain_event)


def _on_after_rollback(session: Session) -> None:
    session.info.pop(_PENDING_KEY, None)


def install_listeners() -> None:
    """把提交后派发 / 回滚清空钩子挂到 SQLAlchemy Session 类级事件（幂等）。"""
    if not sa_event.contains(Session, "after_commit", _on_after_commit):
        sa_event.listen(Session, "after_commit", _on_after_commit)
    if not sa_event.contains(Session, "after_rollback", _on_after_rollback):
        sa_event.listen(Session, "after_rollback", _on_after_rollback)


install_listeners()
