from fastapi import APIRouter

from app.api.v1 import (
    attendance,
    audit,
    auth,
    blacklist,
    complaints,
    dashboard,
    learning,
    messages,
    reservations,
    reviews,
    rooms,
    seats,
    system,
    users,
    violations,
    waitlist,
)

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(rooms.router)
api_router.include_router(seats.router)
api_router.include_router(reservations.router)
api_router.include_router(attendance.router)
api_router.include_router(violations.router)
api_router.include_router(reviews.router)
api_router.include_router(complaints.router)
api_router.include_router(blacklist.router)
api_router.include_router(audit.router)
api_router.include_router(dashboard.router)
api_router.include_router(messages.router)
api_router.include_router(waitlist.router)
api_router.include_router(learning.router)
api_router.include_router(system.router)
