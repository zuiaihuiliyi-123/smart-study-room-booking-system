"""X4 可扩展性验收：三个扩展点"注册即生效 + 核心路径零耦合"。

- 新增规则参数：POLICY_REGISTRY 加 1 条 + Settings 默认值，业务服务零改动；
- 新增事件订阅者：@subscribe 注册一个函数，取消预约走现有核心服务即触发（核心路径零改动）；
- 新增定时任务：TASKS 追加 1 条，scheduler.py 无需改动即被注册。
"""

from __future__ import annotations

from datetime import datetime, time

import pytest

from app.core import events, policy
from app.core.config import settings
from app.core.events import DomainEvent
from app.models.enums import ReservationStatus
from app.models.reservation_slot import ReservationSlot
from app.models.system_config import SystemConfig
from app.schemas.reservation import CancelRequest
from app.services import notification_service, reservation_service
from app.tasks import registry
from app.tasks import scheduler as scheduler_module
from app.utils import time_utils

FIXED_NOW = datetime(2026, 12, 17, 10, 0)
D1 = datetime(2026, 12, 18).date()


@pytest.fixture(autouse=True)
def _clear_policy_cache():
    policy.invalidate_cache()
    yield
    policy.invalidate_cache()


def test_new_policy_parameter_only_needs_registry_entry(db, monkeypatch) -> None:
    monkeypatch.setattr(settings, "dashboard_block_minutes", 30)
    spec = policy.PolicySpec(
        "ext_temp_param",
        "扩展验收",
        "临时参数",
        "可扩展性测试用临时参数",
        "dashboard_block_minutes",
        1,
        60,
        "分钟",
    )
    policy.POLICY_REGISTRY["ext_temp_param"] = spec
    try:
        policy.invalidate_cache(db)
        assert policy.get(db, "ext_temp_param") == 30  # 默认值直接来自 Settings

        db.add(SystemConfig(config_key="ext_temp_param", value="45", version=1))
        db.commit()
        policy.invalidate_cache(db)
        assert policy.get(db, "ext_temp_param") == 45
        assert policy.get_many(db)["ext_temp_param"] == 45
    finally:
        policy.POLICY_REGISTRY.pop("ext_temp_param", None)
        db.query(SystemConfig).filter_by(config_key="ext_temp_param").delete()
        db.commit()
        policy.invalidate_cache()


def test_new_subscriber_receives_slots_released_without_touching_core(
    db, make_user, make_room, make_seat, make_reservation, monkeypatch
) -> None:
    """取消预约走既有核心服务，新订阅者零改动地收到 reservation.slots_released。"""
    now = FIXED_NOW
    monkeypatch.setattr(time_utils, "now", lambda: now)
    monkeypatch.setattr(notification_service, "notify_safe", lambda **kwargs: None)

    user = make_user(student_no="EXT001")
    seat = make_seat(make_room().id)
    reservation = make_reservation(
        user.id,
        seat.id,
        reserve_date=D1,
        start_time=time(14, 0),
        end_time=time(15, 0),
        status=ReservationStatus.PENDING.value,
    )
    db.add(
        ReservationSlot(
            reservation_id=reservation.id,
            seat_id=seat.id,
            user_id=user.id,
            slot_start=datetime.combine(D1, time(14, 0)),
        )
    )
    db.commit()

    received: list[DomainEvent] = []

    def collector(event: DomainEvent) -> None:
        received.append(event)

    events.subscribe("reservation.slots_released", priority=500)(collector)
    try:
        reservation_service.cancel_my_reservation(
            db, user.id, reservation.id, CancelRequest(reason="行程变化")
        )
        assert len(received) == 1
        payload = received[0].payload
        assert payload["reservation_id"] == reservation.id
        assert payload["user_id"] == user.id
        assert payload["seat_id"] == seat.id
        assert payload["reserve_date"] == D1
        assert payload["start_time"] == time(14, 0)
        assert payload["end_time"] == time(15, 0)
        assert "reason" in payload
        db.refresh(reservation)
        assert reservation.status == ReservationStatus.CANCELLED.value
        assert db.query(ReservationSlot).filter_by(reservation_id=reservation.id).count() == 0
    finally:
        events.unsubscribe("reservation.slots_released", collector)


def test_new_task_only_needs_registry_entry(monkeypatch) -> None:
    spec = registry.TaskSpec(
        id="ext_temp_task",
        name="扩展验收临时任务",
        trigger="interval",
        trigger_kwargs={"minutes": 5},
        operation=lambda: None,
        description="可扩展性验收用临时任务",
    )
    registry.TASKS.append(spec)

    class FakeScheduler:
        def __init__(self) -> None:
            self.running = False
            self.jobs: dict[str, dict] = {}

        def add_job(self, func, trigger, **kwargs):
            self.jobs[kwargs["id"]] = {"trigger": trigger, **kwargs}

        def start(self) -> None:
            self.running = True

        def shutdown(self, wait=False) -> None:
            self.running = False

    fake = FakeScheduler()
    monkeypatch.setattr(scheduler_module, "scheduler", fake)
    monkeypatch.setattr(settings, "scheduler_enabled", True)
    try:
        scheduler_module.start_scheduler()
        assert "ext_temp_task" in fake.jobs
        assert fake.jobs["ext_temp_task"]["minutes"] == 5
        assert fake.jobs["ext_temp_task"]["name"] == "扩展验收临时任务"
    finally:
        registry.TASKS.remove(spec)
        scheduler_module.shutdown_scheduler()


def test_register_subscribers_is_idempotent() -> None:
    from app.services.event_subscribers import register_subscribers

    register_subscribers()
    register_subscribers()
