from datetime import date, time

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dependencies import get_current_user, require_booking_user
from app.models.user import User
from app.schemas.common import MessageResponse, PageResult
from app.schemas.waitlist import (
    WaitlistEntryRead,
    WaitlistJoinRequest,
    WaitlistSlotStatus,
)
from app.services import waitlist_service

router = APIRouter(prefix="/waitlist", tags=["M2 候补排队"])


@router.post("", response_model=WaitlistEntryRead, summary="加入候补")
def join_waitlist(
    payload: WaitlistJoinRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_booking_user),
) -> WaitlistEntryRead:
    return waitlist_service.join_waitlist(db, current_user, payload)


@router.get("/me", response_model=PageResult[WaitlistEntryRead], summary="本人候补记录")
def list_my_waitlist(
    status: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> PageResult[WaitlistEntryRead]:
    return waitlist_service.list_my_waitlist(
        db,
        current_user.id,
        status=status,
        page=page,
        page_size=page_size,
    )


@router.post(
    "/{entry_id}/cancel",
    response_model=MessageResponse,
    summary="退出候补",
)
def cancel_my_waitlist(
    entry_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> MessageResponse:
    waitlist_service.cancel_my_waitlist(db, current_user.id, entry_id)
    return MessageResponse(message="已退出候补")


@router.get(
    "/slot",
    response_model=WaitlistSlotStatus,
    summary="时段候补状态（选座页）",
)
def get_waitlist_slot_status(
    room_id: int,
    reserve_date: date,
    start_time: time,
    end_time: time,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> WaitlistSlotStatus:
    return waitlist_service.get_slot_status(
        db,
        current_user.id,
        room_id=room_id,
        reserve_date=reserve_date,
        start_time=start_time,
        end_time=end_time,
    )
