"""单元测试：接口限流固定窗口实现（app/services/rate_limit_service.py）。

覆盖点：
- 固定窗口对齐与首次建桶；
- 窗口内计数累计、等于上限仍放行、超限返回 429 且带 Retry-After；
- 不同 IP（key）、不同接口（scope）互不影响；
- 跨窗口重新计数；
- 过期窗口清理，避免计数表无限增长。
"""

from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.exceptions import BusinessError
from app.models.rate_limit import RateLimitBucket
from app.services import rate_limit_service

NOW = datetime(2026, 11, 25, 10, 30, 42)
WINDOW_START = datetime(2026, 11, 25, 10, 30, 0)
IP = "192.0.2.10"


def _hit(
    db,
    *,
    scope: str = "login",
    key: str = IP,
    limit: int = 3,
    now: datetime = NOW,
    window_seconds: int = 60,
) -> int:
    return rate_limit_service.hit(
        db,
        scope=scope,
        key=key,
        limit=limit,
        window_seconds=window_seconds,
        now=now,
    )


def _buckets(db) -> list[RateLimitBucket]:
    return list(db.scalars(select(RateLimitBucket)))


def test_first_hit_creates_bucket_aligned_to_minute(db) -> None:
    """首次请求返回 1，窗口起点向下对齐到整分钟。"""
    assert _hit(db) == 1

    buckets = _buckets(db)
    assert len(buckets) == 1
    bucket = buckets[0]
    assert bucket.scope == "login"
    assert bucket.key == IP
    assert bucket.window_start == WINDOW_START
    assert bucket.hits == 1


def test_hits_accumulate_in_one_row_until_limit(db) -> None:
    """同一 (scope, key, 窗口) 只保留一行，计数逐次递增。"""
    assert [_hit(db) for _ in range(3)] == [1, 2, 3]

    buckets = _buckets(db)
    assert len(buckets) == 1
    assert buckets[0].hits == 3


def test_hit_over_limit_raises_429_with_retry_after(db) -> None:
    """等于上限仍放行，超限抛 429，Retry-After 为窗口剩余秒数。"""
    for _ in range(3):
        _hit(db)

    with pytest.raises(BusinessError) as excinfo:
        _hit(db)

    error = excinfo.value
    assert error.code == "RATE_LIMITED"
    assert error.status_code == 429
    assert error.message == "请求过于频繁，请稍后重试"
    assert error.details == {"scope": "login", "limit": 3, "window_seconds": 60}
    # 10:30:42 距离窗口结束 10:31:00 还有 18 秒
    assert error.headers == {"Retry-After": "18"}


def test_limit_counts_are_isolated_by_ip_and_scope(db) -> None:
    """一个 IP 超限不影响其他 IP；登录与注册接口各自计数。"""
    assert _hit(db, limit=1) == 1
    with pytest.raises(BusinessError):
        _hit(db, limit=1)

    assert _hit(db, key="198.51.100.7", limit=1) == 1
    assert _hit(db, scope="register", limit=1) == 1

    keys = {(bucket.scope, bucket.key) for bucket in _buckets(db)}
    assert keys == {
        ("login", IP),
        ("login", "198.51.100.7"),
        ("register", IP),
    }


def test_counter_resets_in_next_window(db) -> None:
    """跨窗口后重新计数，旧窗口记录保留（便于排查）。"""
    for _ in range(3):
        _hit(db)

    next_minute = NOW + timedelta(seconds=19)  # 10:31:01
    assert _hit(db, now=next_minute) == 1

    starts = {bucket.window_start for bucket in _buckets(db)}
    assert starts == {WINDOW_START, datetime(2026, 11, 25, 10, 31, 0)}


def test_custom_window_seconds_aligns_start(db) -> None:
    """自定义窗口长度同样向下对齐（30 秒窗口 → :30 起）。"""
    assert _hit(db, limit=1, window_seconds=30) == 1
    assert _buckets(db)[0].window_start == datetime(2026, 11, 25, 10, 30, 30)


def test_expired_windows_are_cleaned_up(db) -> None:
    """超过 1 天的窗口在本次命中时被清理，近期窗口保留。"""
    old = RateLimitBucket(
        scope="login", key=IP, window_start=NOW - timedelta(days=2), hits=9
    )
    recent = RateLimitBucket(
        scope="login",
        key="198.51.100.99",
        window_start=NOW - timedelta(hours=1),
        hits=4,
    )
    db.add_all([old, recent])
    db.commit()

    assert _hit(db) == 1

    remaining = {(bucket.key, bucket.window_start) for bucket in _buckets(db)}
    assert (IP, NOW - timedelta(days=2)) not in remaining
    assert ("198.51.100.99", NOW - timedelta(hours=1)) in remaining
    assert (IP, WINDOW_START) in remaining
