"""M1 座位资源：座位查询、新增与资源状态调整（FR-002/FR-003/FR-004）。"""

from datetime import date, datetime, time, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import policy
from app.core.exceptions import BusinessError
from app.models.enums import ReservationStatus, SeatStatus
from app.models.reservation import Reservation
from app.models.room import Area, Room
from app.models.seat import Seat
from app.schemas.seat import (
    SEAT_LAYOUT_COLS,
    SEAT_LAYOUT_ROWS,
    SeatCreate,
    SeatStatusBatchUpdate,
    SeatStatusUpdate,
    SeatUpdate,
)
from app.services import audit_service
from app.utils import time_utils

# 座位资源状态只含“可用/维修中/停用”，不含“已预约/使用中”（§10.0 MD-01）
_UNAVAILABLE_STATUSES = {SeatStatus.MAINTENANCE.value, SeatStatus.DISABLED.value}


def derive_seat_type(*, has_power: bool, near_window: bool) -> str:
    """按属性布尔值派生展示类型；靠窗与插座可以同时存在。"""
    if near_window and has_power:
        return "靠窗带电源"
    if near_window:
        return "靠窗"
    if has_power:
        return "带电源"
    return "普通"


def _normalize_position(
    pos_x: int | None, pos_y: int | None
) -> tuple[int | None, int | None]:
    if pos_x is None and pos_y is None:
        return None, None
    if pos_x is None or pos_y is None:
        raise BusinessError(
            "布局坐标必须同时提供列与行",
            code="SEAT_POSITION_INVALID",
            status_code=422,
        )
    if not (0 <= pos_x < SEAT_LAYOUT_COLS and 0 <= pos_y < SEAT_LAYOUT_ROWS):
        raise BusinessError(
            f"座位坐标超出画布范围（列 0～{SEAT_LAYOUT_COLS - 1}，行 0～{SEAT_LAYOUT_ROWS - 1}）",
            code="SEAT_POSITION_INVALID",
            status_code=422,
        )
    return pos_x, pos_y


def _ensure_position_free(
    db: Session,
    *,
    room_id: int,
    pos_x: int | None,
    pos_y: int | None,
    exclude_seat_id: int | None = None,
) -> None:
    if pos_x is None or pos_y is None:
        return
    stmt = select(Seat).where(
        Seat.room_id == room_id,
        Seat.pos_x == pos_x,
        Seat.pos_y == pos_y,
    )
    if exclude_seat_id is not None:
        stmt = stmt.where(Seat.id != exclude_seat_id)
    occupied = db.scalar(stmt.limit(1))
    if occupied is not None:
        raise BusinessError(
            f"该位置已存在座位「{occupied.seat_no}」，请选择空位",
            code="SEAT_POSITION_OCCUPIED",
            status_code=409,
            details={"seat_id": occupied.id, "seat_no": occupied.seat_no},
        )


def _normalize_layout_position(
    layout_x: float | None, layout_y: float | None
) -> tuple[float | None, float | None]:
    """自由拖动坐标：归一化到地图宽高 0～1，须成对提供或成对清空。"""
    if layout_x is None and layout_y is None:
        return None, None
    if layout_x is None or layout_y is None:
        raise BusinessError(
            "自由布局坐标必须同时提供 X 与 Y",
            code="SEAT_LAYOUT_POSITION_INVALID",
            status_code=422,
        )
    if not (0 <= layout_x <= 1 and 0 <= layout_y <= 1):
        raise BusinessError(
            "自由布局坐标必须在 0～1 之间",
            code="SEAT_LAYOUT_POSITION_INVALID",
            status_code=422,
        )
    return round(layout_x, 4), round(layout_y, 4)


def _seat_snapshot(seat: Seat) -> dict[str, object]:
    return {
        "seat_no": seat.seat_no,
        "area_id": seat.area_id,
        "seat_type": seat.seat_type,
        "has_power": seat.has_power,
        "near_window": seat.near_window,
        "pos_x": seat.pos_x,
        "pos_y": seat.pos_y,
        "layout_x": seat.layout_x,
        "layout_y": seat.layout_y,
    }


