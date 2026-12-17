/** 用户角色（需求规格说明书 V2.1：R-03 教师用户已于 2026-11-05 取消，编号退役不复用）。 */
export type Role = '学生用户' | '自习室管理员' | '系统管理员'

export interface CurrentUser {
  id: number
  name: string
  student_no: string
  role: Role
  account_status: string
  violation_count: number
  contact: string | null
  /**
   * 受限账户的预计解除时间（BR-010 / ST-040）。
   * 仅“自动限制”有自动解除时间；管理员手动限制返回 null（须管理员解除）。
   */
  restrict_until?: string | null
}

export interface LoginRequest {
  student_no: string
  password: string
}

/** 学生自助注册（后端只开放「学生用户」角色，不接受 role 字段）。 */
export interface RegisterRequest {
  name: string
  student_no: string
  password: string
  contact?: string | null
}

export interface TokenResponse {
  access_token: string
  token_type: string
}

export interface PageResult<T> {
  items: T[]
  total: number
  page: number
  page_size: number
}

export interface Room {
  id: number
  name: string
  location: string
  open_time: string
  close_time: string
  capacity: number
  enabled: boolean
}

export interface Area {
  id: number
  room_id: number
  name: string
}

export interface Seat {
  id: number
  room_id: number
  area_id: number | null
  seat_no: string
  seat_type: string
  has_power: boolean
  near_window: boolean
  status: '可用' | '维修中' | '停用'
  /** 管理端布局编辑坐标（0 起，12×10 画布）；历史数据为空时由前端兜底排列 */
  pos_x: number | null
  pos_y: number | null
  /** 自由拖动位置：地图宽高归一化中心坐标（0～1）；为空时按分区自动排布 */
  layout_x: number | null
  layout_y: number | null
}

export interface Reservation {
  id: number
  user_id: number
  seat_id: number
  reserve_date: string
  start_time: string
  end_time: string
  status: '待使用' | '使用中' | '已完成' | '已取消' | '已违约'
  check_in_time: string | null
  check_out_time: string | null
  cancel_time: string | null
  cancel_reason: string | null
  created_at: string
}

/** 本人预约按状态分组的计数（页签角标一次取回，口径与预约列表一致）。 */
export interface ReservationStatusCounts {
  counts: Record<Reservation['status'], number>
  total: number
}

/** 候补条目状态（v0.2.0 工作线 B · 候补排队 MVP）。 */
export type WaitlistStatus = '排队中' | '优先中' | '已兑现' | '已过期' | '已取消'

/** 候补条目：与后端 `WaitlistEntryRead` 字段一致。 */
export interface WaitlistEntry {
  id: number
  room_id: number
  room_name: string | null
  reserve_date: string
  start_time: string
  end_time: string
  status: WaitlistStatus
  position: number | null
  granted_seat_id: number | null
  granted_seat_no: string | null
  granted_at: string | null
  expires_at: string | null
  remaining_seconds: number | null
  created_at: string
}

/** 选座页时段候补状态：与后端 `WaitlistSlotStatus` 一致。 */
export interface WaitlistSlotStatus {
  enabled: boolean
  full: boolean
  queue_length: number
  my_entry: WaitlistEntry | null
}

export type ViolationAppealStatus = '待审核' | '已通过' | '已驳回'

export interface Violation {
  id: number
  user_id: number
  reservation_id: number
  type: '自动违约' | '手动违约'
  reason: string
  operator_id: number | null
  created_at: string
  /** FR-024：撤销信息；revoked_at 为空表示有效违约 */
  revoked_at: string | null
  revoked_by: number | null
  revoke_reason: string | null
  /** FR-024：该记录的唯一申诉（未申诉时为 null） */
  appeal_id: number | null
  appeal_status: ViolationAppealStatus | null
}

/** FR-024：违约申诉（含违约记录快照，便于列表直接展示）。 */
export interface ViolationAppeal {
  id: number
  violation_id: number
  user_id: number
  reason: string
  status: ViolationAppealStatus
  handler_id: number | null
  handle_note: string | null
  handled_at: string | null
  created_at: string
  violation_type: string | null
  violation_reason: string | null
  violation_created_at: string | null
  reservation_id: number | null
}

export interface Review {
  id: number
  user_id: number
  reservation_id: number
  score: number
  content: string | null
  created_at: string
}

export interface Complaint {
  id: number
  user_id: number
  target_type: string
  target_id: number
  content: string
  status: '待处理' | '处理中' | '已处理' | '已驳回' | '已关闭'
  handler_id: number | null
  handle_note: string | null
  handled_at: string | null
  created_at: string
}

export interface BlacklistEntry {
  id: number
  user_id: number
  reason: string
  mode: '自动' | '手动'
  start_at: string
  expire_at: string | null
  released_at: string | null
  release_reason: string | null
  operator_id: number | null
  /**
   * 兼容字段：解除原因与解除人（ST-043）。
   * 后端以 `release_reason` 为准；这两个字段仅在 mock 中回填，界面优先读取 `release_reason`。
   */
  released_reason?: string | null
  released_by?: number | null
}

