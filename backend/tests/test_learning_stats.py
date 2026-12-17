"""F05 个人学习数据中心：口径、边界、隔离与权限测试。

固定「今天」为 2026-12-17，验收样例见 docs/F05-个人学习数据中心开发任务书.md §6。
"""

from __future__ import annotations

from datetime import date, datetime, time
from types import SimpleNamespace

import pytest

from app.core.security import create_access_token
from app.models.audit_log import AuditLog
from app.models.enums import AccountStatus, ReservationStatus, Role
from app.models.reservation import Reservation
from app.services import learning_stats_service
from app.utils import time_utils

FIXED_NOW = datetime(2026, 12, 17, 10, 0)
DAY_11 = date(2026, 12, 11)
DAY_13 = date(2026, 12, 13)
DAY_14 = date(2026, 12, 14)
DAY_15 = date(2026, 12, 15)
DAY_17 = date(2026, 12, 17)
RANGE_7D = {"start_date": "2026-12-11", "end_date": "2026-12-17"}


@pytest.fixture(autouse=True)
def _freeze_now(monkeypatch):
    monkeypatch.setattr(time_utils, "now", lambda: FIXED_NOW)


def _headers(make_user, *, student_no: str, role: str = Role.STUDENT.value, **kwargs):
    user = make_user(student_no=student_no, role=role, **kwargs)
    token = create_access_token(str(user.id), user.role, user.token_version or 0)
    return user, {"Authorization": f"Bearer {token}"}


def _at(day: date, hour: int, minute: int, second: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute, second))


def _completed(
    make_reservation,
    user_id: int,
    seat_id: int,
    day: date,
    *,
    start: tuple[int, int] = (9, 0),
    end: tuple[int, int] = (10, 0),
    check_in: datetime | None,
    check_out: datetime | None,
    auto_completed: bool = False,
) -> Reservation:
    return make_reservation(
        user_id,
        seat_id,
        reserve_date=day,
        start_time=time(*start),
        end_time=time(*end),
        status=ReservationStatus.COMPLETED.value,
        check_in_time=check_in,
        check_out_time=check_out,
        auto_completed=auto_completed,
    )


def _build_acceptance_sample(make_user, make_room, make_seat, make_reservation):
    """任务书 §6 的可手算样例：目标学生 + 另一名学生 + 区间外记录。"""
    target, headers = _headers(make_user, student_no="F0501")
    other, _ = _headers(make_user, student_no="F0502")
    room_a = make_room(name="自习室A")
    room_b = make_room(name="自习室B")
    seat_a = make_seat(room_a.id)
    seat_b = make_seat(room_b.id)

    # 12-11 A：主动签到 08:55，签退 10:05，70 分钟
    _completed(
        make_reservation,
        target.id,
        seat_a.id,
        DAY_11,
        start=(9, 0),
        end=(10, 0),
        check_in=_at(DAY_11, 8, 55),
        check_out=_at(DAY_11, 10, 5),
    )
    # 12-11 B：主动签到 14:00，签退 14:50，50 分钟
    _completed(
        make_reservation,
        target.id,
        seat_b.id,
        DAY_11,
        start=(14, 0),
        end=(15, 0),
        check_in=_at(DAY_11, 14, 0),
        check_out=_at(DAY_11, 14, 50),
    )
    # 12-13 A：签到 09:00，10:00 自动结束
    _completed(
        make_reservation,
        target.id,
        seat_a.id,
        DAY_13,
        check_in=_at(DAY_13, 9, 0),
        check_out=_at(DAY_13, 10, 0),
        auto_completed=True,
    )
    # 12-14 B：已违约
    make_reservation(
        target.id,
        seat_b.id,
        reserve_date=DAY_14,
        status=ReservationStatus.VIOLATED.value,
    )
    # 12-15 B：已取消
    make_reservation(
        target.id,
        seat_b.id,
        reserve_date=DAY_15,
        status=ReservationStatus.CANCELLED.value,
    )
    # 12-17 A：使用中
    make_reservation(
        target.id,
        seat_a.id,
        reserve_date=DAY_17,
        status=ReservationStatus.IN_USE.value,
    )
    # 12-10 A：已完成，位于区间之外
    _completed(
        make_reservation,
        target.id,
        seat_a.id,
        date(2026, 12, 10),
        check_in=_at(date(2026, 12, 10), 8, 0),
        check_out=_at(date(2026, 12, 10), 8, 40),
    )
    # 另一名学生在区间内的完成记录，不得影响目标学生
    _completed(
        make_reservation,
        other.id,
        seat_a.id,
        date(2026, 12, 12),
        check_in=_at(date(2026, 12, 12), 10, 0),
        check_out=_at(date(2026, 12, 12), 11, 0),
    )
    return target, other, headers, room_a, room_b


