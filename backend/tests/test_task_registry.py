"""X3 定时任务注册表测试：注册项完整性、与 scheduler 注册一一对应。"""

from __future__ import annotations

import pytest

from app.core.config import settings
from app.tasks import registry
from app.tasks import scheduler as scheduler_module

EXPECTED_IDS = {
    "auto_violation",
    "auto_end_reservation",
    "blacklist_expiry",
    "complaint_auto_close",
    "login_attempt_cleanup",
    "waitlist_offer_expiry",
}


def test_task_specs_are_complete_and_unique() -> None:
    ids = [spec.id for spec in registry.TASKS]
    assert len(ids) == len(set(ids)), "任务 id 不能重复"
    assert set(ids) == EXPECTED_IDS
    for spec in registry.TASKS:
        assert spec.id and spec.name and spec.description
        assert callable(spec.operation)
        assert spec.trigger in {"interval", "cron"}
        assert spec.trigger_kwargs, f"{spec.id} 缺少触发频率参数"


def test_scheduler_registers_exactly_registry_tasks(monkeypatch) -> None:
    class FakeScheduler:
        def __init__(self) -> None:
            self.running = False
            self.jobs: dict[str, dict] = {}

        def add_job(self, func, trigger, **kwargs):
            self.jobs[kwargs["id"]] = {"trigger": trigger, "func": func, **kwargs}

        def start(self) -> None:
            self.running = True

        def shutdown(self, wait=False) -> None:
            self.running = False

    fake = FakeScheduler()
    monkeypatch.setattr(scheduler_module, "scheduler", fake)
    monkeypatch.setattr(settings, "scheduler_enabled", True)

    assert scheduler_module.start_scheduler() is True
    assert set(fake.jobs) == {spec.id for spec in registry.TASKS}
    for spec in registry.TASKS:
        job = fake.jobs[spec.id]
        assert job["trigger"] == spec.trigger
        assert job["name"] == spec.name
        assert callable(job["func"])
        for key, value in spec.trigger_kwargs.items():
            assert job[key] == value

    assert fake.jobs["login_attempt_cleanup"]["trigger"] == "cron"
    assert fake.jobs["login_attempt_cleanup"]["hour"] == 3
    assert fake.jobs["login_attempt_cleanup"]["minute"] == 30
    assert fake.jobs["auto_violation"]["trigger"] == "interval"
    assert fake.jobs["auto_violation"]["minutes"] == 1

    scheduler_module.shutdown_scheduler()


def test_each_task_operation_runs_through_runtime_wrapper(monkeypatch) -> None:
    """scheduler 注册的 func 必须经 run_scheduled_task 包装（失败重试 + task_executions 记录）。"""
    calls: list[str] = []

    def fake_runner(task_name: str, operation):
        calls.append(task_name)
        return lambda: None

    class FakeScheduler:
        running = False

        def __init__(self) -> None:
            self.jobs: dict[str, object] = {}

        def add_job(self, func, trigger, **kwargs):
            self.jobs[kwargs["id"]] = func

        def start(self) -> None:
            self.running = True

    fake = FakeScheduler()
    monkeypatch.setattr(scheduler_module, "scheduler", fake)
    monkeypatch.setattr(scheduler_module, "run_scheduled_task", fake_runner)
    monkeypatch.setattr(settings, "scheduler_enabled", True)

    scheduler_module.start_scheduler()
    for spec in registry.TASKS:
        fake.jobs[spec.id]()  # type: ignore[operator]
    assert calls == [spec.id for spec in registry.TASKS]


@pytest.mark.parametrize("task_id", sorted(EXPECTED_IDS))
def test_registry_has_description_for_each_task(task_id: str) -> None:
    spec = next(item for item in registry.TASKS if item.id == task_id)
    assert len(spec.description) >= 8