/**
 * 座位在某时段的占用派生结论（FR-003 / FR-031）。
 *
 * 注意：`occupied` 是**按时段实时计算**的结果，不是座位状态——AGENTS.md §4 明确
 * 「已预约 / 使用中」不得写进 `seat.status`，因此本结构把两个维度分别承载。
 */
export interface SeatOccupancy {
  seat: Seat
  occupied: boolean
  /** 该时段占用该座位的有效预约摘要；未被占用时为 null */
  reservation: Reservation | null
}

/** 场地临时关闭 / 批量状态调整前的影响清单（BR-019 / BR-022：先列清单，再二次确认）。 */
export interface ConflictPreview {
  /** 受影响范围内的座位 */
  seats: Seat[]
  /** 与关闭 / 调整窗口冲突的有效预约（待使用 / 使用中） */
  reservations: Reservation[]
}

/** 临时关闭的执行结果：关闭范围内的座位数、按管理员选择批量取消的预约数、按默认口径保留的预约数。 */
export interface RoomCloseResult {
  closed_seats: number
  cancelled: number
  kept: number
  /** 兼容字段：关闭不再停用座位，窗口外预约不受影响，恒为 0。 */
  notified_outside_window?: number
}

/** 一条场地临时关闭记录：只在 [start_at, end_at) 内生效，窗口结束自动失效。 */
export interface RoomClosure {
  id: number
  room_id: number
  /** 为空表示整间自习室关闭，否则只关闭该分区 */
  area_id?: number | null
  start_at: string
  end_at: string
  reason: string
  operator_id: number
  created_at: string
}

/** 批量调整座位资源状态的结果：已更新的座位 + 仅作提示、未被自动取消的冲突预约。 */
export interface SeatStatusBatchResult {
  updated: Seat[]
  conflicts: Reservation[]
}

export interface StatOverview {
  seat_total: number
  in_use: number
  today_reservations: number
  today_violations: number
  restricted_accounts: number
}

export interface ChartItem {
  name: string
  value: number
}

export interface TrendPoint {
  date: string
  reservations: number
  violations: number
}

/**
 * 图 1 的一行：某自习室在某时段桶内的座位占用率。
 *
 * 口径（本轮任务 + 原型 UC-14「各自习室各时段座位占用率」）：
 * `rate = occupied / capacity`，其中 capacity = 该自习室座位数 × 时段内 30 分钟块数 × 统计天数，
 * `occupied` 为被「待使用 / 使用中 / 已完成」预约覆盖的 30 分钟座位块数（已取消 / 已违约不计）。
 * 空自习室（capacity = 0）时 rate 为 0，由界面显示「无座位」，不用 0 值冒充「空闲」。
 */
export interface SeatUsageSlotRow {
  room_id: number
  room_name: string
  /** 时段桶，形如 `08:00-10:00`（左闭右开） */
  slot: string
  occupied: number
  capacity: number
  rate: number
}

/** 图 3 的一行：用户违约次数（由 `/dashboard/violation-top` 后端聚合） */
export interface ViolationTopEntry {
  user_id: number
  name: string
  student_no: string
  count: number
}

/** 图 3 的聚合结果：Top N 用户 + 统计区间内违约记录总数。 */
export interface ViolationTopResponse {
  items: ViolationTopEntry[]
  total_records: number
}

/** 审计日志（NFR-009）：只追加、只读；管理员查询。 */
export interface AuditLog {
  id: number
  operator_id: number | null
  action_type: string
  target_type: string
  target_id: number | null
  reason: string | null
  before_value: string | null
  after_value: string | null
  created_at: string
}

export interface StationMessage {
  id: number
  type: string
  title: string
  content: string
  related_type: string | null
  related_id: number | null
  is_read: boolean
  created_at: string
}

/** F05 个人学习数据中心：按预约使用日期（reserve_date）归组的一天统计。 */
export interface LearningStatsDaily {
  date: string
  /** 主动签到至主动签退的记录时长合计（秒）；无可靠样本时为 null（不是 0） */
  duration_seconds: number | null
  duration_sample_count: number
  completed_count: number
  auto_completed_count: number
  violated_count: number
  is_study_day: boolean
}

export interface LearningStatsSummary {
  duration_seconds: number | null
  duration_sample_count: number
  study_days: number
  completed_count: number
  auto_completed_count: number
  violated_count: number
  /** 已完成 ÷（已完成 + 已违约），0～1；分母为 0 时为 null */
  fulfillment_rate: number | null
}

export interface LearningStatsTopRoom {
  room_id: number | null
  room_name: string
  completed_count: number
  /** 占区间内全部已完成预约的比例（0～1） */
  share: number
}

/** GET /me/learning-stats 响应（仅 R-01 本人数据）。 */
export interface LearningStats {
  start_date: string
  end_date: string
  as_of: string
  duration_basis: 'recorded' | 'scheduled'
  summary: LearningStatsSummary
  daily: LearningStatsDaily[]
  top_rooms: LearningStatsTopRoom[]
}
