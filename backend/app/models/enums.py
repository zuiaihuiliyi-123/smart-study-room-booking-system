from enum import Enum


class Role(str, Enum):
    """用户角色（需求规格说明书 V2.1：R-01 学生、R-02 自习室管理员、R-04 系统管理员）。

    R-03 教师用户已于 2026-11-05 按业务方决策取消，编号退役保留、不再复用。
    """

    STUDENT = "学生用户"
    ADMIN = "自习室管理员"
    SYSTEM_ADMIN = "系统管理员"


class AccountStatus(str, Enum):
    """账户状态（SM-03）。"""

    NORMAL = "正常"
    RESTRICTED = "受限"
    DISABLED = "停用"


class SeatStatus(str, Enum):
    """座位资源状态（SM-01：只含资源状态，不含“已预约/使用中”）。"""

    AVAILABLE = "可用"
    MAINTENANCE = "维修中"
    DISABLED = "停用"


class ReservationStatus(str, Enum):
    """预约单状态（SM-02）。有效预约 = 待使用 / 使用中。"""

    PENDING = "待使用"
    IN_USE = "使用中"
    COMPLETED = "已完成"
    CANCELLED = "已取消"
    VIOLATED = "已违约"


class ViolationType(str, Enum):
    AUTO = "自动违约"
    MANUAL = "手动违约"


class AppealStatus(str, Enum):
    """违约申诉状态（FR-024）。每条违约记录最多申诉一次。"""

    PENDING = "待审核"
    APPROVED = "已通过"
    REJECTED = "已驳回"


class ComplaintStatus(str, Enum):
    """投诉状态（SM-04）。"""

    PENDING = "待处理"
    PROCESSING = "处理中"
    RESOLVED = "已处理"
    REJECTED = "已驳回"
    CLOSED = "已关闭"


class ComplaintTargetType(str, Enum):
    SEAT = "座位"
    ROOM = "自习室"
    RESERVATION = "预约单"
    USER = "用户"


class BlacklistMode(str, Enum):
    AUTO = "自动"
    MANUAL = "手动"


class MessageType(str, Enum):
    RESERVATION = "预约通知"
    VIOLATION = "违约通知"
    COMPLAINT = "投诉反馈"
    SYSTEM = "系统通知"