def list_seats(db: Session, room_id: int) -> list[Seat]:
    """M1 / FR-003：按自习室查询座位（含资源状态，按座位编号排序）。

    可预约与否不在本接口判定，由 availability 服务按 C1～C6 实时计算（§10.4.2）。
    """
    stmt = select(Seat).where(Seat.room_id == room_id).order_by(Seat.seat_no)
    return list(db.scalars(stmt))


def create_seat(
    db: Session, payload: SeatCreate, operator_id: int | None = None
) -> Seat:
    """M1 / FR-002：新增座位，默认资源状态“可用”。

    - 自习室须存在；若指定区域，区域须属于该自习室；
    - 座位编号在自习室内唯一（DR-003）；
    - 布局坐标可省略（兼容旧调用）；提供时须在 12×10 画布内且不被占用。
    """
    if db.get(Room, payload.room_id) is None:
        raise BusinessError("自习室不存在", code="ROOM_NOT_FOUND", status_code=404)

    if payload.area_id is not None:
        area = db.get(Area, payload.area_id)
        if area is None or area.room_id != payload.room_id:
            raise BusinessError(
                "区域不存在或不属于该自习室",
                code="AREA_NOT_IN_ROOM",
                status_code=404,
            )

    seat_no = payload.seat_no.strip()
    if not seat_no:
        raise BusinessError(
            "座位编号不能为空", code="SEAT_NO_REQUIRED", status_code=422
        )

    duplicated = db.scalar(
        select(Seat).where(
            Seat.room_id == payload.room_id, Seat.seat_no == seat_no
        )
    )
    if duplicated is not None:
        raise BusinessError(
            "该自习室内座位编号已存在", code="SEAT_NO_DUPLICATED", status_code=409
        )

    pos_x, pos_y = _normalize_position(payload.pos_x, payload.pos_y)
    _ensure_position_free(db, room_id=payload.room_id, pos_x=pos_x, pos_y=pos_y)
    layout_x, layout_y = _normalize_layout_position(
        payload.layout_x, payload.layout_y
    )

    # 靠窗 / 插座可同时存在：有任一为真时按布尔值派生 seat_type；
    # 两者均为假时保留 payload.seat_type（兼容旧调用传入的自定义类型）。
    seat_type = (
        derive_seat_type(
            has_power=payload.has_power, near_window=payload.near_window
        )
        if (payload.has_power or payload.near_window)
        else payload.seat_type
    )

    seat = Seat(
        room_id=payload.room_id,
        area_id=payload.area_id,
        seat_no=seat_no,
        seat_type=seat_type,
        has_power=payload.has_power,
        near_window=payload.near_window,
        status=SeatStatus.AVAILABLE.value,
        pos_x=pos_x,
        pos_y=pos_y,
        layout_x=layout_x,
        layout_y=layout_y,
    )
    db.add(seat)
    db.flush()
    audit_service.record(
        db,
        operator_id=operator_id,
        action_type="SEAT_CREATE",
        target_type="SEAT",
        target_id=seat.id,
        reason=f"新增座位 {seat.seat_no}",
        before_value=None,
        after_value=str(_seat_snapshot(seat)),
    )
    db.commit()
    db.refresh(seat)
    return seat


