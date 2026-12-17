"""管理端座位布局编辑：坐标 / 属性（靠窗+插座可共存）/ 编号 / 删除与审计。"""

from datetime import date, time

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.core.exceptions import BusinessError
from app.core.security import create_access_token
from app.models.audit_log import AuditLog
from app.models.enums import ReservationStatus, Role
from app.models.seat import Seat
from app.schemas.seat import SeatCreate, SeatUpdate
from app.services import seat_service

NOW_DATE = date(2099, 1, 1)


def _error_of(func, *args, **kwargs) -> BusinessError:
    with pytest.raises(BusinessError) as exc:
        func(*args, **kwargs)
    return exc.value


def _headers(user) -> dict[str, str]:
    token = create_access_token(str(user.id), user.role, user.token_version or 0)
    return {"Authorization": f"Bearer {token}"}


def test_create_seat_with_position_and_combined_attributes_audits(
    db, make_room, make_user
) -> None:
    room = make_room()
    admin = make_user(student_no="LA001", role=Role.ADMIN.value)

    seat = seat_service.create_seat(
        db,
        SeatCreate(
            room_id=room.id,
            seat_no="A-01",
            near_window=True,
            has_power=True,
            pos_x=2,
            pos_y=3,
        ),
        admin.id,
    )

    # 靠窗 + 插座可同时存在
    assert seat.near_window is True
    assert seat.has_power is True
    assert seat.seat_type == "靠窗带电源"
    assert (seat.pos_x, seat.pos_y) == (2, 3)
    assert seat.status == "可用"

    log = db.scalar(select(AuditLog).where(AuditLog.action_type == "SEAT_CREATE"))
    assert log is not None
    assert log.operator_id == admin.id
    assert log.target_type == "SEAT"
    assert log.target_id == seat.id
    assert "A-01" in (log.reason or "")


def test_create_seat_validates_position_and_uniqueness(db, make_room) -> None:
    room = make_room()
    seat_service.create_seat(
        db, SeatCreate(room_id=room.id, seat_no="A-01", pos_x=0, pos_y=0)
    )

    # 坐标被占用
    error = _error_of(
        seat_service.create_seat,
        db,
        SeatCreate(room_id=room.id, seat_no="A-02", pos_x=0, pos_y=0),
    )
    assert error.code == "SEAT_POSITION_OCCUPIED"
    assert error.status_code == 409

    # 只提供一半坐标
    error = _error_of(
        seat_service.create_seat,
        db,
        SeatCreate(room_id=room.id, seat_no="A-03", pos_x=1),
    )
    assert error.code == "SEAT_POSITION_INVALID"
    assert error.status_code == 422

    # 编号重复仍拒绝
    error = _error_of(
        seat_service.create_seat,
        db,
        SeatCreate(room_id=room.id, seat_no="A-01", pos_x=1, pos_y=0),
    )
    assert error.code == "SEAT_NO_DUPLICATED"

    # schema 拦截越界坐标
    with pytest.raises(ValidationError):
        SeatCreate(room_id=room.id, seat_no="A-99", pos_x=12, pos_y=0)
    with pytest.raises(ValidationError):
        SeatCreate(room_id=room.id, seat_no="A-99", pos_x=0, pos_y=10)


