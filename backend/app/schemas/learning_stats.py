"""F05 个人学习数据中心响应结构（只读聚合，不落库）。"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field


class LearningStatsDaily(BaseModel):
    """按预约使用日期（reserve_date）归组的一天统计。"""

    date: date
    #: 当天主动签退记录时长合计（秒）；无样本时为 None（不是 0）
    duration_seconds: int | None = None
    duration_sample_count: int = 0
    completed_count: int = 0
    auto_completed_count: int = 0
    violated_count: int = 0
    is_study_day: bool = False


class LearningStatsSummary(BaseModel):
    """区间汇总；各字段与 daily 逐日求和保持一致。"""

    duration_seconds: int | None = None
    duration_sample_count: int = 0
    study_days: int = 0
    completed_count: int = 0
    auto_completed_count: int = 0
    violated_count: int = 0
    #: 已完成 ÷（已完成 + 已违约），0～1 的数值；分母为 0 时为 null
    fulfillment_rate: float | None = None


class LearningStatsTopRoom(BaseModel):
    """常用自习室（按本人已完成预约次数取前 3）。"""

    room_id: int | None = None
    room_name: str
    completed_count: int
    #: 占本人区间内全部已完成预约的比例（0～1）
    share: float


class LearningStatsResponse(BaseModel):
    start_date: date
    end_date: date
    as_of: datetime
    #: recorded：只统计可确认主动签退的记录；首版恒为 recorded
    duration_basis: Literal["recorded", "scheduled"] = Field(
        default="recorded",
        description="时长口径：recorded（主动签到至主动签退）/ scheduled（计划时段）",
    )
    summary: LearningStatsSummary
    daily: list[LearningStatsDaily]
    top_rooms: list[LearningStatsTopRoom]
