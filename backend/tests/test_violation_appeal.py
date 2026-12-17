"""FR-024 违约申诉闭环测试。

覆盖：7 天内申诉 1 次、只能申诉本人记录、管理员通过/驳回、
撤销违约并显式重算 user.violation_count、低于阈值解除自动限制、
手动限制不受影响、看板只计有效违约、审计与站内消息。
"""

from datetime import date, datetime, time, timedelta

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.exceptions import BusinessError
from app.core.security import hash_password
from app.models.audit_log import AuditLog
from app.models.blacklist import BlacklistEntry
from app.models.complaint import Complaint  # noqa: F401  确保模型注册
from app.models.enums import (
    AccountStatus,
    AppealStatus,
    BlacklistMode,
    ReservationStatus,
    Role,
    ViolationType,
)
from app.models.reservation import Reservation
from app.models.violation import ViolationRecord
from app.schemas.violation import ViolationAppealCreate, ViolationAppealHandle
from app.services import (
    blacklist_service,
    dashboard_service,
    notification_service,
    violation_appeal_service,
    violation_service,
)
from app.utils import time_utils

NOW = datetime(2026, 12, 17, 10, 0)


@pytest.fixture()
def sent_notifications(monkeypatch):
    sent: list[dict] = []
    monkeypatch.setattr(
        notification_service, "notify_safe", lambda **kwargs: sent.append(kwargs)
    )
    monkeypatch.setattr(time_utils, "now", lambda: NOW)
    return sent


def _error_of(func, *args, **kwargs) -> BusinessError:
    with pytest.raises(BusinessError) as exc:
        func(*args, **kwargs)
    return exc.value


def _student(make_user, student_no: str, **kwargs):
    return make_user(student_no=student_no, **kwargs)


def _admin(make_user, student_no: str = "APADM001"):
    return make_user(student_no=student_no, role=Role.ADMIN.value, name="管理员")