def update_seat(
    db: Session, seat_id: int, payload: SeatUpdate, operator_id: int | None = None
) -> Seat:
    """座位布局编辑：修改编号 / 分区 / 属性 / 坐标（NFR-009 审计）。"""
    seat = db.get(Seat, seat_id)
    if seat is None:
        raise BusinessError("座位不存在", code="SEAT_NOT_FOUND", status_code=404)

    fields = payload.model_fields_set
    before = _seat_snapshot(seat)
    position_changed = False
    other_changed = False

    if "seat_no" in fields:
        new_seat_no = (payload.seat_no or "").strip()
        if not new_seat_no:
            raise BusinessError(
                "座位编号不能为空", code="SEAT_NO_REQUIRED", status_code=422
            )
        if new_seat_no != seat.seat_no:
            duplicated = db.scalar(
                select(Seat).where(
                    Seat.room_id == seat.room_id,
                    Seat.seat_no == new_seat_no,
                    Seat.id != seat.id,
                )
            )
            if duplicated is not None:
                raise BusinessError(
                    "该自习室内座位编号已存在",
                    code="SEAT_NO_DUPLICATED",
                    status_code=409,
                )
            seat.seat_no = new_seat_no
            other_changed = True

    if "area_id" in fields and payload.area_id != seat.area_id:
        if payload.area_id is not None:
            area = db.get(Area, payload.area_id)
            if area is None or area.room_id != seat.room_id:
                raise BusinessError(
                    "区域不存在或不属于该自习室",
                    code="AREA_NOT_IN_ROOM",
                    status_code=404,
                )
        seat.area_id = payload.area_id
        other_changed = True

    if "pos_x" in fields or "pos_y" in fields:
        raw_x = payload.pos_x if "pos_x" in fields else seat.pos_x
        raw_y = payload.pos_y if "pos_y" in fields else seat.pos_y
        pos_x, pos_y = _normalize_position(raw_x, raw_y)
        if (pos_x, pos_y) != (seat.pos_x, seat.pos_y):
            _ensure_position_free(
                db,
                room_id=seat.room_id,
                pos_x=pos_x,
                pos_y=pos_y,
                exclude_seat_id=seat.id,
            )
            seat.pos_x = pos_x
            seat.pos_y = pos_y
            position_changed = True

    if "layout_x" in fields or "layout_y" in fields:
        raw_layout_x = payload.layout_x if "layout_x" in fields else seat.layout_x
        raw_layout_y = payload.layout_y if "layout_y" in fields else seat.layout_y
        layout_x, layout_y = _normalize_layout_position(
            raw_layout_x, raw_layout_y
        )
        if (layout_x, layout_y) != (seat.layout_x, seat.layout_y):
            seat.layout_x = layout_x
            seat.layout_y = layout_y
            other_changed = True

    attr_changed = False
    new_power = (
        payload.has_power if "has_power" in fields and payload.has_power is not None
        else seat.has_power
    )
    new_near = (
        payload.near_window
        if "near_window" in fields and payload.near_window is not None
        else seat.near_window
    )
    if (new_power, new_near) != (seat.has_power, seat.near_window):
        seat.has_power = new_power
        seat.near_window = new_near
        seat.seat_type = derive_seat_type(
            has_power=new_power, near_window=new_near
        )
        attr_changed = True
        other_changed = True

    if (
        "seat_type" in fields
        and payload.seat_type is not None
        and not attr_changed
        and payload.seat_type != seat.seat_type
    ):
        seat.seat_type = payload.seat_type
        other_changed = True

    if not position_changed and not other_changed:
        return seat

    action_type = (
        "SEAT_MOVE" if position_changed and not other_changed else "SEAT_UPDATE"
    )
    reason = (payload.reason or "").strip() or (
        "移动座位" if action_type == "SEAT_MOVE" else "修改座位信息"
    )
    audit_service.record(
        db,
        operator_id=operator_id,
        action_type=action_type,
        target_type="SEAT",
        target_id=seat.id,
        reason=reason,
        before_value=str(before),
        after_value=str(_seat_snapshot(seat)),
    )
    db.commit()
    db.refresh(seat)
    return seat


def delete_seat(
    db: Session, seat_id: int, operator_id: int | None = None
) -> None:
    """删除座位：仅当没有任何预约引用时允许；有引用时引导改用「停用」。"""
    seat = db.get(Seat, seat_id)
    if seat is None:
        raise BusinessError("座位不存在", code="SEAT_NOT_FOUND", status_code=404)

    reservation_count = (
        db.scalar(
            select(func.count())
            .select_from(Reservation)
            .where(Reservation.seat_id == seat_id)
        )
        or 0
    )
    if reservation_count > 0:
        raise BusinessError(
            f"该座位存在 {reservation_count} 条预约记录，不能删除；请改为「停用」",
            code="SEAT_HAS_RESERVATIONS",
            status_code=409,
            details={"reservation_count": reservation_count},
        )

    snapshot = _seat_snapshot(seat)
    seat_no = seat.seat_no
    db.delete(seat)
    audit_service.record(
        db,
        operator_id=operator_id,
        action_type="SEAT_DELETE",
        target_type="SEAT",
        target_id=seat_id,
        reason=f"删除座位 {seat_no}",
        before_value=str(snapshot),
        after_value=None,
    )
    db.commit()


