"""长文本写入数据库列宽边界的回归测试。

MySQL 严格模式下超长会抛 DataError；审计 reason 与站内消息标题 / 内容 /
关联类型分别受 VARCHAR 列宽限制，服务层在写入前统一截断（末尾以省略号标记），
避免合法长度（如 500 字审核说明）的用户输入导致业务接口 500 或通知静默丢失。
"""

from sqlalchemy import select

from app.models.audit_log import AuditLog
from app.models.enums import MessageType, Role
from app.models.message import StationMessage
from app.services import audit_service, notification_service


def test_audit_reason_clipped_to_column_width(db, make_user) -> None:
    admin = make_user(student_no="LIM0001", role=Role.ADMIN.value)
    long_note = "审" * 400

    audit_service.record(
        db,
        operator_id=admin.id,
        action_type="TEST_LONG_NOTE",
        target_type="api",
        reason=long_note,
    )
    db.commit()

    log = db.scalar(select(AuditLog))
    assert log is not None and log.reason is not None
    assert len(log.reason) == audit_service.REASON_MAX_LENGTH == 255
    assert log.reason.endswith("…")
    assert log.reason[:-1] == long_note[: audit_service.REASON_MAX_LENGTH - 1]


def test_audit_short_reason_unchanged(db, make_user) -> None:
    admin = make_user(student_no="LIM0002", role=Role.ADMIN.value)
    note = "核实签到记录，撤销违约"

    audit_service.record(
        db,
        operator_id=admin.id,
        action_type="TEST_SHORT_NOTE",
        target_type="api",
        reason=note,
    )
    db.commit()

    log = db.scalar(select(AuditLog))
    assert log is not None
    assert log.reason == note


def test_notification_fields_clipped_to_column_widths(db, make_user) -> None:
    student = make_user(student_no="LIM0003")

    notification_service.notify(
        db,
        user_id=student.id,
        message_type=MessageType.SYSTEM,
        title="标" * 150,
        content="内" * 800,
        related_type="关" * 80,
    )
    db.commit()

    message = db.scalar(select(StationMessage))
    assert message is not None
    assert len(message.title) == notification_service.TITLE_MAX_LENGTH == 100
    assert len(message.content) == notification_service.CONTENT_MAX_LENGTH == 500
    assert message.related_type is not None
    assert len(message.related_type) == notification_service.RELATED_TYPE_MAX_LENGTH == 50
    assert message.title.endswith("…")
    assert message.content.endswith("…")
    assert message.related_type.endswith("…")


def test_notification_normal_fields_unchanged(db, make_user) -> None:
    student = make_user(student_no="LIM0004")

    notification_service.notify(
        db,
        user_id=student.id,
        message_type=MessageType.VIOLATION,
        title="违约申诉已通过",
        content="该条违约已撤销，累计有效违约次数已重算为 2 次。",
        related_type="违约记录",
        related_id=9,
    )
    db.commit()

    message = db.scalar(select(StationMessage))
    assert message is not None
    assert message.title == "违约申诉已通过"
    assert message.content == "该条违约已撤销，累计有效违约次数已重算为 2 次。"
    assert message.related_type == "违约记录"
    assert message.related_id == 9