def _violation(
    db,
    make_reservation,
    make_room,
    make_seat,
    user,
    *,
    created_at: datetime,
    type_: ViolationType = ViolationType.AUTO,
    reason: str = "超时未签到",
) -> ViolationRecord:
    room = make_room()
    seat = make_seat(room.id)
    reservation = make_reservation(
        user.id,
        seat.id,
        status=ReservationStatus.VIOLATED.value,
        reserve_date=date(2026, 12, 10),
        start_time=time(8, 0),
        end_time=time(10, 0),
    )
    record = ViolationRecord(
        user_id=user.id,
        reservation_id=reservation.id,
        type=type_.value,
        reason=reason,
        created_at=created_at,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return record


def _appeal(db, student, violation, reason="当时因突发疾病无法到场"):
    return violation_appeal_service.create_appeal(
        db, student, violation.id, ViolationAppealCreate(reason=reason)
    )


def _handle(db, admin, appeal_id, decision: AppealStatus, note="核实属实"):
    return violation_appeal_service.handle_appeal(
        db,
        admin,
        appeal_id,
        ViolationAppealHandle(status=decision, handle_note=note),
    )


# ---------------- 提交申诉 ----------------


def test_submit_appeal_within_window_creates_pending_and_audit(
    db, make_user, make_room, make_seat, make_reservation, sent_notifications
) -> None:
    student = _student(make_user, "AP1001", violation_count=1)
    admin = _admin(make_user)
    violation = _violation(
        db, make_reservation, make_room, make_seat, student,
        created_at=NOW - timedelta(days=2),
    )

    result = _appeal(db, student, violation)

    assert result.status == AppealStatus.PENDING.value
    assert result.reason == "当时因突发疾病无法到场"
    assert result.violation_id == violation.id
    assert result.violation_type == ViolationType.AUTO.value
    assert result.violation_reason == violation.reason
    assert result.reservation_id == violation.reservation_id
    assert result.handler_id is None
    assert result.handled_at is None

    # 提交申诉本身不改动违约记录与累计次数
    db.refresh(student)
    db.refresh(violation)
    assert student.violation_count == 1
    assert violation.revoked_at is None

    audit = db.scalar(
        select(AuditLog).where(AuditLog.action_type == "VIOLATION_APPEAL_SUBMIT")
    )
    assert audit is not None
    assert audit.operator_id == student.id
    assert audit.target_type == "VIOLATION_APPEAL"
    assert audit.target_id == result.id
    assert audit.reason == "当时因突发疾病无法到场"

    # 学生本人可查看申诉列表（含违约记录快照）
    mine = violation_appeal_service.list_my_appeals(db, student.id, 1, 20)
    assert mine.total == 1
    assert mine.items[0].id == result.id
    assert admin is not None
    assert sent_notifications == []


def test_submit_appeal_window_boundary(db, make_user, make_room, make_seat, make_reservation, sent_notifications) -> None:
    student = _student(make_user, "AP1002")
    make_room()
    # 恰好第 7 天（NOW 为截止时刻）仍可申诉
    on_deadline = _violation(
        db, make_reservation, make_room, make_seat, student,
        created_at=NOW - timedelta(days=settings.appeal_window_days),
    )
    result = _appeal(db, student, on_deadline)
    assert result.status == AppealStatus.PENDING.value

    # 超过 7 天 1 秒：拒绝
    expired = _violation(
        db, make_reservation, make_room, make_seat, student,
        created_at=NOW - timedelta(days=settings.appeal_window_days, seconds=1),
    )
    error = _error_of(
        _appeal, db, student, expired
    )
    assert error.code == "APPEAL_WINDOW_EXPIRED"
    assert error.status_code == 409
    assert "deadline" in error.details


def test_submit_appeal_ownership_revoked_and_duplicate(
    db, make_user, make_room, make_seat, make_reservation, sent_notifications
) -> None:
    owner = _student(make_user, "AP1003")
    other = _student(make_user, "AP1004")
    violation = _violation(
        db, make_reservation, make_room, make_seat, owner,
        created_at=NOW - timedelta(days=1),
    )

    # 非本人记录
    error = _error_of(_appeal, db, other, violation)
    assert error.code == "VIOLATION_NOT_OWNER"
    assert error.status_code == 403

    # 不存在的记录
    error = _error_of(
        violation_appeal_service.create_appeal,
        db, owner, 99999, ViolationAppealCreate(reason="理由"),
    )
    assert error.code == "VIOLATION_NOT_FOUND"
    assert error.status_code == 404

    # 空白理由
    error = _error_of(
        violation_appeal_service.create_appeal,
        db, owner, violation.id, ViolationAppealCreate(reason="   "),
    )
    assert error.code == "APPEAL_REASON_REQUIRED"
    assert error.status_code == 422

    # 第一次申诉成功
    first = _appeal(db, owner, violation)
    # 同一记录第二次申诉：拒绝（每条记录仅 1 次）
    error = _error_of(_appeal, db, owner, violation)
    assert error.code == "APPEAL_ALREADY_EXISTS"
    assert error.status_code == 409
    assert error.details["appeal_id"] == first.id

    # 已撤销的违约记录不能申诉
    violation.revoked_at = NOW
    violation.revoke_reason = "已撤销"
    db.commit()
    second_violation = _violation(
        db, make_reservation, make_room, make_seat, owner,
        created_at=NOW - timedelta(days=1),
    )
    second_violation.revoked_at = NOW
    second_violation.revoke_reason = "已撤销"
    db.commit()
    error = _error_of(_appeal, db, owner, second_violation)
    assert error.code == "VIOLATION_ALREADY_REVOKED"
    assert error.status_code == 409


def test_rejected_appeal_cannot_be_submitted_again(
    db, make_user, make_room, make_seat, make_reservation, sent_notifications
) -> None:
    student = _student(make_user, "AP1005")
    admin = _admin(make_user)
    violation = _violation(
        db, make_reservation, make_room, make_seat, student,
        created_at=NOW - timedelta(days=1),
    )
    appeal = _appeal(db, student, violation)
    rejected = _handle(db, admin, appeal.id, AppealStatus.REJECTED, "理由不成立")
    assert rejected.status == AppealStatus.REJECTED.value

    error = _error_of(_appeal, db, student, violation)
    assert error.code == "APPEAL_ALREADY_EXISTS"


# ---------------- 管理员审核：通过 ----------------


def test_approve_appeal_revokes_recalculates_and_lifts_auto_restriction(
    db, make_user, make_room, make_seat, make_reservation, sent_notifications
) -> None:
    student = _student(make_user, "AP2001")
    admin = _admin(make_user)
    violations = [
        _violation(
            db, make_reservation, make_room, make_seat, student,
            created_at=NOW - timedelta(hours=5 - index),
            reason=f"违约 {index + 1}",
        )
        for index in range(settings.violation_threshold)
    ]
    # 达到阈值 → 自动限制 7 天
    entry = blacklist_service.restrict_if_threshold(db, student.id, now=NOW)
    assert entry is not None
    db.refresh(student)
    assert student.violation_count == 3
    assert student.account_status == AccountStatus.RESTRICTED.value
    # 触发阈值时的自动限制通知与本申诉的结果通知分开断言
    assert [item["title"] for item in sent_notifications] == ["账户已被自动限制"]
    sent_notifications.clear()

    target = violations[0]
    appeal = _appeal(db, student, target)
    result = _handle(db, admin, appeal.id, AppealStatus.APPROVED, "核实为系统误判")

    assert result.status == AppealStatus.APPROVED.value
    assert result.handler_id == admin.id
    assert result.handled_at == NOW
    assert result.handle_note == "核实为系统误判"

    db.refresh(target)
    assert target.revoked_at == NOW
    assert target.revoked_by == admin.id
    assert target.revoke_reason == "核实为系统误判"

    db.refresh(student)
    assert student.violation_count == 2  # 显式重算：3 - 1
    assert student.account_status == AccountStatus.NORMAL.value

    db.refresh(entry)
    assert entry.released_at == NOW
    assert entry.active_user_id is None
    assert "违约申诉通过" in entry.release_reason
    assert student.violation_count < settings.violation_threshold

    # 审计：申诉通过 + 撤销违约 + 解除黑名单
    actions = {
        log.action_type: log
        for log in db.scalars(select(AuditLog)).all()
    }
    assert "VIOLATION_APPEAL_APPROVE" in actions
    assert "VIOLATION_REVOKE" in actions
    assert "BLACKLIST_RELEASE" in actions
    assert actions["VIOLATION_APPEAL_APPROVE"].operator_id == admin.id
    assert actions["VIOLATION_APPEAL_APPROVE"].target_type == "VIOLATION_APPEAL"
    assert actions["VIOLATION_REVOKE"].target_type == "VIOLATION"
    assert actions["VIOLATION_REVOKE"].target_id == target.id
    assert actions["BLACKLIST_RELEASE"].operator_id == admin.id
    assert actions["BLACKLIST_RELEASE"].reason == entry.release_reason

    # 站内消息：申诉结果（违约记录）+ 账户限制解除（黑名单）
    assert len(sent_notifications) == 2
    titles = [item["title"] for item in sent_notifications]
    assert "违约申诉已通过" in titles
    assert "账户限制已解除（违约申诉）" in titles
    appeal_message = next(item for item in sent_notifications if item["title"] == "违约申诉已通过")
    assert appeal_message["user_id"] == student.id
    assert appeal_message["related_type"] == "违约记录"
    assert appeal_message["related_id"] == target.id
    assert "2 次" in appeal_message["content"]
    lift_message = next(
        item for item in sent_notifications if item["title"] == "账户限制已解除（违约申诉）"
    )
    assert lift_message["related_type"] == "黑名单"
    assert lift_message["related_id"] == entry.id

    # 列表回填撤销信息与申诉状态
    mine = violation_service.list_my_violations(db, student.id, 1, 20)
    by_id = {item.id: item for item in mine.items}
    assert by_id[target.id].appeal_status == AppealStatus.APPROVED.value
    assert by_id[target.id].revoked_at is not None
    assert by_id[target.id].revoked_by == admin.id
    assert by_id[target.id].revoke_reason == "核实为系统误判"
    all_items = violation_service.list_all_violations(db, 1, 20)
    assert {item.id: item.appeal_status for item in all_items.items}[target.id] == "已通过"


def test_approve_appeal_keeps_restricted_when_still_at_threshold(
    db, make_user, make_room, make_seat, make_reservation, sent_notifications
) -> None:
    student = _student(make_user, "AP2002")
    admin = _admin(make_user)
    violations = [
        _violation(
            db, make_reservation, make_room, make_seat, student,
            created_at=NOW - timedelta(hours=10 - index),
        )
        for index in range(settings.violation_threshold + 1)  # 4 次
    ]
    entry = blacklist_service.restrict_if_threshold(db, student.id, now=NOW)
    assert entry is not None

    appeal = _appeal(db, student, violations[0])
    _handle(db, admin, appeal.id, AppealStatus.APPROVED, "撤销其中一次")

    db.refresh(student)
    db.refresh(entry)
    assert student.violation_count == settings.violation_threshold  # 仍为 3
    assert student.account_status == AccountStatus.RESTRICTED.value
    assert entry.released_at is None
    assert entry.active_user_id == student.id
    assert not any(item["title"] == "账户限制已解除（违约申诉）" for item in sent_notifications)


def test_approve_appeal_does_not_lift_manual_restriction(
    db, make_user, make_room, make_seat, make_reservation, sent_notifications
) -> None:
    student = _student(make_user, "AP2003")
    admin = _admin(make_user)
    violations = [
        _violation(
            db, make_reservation, make_room, make_seat, student,
            created_at=NOW - timedelta(hours=5 - index),
        )
        for index in range(settings.violation_threshold)
    ]
    # 管理员手动限制（独立于违约阈值）
    from app.schemas.blacklist import BlacklistCreate

    manual = blacklist_service.add_entry(
        db,
        admin,
        BlacklistCreate(
            user_id=student.id,
            reason="多次占座打架，手动限制",
            expire_at=NOW + timedelta(days=2),
        ),
    )
    db.refresh(student)
    assert student.account_status == AccountStatus.RESTRICTED.value

    appeal = _appeal(db, student, violations[0])
    _handle(db, admin, appeal.id, AppealStatus.APPROVED, "核实撤销")

    db.refresh(student)
    db.refresh(manual)
    assert student.violation_count == 2
    assert manual.released_at is None
    assert manual.active_user_id == student.id
    assert student.account_status == AccountStatus.RESTRICTED.value
    assert not any(
        log.action_type == "BLACKLIST_RELEASE"
        for log in db.scalars(select(AuditLog)).all()
    )
    appeal_message = next(item for item in sent_notifications if item["title"] == "违约申诉已通过")
    assert "仍存在有效限制" in appeal_message["content"]


def test_next_violation_after_appeal_reaches_threshold_again(
    db, make_user, make_room, make_seat, make_reservation, sent_notifications
) -> None:
    """申诉提前解除自动限制不应成为计数重置点，新的违约仍应触发阈值限制。"""
    student = _student(make_user, "AP2004")
    admin = _admin(make_user)
    violations = [
        _violation(
            db, make_reservation, make_room, make_seat, student,
            created_at=NOW - timedelta(hours=5 - index),
        )
        for index in range(settings.violation_threshold)
    ]
    entry = blacklist_service.restrict_if_threshold(db, student.id, now=NOW)
    assert entry is not None
    appeal = _appeal(db, student, violations[0])
    _handle(db, admin, appeal.id, AppealStatus.APPROVED, "撤销一次")
    db.refresh(student)
    assert student.violation_count == 2
    assert student.account_status == AccountStatus.NORMAL.value

    # 第 4 次违约（此刻有效违约 = 3 条）
    later = NOW + timedelta(hours=2)
    new_violation = _violation(
        db, make_reservation, make_room, make_seat, student,
        created_at=later,
    )
    new_entry = blacklist_service.restrict_if_threshold(db, student.id, now=later)

    assert new_entry is not None
    assert new_entry.id != entry.id
    db.refresh(student)
    assert student.violation_count == settings.violation_threshold
    assert student.account_status == AccountStatus.RESTRICTED.value
    assert new_violation.revoked_at is None


# ---------------- 管理员审核：驳回与校验 ----------------


def test_reject_appeal_keeps_violation_count_and_notifies(
    db, make_user, make_room, make_seat, make_reservation, sent_notifications
) -> None:
    student = _student(make_user, "AP3001", violation_count=1)
    admin = _admin(make_user)
    violation = _violation(
        db, make_reservation, make_room, make_seat, student,
        created_at=NOW - timedelta(days=1),
    )
    appeal = _appeal(db, student, violation)

    result = _handle(db, admin, appeal.id, AppealStatus.REJECTED, "签到记录完整，驳回")

    assert result.status == AppealStatus.REJECTED.value
    assert result.handler_id == admin.id
    assert result.handle_note == "签到记录完整，驳回"
    db.refresh(violation)
    db.refresh(student)
    assert violation.revoked_at is None
    assert student.violation_count == 1

    audit = db.scalar(
        select(AuditLog).where(AuditLog.action_type == "VIOLATION_APPEAL_REJECT")
    )
    assert audit is not None
    assert audit.operator_id == admin.id
    assert audit.reason == "签到记录完整，驳回"

    assert len(sent_notifications) == 1
    message = sent_notifications[0]
    assert message["title"] == "违约申诉已驳回"
    assert message["related_type"] == "违约记录"
    assert message["related_id"] == violation.id
    assert "签到记录完整" in message["content"]

    # 已处理的申诉不能重复审核
    error = _error_of(
        _handle, db, admin, appeal.id, AppealStatus.APPROVED, "再次审核"
    )
    assert error.code == "APPEAL_ALREADY_HANDLED"
    assert error.status_code == 409


def test_handle_appeal_validates_decision_note_and_existence(
    db, make_user, make_room, make_seat, make_reservation, sent_notifications
) -> None:
    student = _student(make_user, "AP3002")
    admin = _admin(make_user)
    violation = _violation(
        db, make_reservation, make_room, make_seat, student,
        created_at=NOW - timedelta(days=1),
    )
    appeal = _appeal(db, student, violation)

    error = _error_of(
        violation_appeal_service.handle_appeal,
        db, admin, appeal.id,
        ViolationAppealHandle(status=AppealStatus.PENDING, handle_note="不能直接置为待审核"),
    )
    assert error.code == "APPEAL_DECISION_INVALID"
    assert error.status_code == 422

    error = _error_of(
        violation_appeal_service.handle_appeal,
        db, admin, appeal.id,
        ViolationAppealHandle(status=AppealStatus.APPROVED, handle_note="   "),
    )
    assert error.code == "APPEAL_NOTE_REQUIRED"
    assert error.status_code == 422

    error = _error_of(
        _handle, db, admin, 99999, AppealStatus.APPROVED, "不存在"
    )
    assert error.code == "APPEAL_NOT_FOUND"
    assert error.status_code == 404


def test_long_handle_note_preserves_full_note_and_clips_audit_reason(
    db, make_user, make_room, make_seat, make_reservation, sent_notifications
) -> None:
    """审核说明允许 500 字：申诉 / 撤销依据保留全文，审计 reason（255）安全截断。"""
    student = _student(make_user, "AP3003")
    admin = _admin(make_user)
    violation = _violation(
        db, make_reservation, make_room, make_seat, student,
        created_at=NOW - timedelta(days=1),
    )
    appeal = _appeal(db, student, violation)
    long_note = "核" * 480

    result = _handle(db, admin, appeal.id, AppealStatus.APPROVED, long_note)

    assert result.handle_note == long_note
    db.refresh(violation)
    assert violation.revoke_reason == long_note

    logs = {
        log.action_type: log
        for log in db.scalars(
            select(AuditLog).where(
                AuditLog.action_type.in_(
                    ["VIOLATION_APPEAL_APPROVE", "VIOLATION_REVOKE"]
                )
            )
        ).all()
    }
    assert set(logs) == {"VIOLATION_APPEAL_APPROVE", "VIOLATION_REVOKE"}
    for log in logs.values():
        assert log.reason is not None
        assert len(log.reason) == 255
        assert log.reason.endswith("…")


# ---------------- 看板只计有效违约 ----------------


def test_dashboard_counts_only_valid_violations(
    db, make_user, make_room, make_seat, make_reservation, sent_notifications
) -> None:
    student = _student(make_user, "AP4001")
    admin = _admin(make_user)
    today = NOW.date()
    violations = [
        _violation(
            db, make_reservation, make_room, make_seat, student,
            created_at=NOW - timedelta(hours=1) + timedelta(minutes=index),
            reason=f"今日违约 {index + 1}",
        )
        for index in range(3)
    ]
    room = make_room()
    seat = make_seat(room.id)
    make_reservation(
        student.id,
        seat.id,
        reserve_date=today,
        start_time=time(9, 0),
        end_time=time(11, 0),
        created_at=NOW - timedelta(hours=2),
    )

    before = dashboard_service.get_overview(db)
    assert before.today_violations == 3
    top_before = dashboard_service.get_violation_top(db, today, today)
    assert top_before.total_records == 3
    assert top_before.items[0].count == 3
    trend_before = dashboard_service.get_trend(db, today, today)
    assert trend_before[0].violations == 3

    appeal = _appeal(db, student, violations[0])
    _handle(db, admin, appeal.id, AppealStatus.APPROVED, "核实撤销")

    after = dashboard_service.get_overview(db)
    assert after.today_violations == 2
    top_after = dashboard_service.get_violation_top(db, today, today)
    assert top_after.total_records == 2
    assert top_after.items[0].count == 2
    trend_after = dashboard_service.get_trend(db, today, today)
    assert trend_after[0].violations == 2


def test_recalculate_respects_expiry_reset_point(
    db, make_user, make_room, make_seat, make_reservation, sent_notifications
) -> None:
    student = _student(make_user, "AP4002")
    # 一次已经期满解除的自动限制（计数重置点）
    db.add(
        BlacklistEntry(
            user_id=student.id,
            reason="历史自动限制",
            mode=BlacklistMode.AUTO.value,
            start_at=NOW - timedelta(days=20),
            expire_at=NOW - timedelta(days=13),
            released_at=NOW - timedelta(days=13),
            release_reason="自动限制期限届满，系统自动解除（ST-042）",
        )
    )
    db.commit()
    # 重置点之前的 2 条历史违约不再计数
    for index in range(2):
        _violation(
            db, make_reservation, make_room, make_seat, student,
            created_at=NOW - timedelta(days=15, minutes=index),
        )
    # 重置点之后：2 条有效 + 1 条已撤销
    for index in range(2):
        _violation(
            db, make_reservation, make_room, make_seat, student,
            created_at=NOW - timedelta(days=1, minutes=index),
        )
    revoked = _violation(
        db, make_reservation, make_room, make_seat, student,
        created_at=NOW - timedelta(hours=3),
    )
    revoked.revoked_at = NOW - timedelta(hours=1)
    revoked.revoke_reason = "申诉通过"
    db.commit()

    student.violation_count = 99
    db.commit()
    count = blacklist_service.recalculate_violation_count(db, student.id, now=NOW)
    db.refresh(student)
    assert count == 2
    assert student.violation_count == 2


def test_revoke_does_not_restore_reservation_status_or_slots(
    db, make_user, make_room, make_seat, make_reservation, sent_notifications
) -> None:
    """撤销的是违约记录与次数；关联预约单仍保持「已违约」终态。"""
    student = _student(make_user, "AP4003")
    admin = _admin(make_user)
    violation = _violation(
        db, make_reservation, make_room, make_seat, student,
        created_at=NOW - timedelta(days=1),
    )
    reservation = db.get(Reservation, violation.reservation_id)
    appeal = _appeal(db, student, violation)
    _handle(db, admin, appeal.id, AppealStatus.APPROVED, "核实撤销")
    db.refresh(reservation)
    assert reservation.status == ReservationStatus.VIOLATED.value


# ---------------- HTTP 层权限与接口 ----------------


def test_appeal_http_flow_and_permissions(
    api_client, db, make_user, make_room, make_seat, make_reservation, sent_notifications
) -> None:
    student = make_user(
        student_no="AP5001",
        name="申诉学生",
        password_hash=hash_password("student123"),
    )
    other = make_user(
        student_no="AP5002",
        name="其他学生",
        password_hash=hash_password("student123"),
    )
    make_user(
        student_no="APADM500",
        name="管理员",
        role=Role.ADMIN.value,
        password_hash=hash_password("admin123"),
    )
    violation = _violation(
        db, make_reservation, make_room, make_seat, student,
        created_at=NOW - timedelta(days=1),
    )

    def login(student_no: str, password: str) -> dict[str, str]:
        response = api_client.post(
            "/api/v1/auth/login",
            json={"student_no": student_no, "password": password},
        )
        assert response.status_code == 200, response.text
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    student_headers = login("AP5001", "student123")
    other_headers = login("AP5002", "student123")
    admin_headers = login("APADM500", "admin123")

    # 其他学生不能申诉他人记录
    forbidden = api_client.post(
        f"/api/v1/violations/{violation.id}/appeals",
        headers=other_headers,
        json={"reason": "越权申诉"},
    )
    assert forbidden.status_code == 403, forbidden.text

    # 管理员不能替学生提交申诉（学生专属）
    admin_submit = api_client.post(
        f"/api/v1/violations/{violation.id}/appeals",
        headers=admin_headers,
        json={"reason": "管理员代申诉"},
    )
    assert admin_submit.status_code == 403, admin_submit.text

    # 学生提交申诉
    created = api_client.post(
        f"/api/v1/violations/{violation.id}/appeals",
        headers=student_headers,
        json={"reason": "当天已签到，系统误判"},
    )
    assert created.status_code == 201, created.text
    appeal_id = created.json()["id"]
    assert created.json()["status"] == "待审核"

    # 重复提交 → 409
    duplicate = api_client.post(
        f"/api/v1/violations/{violation.id}/appeals",
        headers=student_headers,
        json={"reason": "再次申诉"},
    )
    assert duplicate.status_code == 409, duplicate.text

    # 本人申诉列表可见
    mine = api_client.get("/api/v1/violations/me/appeals", headers=student_headers)
    assert mine.status_code == 200
    assert mine.json()["total"] == 1
    assert mine.json()["items"][0]["id"] == appeal_id

    # 学生不能访问管理端申诉列表 / 审核接口
    student_list_all = api_client.get("/api/v1/violations/appeals", headers=student_headers)
    assert student_list_all.status_code == 403
    student_handle = api_client.post(
        f"/api/v1/violations/appeals/{appeal_id}/handle",
        headers=student_headers,
        json={"status": "已通过", "handle_note": "自批"},
    )
    assert student_handle.status_code == 403

    # 管理员列表（默认全部，可按状态筛选）
    pending_list = api_client.get(
        "/api/v1/violations/appeals",
        headers=admin_headers,
        params={"status": "待审核"},
    )
    assert pending_list.status_code == 200
    assert pending_list.json()["total"] == 1
    assert pending_list.json()["items"][0]["violation_type"] == "自动违约"

    # 管理员审核通过
    handled = api_client.post(
        f"/api/v1/violations/appeals/{appeal_id}/handle",
        headers=admin_headers,
        json={"status": "已通过", "handle_note": "核实签到记录，撤销违约"},
    )
    assert handled.status_code == 200, handled.text
    assert handled.json()["status"] == "已通过"

    db.refresh(student)
    db.refresh(violation)
    assert student.violation_count == 0
    assert violation.revoked_at is not None

    # 学生端违约记录携带撤销 + 申诉状态
    mine_violations = api_client.get("/api/v1/violations/me", headers=student_headers)
    assert mine_violations.status_code == 200
    item = mine_violations.json()["items"][0]
    assert item["revoked_at"] is not None
    assert item["appeal_status"] == "已通过"

    # 学号筛选申诉列表
    filtered = api_client.get(
        "/api/v1/violations/appeals",
        headers=admin_headers,
        params={"student_no": "AP5002"},
    )
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 0
    assert other is not None