def test_acceptance_sample_matches_hand_calculation(
    api_client, make_user, make_room, make_seat, make_reservation
) -> None:
    target, other, headers, room_a, room_b = _build_acceptance_sample(
        make_user, make_room, make_seat, make_reservation
    )
    response = api_client.get("/api/v1/me/learning-stats", params=RANGE_7D, headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["start_date"] == "2026-12-11"
    assert body["end_date"] == "2026-12-17"
    assert body["as_of"].startswith("2026-12-17T10:00:00")
    assert body["duration_basis"] == "recorded"

    assert body["summary"] == {
        "duration_seconds": 7200,
        "duration_sample_count": 2,
        "study_days": 2,
        "completed_count": 3,
        "auto_completed_count": 1,
        "violated_count": 1,
        "fulfillment_rate": 0.75,
    }

    daily = body["daily"]
    assert [item["date"] for item in daily] == [
        "2026-12-11",
        "2026-12-12",
        "2026-12-13",
        "2026-12-14",
        "2026-12-15",
        "2026-12-16",
        "2026-12-17",
    ]
    by_date = {item["date"]: item for item in daily}
    assert by_date["2026-12-11"] == {
        "date": "2026-12-11",
        "duration_seconds": 7200,
        "duration_sample_count": 2,
        "completed_count": 2,
        "auto_completed_count": 0,
        "violated_count": 0,
        "is_study_day": True,
    }
    # 12-13 仅自动结束：保留完成次数、计入学习日，但无主动签退时长
    assert by_date["2026-12-13"] == {
        "date": "2026-12-13",
        "duration_seconds": None,
        "duration_sample_count": 0,
        "completed_count": 1,
        "auto_completed_count": 1,
        "violated_count": 0,
        "is_study_day": True,
    }
    assert by_date["2026-12-14"]["violated_count"] == 1
    assert by_date["2026-12-14"]["completed_count"] == 0
    assert by_date["2026-12-12"]["completed_count"] == 0  # 另一名学生的记录不计入
    for empty_day in ("2026-12-12", "2026-12-15", "2026-12-16", "2026-12-17"):
        assert by_date[empty_day]["completed_count"] == 0
        assert by_date[empty_day]["violated_count"] == 0
        assert by_date[empty_day]["duration_seconds"] is None
        assert by_date[empty_day]["is_study_day"] is False

    # daily 逐日合计与 summary 一致
    assert sum(item["duration_seconds"] or 0 for item in daily) == body["summary"]["duration_seconds"]
    assert sum(item["duration_sample_count"] for item in daily) == body["summary"]["duration_sample_count"]
    assert sum(item["completed_count"] for item in daily) == body["summary"]["completed_count"]
    assert sum(item["auto_completed_count"] for item in daily) == body["summary"]["auto_completed_count"]
    assert sum(item["violated_count"] for item in daily) == body["summary"]["violated_count"]
    assert sum(1 for item in daily if item["is_study_day"]) == body["summary"]["study_days"]

    assert body["top_rooms"] == [
        {
            "room_id": room_a.id,
            "room_name": "自习室A",
            "completed_count": 2,
            "share": 0.666667,
        },
        {
            "room_id": room_b.id,
            "room_name": "自习室B",
            "completed_count": 1,
            "share": 0.333333,
        },
    ]
    serialized = response.text
    for forbidden in (target.name, target.student_no, other.name, other.student_no):
        assert forbidden not in serialized


def test_default_range_is_last_seven_days(api_client, make_user) -> None:
    _, headers = _headers(make_user, student_no="F0503")
    response = api_client.get("/api/v1/me/learning-stats", headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["start_date"] == "2026-12-11"
    assert body["end_date"] == "2026-12-17"
    assert len(body["daily"]) == 7


@pytest.mark.parametrize(
    ("params", "expected_fragment"),
    [
        ({"start_date": "2026-12-11"}, "同时提供"),
        ({"end_date": "2026-12-17"}, "同时提供"),
        ({"start_date": "2026-12-18", "end_date": "2026-12-17"}, "不能晚于"),
        ({"start_date": "2026-12-11", "end_date": "2026-12-18"}, "不能晚于今天"),
        ({"start_date": "2026-11-16", "end_date": "2026-12-17"}, "31"),
        ({"start_date": "2026-12-18", "end_date": "2026-12-20"}, "不能晚于今天"),
    ],
)
def test_invalid_date_ranges_return_422(api_client, make_user, params, expected_fragment) -> None:
    _, headers = _headers(make_user, student_no="F0504")
    response = api_client.get("/api/v1/me/learning-stats", params=params, headers=headers)
    assert response.status_code == 422, response.text
    body = response.json()
    assert body["code"] == "LEARNING_STATS_INVALID_RANGE"
    assert expected_fragment in body["message"]


def test_invalid_date_format_returns_friendly_422(api_client, make_user) -> None:
    _, headers = _headers(make_user, student_no="F0505")
    response = api_client.get(
        "/api/v1/me/learning-stats",
        params={"start_date": "2026/12/11", "end_date": "2026-12-17"},
        headers=headers,
    )
    assert response.status_code == 422, response.text
    body = response.json()
    assert body["code"] == "VALIDATION_ERROR"
    assert "开始日期" in body["message"]


def test_31_day_boundary_and_cross_month_year(api_client, make_user, monkeypatch) -> None:
    monkeypatch.setattr(time_utils, "now", lambda: datetime(2027, 1, 5, 9, 0))
    _, headers = _headers(make_user, student_no="F0506")

    ok = api_client.get(
        "/api/v1/me/learning-stats",
        params={"start_date": "2026-12-06", "end_date": "2027-01-05"},
        headers=headers,
    )
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert len(body["daily"]) == 31
    assert body["daily"][0]["date"] == "2026-12-06"
    assert body["daily"][-1]["date"] == "2027-01-05"
    dates = [item["date"] for item in body["daily"]]
    assert dates == sorted(dates)

    too_long = api_client.get(
        "/api/v1/me/learning-stats",
        params={"start_date": "2026-12-05", "end_date": "2027-01-05"},
        headers=headers,
    )
    assert too_long.status_code == 422
    assert too_long.json()["code"] == "LEARNING_STATS_INVALID_RANGE"


def test_empty_cancelled_only_and_violated_only(
    api_client, make_user, make_room, make_seat, make_reservation
) -> None:
    room = make_room(name="空数据自习室")
    seat = make_seat(room.id)

    empty_user, empty_headers = _headers(make_user, student_no="F0510")
    response = api_client.get("/api/v1/me/learning-stats", params=RANGE_7D, headers=empty_headers)
    assert response.status_code == 200
    body = response.json()
    assert body["summary"] == {
        "duration_seconds": None,
        "duration_sample_count": 0,
        "study_days": 0,
        "completed_count": 0,
        "auto_completed_count": 0,
        "violated_count": 0,
        "fulfillment_rate": None,
    }
    assert body["top_rooms"] == []
    assert len(body["daily"]) == 7
    assert all(item["duration_seconds"] is None for item in body["daily"])

    cancelled_user, cancelled_headers = _headers(make_user, student_no="F0511")
    make_reservation(
        cancelled_user.id,
        seat.id,
        reserve_date=DAY_13,
        status=ReservationStatus.CANCELLED.value,
        cancel_time=_at(DAY_13, 8, 0),
    )
    cancelled = api_client.get(
        "/api/v1/me/learning-stats", params=RANGE_7D, headers=cancelled_headers
    ).json()
    assert cancelled["summary"] == body["summary"]
    assert cancelled["top_rooms"] == []

    violated_user, violated_headers = _headers(make_user, student_no="F0512")
    for day in (DAY_13, DAY_14):
        make_reservation(
            violated_user.id,
            seat.id,
            reserve_date=day,
            status=ReservationStatus.VIOLATED.value,
        )
    violated = api_client.get(
        "/api/v1/me/learning-stats", params=RANGE_7D, headers=violated_headers
    ).json()
    assert violated["summary"] == {
        "duration_seconds": None,
        "duration_sample_count": 0,
        "study_days": 0,
        "completed_count": 0,
        "auto_completed_count": 0,
        "violated_count": 2,
        # 仅有违约：履约率为 0（与无数据 null 不同）
        "fulfillment_rate": 0.0,
    }
    assert violated["top_rooms"] == []
    assert empty_user.id != violated_user.id


def test_auto_completed_only_counts_completion_and_study_day_not_duration(
    api_client, make_user, make_room, make_seat, make_reservation
) -> None:
    user, headers = _headers(make_user, student_no="F0520")
    room = make_room(name="自动结束自习室")
    seat = make_seat(room.id)
    _completed(
        make_reservation,
        user.id,
        seat.id,
        DAY_13,
        check_in=_at(DAY_13, 9, 0),
        check_out=_at(DAY_13, 10, 0),
        auto_completed=True,
    )
    body = api_client.get(
        "/api/v1/me/learning-stats", params=RANGE_7D, headers=headers
    ).json()
    assert body["summary"] == {
        "duration_seconds": None,
        "duration_sample_count": 0,
        "study_days": 1,
        "completed_count": 1,
        "auto_completed_count": 1,
        "violated_count": 0,
        "fulfillment_rate": 1.0,
    }
    assert body["top_rooms"] == [
        {
            "room_id": room.id,
            "room_name": "自动结束自习室",
            "completed_count": 1,
            "share": 1.0,
        }
    ]


def test_missing_or_inverted_times_never_produce_duration_or_study_day(
    api_client, make_user, make_room, make_seat, make_reservation
) -> None:
    user, headers = _headers(make_user, student_no="F0521")
    room = make_room(name="时间异常自习室")
    seat = make_seat(room.id)

    # 缺签到
    _completed(
        make_reservation,
        user.id,
        seat.id,
        date(2026, 12, 11),
        check_in=None,
        check_out=_at(date(2026, 12, 11), 10, 0),
    )
    # 缺签退
    _completed(
        make_reservation,
        user.id,
        seat.id,
        date(2026, 12, 12),
        check_in=_at(date(2026, 12, 12), 9, 0),
        check_out=None,
    )
    # 签退早于签到（倒置）
    _completed(
        make_reservation,
        user.id,
        seat.id,
        date(2026, 12, 13),
        check_in=_at(date(2026, 12, 13), 10, 0),
        check_out=_at(date(2026, 12, 13), 9, 0),
    )
    # 签退等于签到
    _completed(
        make_reservation,
        user.id,
        seat.id,
        date(2026, 12, 14),
        check_in=_at(date(2026, 12, 14), 9, 0),
        check_out=_at(date(2026, 12, 14), 9, 0),
    )
    # 自动结束但缺签到
    _completed(
        make_reservation,
        user.id,
        seat.id,
        date(2026, 12, 15),
        check_in=None,
        check_out=_at(date(2026, 12, 15), 10, 0),
        auto_completed=True,
    )

    body = api_client.get(
        "/api/v1/me/learning-stats", params=RANGE_7D, headers=headers
    ).json()
    summary = body["summary"]
    assert summary["completed_count"] == 5
    assert summary["auto_completed_count"] == 1
    assert summary["duration_sample_count"] == 0
    assert summary["duration_seconds"] is None
    assert summary["study_days"] == 0
    assert all(item["duration_seconds"] is None for item in body["daily"])
    assert body["top_rooms"][0]["completed_count"] == 5


def test_manual_checkout_equal_to_planned_end_is_still_a_duration_sample(
    api_client, make_user, make_room, make_seat, make_reservation
) -> None:
    """主动签退恰好等于计划结束（auto_completed=False）不得被误判为自动结束。"""
    user, headers = _headers(make_user, student_no="F0522")
    room = make_room(name="准时签退自习室")
    seat = make_seat(room.id)
    _completed(
        make_reservation,
        user.id,
        seat.id,
        DAY_13,
        start=(9, 0),
        end=(10, 0),
        check_in=_at(DAY_13, 9, 0),
        check_out=_at(DAY_13, 10, 0),
        auto_completed=False,
    )
    body = api_client.get(
        "/api/v1/me/learning-stats", params=RANGE_7D, headers=headers
    ).json()
    assert body["summary"]["duration_seconds"] == 3600
    assert body["summary"]["duration_sample_count"] == 1
    assert body["summary"]["auto_completed_count"] == 0
    assert body["summary"]["study_days"] == 1


def test_duration_is_summed_in_seconds_without_rounding_each_record(
    api_client, make_user, make_room, make_seat, make_reservation
) -> None:
    user, headers = _headers(make_user, student_no="F0523")
    room = make_room(name="秒级自习室")
    seat = make_seat(room.id)
    _completed(
        make_reservation,
        user.id,
        seat.id,
        DAY_11,
        check_in=_at(DAY_11, 9, 0, 20),
        check_out=_at(DAY_11, 9, 0, 50),  # 30 秒
    )
    _completed(
        make_reservation,
        user.id,
        seat.id,
        DAY_13,
        start=(14, 0),
        end=(15, 0),
        check_in=_at(DAY_13, 14, 0, 5),
        check_out=_at(DAY_13, 14, 0, 25),  # 20 秒
    )
    body = api_client.get(
        "/api/v1/me/learning-stats", params=RANGE_7D, headers=headers
    ).json()
    assert body["summary"]["duration_seconds"] == 50
    assert body["summary"]["duration_sample_count"] == 2
    by_date = {item["date"]: item for item in body["daily"]}
    assert by_date["2026-12-11"]["duration_seconds"] == 30
    assert by_date["2026-12-13"]["duration_seconds"] == 20


def test_top_rooms_tie_break_limit_and_missing_relation(
    api_client, make_user, make_room, make_seat, make_reservation
) -> None:
    user, headers = _headers(make_user, student_no="F0530")
    room_1 = make_room(name="自习室甲")
    room_2 = make_room(name="自习室乙")
    room_3 = make_room(name="次数最多自习室")
    room_4 = make_room(name="第四自习室")
    seat_1 = make_seat(room_1.id)
    seat_2 = make_seat(room_2.id)
    seat_3 = make_seat(room_3.id)
    seat_4 = make_seat(room_4.id)
    # 关联缺失：座位指向不存在的房间；以及预约指向不存在的座位
    orphan_seat = make_seat(999999)
    missing_seat_id = 888888

    def complete(seat_id: int, day: date) -> None:
        _completed(
            make_reservation,
            user.id,
            seat_id,
            day,
            check_in=_at(day, 9, 0),
            check_out=_at(day, 9, 30),
        )

    complete(seat_3.id, date(2026, 12, 11))
    complete(seat_3.id, date(2026, 12, 12))  # 次数最多：2
    complete(seat_1.id, date(2026, 12, 11))
    complete(seat_2.id, date(2026, 12, 11))  # 与 room_1 同次数，按房间 ID 升序
    complete(seat_4.id, date(2026, 12, 11))  # 第 4 名，被 TOP3 截断
    complete(orphan_seat.id, date(2026, 12, 12))
    complete(missing_seat_id, date(2026, 12, 13))

    body = api_client.get(
        "/api/v1/me/learning-stats", params=RANGE_7D, headers=headers
    ).json()
    assert body["summary"]["completed_count"] == 7
    top = body["top_rooms"]
    assert len(top) == 3
    assert [item["room_id"] for item in top] == [room_3.id, room_1.id, room_2.id]
    assert [item["completed_count"] for item in top] == [2, 1, 1]
    assert all(abs(item["share"] - item["completed_count"] / 7) < 1e-5 for item in top)

    # 关联缺失的历史记录保留总数并显示「历史自习室」
    user2, headers2 = _headers(make_user, student_no="F0531")
    for seat_id in (orphan_seat.id, missing_seat_id, seat_4.id):
        _completed(
            make_reservation,
            user2.id,
            seat_id,
            DAY_11,
            check_in=_at(DAY_11, 9, 0),
            check_out=_at(DAY_11, 9, 30),
        )
    body2 = api_client.get(
        "/api/v1/me/learning-stats", params=RANGE_7D, headers=headers2
    ).json()
    assert body2["summary"]["completed_count"] == 3
    names = [item["room_name"] for item in body2["top_rooms"]]
    assert names.count("历史自习室") == 2
    assert sum(item["completed_count"] for item in body2["top_rooms"]) == 3


def test_top_rooms_group_by_room_id_not_room_name(monkeypatch) -> None:
    """同名但不同 ID 的房间必须分组独立（不按房间名合并）。"""

    class _FakeResult:
        def __init__(self, rows):
            self._rows = rows

        def all(self):
            return self._rows

    class _FakeDb:
        def __init__(self, rows):
            self._rows = rows

        def execute(self, _stmt):
            return _FakeResult(self._rows)

    def _row(room_id: int, room_name: str) -> SimpleNamespace:
        return SimpleNamespace(
            id=room_id,
            reserve_date=DAY_11,
            status=ReservationStatus.COMPLETED.value,
            check_in_time=_at(DAY_11, 9, 0),
            check_out_time=_at(DAY_11, 9, 30),
            auto_completed=False,
            room_id=room_id,
            name=room_name,
        )

    monkeypatch.setattr(learning_stats_service.time_utils, "now", lambda: FIXED_NOW)
    rows = [_row(20, "同名自习室"), _row(10, "同名自习室")]
    result = learning_stats_service.get_learning_stats(
        _FakeDb(rows), 1, start_date=DAY_11, end_date=DAY_11
    )
    assert result.summary.completed_count == 2
    assert [(item.room_id, item.room_name, item.completed_count) for item in result.top_rooms] == [
        (10, "同名自习室", 1),
        (20, "同名自习室", 1),
    ]


def test_cross_user_isolation_and_extra_params_cannot_switch_target(
    api_client, make_user, make_room, make_seat, make_reservation
) -> None:
    user_a, headers_a = _headers(make_user, student_no="F0540")
    user_b, _ = _headers(make_user, student_no="F0541")
    room = make_room(name="隔离测试自习室")
    seat = make_seat(room.id)
    for day in (DAY_11, DAY_13):
        _completed(
            make_reservation,
            user_a.id,
            seat.id,
            day,
            check_in=_at(day, 9, 0),
            check_out=_at(day, 9, 30),
        )
    _completed(
        make_reservation,
        user_b.id,
        seat.id,
        DAY_14,
        check_in=_at(DAY_14, 9, 0),
        check_out=_at(DAY_14, 10, 0),
    )

    response = api_client.get(
        "/api/v1/me/learning-stats",
        params={**RANGE_7D, "user_id": user_b.id, "student_no": user_b.student_no},
        headers=headers_a,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["summary"]["completed_count"] == 2
    assert body["summary"]["duration_seconds"] == 3600
    assert body["summary"]["duration_sample_count"] == 2
    assert "隔离测试自习室" in response.text


def test_role_and_auth_boundaries(api_client, db, make_user, make_room, make_seat, make_reservation) -> None:
    # 未登录 401
    anonymous = api_client.get("/api/v1/me/learning-stats")
    assert anonymous.status_code == 401

    # R-02 / R-04 403 且写越权审计
    for student_no, role in (
        ("F0550", Role.ADMIN.value),
        ("F0551", Role.SYSTEM_ADMIN.value),
    ):
        _, headers = _headers(make_user, student_no=student_no, role=role)
        response = api_client.get("/api/v1/me/learning-stats", headers=headers)
        assert response.status_code == 403, response.text
    audits = db.query(AuditLog).filter_by(action_type="UNAUTHORIZED_ATTEMPT").all()
    assert len(audits) == 2

    # 受限但仍可登录的学生可以查看自己的数据
    restricted, headers = _headers(
        make_user,
        student_no="F0552",
        account_status=AccountStatus.RESTRICTED.value,
    )
    room = make_room(name="受限学生自习室")
    seat = make_seat(room.id)
    _completed(
        make_reservation,
        restricted.id,
        seat.id,
        DAY_11,
        check_in=_at(DAY_11, 9, 0),
        check_out=_at(DAY_11, 9, 30),
    )
    response = api_client.get(
        "/api/v1/me/learning-stats", params=RANGE_7D, headers=headers
    )
    assert response.status_code == 200, response.text
    assert response.json()["summary"]["completed_count"] == 1


def test_learning_stats_is_read_only_and_returns_only_aggregated_fields(
    api_client, db, make_user, make_room, make_seat, make_reservation
) -> None:
    user, headers = _headers(make_user, student_no="F0560")
    room = make_room(name="只读测试自习室")
    seat = make_seat(room.id)
    reservation = _completed(
        make_reservation,
        user.id,
        seat.id,
        DAY_11,
        check_in=_at(DAY_11, 9, 0),
        check_out=_at(DAY_11, 9, 45),
    )
    before = db.get(Reservation, reservation.id)
    snapshot = (before.status, before.check_in_time, before.check_out_time, before.auto_completed)

    response = api_client.get("/api/v1/me/learning-stats", params=RANGE_7D, headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {
        "start_date",
        "end_date",
        "as_of",
        "duration_basis",
        "summary",
        "daily",
        "top_rooms",
    }
    assert set(body["summary"]) == {
        "duration_seconds",
        "duration_sample_count",
        "study_days",
        "completed_count",
        "auto_completed_count",
        "violated_count",
        "fulfillment_rate",
    }
    assert set(body["daily"][0]) == {
        "date",
        "duration_seconds",
        "duration_sample_count",
        "completed_count",
        "auto_completed_count",
        "violated_count",
        "is_study_day",
    }
    assert set(body["top_rooms"][0]) == {"room_id", "room_name", "completed_count", "share"}
    # 禁止出现的个人/预约明细字段
    for forbidden_key in ("name", "student_no", "contact", "user_id", "check_in_time", "check_out_time"):
        assert forbidden_key not in body["summary"]
        assert forbidden_key not in body["daily"][0]
        assert forbidden_key not in body["top_rooms"][0]

    db.expire_all()
    after = db.get(Reservation, reservation.id)
    assert (after.status, after.check_in_time, after.check_out_time, after.auto_completed) == snapshot


def test_other_student_records_never_leak_into_top_rooms_or_daily(
    api_client, make_user, make_room, make_seat, make_reservation
) -> None:
    user_a, headers_a = _headers(make_user, student_no="F0561")
    user_b, _ = _headers(make_user, student_no="F0562")
    room_a = make_room(name="A 的自习室")
    room_b = make_room(name="B 的自习室")
    seat_a = make_seat(room_a.id)
    seat_b = make_seat(room_b.id)
    _completed(
        make_reservation,
        user_b.id,
        seat_b.id,
        DAY_11,
        check_in=_at(DAY_11, 8, 0),
        check_out=_at(DAY_11, 10, 0),
    )
    make_reservation(
        user_b.id,
        seat_b.id,
        reserve_date=DAY_13,
        status=ReservationStatus.VIOLATED.value,
    )
    body = api_client.get(
        "/api/v1/me/learning-stats", params=RANGE_7D, headers=headers_a
    ).json()
    assert body["summary"]["completed_count"] == 0
    assert body["summary"]["violated_count"] == 0
    assert body["summary"]["fulfillment_rate"] is None
    assert body["top_rooms"] == []
    assert all(item["completed_count"] == 0 and item["violated_count"] == 0 for item in body["daily"])
    assert user_a.id != user_b.id and seat_a.id != seat_b.id
