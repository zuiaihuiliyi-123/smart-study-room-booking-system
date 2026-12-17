from datetime import date

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dependencies import (
    get_current_user,
    require_admin,
    require_student,
)
from app.models.user import User
from app.models.violation import ViolationRecord
from app.schemas.common import PageResult
from app.schemas.violation import (
    ManualViolationCreate,
    ViolationAppealCreate,
    ViolationAppealHandle,
    ViolationAppealRead,
    ViolationRead,
)
from app.services import violation_appeal_service, violation_service

router = APIRouter(prefix="/violations", tags=["M3 违约管理"])


@router.get("/me", response_model=PageResult[ViolationRead], summary="本人违约记录")
def list_my_violations(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> PageResult[ViolationRead]:
    return violation_service.list_my_violations(
        db, current_user.id, page, page_size
    )


@router.get(
    "/me/appeals",
    response_model=PageResult[ViolationAppealRead],
    summary="本人违约申诉",
)
def list_my_appeals(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> PageResult[ViolationAppealRead]:
    return violation_appeal_service.list_my_appeals(
        db, current_user.id, page, page_size
    )


@router.get(
    "/appeals",
    response_model=PageResult[ViolationAppealRead],
    summary="违约申诉列表（管理员）",
)
def list_all_appeals(
    status_filter: str | None = Query(None, alias="status"),
    student_no: str | None = None,
    created_from: date | None = None,
    created_to: date | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
) -> PageResult[ViolationAppealRead]:
    return violation_appeal_service.list_all_appeals(
        db,
        page,
        page_size,
        status=status_filter,
        student_no=student_no,
        created_from=created_from,
        created_to=created_to,
    )


@router.post(
    "/appeals/{appeal_id}/handle",
    response_model=ViolationAppealRead,
    summary="审核违约申诉（管理员）",
)
def handle_appeal(
    appeal_id: int,
    payload: ViolationAppealHandle,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> ViolationAppealRead:
    return violation_appeal_service.handle_appeal(
        db, admin, appeal_id, payload
    )


@router.get("", response_model=PageResult[ViolationRead], summary="违约记录（管理员）")
def list_all_violations(
    violation_type: str | None = Query(None, alias="type"),
    created_from: date | None = None,
    created_to: date | None = None,
    student_no: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
) -> PageResult[ViolationRead]:
    return violation_service.list_all_violations(
        db,
        page,
        page_size,
        violation_type=violation_type,
        created_from=created_from,
        created_to=created_to,
        student_no=student_no,
    )


@router.post(
    "/manual",
    response_model=ViolationRead,
    summary="手动违约登记（管理员）",
)
def register_manual(
    payload: ManualViolationCreate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> ViolationRecord:
    return violation_service.register_manual(db, admin, payload)


@router.post(
    "/{violation_id}/appeals",
    response_model=ViolationAppealRead,
    status_code=status.HTTP_201_CREATED,
    summary="提交违约申诉（学生）",
)
def create_appeal(
    violation_id: int,
    payload: ViolationAppealCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_student),
) -> ViolationAppealRead:
    return violation_appeal_service.create_appeal(
        db, current_user, violation_id, payload
    )
