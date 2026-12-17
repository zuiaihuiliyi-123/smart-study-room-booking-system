"""F05 个人学习数据中心：仅基于现有预约/座位/自习室数据的只读聚合。

口径（固定于 docs/F05-个人学习数据中心开发任务书.md §3，页面与测试共用）：

- 所有指标按预约使用日期 ``reserve_date`` 归组；区间两端自然日均含。
- 记录使用时长：仅「已完成 + 可确认主动签退（auto_completed=False）+ 签到签退齐全
  且签退晚于签到」的预约单，逐单取真实差值按秒汇总；不补齐计划时段、不纳入自动结束。
- 学习天数：已完成且签到/结束时间齐全、结束晚于签到的记录按使用日期去重，
  含带签到依据的自动结束。
- 完成次数：全部已完成预约单（含自动结束及时间字段不完整的记录）按 ID 计数。
- 履约率：已完成 ÷（已完成 + 已违约）；分母为 0 返回 None。
- 常用自习室：按已完成单的房间 ID 分组，次数降序、同次数按房间 ID 升序取前 3；
  关联缺失的归为「历史自习室」，不同 ID 的同名房间不合并。

数据来源可靠性（2026-12-17 核对）：
``auto_completed`` 列与系统自动结束逻辑在同一次提交 ``4e8da26``（迁移
``c3f1a2b4d5e6``）一起引入；此前 ``auto_end_reservation`` 只有骨架、不写已完成记录，
``attendance_service.check_out`` 是唯一把预约置为已完成的写入路径（``auto_completed``
取模型默认 False）。种子脚本的已完成记录均显式写入签到/签退时间且不标记自动结束。
因此库内不存在“旧代码自动结束但 auto_completed=False”的来源不明记录，
主口径统一使用 recorded。

本服务不写任何数据、不使用跨用户共享缓存，也不返回姓名、学号、联系方式等个人信息。
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import BusinessError
from app.models.enums import ReservationStatus
from app.models.reservation import Reservation
from app.models.room import Room
from app.models.seat import Seat
from app.schemas.learning_stats import (
    LearningStatsDaily,
    LearningStatsResponse,
    LearningStatsSummary,
    LearningStatsTopRoom,
)
from app.utils import time_utils

DEFAULT_RANGE_DAYS = 7
MAX_RANGE_DAYS = 31
HISTORY_ROOM_NAME = "历史自习室"
DURATION_BASIS = "recorded"
INVALID_RANGE_CODE = "LEARNING_STATS_INVALID_RANGE"


def _invalid(message: str) -> BusinessError:
    return BusinessError(message, code=INVALID_RANGE_CODE, status_code=422)


def resolve_date_range(
    start_date: date | None,
    end_date: date | None,
    *,
    today: date,
) -> tuple[date, date]:
    """校验并解析查询区间；省略两个日期时默认「今天及前 6 天」。"""
    if start_date is None and end_date is None:
        return today - timedelta(days=DEFAULT_RANGE_DAYS - 1), today
    if start_date is None or end_date is None:
        raise _invalid("请同时提供开始日期和结束日期")
    if start_date > end_date:
        raise _invalid("开始日期不能晚于结束日期")
    if end_date > today:
        raise _invalid("统计结束日期不能晚于今天")
    if (end_date - start_date).days + 1 > MAX_RANGE_DAYS:
        raise _invalid(f"统计范围不能超过 {MAX_RANGE_DAYS} 个自然日")
    return start_date, end_date


def _valid_interval(row: Any) -> bool:
    """签到、签退时间齐全且签退晚于签到（倒置/缺失均不算有效记录）。"""
    return (
        row.check_in_time is not None
        and row.check_out_time is not None
        and row.check_out_time > row.check_in_time
    )


def get_learning_stats(
    db: Session,
    user_id: int,
    start_date: date | None = None,
    end_date: date | None = None,
) -> LearningStatsResponse:
    """聚合当前用户在 [start_date, end_date] 内的学习数据（只读）。

    查询对象只由服务端鉴权得到的 ``user_id`` 决定，本函数不接收任何可切换用户的参数。
    """
    as_of = time_utils.now()
    today = as_of.date()
    start, end = resolve_date_range(start_date, end_date, today=today)

    rows = db.execute(
        select(
            Reservation.id,
            Reservation.reserve_date,
            Reservation.status,
            Reservation.check_in_time,
            Reservation.check_out_time,
            Reservation.auto_completed,
            Seat.room_id,
            Room.name,
        )
        .outerjoin(Seat, Reservation.seat_id == Seat.id)
        .outerjoin(Room, Seat.room_id == Room.id)
        .where(
            Reservation.user_id == user_id,
            Reservation.reserve_date >= start,
            Reservation.reserve_date <= end,
            Reservation.status.in_(
                (
                    ReservationStatus.COMPLETED.value,
                    ReservationStatus.VIOLATED.value,
                )
            ),
        )
    ).all()

    days = [start + timedelta(days=offset) for offset in range((end - start).days + 1)]
    buckets: dict[date, dict[str, int | bool]] = {
        day: {
            "duration_seconds": 0,
            "duration_sample_count": 0,
            "completed_count": 0,
            "auto_completed_count": 0,
            "violated_count": 0,
            "is_study_day": False,
        }
        for day in days
    }
    room_counts: dict[int | None, int] = {}
    room_names: dict[int | None, str] = {}

    for row in rows:
        bucket = buckets.get(row.reserve_date)
        if bucket is None:
            continue
        if row.status == ReservationStatus.VIOLATED.value:
            bucket["violated_count"] = int(bucket["violated_count"]) + 1
            continue
        if row.status != ReservationStatus.COMPLETED.value:
            continue

        bucket["completed_count"] = int(bucket["completed_count"]) + 1
        auto_completed = bool(row.auto_completed)
        if auto_completed:
            bucket["auto_completed_count"] = int(bucket["auto_completed_count"]) + 1

        if _valid_interval(row):
            bucket["is_study_day"] = True
            if not auto_completed:
                delta = row.check_out_time - row.check_in_time
                bucket["duration_seconds"] = int(bucket["duration_seconds"]) + int(
                    delta.total_seconds()
                )
                bucket["duration_sample_count"] = (
                    int(bucket["duration_sample_count"]) + 1
                )

        room_key: int | None = row.room_id
        room_counts[room_key] = room_counts.get(room_key, 0) + 1
        if row.name is not None:
            room_names[room_key] = row.name

    daily: list[LearningStatsDaily] = []
    total_duration_seconds = 0
    total_duration_samples = 0
    study_days = 0
    completed_count = 0
    auto_completed_count = 0
    violated_count = 0

    for day in days:
        bucket = buckets[day]
        sample_count = int(bucket["duration_sample_count"])
        day_duration = int(bucket["duration_seconds"]) if sample_count > 0 else None
        item = LearningStatsDaily(
            date=day,
            duration_seconds=day_duration,
            duration_sample_count=sample_count,
            completed_count=int(bucket["completed_count"]),
            auto_completed_count=int(bucket["auto_completed_count"]),
            violated_count=int(bucket["violated_count"]),
            is_study_day=bool(bucket["is_study_day"]),
        )
        daily.append(item)
        total_duration_seconds += int(bucket["duration_seconds"])
        total_duration_samples += sample_count
        completed_count += item.completed_count
        auto_completed_count += item.auto_completed_count
        violated_count += item.violated_count
        if item.is_study_day:
            study_days += 1

    denominator = completed_count + violated_count
    fulfillment_rate = (
        round(completed_count / denominator, 6) if denominator > 0 else None
    )

    ranked_rooms = sorted(
        room_counts.items(),
        key=lambda pair: (-pair[1], pair[0] is None, pair[0] or 0),
    )[:3]
    top_rooms = [
        LearningStatsTopRoom(
            room_id=room_id,
            room_name=room_names.get(room_id, HISTORY_ROOM_NAME),
            completed_count=count,
            share=round(count / completed_count, 6),
        )
        for room_id, count in ranked_rooms
    ]

    summary = LearningStatsSummary(
        duration_seconds=total_duration_seconds if total_duration_samples > 0 else None,
        duration_sample_count=total_duration_samples,
        study_days=study_days,
        completed_count=completed_count,
        auto_completed_count=auto_completed_count,
        violated_count=violated_count,
        fulfillment_rate=fulfillment_rate,
    )

    return LearningStatsResponse(
        start_date=start,
        end_date=end,
        as_of=as_of,
        duration_basis=DURATION_BASIS,
        summary=summary,
        daily=daily,
        top_rooms=top_rooms,
    )
