"""线 C 工程化测试：request_id / 访问日志 / 健康检查 / 通用 500 / 调度锁与心跳。"""

from __future__ import annotations

import importlib
import json
import logging
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.health import router as health_router
from app.core import health as health_core
from app.core.config import settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import JsonFormatter, RequestContextFilter, request_id_ctx, user_id_ctx
from app.core.middleware import RequestContextMiddleware, resolve_request_id
from app.core.security import create_access_token
from app.models.task_execution import TaskExecution
from app.tasks import run_scheduler, runtime
from app.utils import time_utils

FIXED_NOW = datetime(2026, 12, 17, 10, 0, 0)


# ---------------------------------------------------------------------------
# 测试用最小应用与替身
# ---------------------------------------------------------------------------


@pytest.fixture()
def isolated_app() -> FastAPI:
    """只挂健康检查与中间件的最小应用，不依赖业务路由与真实数据库。"""
    application = FastAPI()
    application.add_middleware(RequestContextMiddleware)
    register_exception_handlers(application)
    application.include_router(health_router)

    @application.get("/api/v1/ping")
    def ping() -> dict[str, str]:
        return {"ok": "placeholder"}

    @application.get("/boom")
    def boom() -> None:
        raise RuntimeError("内部细节-secret")

    return application


@pytest.fixture()
def obs_client(isolated_app: FastAPI):
    with TestClient(isolated_app, raise_server_exceptions=False) as client:
        yield client