def test_update_seat_move_attributes_and_rename(db, make_room, make_seat, make_user) -> None:
    room = make_room()
    admin = make_user(student_no="LA002", role=Role.ADMIN.value)
    seat = make_seat(room.id, seat_no="A-01", pos_x=0, pos_y=0)

    # 移动座位
    moved = seat_service.update_seat(
        db, seat.id, SeatUpdate(pos_x=4, pos_y=5, reason="调整到靠墙位置"), admin.id
    )
    assert (moved.pos_x, moved.pos_y) == (4, 5)
    move_log = db.scalar(select(AuditLog).where(AuditLog.action_type == "SEAT_MOVE"))
    assert move_log is not None and move_log.operator_id == admin.id
    assert move_log.reason == "调整到靠墙位置"
    assert "pos_x" in (move_log.before_value or "")

    # 先设靠窗，再叠加插座：两者可以同时存在
    seat_service.update_seat(
        db, seat.id, SeatUpdate(near_window=True), admin.id
    )
    combined = seat_service.update_seat(
        db, seat.id, SeatUpdate(has_power=True, reason="加装插座"), admin.id
    )
    assert combined.near_window is True
    assert combined.has_power is True
    assert combined.seat_type == "靠窗带电源"

    # 取消靠窗保留插座
    power_only = seat_service.update_seat(
        db, seat.id, SeatUpdate(near_window=False), admin.id
    )
    assert power_only.has_power is True
    assert power_only.near_window is False
    assert power_only.seat_type == "带电源"

    # 设为普通（清空两者）
    plain = seat_service.update_seat(
        db, seat.id, SeatUpdate(has_power=False, near_window=False), admin.id
    )
    assert plain.seat_type == "普通"

    # 修改编号
    renamed = seat_service.update_seat(
        db, seat.id, SeatUpdate(seat_no="B-99", reason="重新编号"), admin.id
    )
    assert renamed.seat_no == "B-99"


def test_update_seat_rejects_occupied_position_and_duplicate_number(
    db, make_room, make_seat
) -> None:
    room = make_room()
    first = make_seat(room.id, seat_no="A-01", pos_x=0, pos_y=0)
    second = make_seat(room.id, seat_no="A-02", pos_x=1, pos_y=0)

    error = _error_of(
        seat_service.update_seat,
        db,
        second.id,
        SeatUpdate(pos_x=0, pos_y=0),
    )
    assert error.code == "SEAT_POSITION_OCCUPIED"
    assert error.details["seat_no"] == "A-01"

    error = _error_of(
        seat_service.update_seat,
        db,
        second.id,
        SeatUpdate(seat_no="A-01"),
    )
    assert error.code == "SEAT_NO_DUPLICATED"

    # 移到自己的原位置不算冲突、无变更
    same = seat_service.update_seat(
        db, first.id, SeatUpdate(pos_x=0, pos_y=0)
    )
    assert same.id == first.id


def test_seat_free_layout_coordinates(db, make_room, make_seat, make_user) -> None:
    """自由拖动位置：归一化坐标成对保存、可清空；校验非法输入。"""
    room = make_room()
    admin = make_user(student_no="LA005", role=Role.ADMIN.value)
    seat = make_seat(room.id, seat_no="A-01", pos_x=0, pos_y=0)

    updated = seat_service.update_seat(
        db, seat.id, SeatUpdate(layout_x=0.25, layout_y=0.625, reason="拖动座位"), admin.id
    )
    assert updated.layout_x == 0.25
    assert updated.layout_y == 0.625
    # pos_x / pos_y 的排序坐标保持不变
    assert (updated.pos_x, updated.pos_y) == (0, 0)

    log = db.scalar(select(AuditLog).where(AuditLog.action_type == "SEAT_UPDATE"))
    assert log is not None and log.reason == "拖动座位"

    # schema 拦截越界坐标
    with pytest.raises(ValidationError):
        SeatUpdate(layout_x=1.2, layout_y=0.5)

    # 成对清空 → 回到自动排布
    cleared = seat_service.update_seat(
        db,
        seat.id,
        SeatUpdate(layout_x=None, layout_y=None, reason="重置座位位置"),
        admin.id,
    )
    assert cleared.layout_x is None
    assert cleared.layout_y is None

    # 无坐标时只给一半 → 拒绝
    error = _error_of(
        seat_service.update_seat, db, seat.id, SeatUpdate(layout_x=0.5)
    )
    assert error.code == "SEAT_LAYOUT_POSITION_INVALID"
    assert error.status_code == 422


def test_update_seat_area_must_belong_to_room(db, make_room, make_area, make_seat) -> None:
    room_a = make_room()
    room_b = make_room()
    area_b = make_area(room_b.id, name="B 区")
    seat = make_seat(room_a.id, seat_no="A-01")

    error = _error_of(
        seat_service.update_seat, db, seat.id, SeatUpdate(area_id=area_b.id)
    )
    assert error.code == "AREA_NOT_IN_ROOM"


