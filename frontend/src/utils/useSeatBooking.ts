/**
 * 预约座位页的状态机与取数（FR-013 查询 → FR-012 校验 → FR-010 创建）。
 *
 * 关键约定：
 * - 幂等键（BR-021）按「座位 + 日期 + 时段」这一个预约意图生成一次，并缓存在意图表里：
 *   关闭抽屉再打开同一意图会复用同一个键（重试即幂等，返回同一张预约单），
 *   换成另一个座位 / 时段才生成新键（新意图）。提交按钮点击时不会重新生成键。
 * - 筛选条件与已选座位都保存在本 composable 内，查询失败不会清空已选。
 *   若新筛选条件把已选座位排除，会主动清除选中并关闭抽屉，避免图上不可点但底部仍能提交。
 * - 时间判定以服务端为准（NFR-010）；此处的「已开始」「提前天数」等只是提交前的本地预估。
 */
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'

import { createReservation, listAvailableSeats } from '@/api/reservation'
import { listRooms } from '@/api/room'
import { getWaitlistSlotStatus, joinWaitlist } from '@/api/waitlist'
import type { BookingFilters, MatrixGroup, SubmitState, SubmitSuccess } from '@/components/booking/types'
import { useAuthStore } from '@/stores/auth'
import type { Area, Reservation, Room, Seat, WaitlistSlotStatus } from '@/types'
import {
  defaultSlotForDate,
  groupSeatsByArea,
  loadSlotAvailability,
  toBookingFailure,
} from '@/utils/bookingData'
import type { BookingFailure, JudgementItem } from '@/utils/bookingRules'
import {
  BOOKING_RULES,
  buildJudgements,
  ceilToStep,
  checkinWindow,
  dayOffsetFromToday,
  minutesToTimeText,
  mySlotUsage,
  occupancyText,
  parseTimeToMinutes,
  restrictUntilText,
  seatCellState,
  shortTime,
  timeRangeText,
  todayIso,
  userBlockReason,
} from '@/utils/bookingRules'
import { bookingDateOptions } from '@/utils/bookingRules'
import { useClock } from '@/utils/useClock'

const EMPTY_IDS: ReadonlySet<number> = new Set<number>()

function fallbackKey(): string {
  const bytes = new Uint8Array(16)
  globalThis.crypto?.getRandomValues?.(bytes)
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('')
}

/** 幂等键：优先 crypto.randomUUID()（BR-021 要求 8～64 位）。 */
export function createIdempotencyKey(): string {
  const uuid = globalThis.crypto?.randomUUID?.()
  return uuid ?? fallbackKey()
}

/**
 * 座位属性筛选（类型 / 插座 / 靠窗）。
 *
 * 这里只决定椅子是否“命中”筛选，不参与分区、桌子、椅子位置的计算；
 * 地图布局始终由完整座位集合生成，筛选不会让房间重新排布。
 */
function matchesSeatFilters(seat: Seat, filters: BookingFilters): boolean {
  return (
    (filters.seatType === '' || seat.seat_type === filters.seatType) &&
    (!filters.powerOnly || seat.has_power) &&
    (!filters.windowOnly || seat.near_window)
  )
}

