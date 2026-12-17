"""X2 领域事件总线测试：提交后派发、回滚不派发、优先级、异常隔离、链深保护、payload 复制。"""

from __future__ import annotations

import logging

from sqlalchemy import text

from app.core import events
from app.core.events import DomainEvent


def _begin(db) -> None:
    """先开启一个真实事务，确保随后的 commit 会触发 after_commit 事件。"""
    db.execute(text("SELECT 1"))


def test_event_dispatched_only_after_commit(db) -> None:
    received: list[dict] = []

    def handler(event: DomainEvent) -> None:
        received.append(dict(event.payload))

    events.subscribe("test.committed")(handler)
    try:
        _begin(db)
        events.publish(db, "test.committed", n=1)
        assert received == [], "提交前不应派发"
        db.commit()
        assert received == [{"n": 1}]
    finally:
        events.unsubscribe("test.committed", handler)


def test_event_discarded_on_rollback(db) -> None:
    received: list[dict] = []

    def handler(event: DomainEvent) -> None:
        received.append(dict(event.payload))

    events.subscribe("test.rollback")(handler)
    try:
        _begin(db)
        events.publish(db, "test.rollback", n=1)
        db.rollback()
        assert received == []
        db.commit()
        assert received == [], "回滚后即使再次提交也不应派发已丢弃的事件"
    finally:
        events.unsubscribe("test.rollback", handler)


def test_subscribers_run_in_priority_then_registration_order(db) -> None:
    calls: list[str] = []

    def late_a(event: DomainEvent) -> None:
        calls.append("late-a")

    def early(event: DomainEvent) -> None:
        calls.append("early")

    def late_b(event: DomainEvent) -> None:
        calls.append("late-b")

    events.subscribe("test.order", priority=200)(late_a)
    events.subscribe("test.order", priority=50)(early)
    events.subscribe("test.order", priority=200)(late_b)
    try:
        _begin(db)
        events.publish(db, "test.order")
        db.commit()
        assert calls == ["early", "late-a", "late-b"]
    finally:
        for handler in (late_a, early, late_b):
            events.unsubscribe("test.order", handler)


def test_subscriber_exception_is_isolated(db, caplog) -> None:
    calls: list[str] = []

    def broken(event: DomainEvent) -> None:
        raise RuntimeError("订阅者内部错误")

    def healthy(event: DomainEvent) -> None:
        calls.append("ok")

    events.subscribe("test.isolation", priority=10)(broken)
    events.subscribe("test.isolation", priority=20)(healthy)
    try:
        _begin(db)
        events.publish(db, "test.isolation")
        with caplog.at_level(logging.ERROR, logger="app.core.events"):
            db.commit()
        assert calls == ["ok"]
        assert any("事件订阅者执行失败" in record.getMessage() for record in caplog.records)
    finally:
        events.unsubscribe("test.isolation", broken)
        events.unsubscribe("test.isolation", healthy)


def test_payload_is_deep_copied_at_publish(db) -> None:
    received: list[dict] = []

    def handler(event: DomainEvent) -> None:
        received.append(dict(event.payload))

    tags = ["a"]
    events.subscribe("test.copy")(handler)
    try:
        _begin(db)
        events.publish(db, "test.copy", tags=tags)
        tags.append("mutated-after-publish")
        db.commit()
        assert received == [{"tags": ["a"]}]
    finally:
        events.unsubscribe("test.copy", handler)


def test_dispatch_depth_guard_stops_recursion(caplog) -> None:
    calls: list[int] = []

    def recursive(event: DomainEvent) -> None:
        calls.append(len(calls) + 1)
        events.dispatch(DomainEvent(name="test.recurse", payload={}))

    events.subscribe("test.recurse")(recursive)
    try:
        with caplog.at_level(logging.ERROR, logger="app.core.events"):
            events.dispatch(DomainEvent(name="test.recurse", payload={}))
        # 深度上限 3：handler 只被调用 3 次，第 4 层派发被拒绝
        assert len(calls) == events.MAX_DISPATCH_DEPTH
        assert any("事件链深度超过上限" in record.getMessage() for record in caplog.records)
    finally:
        events.unsubscribe("test.recurse", recursive)


def test_dispatch_without_subscribers_returns_zero() -> None:
    assert events.dispatch(DomainEvent(name="test.nobody.listens", payload={})) == 0
    assert events.subscriber_count("test.nobody.listens") == 0


def test_unsubscribe_removes_only_target_handler() -> None:
    def first(event: DomainEvent) -> None:
        pass

    def second(event: DomainEvent) -> None:
        pass

    events.subscribe("test.unsub")(first)
    events.subscribe("test.unsub")(second)
    try:
        assert events.subscriber_count("test.unsub") == 2
        events.unsubscribe("test.unsub", first)
        assert events.subscriber_count("test.unsub") == 1
        events.unsubscribe("test.unsub", second)
        assert events.subscriber_count("test.unsub") == 0
    finally:
        events.unsubscribe("test.unsub", first)
        events.unsubscribe("test.unsub", second)