def test_delete_seat_only_when_no_reservations(
    db, make_room, make_seat, make_user, make_reservation
) -> None:
    room = make_room()
    admin = make_user(student_no="LA003", role=Role.ADMIN.value)
    student = make_user(student_no="LS003")
    empty_seat = make_seat(room.id, seat_no="A-01")
    used_seat = make_seat(room.id, seat_no="A-02")
    make_reservation(
        student.id,
        used_seat.id,
        reserve_date=NOW_DATE,
        start_time=time(9, 0),
        end_time=time(10, 0),
        status=ReservationStatus.COMPLETED.value,
    )

    # 有预约引用（含历史终态）→ 拒绝删除，引导停用
    error = _error_of(seat_service.delete_seat, db, used_seat.id, admin.id)
    assert error.code == "SEAT_HAS_RESERVATIONS"
    assert error.status_code == 409
    assert error.details["reservation_count"] == 1

    # 无预约引用 → 删除成功并写审计
    seat_service.delete_seat(db, empty_seat.id, admin.id)
    assert db.get(Seat, empty_seat.id) is None
    log = db.scalar(select(AuditLog).where(AuditLog.action_type == "SEAT_DELETE"))
    assert log is not None
    assert log.target_id == empty_seat.id
    assert log.operator_id == admin.id


def test_seat_layout_http_endpoints_and_permissions(
    api_client, db, make_room, make_area, make_seat, make_user
) -> None:
    room = make_room()
    area = make_area(room.id, name="A 区")
    seat = make_seat(room.id, seat_no="A-01", pos_x=0, pos_y=0)
    admin = make_user(student_no="LA004", role=Role.ADMIN.value)
    student = make_user(student_no="LS004")
    admin_headers = _headers(admin)
    student_headers = _headers(student)

    # 学生无权新增 / 修改 / 删除
    forbidden_create = api_client.post(
        "/api/v1/seats",
        headers=student_headers,
        json={"room_id": room.id, "seat_no": "X-01"},
    )
    assert forbidden_create.status_code == 403
    forbidden_update = api_client.patch(
        f"/api/v1/seats/{seat.id}", headers=student_headers, json={"pos_x": 1}
    )
    assert forbidden_update.status_code == 403
    forbidden_delete = api_client.delete(
        f"/api/v1/seats/{seat.id}", headers=student_headers
    )
    assert forbidden_delete.status_code == 403

    # 管理员新增（默认属性普通）
    created = api_client.post(
        "/api/v1/seats",
        headers=admin_headers,
        json={
            "room_id": room.id,
            "area_id": area.id,
            "seat_no": "A-02",
            "near_window": True,
            "has_power": True,
            "pos_x": 1,
            "pos_y": 0,
        },
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["pos_x"] == 1 and body["pos_y"] == 0
    assert body["near_window"] is True and body["has_power"] is True
    assert body["seat_type"] == "靠窗带电源"
    new_id = body["id"]

    # 管理员移动与改属性
    moved = api_client.patch(
        f"/api/v1/seats/{new_id}",
        headers=admin_headers,
        json={"pos_x": 2, "pos_y": 1, "reason": "布局调整"},
    )
    assert moved.status_code == 200, moved.text
    assert (moved.json()["pos_x"], moved.json()["pos_y"]) == (2, 1)

    attr = api_client.patch(
        f"/api/v1/seats/{new_id}",
        headers=admin_headers,
        json={"near_window": False},
    )
    assert attr.status_code == 200, attr.text
    assert attr.json()["has_power"] is True
    assert attr.json()["seat_type"] == "带电源"

    # 座位列表返回坐标
    listed = api_client.get(f"/api/v1/rooms/{room.id}/seats", headers=admin_headers)
    assert listed.status_code == 200
    row = next(item for item in listed.json() if item["id"] == new_id)
    assert row["pos_x"] == 2 and row["pos_y"] == 1

    # 管理员删除无预约的座位
    deleted = api_client.delete(f"/api/v1/seats/{new_id}", headers=admin_headers)
    assert deleted.status_code == 204, deleted.text