export function useSeatBooking() {
  const clock = useClock()
  const auth = useAuthStore()

  const rooms = ref<Room[]>([])
  const seats = ref<Seat[]>([])
  const areas = ref<Area[]>([])
  const myReservations = ref<Reservation[]>([])
  const availableIds = ref<ReadonlySet<number> | null>(null)
  /** 该时段被场地临时关闭覆盖的座位（窗口结束后自动恢复） */
  const closedIds = ref<ReadonlySet<number>>(new Set<number>())
  const loading = ref(true)
  const loadError = ref<BookingFailure | null>(null)
  /** 候补排队（v0.2.0 工作线 B）：选座页时段候补状态；开关关闭时 enabled=false */
  const waitlistStatus = ref<WaitlistSlotStatus | null>(null)
  const waitlistJoining = ref(false)

  const filters = reactive<BookingFilters>({
    roomId: null,
    reserveDate: '',
    startTime: '',
    endTime: '',
    seatType: '',
    powerOnly: false,
    windowOnly: false,
  })

/** 我在当前时段已占的座位：座位图上标「我的」，也用于解释 C4 冲突从哪来 */
const mySeatIds = computed<readonly number[]>(() => {
  const start = parseTimeToMinutes(filters.startTime) ?? -1
  const end = parseTimeToMinutes(filters.endTime) ?? -1
  if (start < 0 || end <= start) return []
  const ids = new Set<number>()
  for (const item of myReservations.value) {
    if (item.status !== '待使用' && item.status !== '使用中') continue
    if (item.reserve_date !== filters.reserveDate) continue
    const itemStart = parseTimeToMinutes(item.start_time) ?? -1
    const itemEnd = parseTimeToMinutes(item.end_time) ?? -1
    if (itemStart < 0 || itemEnd <= itemStart) continue
    if (itemStart < end && start < itemEnd) ids.add(item.seat_id)
  }
  return [...ids]
})

const selectedSeatId = ref<number | null>(null)
const drawerVisible = ref(false)
const currentKey = ref('')
const submitState = ref<SubmitState>('idle')
const failure = ref<BookingFailure | null>(null)
const success = ref<SubmitSuccess | null>(null)
/** 自动切换日期 / 时段的内联提示；不用 toast，避免连续弹窗打扰 */
const autoNotice = ref('')

function setAutoNotice(text: string): void {
  autoNotice.value = text
}

function dismissAutoNotice(): void {
  autoNotice.value = ''
}

/** 本次会话已成功的提交，按意图键缓存，重新打开同一意图时仍显示「已提交」 */
const submitted = ref(new Map<string, SubmitSuccess>())
const intentKeys = new Map<string, string>()

/* ---------------------------------------------------------------- 派生量 */

const todayKey = computed(() => todayIso(clock.value))
const minuteTick = computed(() => Math.floor(clock.value.getTime() / 60_000))
const dateOptions = computed(() => bookingDateOptions(new Date(`${todayKey.value}T00:00:00`)))
const room = computed(() => rooms.value.find((item) => item.id === filters.roomId) ?? null)
const openTime = computed(() => shortTime(room.value?.open_time) || '08:00')
const closeTime = computed(() => shortTime(room.value?.close_time) || '22:00')
const seatTypes = computed(() => [...new Set(seats.value.map((seat) => seat.seat_type))])

/**
 * 时间选择器允许回看今天已经开始的时段（只读查看占用），因此不把当前时刻作为
 * 选择下限；真正提交时 C6 仍会拦截已开始时段。默认时段仍取下一个可预约刻度。
 */
const minStartTime = computed(() => {
  void minuteTick.value
  return minutesToTimeText(parseTimeToMinutes(openTime.value) ?? 8 * 60)
})

/** 今天所选时段是否已经开始：开始后地图仍可查看，但不能再提交预约。 */
const slotStarted = computed(() => {
  if (filters.reserveDate !== todayKey.value) return false
  const start = parseTimeToMinutes(filters.startTime)
  if (start === null) return false
  return start <= clock.value.getHours() * 60 + clock.value.getMinutes()
})

const usage = computed(() =>
    mySlotUsage(myReservations.value, filters.reserveDate, filters.startTime, filters.endTime),
)
const userBlock = computed(() => userBlockReason(usage.value))

/**
 * 占用情况是否可信。
 *
 * 服务端 `available-seats` 在「本人该时段已有预约」（C4）时直接返回空集合，
 * 空集合既可能是「全被别人约走」也可能是「本人冲突」，无法区分。
 * 这种情况下不把座位画成「已约」，改用「占用暂不显示」，只呈现资源状态。
 */
const occupancyKnown = computed(() => {
  const ids = availableIds.value
  if (ids === null) return false
  if (userBlock.value === 'C4' && ids.size === 0 && seats.value.length > 0) return false
  return true
})

/**
 * 命中当前筛选的座位：只用于“可约 / 命中”统计与空状态，
 * 不参与地图布局。地图始终使用完整 `seats` 集合。
 */
const matchedSeats = computed(() =>
  seats.value.filter((seat) => matchesSeatFilters(seat, filters)),
)
const matchedSeatIds = computed(
  () => new Set(matchedSeats.value.map((seat) => seat.id)),
)

/*
 * 日期条余量：把「同一自习室、同一时段、另外 7 天」的可约座位也取回来，
 * 用户不用逐个点开日期才知道哪天有位。8 个日期并发 3 路，失败只影响那一天（记 null）。
 * 只在换自习室或改时段时重取——座位类型 / 插座 / 靠窗是本地的筛选，不额外请求。
 */
const dateFreeSeats = ref<Map<string, ReadonlySet<number>>>(new Map<string, ReadonlySet<number>>())
const dateLoading = ref(false)
let dateSeq = 0

async function loadDateAvailability(): Promise<void> {
  const roomId = filters.roomId
  if (roomId === null) {
    dateFreeSeats.value = new Map()
    return
  }
  const token = (dateSeq += 1)
  const dates = dateOptions.value.map((item) => item.value)
  const startTime = filters.startTime
  const endTime = filters.endTime
  const collected = new Map<string, ReadonlySet<number>>()
  let cursor = 0
  dateLoading.value = true
  const worker = async (): Promise<void> => {
    while (cursor < dates.length) {
      const reserveDate = dates[cursor]
      cursor += 1
      try {
        const seatsFree = await listAvailableSeats({
          room_id: roomId,
          reserve_date: reserveDate,
          start_time: startTime,
          end_time: endTime,
          include_conflict: true,
        })
        collected.set(reserveDate, new Set(seatsFree.map((seat) => seat.id)))
      } catch {
        collected.set(reserveDate, new Set<number>())
      }
    }
  }
  await Promise.all([worker(), worker(), worker()])
  // 期间又换了条件：这批结果已过期，丢掉
  if (token !== dateSeq) return
  dateFreeSeats.value = collected
  dateLoading.value = false
}

/** 每个日期在当前筛选下的可约数量；`null` = 还没取到，`-1` = 这个时段已经过去 */
const dateCounts = computed<Record<string, number | null>>(() => {
  const counts: Record<string, number | null> = {}
  const free = dateFreeSeats.value
  const today = todayKey.value
  const endMinutes = parseTimeToMinutes(filters.endTime) ?? 22 * 60
  const now = clock.value
  const nowMinutes = now.getHours() * 60 + now.getMinutes()
  for (const option of dateOptions.value) {
    // 今天但时段已经结束：写 0 会显示成「已满」，会误导成「都约满了」
    if (option.value === today && nowMinutes >= endMinutes) {
      counts[option.value] = -1
      continue
    }
    const ids = free.get(option.value)
    counts[option.value] = ids === undefined
      ? null
      : seats.value.filter((seat) => ids.has(seat.id) && matchesSeatFilters(seat, filters)).length
  }
  return counts
})

const groups = computed<MatrixGroup[]>(() => {
  const ids = availableIds.value
  if (ids === null) return []
  return groupSeatsByArea(seats.value).map((group) => ({
    key: group.key,
    title: group.title,
    note: group.note,
    cells: group.seats.map((seat) => ({
      seat,
      state: seatCellState(seat, ids, occupancyKnown.value, closedIds.value),
      occupancy: occupancyText(seat, ids, occupancyKnown.value, closedIds.value),
      matched: matchedSeatIds.value.has(seat.id),
    })),
}))
})

/**
 * 筛选条件变化后，如果当前选中的座位不再命中，清掉选中并关闭抽屉。
 * 否则会出现“图上已经淡显不可点，底部操作条却还能提交”的不一致。
 */
watch(matchedSeatIds, (ids) => {
  const current = selectedSeatId.value
  if (current === null || ids.has(current)) return
  selectedSeatId.value = null
  drawerVisible.value = false
  failure.value = null
})

const freeCount = computed(() => {
  const ids = availableIds.value
  if (ids === null || !occupancyKnown.value) return 0
  return matchedSeats.value.filter(
    (seat) => seatCellState(seat, ids, true, closedIds.value) === 'free',
  ).length
})

const selectedSeat = computed(
  () => seats.value.find((seat) => seat.id === selectedSeatId.value) ?? null,
)

const selectedAreaTitle = computed(() => {
  const hit = groups.value.find((group) =>
      group.cells.some((cell) => cell.seat.id === selectedSeatId.value),
  )
  return hit?.title ?? '—'
})

const staleReason = computed(() =>
    selectedSeatId.value !== null && selectedSeat.value === null
    ? '已选座位不属于当前筛选的自习室，请重新选择后再提交。'
    : '',
)

const judgements = computed<JudgementItem[]>(() => {
  const seat = selectedSeat.value
  const currentRoom = room.value
  if (!seat || !currentRoom) return []
  return buildJudgements({
    seat,
    room: currentRoom,
    reserveDate: filters.reserveDate,
    startTime: filters.startTime,
    endTime: filters.endTime,
    availableIds: availableIds.value,
    usage: usage.value,
    accountStatus: auth.user?.account_status ?? '正常',
    restrictUntil: restrictUntilText(
      failure.value?.restrictUntil || auth.user?.restrict_until || '',
    ),
    dayOffset: dayOffsetFromToday(clock.value, filters.reserveDate),
    now: clock.value,
  })
})

const canSubmit = computed(
  () =>
    submitState.value === 'idle' &&
    selectedSeat.value !== null &&
    staleReason.value === '' &&
    judgements.value.length > 0 &&
    judgements.value.every((item) => item.state === 'pass'),
)

const summary = computed(() => {
  const label =
    dateOptions.value.find((item) => item.value === filters.reserveDate)?.label ??
    filters.reserveDate
  return `${room.value?.name ?? '—'} · ${label} · ${timeRangeText(filters.startTime, filters.endTime)}`
})

const hint = computed(() => {
  if (loadError.value) return ''
  if (slotStarted.value) return '该时段已开始 · 仅供查看占用'
  if (userBlock.value) return ''
  return `可约 ${freeCount.value} / ${matchedSeats.value.length} 座`
})

const blockedHint = computed(() => {
  const block = userBlock.value
  if (block === null) return ''
  if (block === 'C4') {
    const conflict = usage.value.conflict
    return `${timeRangeText(conflict?.start_time ?? '', conflict?.end_time ?? '')} 已有预约，同一时段只能约一个座位。`
  }
  return `今天已有 ${usage.value.dailyCount} 条预约（每人每天最多 ${BOOKING_RULES.dailyLimit} 条），换个日期再约。`
})

/* ---------------------------------------------------------------- 取数 */

/**
 * 默认时段：在「按日期取默认时段」的基础上，顺延跳过本人已有的有效预约（C4），
 * 否则「重置」会把用户带回一个必然撞上自己的时段，只能看到「该时段不可预约」。
 */
function defaultSlotAvoidingSelf(): { startTime: string; endTime: string } {
  const close = parseTimeToMinutes(closeTime.value) ?? 22 * 60
  let slot = defaultSlotForDate(room.value, filters.reserveDate, clock.value)
  for (let attempt = 0; attempt < 4; attempt += 1) {
    const mine = mySlotUsage(
      myReservations.value,
      filters.reserveDate,
      slot.startTime,
      slot.endTime,
    )
    const conflictEnd = mine.conflict ? parseTimeToMinutes(mine.conflict.end_time) : null
    if (conflictEnd === null || conflictEnd + 60 > close) break
    slot = {
      startTime: minutesToTimeText(conflictEnd),
      endTime: minutesToTimeText(Math.min(conflictEnd + 120, close)),
    }
  }
  return slot
}

/** 明天的 ISO 日期（今天已无可预约时段时用于顺延默认日期）。 */
function nextIsoDate(iso: string): string {
  const next = new Date(`${iso}T00:00:00`)
  next.setDate(next.getDate() + 1)
  return `${next.getFullYear()}-${String(next.getMonth() + 1).padStart(2, '0')}-${String(
    next.getDate(),
  ).padStart(2, '0')}`
}

/**
 * 今天是否还剩可预约时段：把「当前时刻向上取整到粒度」当作最早可选的开始时间，
 * 它再放一个最小粒度仍不超过闭馆时间，今天才算还可约。
 * 例：闭馆 22:00、粒度 5 分钟时，21:55 是今天最后一个可选的开始时间。
 */
function todayHasSlotLeft(): boolean {
  const open = parseTimeToMinutes(openTime.value) ?? 8 * 60
  const close = parseTimeToMinutes(closeTime.value) ?? 22 * 60
  const now = clock.value
  /* +1 分钟：正好落在 5 分钟刻度时，这个时刻已经开始，可选的起点要往后一格 */
  const aligned = ceilToStep(Math.max(open, now.getHours() * 60 + now.getMinutes() + 1))
  return aligned + BOOKING_RULES.granularity <= close
}

/**
 * 今天已过最后一个可选的开始时间时，把默认日期顺延到明天。
 *
 * 否则页面一进来就落在「该时段已经开始，不能预约」上：座位列表为空，
 * 依赖座位数据的筛选（座位类型、可约数量）也跟着一起变空。
 */
function shiftDateIfTodayOver(): boolean {
  if (filters.reserveDate !== todayKey.value || todayHasSlotLeft()) return false
  filters.reserveDate = nextIsoDate(todayKey.value)
  return true
}

/** 默认时段：今天还可约就沿用「当前时刻对齐」，否则顺延到明天。返回是否顺延。 */
function applyDefaultSlot(): boolean {
  const shifted = shiftDateIfTodayOver()
  const slot = defaultSlotAvoidingSelf()
  filters.startTime = slot.startTime
  filters.endTime = slot.endTime
  return shifted
}

function applyDefaults(): boolean {
  const first = rooms.value[0] ?? null
  filters.roomId = first?.id ?? null
  filters.reserveDate = todayIso(clock.value)
  filters.seatType = ''
  filters.powerOnly = false
  filters.windowOnly = false
  return applyDefaultSlot()
}

function validationError(): string | null {
  if (filters.roomId === null) return '请先选择自习室'
  if (!filters.reserveDate) return '请选择预约日期'
  const start = parseTimeToMinutes(filters.startTime)
  const end = parseTimeToMinutes(filters.endTime)
  if (start === null || end === null) return '请选择开始时间与结束时间'
  if (end <= start) return '结束时间必须晚于开始时间'
  if (end - start > BOOKING_RULES.maxHours * 60) {
    return `单次预约时长不能超过 ${BOOKING_RULES.maxHours} 小时`
  }
  if (start % BOOKING_RULES.granularity !== 0 || end % BOOKING_RULES.granularity !== 0) {
    return `预约时间须以 ${BOOKING_RULES.granularity} 分钟为粒度，须落在 ${BOOKING_RULES.granularity} 分钟刻度上`
  }
  const offset = dayOffsetFromToday(clock.value, filters.reserveDate)
  if (offset < 0) return '不能预约已经过去的日期'
  if (offset > BOOKING_RULES.advanceDays) {
    return `最多只能提前 ${BOOKING_RULES.advanceDays} 天预约`
  }
  /*
   * 已开始的时段不在这里拦截：查询接口可以只读返回该时段的占用情况，
   * 让用户仍能看到地图。C6 会把「已开始」判为不可提交，见 buildJudgements。
   */
  return null
}

/** 查询轮次：切换自习室 / 时段会连发多次，回来的顺序未必与发出的顺序一致。 */
let querySeq = 0

/** 当前筛选时段键：回来时用它判断候补状态是否已过期。 */
function waitlistCombo(): string {
  return [filters.roomId ?? 0, filters.reserveDate, filters.startTime, filters.endTime].join('|')
}

let waitlistPollTimer: ReturnType<typeof setInterval> | null = null
const WAITLIST_POLL_MS = 5_000

/** 取当前时段的候补状态（是否开启 / 是否满员 / 我的排位或优先资格）；失败静默。 */
async function loadWaitlistStatus(): Promise<void> {
  if (filters.roomId === null || !filters.reserveDate || !filters.startTime || !filters.endTime) {
    waitlistStatus.value = null
    return
  }
  const combo = waitlistCombo()
  try {
    const data = await getWaitlistSlotStatus({
      room_id: filters.roomId,
      reserve_date: filters.reserveDate,
      start_time: filters.startTime,
      end_time: filters.endTime,
    })
    if (waitlistCombo() !== combo) return
    waitlistStatus.value = data
  } catch {
    if (waitlistCombo() === combo) waitlistStatus.value = null
  }
}

/**
 * 候补状态轮询（等待释放期间无需手动刷新）：
 * - 变为「优先中」或优先资格结束（已兑现/过期/顺延）→ 重查座位可用性；
 * - 他人原本被 409 拦截，候补优先解除后 → 自动恢复查询。
 */
async function pollWaitlist(): Promise<void> {
  if (typeof document !== 'undefined' && document.hidden) return
  const previous = waitlistStatus.value?.my_entry ?? null
  const wasPriority = previous?.status === '优先中'
  const wasBlocked = loadError.value?.code === 'WAITLIST_PRIORITY_HOLD'
  await loadWaitlistStatus()
  const current = waitlistStatus.value?.my_entry ?? null
  const hasPriority = current?.status === '优先中'
  const priorityChanged =
    (hasPriority && current?.id !== previous?.id) || (wasPriority && !hasPriority)
  const blockCleared =
    wasBlocked &&
    waitlistStatus.value?.enabled === true &&
    waitlistStatus.value?.full === false
  if (priorityChanged || blockCleared) {
    await query(true)
  }
}

/** 满员时加入候补；成功后刷新排位。 */
async function joinWaitlistAction(): Promise<void> {
  if (filters.roomId === null || waitlistJoining.value) return
  waitlistJoining.value = true
  try {
    await joinWaitlist({
      room_id: filters.roomId,
      reserve_date: filters.reserveDate,
      start_time: filters.startTime,
      end_time: filters.endTime,
    })
    ElMessage.success('已加入候补，座位释放后将按顺序通知')
    await loadWaitlistStatus()
  } catch {
    // 失败提示由请求拦截器统一给出（如未满员 / 功能未开启）
  } finally {
    waitlistJoining.value = false
  }
}

/**
 * 校验不通过时**不再发请求**，但要保证界面不卡在「正在查询…」：
 * 之前只弹一条会消失的 toast，`loading` 留在 true，页面就永远转圈（收口轮修掉）。
 * 这里把原因同时写进 `loadError`，让错误块常驻显示，并提供重试入口。
 */
/**
 * 自动刷新：日期 / 时段 / 类型 / 只有电源 这些筛选项决定「看哪个时段的座位」，
 * 改完不必再点按钮。400ms 防抖把「改开始时间 → 结束时间被自动收敛」这类连击合并成一次请求；
 * `autoReady` 保证首屏 bootstrap（含默认时段顺延）期间不会被监听器打断。
 */
let autoTimer: ReturnType<typeof setTimeout> | null = null
let autoReady = false

watch(
  () =>
    [
      filters.roomId,
      filters.reserveDate,
      filters.startTime,
      filters.endTime,
      filters.seatType,
      filters.powerOnly,
      filters.windowOnly,
    ].join('|'),
  () => {
    if (!autoReady) return
    if (autoTimer) clearTimeout(autoTimer)
    autoTimer = setTimeout(() => {
      autoTimer = null
      void query()
    }, 400)
  },
)

/** 最近一次真正发出的查询：用于把「显式查询」和随后的防抖自动刷新合并成一次 */
let lastQueryKey = ''
let lastQueryAt = 0

/*
 * 日期条余量只在「自习室 / 时段」变化时重取；换日期不重取（那 8 个数字是一样的）。
 * 与主查询同一个 400ms 节奏，避免连改开始时间时打出两批请求。
 */
let dateTimer: ReturnType<typeof setTimeout> | null = null
watch(
  () => [filters.roomId, filters.startTime, filters.endTime].join('|'),
  () => {
    if (!autoReady) return
    if (dateTimer) clearTimeout(dateTimer)
    dateTimer = setTimeout(() => {
      dateTimer = null
      void loadDateAvailability()
    }, 400)
  },
)

async function query(force = false) {
  // 换馆 / 换日期时 applyRoomChange() 会先发一次 query()，Vue 之后才把对应的 watch 排进队列，
  // 所以这里清定时器清不掉它——同一条件会在 400ms 后再发一次一模一样的请求。
  // 改成按「条件 + 时间窗」去重：同一组条件 800ms 内只发一次；手动刷新传 force 绕过。
  const key = [
    filters.roomId,
    filters.reserveDate,
    filters.startTime,
    filters.endTime,
    filters.seatType,
    filters.powerOnly,
    filters.windowOnly,
  ].join('|')
  if (!force && key === lastQueryKey && Date.now() - lastQueryAt < 800) {
    if (autoTimer) {
      clearTimeout(autoTimer)
      autoTimer = null
    }
    return
  }
  lastQueryKey = key
  lastQueryAt = Date.now()
  if (autoTimer) {
    clearTimeout(autoTimer)
    autoTimer = null
  }
  const problem = validationError()
  if (problem) {
    loading.value = false
    loadError.value = {
      kind: 'rule',
      message: problem,
      judgement: null,
      code: 'INVALID_SLOT',
      rule: '',
      restrictUntil: '',
    }
    ElMessage.warning(problem)
    return
  }
  if (filters.roomId === null) {
    loading.value = false
    return
  }
  loading.value = true
  loadError.value = null
  const seq = (querySeq += 1)
  try {
    const data = await loadSlotAvailability(
      filters.roomId,
      filters.reserveDate,
      filters.startTime,
      filters.endTime,
    )
    // 期间用户又换了自习室 / 时段：本次结果已过期，丢弃，避免旧馆座位盖住新馆
    if (seq !== querySeq) return
    seats.value = data.seats
    areas.value = data.areas
    availableIds.value = data.availableIds
    closedIds.value = data.closedIds
    myReservations.value = data.myReservations
    void loadWaitlistStatus()
  } catch (error) {
    if (seq !== querySeq) return
    // 失败不清空已选条件：filters 与 selectedSeatId 保持原值
    availableIds.value = null
    closedIds.value = new Set<number>()
    loadError.value = toBookingFailure(error)
    // 候补优先资格期间他人选座会返回 409：仍取一次候补状态，用于展示「候补优先中」
    void loadWaitlistStatus()
  } finally {
    if (seq === querySeq) loading.value = false
  }
}

async function bootstrap() {
  try {
    // 学生视角只看启用的自习室：停用是「这间暂时不开放预约」，不该出现在切换条里，
    // 更不该选中后把整页变成「查询失败 · 该自习室已停用」的错误态。
    rooms.value = (await listRooms()).filter((item) => item.enabled !== false)
  } catch (error) {
    loadError.value = toBookingFailure(error)
    loading.value = false
    return
  }
  autoNotice.value = ''
  if (applyDefaults()) setAutoNotice('今天已无可预约时段，已自动切到明天')
  await query()
  // 首屏默认时段若与本人既有有效预约重叠（C4），自动顺延到冲突结束之后，
  // 否则用户一进页面就只看到「该时段不可预约」而看不到座位矩阵。
  if (userBlock.value === 'C4') {
    await findAlternative()
    setAutoNotice('默认时段已被占用，已自动改选到下一个可用时段')
  }
  autoReady = true
  // 首屏就把日期条上另外几天的余量取回来，用户不必逐个点开才知道哪天有位
  void loadDateAvailability()
}

function resetFilters() {
  autoNotice.value = ''
  if (applyDefaults()) setAutoNotice('今天已无可预约时段，已自动切到明天')
  void query()
}

/**
 * 换自习室后自动刷新。
 *
 * 座位集合、占用情况、开放时间都随自习室变，所以这里一次做完三件事：
 * 1. 把时段收进新馆的开放时间（否则会留下必然失败的组合）；
 * 2. 清空已选座位并关掉抽屉——旧座位属于旧馆，留着会让提交指向别的自习室；
 * 3. 立即按新自习室重新取数，用户不必再点一次「查询」才看到新馆的座位矩阵。
 */
function applyRoomChange() {
  autoNotice.value = ''
  const shifted = shiftDateIfTodayOver()
  const open = parseTimeToMinutes(openTime.value) ?? 8 * 60
  const close = parseTimeToMinutes(closeTime.value) ?? 22 * 60
  const start = parseTimeToMinutes(filters.startTime)
  const end = parseTimeToMinutes(filters.endTime)
  if (start === null || end === null || start < open || end > close || end <= start) {
    const slot = defaultSlotAvoidingSelf()
    filters.startTime = slot.startTime
    filters.endTime = slot.endTime
  }
  selectedSeatId.value = null
  drawerVisible.value = false
  if (shifted) setAutoNotice('今天已无可预约时段，已自动切到明天')
  void query()
}

/** 换回今天时若原时段已过，自动收敛到下一个可预约时段。 */
function applyDateChange() {
  autoNotice.value = ''
  if (filters.reserveDate !== todayKey.value) return
  // 今天已经过了最后一个可选的开始时间：顺延到明天，而不是留一个必然失败的时段
  if (applyDefaultSlot()) {
    setAutoNotice('今天已无可预约时段，已自动切到明天')
    return
  }
  const now = clock.value
  const start = parseTimeToMinutes(filters.startTime)
  if (start !== null && start <= now.getHours() * 60 + now.getMinutes()) {
    const slot = defaultSlotAvoidingSelf()
    filters.startTime = slot.startTime
    filters.endTime = slot.endTime
  }
}

/* ---------------------------------------------------------------- 提交意图 */

function intentCombo(): string {
  return [selectedSeatId.value ?? 0, filters.reserveDate, filters.startTime, filters.endTime].join('|')
}

/** 同一意图只生成一次幂等键；重试沿用原键（幂等），换座位 / 时段才换键。 */
function syncIntent() {
  const combo = intentCombo()
  if (!intentKeys.has(combo)) intentKeys.set(combo, createIdempotencyKey())
  currentKey.value = intentKeys.get(combo) ?? ''
  const done = submitted.value.get(combo) ?? null
  success.value = done
  submitState.value = done ? 'submitted' : 'idle'
  if (!done) failure.value = null
}

function openSeat(seat: Seat) {
  selectedSeatId.value = seat.id
  syncIntent()
  drawerVisible.value = true
}

async function submit() {
  const seat = selectedSeat.value
  if (!seat || submitState.value !== 'idle') return
  submitState.value = 'submitting'
  failure.value = null
  try {
    const created = await createReservation({
      seat_id: seat.id,
      reserve_date: filters.reserveDate,
      start_time: filters.startTime,
      end_time: filters.endTime,
      idempotency_key: currentKey.value,
    })
  const info: SubmitSuccess = {
    id: created.id,
    seatText: `${room.value?.name ?? ''} · ${seat.seat_no}`,
    reserveDate: created.reserve_date,
    startTime: created.start_time,
    endTime: created.end_time,
    window: checkinWindow(created.reserve_date, created.start_time),
  }
    submitted.value.set(intentCombo(), info)
    success.value = info
    submitState.value = 'submitted'
    ElMessage.success('预约提交成功')
    // 成功后不重新拉「可预约座位」：服务端会把本人冲突（C4）一起算进去，
    // 结果是一张「全空」的座位表，用户就看不到其它座位的状态了。
    // 这里只把刚约到的这个座位从可约集合里去掉，并把自己这条预约并入 myReservations，
    // 座位矩阵与「该时段已被预约」的展示保持可用；换筛选条件时再整体重查。
    if (availableIds.value) {
      const next = new Set(availableIds.value)
      next.delete(seat.id)
      availableIds.value = next
    }
    myReservations.value = [...myReservations.value, created]
    // 候补持有人下单成功后资格已兑现：刷新页面的候补状态
    void loadWaitlistStatus()
  } catch (error) {
    failure.value = toBookingFailure(error)
    submitState.value = 'idle'
  }
}

/** 只要「本人时段占用 / 每日次数」这类用户级条件成立，界面就不再显示座位矩阵。 */
async function findAlternative() {
  if (slotStarted.value) {
    const slot = defaultSlotAvoidingSelf()
    filters.startTime = slot.startTime
    filters.endTime = slot.endTime
    await query()
    return
  }
  const conflict = usage.value.conflict
  if (userBlock.value === 'C4' && conflict) {
    const close = parseTimeToMinutes(closeTime.value) ?? 22 * 60
    const start = parseTimeToMinutes(conflict.end_time) ?? 0
    if (start + 60 <= close) {
      filters.startTime = minutesToTimeText(start)
      filters.endTime = minutesToTimeText(Math.min(start + 120, close))
      await query()
      return
    }
  }
  const options = dateOptions.value
  const index = options.findIndex((item) => item.value === filters.reserveDate)
  const next = options[Math.min(index + 1, options.length - 1)]
  if (next && next.value !== filters.reserveDate) filters.reserveDate = next.value
  const slot = defaultSlotAvoidingSelf()
  filters.startTime = slot.startTime
  filters.endTime = slot.endTime
  await query()
}

watch(
  () => [selectedSeatId.value, filters.reserveDate, filters.startTime, filters.endTime].join('|'),
  () => {
    if (drawerVisible.value) syncIntent()
  },
)

onMounted(() => {
  // 刷新账户状态，保证 C5（用户资格）用的是服务端当前值
  void auth.fetchMe().catch(() => undefined)
  void bootstrap()
  // 候补状态每 5 秒轮询一次：被授予优先资格 / 资格结束 / 他人封锁解除时自动刷新
  waitlistPollTimer = setInterval(() => {
    void pollWaitlist()
  }, WAITLIST_POLL_MS)
})

onBeforeUnmount(() => {
  // 切页时取消尚未触发的防抖查询，并让在途查询结果作废（querySeq 比对）
  if (autoTimer) {
    clearTimeout(autoTimer)
    autoTimer = null
  }
  if (waitlistPollTimer) {
    clearInterval(waitlistPollTimer)
    waitlistPollTimer = null
  }
  querySeq += 1
})

return {
  // 数据
  rooms,
  seats,
  areas,
  filters,
  loading,
  loadError,
  // 派生
  dateOptions,
  dateCounts,
  dateLoading,
  room,
  openTime,
  closeTime,
  seatTypes,
  minStartTime,
  groups,
  freeCount,
  visibleCount: computed(() => matchedSeats.value.length),
  userBlock,
  blockedHint,
  summary,
  hint,
  slotStarted,
  occupancyKnown,
  mySeatIds,
  // 抽屉
  drawerVisible,
  selectedSeat,
  selectedSeatId,
  selectedAreaTitle,
  staleReason,
  judgements,
  canSubmit,
  submitState,
  failure,
  success,
  autoNotice,
  dismissAutoNotice,
  // 行为
  query,
  resetFilters,
  applyRoomChange,
  applyDateChange,
  openSeat,
  submit,
  findAlternative,
  // 候补排队（v0.2.0 工作线 B）
  waitlistStatus,
  waitlistJoining,
  joinWaitlist: joinWaitlistAction,
  refreshWaitlist: loadWaitlistStatus,
  availableEmpty: computed(
    () => availableIds.value !== null && occupancyKnown.value && freeCount.value === 0,
  ),
  emptyIds: EMPTY_IDS,
}
}