def _conflicting_future_reservations(db: Session, seat_id: int) -> list[Reservation]:
    """检索该座位“尚未结束”的有效预约（待使用）。

    有效预约 = 待使用 / 使用中（TM-18）；此处按 ST-006/ST-033 关注待使用。
    “尚未结束”= 预约日期在今天之后，或就在今天但结束时间晚于当前时刻。
    """
    now = time_utils.now()
    stmt = (
        select(Reservation)
        .where(
            Reservation.seat_id == seat_id,
            Reservation.status == ReservationStatus.PENDING.value,
        )
        .where(
            (Reservation.reserve_date > now.date())
            | (
                (Reservation.reserve_date == now.date())
                & (Reservation.end_time > now.time())
            )
        )
        .order_by(Reservation.reserve_date, Reservation.start_time)
    )
    return list(db.scalars(stmt))


def update_seat_status(
    db: Session,
    seat_id: int,
    payload: SeatStatusUpdate,
    operator_id: int,
) -> Seat:
    """M1 / FR-004：调整座位资源状态（单座位接口）。

    有冲突时**拒绝变更并提示冲突清单**，引导管理员走「批量状态调整 +
    冲突预览」流程（``update_status_batch``，已按 BR-019 实现「变更状态 +
    返回清单」）。本接口因此作为**安全阀**：单座位快速操作遇冲突即拦下，
    避免管理员跳过冲突预览直接停用座位而漏看受影响预约。

    说明：BR-019 / ST-006 的「资源状态照常变更」口径由批量接口承接
    （``PATCH /seats/status``），前端座位管理页也只调用批量接口；本单座位
    接口未被前端使用，其「409 拒绝」是有意的引导设计而非 BR-019 原文实现。
    每次成功变更写入审计日志（NFR-009，含变更前后值）。
    """
    seat = db.get(Seat, seat_id)
    if seat is None:
        raise BusinessError("座位不存在", code="SEAT_NOT_FOUND", status_code=404)

    new_status = (
        payload.status.value if isinstance(payload.status, SeatStatus) else payload.status
    )
    old_status = seat.status
    if new_status == old_status:
        return seat

    if new_status in _UNAVAILABLE_STATUSES:
        conflicts = _conflicting_future_reservations(db, seat_id)
        if conflicts:
            preview = "、".join(str(item.id) for item in conflicts[:10])
            more = "" if len(conflicts) <= 10 else " 等"
            raise BusinessError(
                f"该座位存在 {len(conflicts)} 条尚未结束的有效预约（{preview}{more}），"
                "请先处理冲突预约；系统不会自动取消（BR-019）",
                code="SEAT_STATUS_CONFLICT",
                status_code=409,
            )

    seat.status = new_status
    audit_service.record(
        db,
        operator_id=operator_id,
        action_type="SEAT_STATUS_UPDATE",
        target_type="SEAT",
        target_id=seat_id,
        reason=payload.reason,
        before_value=old_status,
        after_value=new_status,
    )
    db.commit()
    db.refresh(seat)
    return seat


def _overlapping_reservations(
    db: Session,
    seat_ids: set[int],
    start_at: datetime,
    end_at: datetime,
) -> list[Reservation]:
    if not seat_ids:
        return []
    records = list(
        db.scalars(
            select(Reservation)
            .where(
                Reservation.seat_id.in_(seat_ids),
                Reservation.status.in_(
                    (ReservationStatus.PENDING.value, ReservationStatus.IN_USE.value)
                ),
                Reservation.reserve_date >= start_at.date(),
                Reservation.reserve_date <= end_at.date(),
            )
            .order_by(Reservation.reserve_date, Reservation.start_time)
        ).all()
    )
    return [
        record
        for record in records
        if datetime.combine(record.reserve_date, record.start_time) < end_at
        and start_at < datetime.combine(record.reserve_date, record.end_time)
    ]