@pytest.fixture()
def task_execution_factory(monkeypatch: pytest.MonkeyPatch):
    """独立内存库，只建 task_executions 表，用于心跳相关测试。"""
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    TaskExecution.__table__.create(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    yield factory
    engine.dispose()


def _add_execution(factory: Any, started_at: datetime) -> None:
    with factory() as db:
        db.add(
            TaskExecution(
                task_name="auto_violation",
                status="成功",
                attempts=1,
                started_at=started_at,
                finished_at=started_at,
                duration_ms=1,
            )
        )
        db.commit()


class _ExplodingEngine:
    def connect(self) -> Any:
        raise RuntimeError("connect failed")


class _FakeConn:
    def __enter__(self) -> _FakeConn:
        return self

    def __exit__(self, *args: object) -> bool:
        return False


class _FakeConnectableEngine:
    def connect(self) -> _FakeConn:
        return _FakeConn()


class _FakeMigrationContext:
    def __init__(self, heads: tuple[str, ...]) -> None:
        self._heads = heads

    def get_current_heads(self) -> tuple[str, ...]:
        return self._heads


# ---------------------------------------------------------------------------
# request_id 与访问日志
# ---------------------------------------------------------------------------


def test_request_id_is_generated_when_absent(obs_client: TestClient) -> None:
    response = obs_client.get("/health/live")
    assert response.status_code == 200
    request_id = response.headers["X-Request-ID"]
    assert len(request_id) == 32
    assert request_id.isalnum()


@pytest.mark.parametrize("incoming", ["req-abc_123", "A" * 64])
def test_valid_request_id_is_echoed(obs_client: TestClient, incoming: str) -> None:
    response = obs_client.get("/health/live", headers={"X-Request-ID": incoming})
    assert response.headers["X-Request-ID"] == incoming


@pytest.mark.parametrize("bad", ["bad id!", "x" * 65, "a/b"])
def test_invalid_request_id_is_replaced(obs_client: TestClient, bad: str) -> None:
    response = obs_client.get("/health/live", headers={"X-Request-ID": bad})
    generated = response.headers["X-Request-ID"]
    assert generated != bad
    assert len(generated) == 32


def test_resolve_request_id_rejects_non_ascii() -> None:
    generated = resolve_request_id("中文请求号")
    assert generated != "中文请求号"
    assert len(generated) == 32
    assert len(resolve_request_id(None)) == 32
    assert len(resolve_request_id("")) == 32


def test_access_log_contains_structured_fields(
    obs_client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="app.access"):
        response = obs_client.get(
            "/api/v1/ping", headers={"X-Request-ID": "trace-001"}
        )
    assert response.status_code == 200
    records = [r for r in caplog.records if r.name == "app.access"]
    assert len(records) == 1
    record = records[0]
    assert record.method == "GET"
    assert record.path == "/api/v1/ping"
    assert record.status == 200
    assert isinstance(record.duration_ms, int)
    assert record.request_id == "trace-001"
    assert record.user_id is None


def test_health_requests_logged_at_debug(
    obs_client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG, logger="app.access"):
        obs_client.get("/health/live")
    records = [r for r in caplog.records if r.name == "app.access"]
    assert records and records[-1].levelno == logging.DEBUG


def test_slow_request_logged_as_warning(
    obs_client: TestClient,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "slow_request_threshold_ms", -1)
    with caplog.at_level(logging.WARNING, logger="app.access"):
        obs_client.get("/api/v1/ping")
    records = [r for r in caplog.records if r.name == "app.access"]
    assert records and records[-1].levelno == logging.WARNING


def test_access_log_records_authenticated_user_id(
    api_client: TestClient,
    make_user: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    user = make_user(student_no="OBS001")
    token = create_access_token(str(user.id), user.role, user.token_version or 0)
    with caplog.at_level(logging.INFO, logger="app.access"):
        response = api_client.get(
            "/api/v1/messages/me",
            headers={"Authorization": f"Bearer {token}", "X-Request-ID": "auth-req-1"},
        )
    assert response.status_code == 200
    records = [r for r in caplog.records if r.name == "app.access"]
    assert records and records[-1].user_id == user.id
    assert records[-1].request_id == "auth-req-1"


# ---------------------------------------------------------------------------
# 全局 500
# ---------------------------------------------------------------------------


def test_unhandled_exception_returns_unified_500_without_leaking(
    obs_client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="app.access"):
        response = obs_client.get("/boom", headers={"X-Request-ID": "boom-req-1"})
    assert response.status_code == 500
    body = response.json()
    assert body["code"] == "INTERNAL_ERROR"
    assert body["request_id"] == "boom-req-1"
    assert response.headers["X-Request-ID"] == "boom-req-1"
    assert "内部细节" not in response.text
    assert "Traceback" not in response.text
    access_records = [r for r in caplog.records if r.name == "app.access"]
    assert access_records and access_records[-1].status == 500


# ---------------------------------------------------------------------------
# 健康检查
# ---------------------------------------------------------------------------


def test_health_and_live_keep_contract(obs_client: TestClient) -> None:
    assert obs_client.get("/health").json() == {"status": "ok"}
    assert obs_client.get("/health/live").json() == {"status": "ok"}


def test_ready_returns_200_when_report_ready(
    obs_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    report = {
        "status": "ready",
        "checks": {
            "database": {"ok": True},
            "migrations": {"ok": True, "current": ["rev"], "head": ["rev"]},
            "scheduler": {"ok": False, "required": False},
        },
    }
    monkeypatch.setattr("app.api.health.readiness_report", lambda: report)
    response = obs_client.get("/health/ready")
    assert response.status_code == 200
    assert response.json() == report


def test_ready_returns_503_when_not_ready(
    obs_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    report = {
        "status": "not_ready",
        "checks": {"database": {"ok": False, "error": "database_unavailable"}},
    }
    monkeypatch.setattr("app.api.health.readiness_report", lambda: report)
    response = obs_client.get("/health/ready")
    assert response.status_code == 503
    assert response.json() == report


def test_readiness_report_marks_not_ready_when_database_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(health_core, "check_database", lambda: {"ok": False, "error": "x"})
    monkeypatch.setattr(health_core, "check_migrations", lambda: {"ok": True})
    monkeypatch.setattr(health_core, "check_scheduler_heartbeat", lambda: {"ok": True})
    assert health_core.readiness_report()["status"] == "not_ready"


def test_readiness_report_marks_not_ready_when_migrations_mismatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(health_core, "check_database", lambda: {"ok": True})
    monkeypatch.setattr(health_core, "check_migrations", lambda: {"ok": False})
    monkeypatch.setattr(health_core, "check_scheduler_heartbeat", lambda: {"ok": True})
    assert health_core.readiness_report()["status"] == "not_ready"


def test_readiness_report_scheduler_only_enforced_when_required(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(health_core, "check_database", lambda: {"ok": True})
    monkeypatch.setattr(health_core, "check_migrations", lambda: {"ok": True})
    monkeypatch.setattr(health_core, "check_scheduler_heartbeat", lambda: {"ok": False})

    monkeypatch.setattr(settings, "health_require_scheduler", False)
    assert health_core.readiness_report()["status"] == "ready"

    monkeypatch.setattr(settings, "health_require_scheduler", True)
    assert health_core.readiness_report()["status"] == "not_ready"


def test_check_database_ok_with_sqlite() -> None:
    engine = create_engine("sqlite://", poolclass=StaticPool)
    try:
        assert health_core.check_database(engine) == {"ok": True}
    finally:
        engine.dispose()


def test_check_database_reports_unavailable_on_error() -> None:
    result = health_core.check_database(_ExplodingEngine())  # type: ignore[arg-type]
    assert result == {"ok": False, "error": "database_unavailable"}


def test_check_migrations_ok_when_heads_match(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(health_core, "_expected_heads", lambda: ["rev2"])
    monkeypatch.setattr(
        health_core.MigrationContext,
        "configure",
        lambda conn: _FakeMigrationContext(("rev2",)),
    )
    result = health_core.check_migrations(_FakeConnectableEngine())  # type: ignore[arg-type]
    assert result == {"ok": True, "current": ["rev2"], "head": ["rev2"]}


def test_check_migrations_not_ok_when_heads_mismatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(health_core, "_expected_heads", lambda: ["rev2", "rev3"])
    monkeypatch.setattr(
        health_core.MigrationContext,
        "configure",
        lambda conn: _FakeMigrationContext(("rev2",)),
    )
    result = health_core.check_migrations(_FakeConnectableEngine())  # type: ignore[arg-type]
    assert result["ok"] is False
    assert result["current"] == ["rev2"]
    assert result["head"] == ["rev2", "rev3"]


def test_check_migrations_handles_exception(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom() -> list[str]:
        raise RuntimeError("alembic broken")

    monkeypatch.setattr(health_core, "_expected_heads", _boom)
    result = health_core.check_migrations(_FakeConnectableEngine())  # type: ignore[arg-type]
    assert result == {"ok": False, "error": "migration_check_failed"}


def test_scheduler_heartbeat_fresh(
    task_execution_factory: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(health_core, "SessionLocal", task_execution_factory)
    monkeypatch.setattr(time_utils, "now", lambda: FIXED_NOW)
    _add_execution(task_execution_factory, FIXED_NOW - timedelta(seconds=30))

    result = health_core.check_scheduler_heartbeat()
    assert result["ok"] is True
    assert result["age_seconds"] == 30
    assert result["last_heartbeat_at"] == (FIXED_NOW - timedelta(seconds=30)).isoformat(
        timespec="seconds"
    )
    assert result["required"] is False


def test_scheduler_heartbeat_stale_is_not_ok(
    task_execution_factory: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(health_core, "SessionLocal", task_execution_factory)
    monkeypatch.setattr(time_utils, "now", lambda: FIXED_NOW)
    monkeypatch.setattr(settings, "health_require_scheduler", True)
    _add_execution(task_execution_factory, FIXED_NOW - timedelta(seconds=301))

    result = health_core.check_scheduler_heartbeat()
    assert result["ok"] is False
    assert result["required"] is True


def test_scheduler_heartbeat_missing(
    task_execution_factory: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(health_core, "SessionLocal", task_execution_factory)
    monkeypatch.setattr(time_utils, "now", lambda: FIXED_NOW)
    result = health_core.check_scheduler_heartbeat()
    assert result["ok"] is False
    assert result["last_heartbeat_at"] is None
    assert result["age_seconds"] is None


def test_scheduler_heartbeat_unavailable_on_db_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _broken_factory() -> Any:
        raise RuntimeError("db down")

    monkeypatch.setattr(health_core, "SessionLocal", _broken_factory)
    result = health_core.check_scheduler_heartbeat()
    assert result["ok"] is False
    assert result["error"] == "heartbeat_unavailable"


# ---------------------------------------------------------------------------
# 日志工具
# ---------------------------------------------------------------------------


def test_json_formatter_outputs_structured_fields() -> None:
    formatter = JsonFormatter()
    record = logging.LogRecord(
        "app.test", logging.INFO, __file__, 1, "hello %s", ("world",), None
    )
    record.request_id = "rid-1"
    record.user_id = 7
    record.method = "GET"
    record.status = 200
    payload = json.loads(formatter.format(record))
    assert payload["message"] == "hello world"
    assert payload["level"] == "INFO"
    assert payload["logger"] == "app.test"
    assert payload["request_id"] == "rid-1"
    assert payload["user_id"] == 7
    assert payload["method"] == "GET"
    assert payload["status"] == 200
    assert "time" in payload


def test_request_context_filter_injects_context_values() -> None:
    token_rid = request_id_ctx.set("ctx-rid")
    token_uid = user_id_ctx.set(42)
    try:
        record = logging.LogRecord("app.test", logging.INFO, __file__, 1, "msg", (), None)
        assert RequestContextFilter().filter(record) is True
        assert record.request_id == "ctx-rid"
        assert record.user_id == 42
    finally:
        request_id_ctx.reset(token_rid)
        user_id_ctx.reset(token_uid)


def test_configure_logging_json_is_idempotent_and_keeps_pytest_handlers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    logging_mod = importlib.import_module("app.core.logging")
    root = logging.getLogger()
    original_handlers = list(root.handlers)
    original_level = root.level
    monkeypatch.setattr(settings, "log_json", True)
    try:
        logging_mod.configure_logging()
        logging_mod.configure_logging()
        managed = [
            h for h in root.handlers if getattr(h, logging_mod._MANAGED_HANDLER_MARK, False)
        ]
        assert len(managed) == 1
        pytest_handlers = [
            h for h in original_handlers if type(h).__module__.startswith("_pytest")
        ]
        assert all(h in root.handlers for h in pytest_handlers)
    finally:
        for handler in list(root.handlers):
            if getattr(handler, "_ssr_managed", False):
                root.removeHandler(handler)
        for handler in original_handlers:
            if handler not in root.handlers:
                root.addHandler(handler)
        root.setLevel(original_level)


# ---------------------------------------------------------------------------
# 调度心跳写入与调度锁
# ---------------------------------------------------------------------------


def test_touch_scheduler_heartbeat_writes_record(
    task_execution_factory: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runtime, "SessionLocal", task_execution_factory)
    runtime.touch_scheduler_heartbeat("单测心跳")
    with task_execution_factory() as db:
        rows = db.query(TaskExecution).all()
    assert len(rows) == 1
    assert rows[0].task_name == runtime.HEARTBEAT_TASK_NAME
    assert rows[0].status == "成功"
    assert rows[0].attempts == 1
    assert rows[0].message == "单测心跳"


def test_touch_scheduler_heartbeat_never_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    class _BrokenSession:
        def __enter__(self) -> Any:
            raise RuntimeError("db down")

        def __exit__(self, *args: object) -> bool:
            return False

    monkeypatch.setattr(runtime, "SessionLocal", _BrokenSession)
    runtime.touch_scheduler_heartbeat()  # 不抛出即通过


class _FakeResult:
    def __init__(self, value: Any) -> None:
        self._value = value

    def scalar(self) -> Any:
        return self._value


class _FakeLockConnection:
    def __init__(self, value: Any) -> None:
        self.value = value
        self.executed: list[tuple[str, Any]] = []
        self.closed = False

    def execute(self, statement: Any, params: Any = None) -> _FakeResult:
        self.executed.append((str(statement), params))
        return _FakeResult(self.value)

    def close(self) -> None:
        self.closed = True


class _FakeEngine:
    def __init__(self, dialect_name: str, connection: Any = None) -> None:
        self.dialect = SimpleNamespace(name=dialect_name)
        self._connection = connection
        self.connect_calls = 0

    def connect(self) -> Any:
        self.connect_calls += 1
        return self._connection


def test_acquire_scheduler_lock_skips_non_mysql() -> None:
    engine = _FakeEngine("sqlite")
    connection, ok = run_scheduler.acquire_scheduler_lock(engine)  # type: ignore[arg-type]
    assert connection is None
    assert ok is True
    assert engine.connect_calls == 0


def test_acquire_scheduler_lock_mysql_success() -> None:
    fake_conn = _FakeLockConnection(1)
    engine = _FakeEngine("mysql", fake_conn)
    connection, ok = run_scheduler.acquire_scheduler_lock(engine)  # type: ignore[arg-type]
    assert connection is fake_conn
    assert ok is True
    sql, params = fake_conn.executed[0]
    assert "GET_LOCK" in sql
    assert params == {"name": settings.scheduler_lock_name}


def test_acquire_scheduler_lock_mysql_rejects_second_instance() -> None:
    fake_conn = _FakeLockConnection(0)
    engine = _FakeEngine("mysql", fake_conn)
    connection, ok = run_scheduler.acquire_scheduler_lock(engine)  # type: ignore[arg-type]
    assert connection is None
    assert ok is False
    assert fake_conn.closed is True


def test_release_scheduler_lock_releases_and_closes() -> None:
    fake_conn = _FakeLockConnection(1)
    run_scheduler.release_scheduler_lock(fake_conn)
    sql, params = fake_conn.executed[0]
    assert "RELEASE_LOCK" in sql
    assert params == {"name": settings.scheduler_lock_name}
    assert fake_conn.closed is True


def test_release_scheduler_lock_noop_without_connection() -> None:
    run_scheduler.release_scheduler_lock(None)


def test_run_returns_1_when_another_scheduler_holds_lock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "scheduler_enabled", False)
    monkeypatch.setattr(run_scheduler, "configure_logging", lambda: None)
    monkeypatch.setattr(run_scheduler, "acquire_scheduler_lock", lambda: (None, False))
    assert run_scheduler.run() == 1


def test_run_returns_1_when_lock_acquire_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "scheduler_enabled", False)
    monkeypatch.setattr(run_scheduler, "configure_logging", lambda: None)

    def _boom() -> tuple[Any, bool]:
        raise RuntimeError("db down")

    monkeypatch.setattr(run_scheduler, "acquire_scheduler_lock", _boom)
    assert run_scheduler.run() == 1
