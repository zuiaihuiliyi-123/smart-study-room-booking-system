"""X1 规则参数中心测试：注册表完整性、默认回落、覆盖、非法值回落、缓存与失效。"""

from __future__ import annotations

import logging

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core import policy
from app.core.config import settings
from app.core.database import Base
from app.models.system_config import SystemConfig


@pytest.fixture(autouse=True)
def _clear_policy_cache():
    policy.invalidate_cache()
    yield
    policy.invalidate_cache()


def _set_override(db, key: str, value: str) -> None:
    row = db.query(SystemConfig).filter_by(config_key=key).first()
    if row is None:
        db.add(SystemConfig(config_key=key, value=value, version=1))
    else:
        row.value = value
    db.commit()


def test_registry_specs_are_complete_and_consistent() -> None:
    expected_keys = {
        "advance_booking_days",
        "max_reservation_hours",
        "daily_reservation_limit",
        "cancel_before_minutes",
        "checkin_early_minutes",
        "checkin_late_minutes",
        "violation_threshold",
        "restriction_days",
        "complaint_close_days",
        "waitlist_offer_minutes",
        "waitlist_max_active",
        "appeal_window_days",
    }
    assert expected_keys <= set(policy.POLICY_REGISTRY)
    for key, spec in policy.POLICY_REGISTRY.items():
        assert spec.key == key
        assert spec.label and spec.description and spec.category
        assert spec.min_value < spec.max_value
        assert hasattr(settings, spec.default_attr), f"{key} 的默认值属性不存在"
        default = policy.default_value(spec)
        assert spec.min_value <= default <= spec.max_value
        assert spec.value_type == "int"


def test_registry_does_not_include_deployment_level_settings() -> None:
    for key in (
        "reservation_granularity_minutes",
        "dashboard_block_minutes",
        "jwt_secret_key",
        "scheduler_enabled",
    ):
        assert key not in policy.POLICY_REGISTRY


def test_get_falls_back_to_settings_default(db) -> None:
    assert policy.get(db, "cancel_before_minutes") == settings.cancel_before_minutes
    all_values = policy.get_many(db)
    assert set(all_values) == set(policy.POLICY_REGISTRY)


def test_settings_monkeypatch_still_works(db, monkeypatch) -> None:
    monkeypatch.setattr(settings, "cancel_before_minutes", 12)
    policy.invalidate_cache(db)
    assert policy.get(db, "cancel_before_minutes") == 12


def test_db_override_takes_precedence_over_default(db) -> None:
    _set_override(db, "cancel_before_minutes", "45")
    policy.invalidate_cache(db)
    assert policy.get(db, "cancel_before_minutes") == 45
    assert policy.get(db, "advance_booking_days") == settings.advance_booking_days


def test_invalid_stored_value_falls_back_to_default(db, caplog) -> None:
    _set_override(db, "violation_threshold", "not-a-number")
    _set_override(db, "daily_reservation_limit", "999")
    policy.invalidate_cache(db)
    with caplog.at_level(logging.WARNING, logger="app.core.policy"):
        assert policy.get(db, "violation_threshold") == settings.violation_threshold
        assert policy.get(db, "daily_reservation_limit") == settings.daily_reservation_limit
    assert any("库内值非法" in record.getMessage() for record in caplog.records)


def test_unregistered_key_in_db_is_ignored(db) -> None:
    _set_override(db, "removed_legacy_key", "123")
    policy.invalidate_cache(db)
    assert policy.get(db, "advance_booking_days") == settings.advance_booking_days


def test_cache_is_used_until_invalidated(db) -> None:
    _set_override(db, "cancel_before_minutes", "20")
    policy.invalidate_cache(db)
    assert policy.get(db, "cancel_before_minutes") == 20

    # 直接改库但不清缓存：TTL 内仍读缓存值
    _set_override(db, "cancel_before_minutes", "30")
    assert policy.get(db, "cancel_before_minutes") == 20

    policy.invalidate_cache(db)
    assert policy.get(db, "cancel_before_minutes") == 30


def test_cache_is_isolated_between_databases() -> None:
    def _new_session():
        engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
        Base.metadata.create_all(engine)
        return engine, sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()

    engine_a, db_a = _new_session()
    engine_b, db_b = _new_session()
    try:
        _set_override(db_a, "cancel_before_minutes", "25")
        policy.invalidate_cache(db_a)
        assert policy.get(db_a, "cancel_before_minutes") == 25
        # 另一套数据库没有覆盖行 → 仍返回默认值，不串缓存
        assert policy.get(db_b, "cancel_before_minutes") == settings.cancel_before_minutes
    finally:
        db_a.close()
        db_b.close()
        engine_a.dispose()
        engine_b.dispose()


def test_validate_value_accepts_int_and_numeric_str_and_rejects_bad() -> None:
    spec = policy.get_spec("cancel_before_minutes")
    assert policy.validate_value(spec, 15) == 15
    assert policy.validate_value(spec, " 30 ") == 30
    for bad in (True, None, "abc", 1.5, -1, 241):
        with pytest.raises(ValueError):
            policy.validate_value(spec, bad)


def test_invalidate_cache_without_db_clears_all(db) -> None:
    _set_override(db, "cancel_before_minutes", "25")
    policy.invalidate_cache()
    assert policy.get(db, "cancel_before_minutes") == 25
    # 直接删掉覆盖行但不传 db 失效缓存 → 无参调用清空全部缓存后回落默认值
    db.query(SystemConfig).filter_by(config_key="cancel_before_minutes").delete()
    db.commit()
    policy.invalidate_cache()
    assert policy.get(db, "cancel_before_minutes") == settings.cancel_before_minutes