def list_occupancy(
    db: Session,
    room_id: int,
    reserve_date: date,
    start_time: time,
    end_time: time,
) -> list[dict]:
    """FR-003 / FR-031：座位资源状态 + 该时段占用（两个维度分开返回）。"""
    if end_time <= start_time:
        raise BusinessError(
            "查询时段不合法：结束时间必须晚于开始时间",
            code="INVALID_ARGUMENT",
            status_code=422,
        )
    seats = list(
        db.scalars(
            select(Seat)
            .where(Seat.room_id == room_id)
            .order_by(Seat.seat_no)
        ).all()
    )
    conflicts = _overlapping_reservations(
        db,
        {seat.id for seat in seats},
        datetime.combine(reserve_date, start_time),
        datetime.combine(reserve_date, end_time),
    )
    hit_by_seat = {record.seat_id: record for record in conflicts}
    return [
        {
            "seat": seat,
            "occupied": seat.id in hit_by_seat,
            "reservation": hit_by_seat.get(seat.id),
        }
        for seat in seats
    ]


def list_conflicts(
    db: Session,
    seat_ids: list[int],
    start_at: datetime,
    end_at: datetime,
) -> list[Reservation]:
    """BR-019：列出与「座位 + 调整窗口」冲突的有效预约，不自动取消。"""
    if not seat_ids:
        raise BusinessError(
            "请至少选择一个座位", code="INVALID_ARGUMENT", status_code=422
        )
    if start_at >= end_at:
        raise BusinessError(
            "调整窗口不合法：结束时间必须晚于开始时间",
            code="INVALID_ARGUMENT",
            status_code=422,
        )
    existing = set(
        db.scalars(select(Seat.id).where(Seat.id.in_(seat_ids))).all()
    )
    if len(existing) != len(set(seat_ids)):
        raise BusinessError(
            "部分座位不存在，请刷新后重试", code="SEAT_NOT_FOUND", status_code=404
        )
    return _overlapping_reservations(db, set(seat_ids), start_at, end_at)


def update_status_batch(
    db: Session,
    payload: SeatStatusBatchUpdate,
    operator_id: int,
) -> tuple[list[Seat], list[Reservation]]:
    """FR-004 + BR-022：批量调整资源状态。

    按 BR-019 口径不自动取消任何预约，只把冲突清单返回给调用方持续提示。
    """
    reason = payload.reason.strip()
    if not reason:
        raise BusinessError(
            "请填写调整原因", code="REASON_REQUIRED", status_code=422
        )

    unique_ids = sorted(set(payload.seat_ids))
    seats = list(
        db.scalars(select(Seat).where(Seat.id.in_(unique_ids))).all()
    )
    if len(seats) != len(unique_ids):
        raise BusinessError(
            "部分座位不存在，请刷新后重试", code="SEAT_NOT_FOUND", status_code=404
        )

    new_status = (
        payload.status.value
        if isinstance(payload.status, SeatStatus)
        else payload.status
    )
    for seat in seats:
        seat.status = new_status

    conflicts: list[Reservation] = []
    if new_status != SeatStatus.AVAILABLE.value:
        now = time_utils.now()
        conflicts = _overlapping_reservations(
            db,
            {seat.id for seat in seats},
            now,
            now + timedelta(days=policy.get(db, "advance_booking_days")),
        )

    audit_service.record(
        db,
        operator_id=operator_id,
        action_type="SEAT_STATUS_BATCH",
        target_type="SEAT",
        target_id=None,
        reason=reason,
        before_value=str({"seat_ids": unique_ids}),
        after_value=str(
            {
                "status": new_status,
                "conflict_reservation_ids": [item.id for item in conflicts],
            }
        ),
    )
    db.commit()
    for seat in seats:
        db.refresh(seat)
    return seats, conflicts
