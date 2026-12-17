"""集中导入所有 ORM 模型，确保 Alembic autogenerate 能发现全部表。"""

from app.models.audit_log import AuditLog
from app.models.blacklist import BlacklistEntry
from app.models.complaint import Complaint
from app.models.login_attempt import LoginAttempt
from app.models.message import StationMessage
from app.models.rate_limit import RateLimitBucket
from app.models.reservation import Reservation
from app.models.reservation_slot import ReservationSlot
from app.models.review import Review
from app.models.room import Area, Room, RoomClosure
from app.models.seat import Seat
from app.models.system_config import SystemConfig
from app.models.task_execution import TaskExecution
from app.models.user import User
from app.models.violation import ViolationAppeal, ViolationRecord
from app.models.waitlist_entry import WaitlistEntry

__all__ = [
    "Area",
    "AuditLog",
    "BlacklistEntry",
    "Complaint",
    "LoginAttempt",
    "RateLimitBucket",
    "Reservation",
    "ReservationSlot",
    "Review",
    "Room",
    "RoomClosure",
    "Seat",
    "StationMessage",
    "SystemConfig",
    "TaskExecution",
    "User",
    "ViolationAppeal",
    "ViolationRecord",
    "WaitlistEntry",
]
