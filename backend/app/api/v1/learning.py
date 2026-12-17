"""F05 个人学习数据中心 API：只读、仅本人、仅学生角色（R-01）。"""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dependencies import require_student
from app.models.user import User
from app.schemas.learning_stats import LearningStatsResponse
from app.services import learning_stats_service

router = APIRouter(prefix="/me", tags=["F05 个人学习数据"])


@router.get(
    "/learning-stats",
    response_model=LearningStatsResponse,
    summary="本人学习数据统计（仅 R-01，本人数据）",
)
def learning_stats(
    start_date: date | None = Query(
        default=None,
        description="开始日期 YYYY-MM-DD（含）；与 end_date 同时省略时默认近 7 天",
    ),
    end_date: date | None = Query(
        default=None,
        description="结束日期 YYYY-MM-DD（含）；不能晚于今天，区间最多 31 个自然日",
    ),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_student),
) -> LearningStatsResponse:
    """统计对象固定为当前登录学生本人（来自鉴权依赖），不接受任何用户标识参数。"""
    return learning_stats_service.get_learning_stats(
        db,
        current_user.id,
        start_date=start_date,
        end_date=end_date,
    )
