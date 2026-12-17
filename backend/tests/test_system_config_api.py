"""X1 系统参数配置 API 测试（FR-064）：仅 R-04 可读写、校验、乐观并发、审计、生效链路。"""

from __future__ import annotations

from datetime import datetime, time

import pytest

from app.core import policy
from app.core.config import settings
from app.core.exceptions import BusinessError
from app.core.security import create_access_token
from app.models.audit_log import AuditLog
from app.models.enums import Role
from app.services import availability_service
from app.utils import time_utils

FIXED_NOW = datetime(2026, 12, 17, 10, 0)
D1 = datetime(2026, 12, 18).date()


@pytest.fixture(autouse=True)
def _clear_policy_cache():
    policy.invalidate_cache()
    yield
    policy.invalidate_cache()


def _headers(make_user, *, student_no: str, role: str) -> dict[str, str]:
    user = make_user(student_no=student_no, role=role)
    token = create_access_token(str(user.id), user.role, user.token_version or 0)
    return {"Authorization": f"Bearer {token}"}


def test_system_admin_can_list_configs_grouped(api_client, make_user) -> None:
    headers = _headers(make_user, student_no="R0401", role=Role.SYSTEM_ADMIN.value)
    response = api_client.get("/api/v1/system/configs", headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["groups"], "应返回按分类分组的参数"
    keys = {item["key"]: item for group in body["groups"] for item in group["items"]}
    assert "cancel_before_minutes" in keys and "violation_threshold" in keys
    item = keys["cancel_before_minutes"]
    assert item["value"] == settings.cancel_before_minutes
    assert item["default"] == settings.cancel_before_minutes
    assert item["customized"] is False
    assert item["version"] == 0
    assert item["min"] == 0 and item["max"] == 240 and item["unit"] == "分钟"


def test_business_admin_and_student_are_forbidden_and_audited(api_client, db, make_user) -> None:
    for student_no, role in (("A0401", Role.ADMIN.value), ("S0401", Role.STUDENT.value)):
        headers = _headers(make_user, student_no=student_no, role=role)
        response = api_client.get("/api/v1/system/configs", headers=headers)
        assert response.status_code == 403, response.text
    audits = db.query(AuditLog).filter_by(action_type="UNAUTHORIZED_ATTEMPT").all()
    assert len(audits) == 2


def test_update_creates_override_and_writes_audit(api_client, db, make_user) -> None:
    headers = _headers(make_user, student_no="R0402", role=Role.SYSTEM_ADMIN.value)
    response = api_client.put(
        "/api/v1/system/configs/cancel_before_minutes",
        headers=headers,
        json={"value": 15, "version": 0},
    )
    assert response.status_code == 200, response.text
    item = response.json()
    assert item["value"] == 15
    assert item["customized"] is True
    assert item["version"] == 1
    assert item["updated_by_name"]

    audit = (
        db.query(AuditLog)
        .filter_by(action_type="SYSTEM_CONFIG_UPDATE")
        .order_by(AuditLog.id.desc())
        .first()
    )
    assert audit is not None
    assert audit.before_value == f"cancel_before_minutes={settings.cancel_before_minutes}"
    assert audit.after_value == "cancel_before_minutes=15"

    # 生效：同一 db 上的规则读取立即返回新值
    assert policy.get(db, "cancel_before_minutes") == 15


def test_update_with_stale_version_returns_409(api_client, make_user) -> None:
    headers = _headers(make_user, student_no="R0403", role=Role.SYSTEM_ADMIN.value)
    first = api_client.put(
        "/api/v1/system/configs/violation_threshold",
        headers=headers,
        json={"value": 5, "version": 0},
    )
    assert first.status_code == 200
    stale = api_client.put(
        "/api/v1/system/configs/violation_threshold",
        headers=headers,
        json={"value": 6, "version": 0},
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == "CONFIG_VERSION_CONFLICT"

    fresh = api_client.put(
        "/api/v1/system/configs/violation_threshold",
        headers=headers,
        json={"value": 6, "version": 1},
    )
    assert fresh.status_code == 200
    assert fresh.json()["version"] == 2
    assert fresh.json()["value"] == 6


@pytest.mark.parametrize("value", [0, 999, -5])
def test_update_rejects_out_of_range(api_client, make_user, value: int) -> None:
    headers = _headers(make_user, student_no="R0404", role=Role.SYSTEM_ADMIN.value)
    response = api_client.put(
        "/api/v1/system/configs/violation_threshold",
        headers=headers,
        json={"value": value, "version": 0},
    )
    assert response.status_code == 422
    assert response.json()["code"] == "CONFIG_VALUE_INVALID"


def test_update_unknown_key_returns_404(api_client, make_user) -> None:
    headers = _headers(make_user, student_no="R0405", role=Role.SYSTEM_ADMIN.value)
    response = api_client.put(
        "/api/v1/system/configs/not_a_real_key",
        headers=headers,
        json={"value": 1, "version": 0},
    )
    assert response.status_code == 404
    assert response.json()["code"] == "CONFIG_NOT_FOUND"


def test_reset_removes_override_and_writes_audit_once(api_client, db, make_user) -> None:
    headers = _headers(make_user, student_no="R0406", role=Role.SYSTEM_ADMIN.value)
    api_client.put(
        "/api/v1/system/configs/cancel_before_minutes",
        headers=headers,
        json={"value": 15, "version": 0},
    )
    reset = api_client.post(
        "/api/v1/system/configs/cancel_before_minutes/reset", headers=headers
    )
    assert reset.status_code == 200, reset.text
    item = reset.json()
    assert item["customized"] is False
    assert item["value"] == item["default"] == settings.cancel_before_minutes
    assert item["version"] == 0
    assert db.query(AuditLog).filter_by(action_type="SYSTEM_CONFIG_RESET").count() == 1

    # 再次恢复默认：幂等，不重复写审计
    again = api_client.post(
        "/api/v1/system/configs/cancel_before_minutes/reset", headers=headers
    )
    assert again.status_code == 200
    assert db.query(AuditLog).filter_by(action_type="SYSTEM_CONFIG_RESET").count() == 1


def test_config_change_takes_effect_in_reservation_rules(
    api_client, db, make_user, make_room, make_seat, monkeypatch
) -> None:
    """改小 max_reservation_hours 后，预约规则校验立即按新值拒绝 2 小时时段。"""
    headers = _headers(make_user, student_no="R0407", role=Role.SYSTEM_ADMIN.value)
    student = make_user(student_no="S0407")
    seat = make_seat(make_room().id)
    monkeypatch.setattr(time_utils, "now", lambda: FIXED_NOW)

    response = api_client.put(
        "/api/v1/system/configs/max_reservation_hours",
        headers=headers,
        json={"value": 1, "version": 0},
    )
    assert response.status_code == 200

    with pytest.raises(BusinessError) as exc_info:
        availability_service.check_reservation_rules(
            db,
            user_id=student.id,
            seat_id=seat.id,
            reserve_date=D1,
            start_time=time(14, 0),
            end_time=time(16, 0),
            now=FIXED_NOW,
        )
    assert exc_info.value.code == "C6_BR-003"
    assert exc_info.value.details["rule"] == "BR-003"
    assert exc_info.value.details["params"]["max_hours"] == 1
    assert "1 小时" in exc_info.value.message
