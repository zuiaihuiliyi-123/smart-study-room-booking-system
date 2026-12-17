"""X1 规则参数中心（配置驱动）。

- ``POLICY_REGISTRY`` 是规则参数的唯一可信来源：每个可在系统设置页在线调整的
  业务参数登记为一条 ``PolicySpec``（新增参数 = registry 加 1 条 + Settings 默认值 1 行）；
- 默认值在**调用时**从 Settings 读取（``getattr(settings, default_attr)``），
  因此既有 ``monkeypatch.setattr(settings, ...)`` 的测试与 .env 默认值继续生效；
- 数据库 ``system_configs`` 只保存「覆盖值」：无行即回落默认值；库内值类型错/越界时
  记 warning 并回落默认值，**绝不抛错**；
- 进程内按数据库引擎缓存覆盖值 ``system_config_cache_seconds``（默认 10 秒）：
  本进程写入后立即失效；API 与 scheduler 两个进程最多 10 秒收敛（不引入 Redis）。
- 部署级配置（预约粒度、看板块、连接池、调度、安全、注册开关等）**不登记**，
  仍由环境变量 + 重启控制。
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Any
from weakref import WeakKeyDictionary

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.system_config import SystemConfig

logger = logging.getLogger(__name__)

CATEGORY_BOOKING = "预约规则"
CATEGORY_ATTENDANCE = "签到与违约"
CATEGORY_COMPLAINT = "投诉处理"
CATEGORY_WAITLIST = "候补与申诉"


@dataclass(frozen=True)
class PolicySpec:
    """一条可在线配置的规则参数定义。"""

    key: str
    category: str
    label: str
    description: str
    default_attr: str
    min_value: int
    max_value: int
    unit: str = ""
    value_type: str = "int"
    editable: bool = True


#: 有序注册表：key 即 system_configs.config_key 与 policy.get 的键。
POLICY_REGISTRY: dict[str, PolicySpec] = {
    # ---- 预约规则 ----
    "advance_booking_days": PolicySpec(
        "advance_booking_days", CATEGORY_BOOKING, "可提前预约天数",
        "只能预约今天起未来 N 天内的时段（BR-002）",
        "advance_booking_days", 1, 30, "天",
    ),
    "max_reservation_hours": PolicySpec(
        "max_reservation_hours", CATEGORY_BOOKING, "单次预约最长时长",
        "单次预约的连续时长上限（BR-003）",
        "max_reservation_hours", 1, 12, "小时",
    ),
    "daily_reservation_limit": PolicySpec(
        "daily_reservation_limit", CATEGORY_BOOKING, "每日预约次数上限",
        "同一学生每日有效预约的数量上限（BR-004）",
        "daily_reservation_limit", 1, 10, "条/日",
    ),
    "cancel_before_minutes": PolicySpec(
        "cancel_before_minutes", CATEGORY_BOOKING, "可无损取消的提前时间",
        "须在预约开始前至少 N 分钟取消，否则拒绝取消（BR-011 / ST-029）",
        "cancel_before_minutes", 0, 240, "分钟",
    ),
    # ---- 签到与违约 ----
    "checkin_early_minutes": PolicySpec(
        "checkin_early_minutes", CATEGORY_ATTENDANCE, "允许提前签到时间",
        "预约开始前 N 分钟起可以签到（BR-007）",
        "checkin_early_minutes", 0, 120, "分钟",
    ),
    "checkin_late_minutes": PolicySpec(
        "checkin_late_minutes", CATEGORY_ATTENDANCE, "签到迟到宽限时间",
        "预约开始后 N 分钟内未签到判定为违约（BR-007 / BR-008）",
        "checkin_late_minutes", 0, 120, "分钟",
    ),
    "violation_threshold": PolicySpec(
        "violation_threshold", CATEGORY_ATTENDANCE, "违约受限期阈值",
        "累计有效违约达到 N 次时账户自动受限（BR-009）",
        "violation_threshold", 1, 10, "次",
    ),
    "restriction_days": PolicySpec(
        "restriction_days", CATEGORY_ATTENDANCE, "自动限制持续天数",
        "自动受限自生效起持续 N 天后到期解除（BR-010）",
        "restriction_days", 1, 90, "天",
    ),
    # ---- 投诉处理 ----
    "complaint_close_days": PolicySpec(
        "complaint_close_days", CATEGORY_COMPLAINT, "已处理投诉自动关闭天数",
        "已处理超过 N 天仍未关闭的投诉由定时任务自动关闭（ST-063 / BR-014）",
        "complaint_close_days", 1, 30, "天",
    ),
    # ---- 候补与申诉（v0.2.0 新增规则，默认值见 Settings） ----
    "waitlist_offer_minutes": PolicySpec(
        "waitlist_offer_minutes", CATEGORY_WAITLIST, "候补递补确认时长",
        "候补递补资格生效后须在 N 分钟内确认，超时自动顺延下一位",
        "waitlist_offer_minutes", 1, 60, "分钟",
    ),
    "waitlist_max_active": PolicySpec(
        "waitlist_max_active", CATEGORY_WAITLIST, "每人活跃候补上限",
        "同一学生同时处于排队中/已递补的候补记录数量上限",
        "waitlist_max_active", 1, 10, "条",
    ),
    "appeal_window_days": PolicySpec(
        "appeal_window_days", CATEGORY_WAITLIST, "违约申诉时限",
        "自违约记录产生起 N 天内可提交申诉（FR-024）",
        "appeal_window_days", 1, 30, "天",
    ),
}


@dataclass
class _CacheEntry:
    values: dict[str, int]
    loaded_at: float


_cache: WeakKeyDictionary[Any, _CacheEntry] = WeakKeyDictionary()
_cache_lock = threading.Lock()


def get_spec(key: str) -> PolicySpec:
    return POLICY_REGISTRY[key]


def default_value(spec_or_key: PolicySpec | str) -> int:
    """调用时读取 Settings 默认值（兼容 monkeypatch.setattr(settings, ...)）。"""
    spec = POLICY_REGISTRY[spec_or_key] if isinstance(spec_or_key, str) else spec_or_key
    return int(getattr(settings, spec.default_attr))


def validate_value(spec: PolicySpec, raw: Any) -> int:
    """把原始值解析为整数并校验范围；不合法抛 ValueError（中文可读消息）。"""
    if isinstance(raw, bool) or raw is None:
        raise ValueError(f"{spec.label}必须是整数")
    if isinstance(raw, int):
        value = raw
    elif isinstance(raw, str):
        text = raw.strip()
        try:
            value = int(text)
        except ValueError:
            raise ValueError(f"{spec.label}必须是整数") from None
    else:
        raise ValueError(f"{spec.label}必须是整数")
    if not (spec.min_value <= value <= spec.max_value):
        unit = f" {spec.unit}" if spec.unit else ""
        raise ValueError(
            f"{spec.label}必须在 {spec.min_value}～{spec.max_value}{unit} 之间"
        )
    return value


def _load_overrides(db: Session) -> dict[str, int]:
    rows = db.execute(select(SystemConfig.config_key, SystemConfig.value)).all()
    values: dict[str, int] = {}
    for key, raw in rows:
        spec = POLICY_REGISTRY.get(key)
        if spec is None:
            # 已下线/未登记的键：忽略，避免库内脏数据影响运行
            continue
        try:
            values[key] = validate_value(spec, raw)
        except ValueError:
            logger.warning("系统参数 %s 库内值非法（%r），本次回落默认值", key, raw)
    return values


def _overrides(db: Session) -> dict[str, int]:
    """读取覆盖值（带按引擎身份的进程内 TTL 缓存）。"""
    bind = db.get_bind()
    now = time.monotonic()
    ttl = settings.system_config_cache_seconds
    with _cache_lock:
        entry = _cache.get(bind)
        if entry is not None and now - entry.loaded_at < ttl:
            return entry.values
    try:
        values = _load_overrides(db)
    except Exception:
        logger.warning("读取系统规则参数失败，本次使用默认值", exc_info=True)
        return {}
    try:
        with _cache_lock:
            _cache[bind] = _CacheEntry(values=values, loaded_at=now)
    except TypeError:  # 绑定对象不支持弱引用：跳过缓存，不影响正确性
        pass
    return values


def get(db: Session, key: str) -> int:
    """读取一个规则参数的当前生效值（覆盖值优先，否则 Settings 默认值）。"""
    spec = POLICY_REGISTRY[key]
    overrides = _overrides(db)
    if key in overrides:
        return overrides[key]
    return default_value(spec)


def get_many(db: Session) -> dict[str, int]:
    """返回注册表中全部参数的当前生效值。"""
    overrides = _overrides(db)
    return {
        key: overrides.get(key, default_value(spec))
        for key, spec in POLICY_REGISTRY.items()
    }


def invalidate_cache(db: Session | None = None) -> None:
    """使进程内缓存失效：传 db 只清该数据库绑定的缓存；不传则清空全部。"""
    with _cache_lock:
        if db is None:
            _cache.clear()
            return
        try:
            _cache.pop(db.get_bind(), None)
        except TypeError:  # 绑定对象不可弱引用时未进缓存，无需清理
            pass
