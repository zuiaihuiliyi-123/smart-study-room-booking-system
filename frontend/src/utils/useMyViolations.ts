/**
 * 「我的违约」页状态机（FR-032 违约记录查询 + FR-044 账户状态 + FR-024 违约申诉）。
 *
 * 口径来源：
 * - BR-009：累计**有效**违约次数达到 **3 次**触发限制；BR-010：限制 **7 天**后自动解除。
 * - FR-024：学生本人可在违约记录产生后 7 天内申诉 1 次；管理员通过后撤销违约并
 *   显式重算有效违约次数，低于阈值 3 次时解除自动限制。
 * - 学生只能查本人的违约记录（BR-018），也**不得看到他人姓名与学号**（NFR-006），
 *   因此「登记人」一列对手动违约只显示操作者编号，不显示管理员姓名。
 *
 * 预计解除时间取 `CurrentUser.restrict_until`（仅自动限制有该时间）。
 * 管理员手动限制不会到期自动解除，该字段为 null，页面明确说明须由管理员解除，
 * 不自行推算日期。
 */
import { computed, ref } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'

import {
  listMyViolationAppeals,
  listMyViolations,
  submitViolationAppeal,
} from '@/api/violation'
import { useAuthStore } from '@/stores/auth'
import type { Reservation, Violation, ViolationAppeal } from '@/types'
import {
  fetchAllMyReservations,
  loadSeatDirectory,
  seatDisplayName,
  toBookingFailure,
  type SeatRef,
} from '@/utils/bookingData'
import { BOOKING_RULES, timeRangeText, restrictUntilText } from '@/utils/bookingRules'
import { parseFocusId } from '@/utils/messageLinks'
import { useClock } from '@/utils/useClock'
import { appealActionText, appealEligibility } from '@/utils/violationAppeal'

export function useMyViolations() {
  const route = useRoute()
  const auth = useAuthStore()
  /** 每分钟刷新一次申诉窗口判定（7 天窗口无需秒级精度） */
  const now = useClock(60_000)

  const items = ref<Violation[]>([])
  const total = ref(0)
  const page = ref(1)
  const pageSize = ref(10)
  const loading = ref(true)
  const errorMessage = ref('')
  const refreshing = ref(false)
  const focusId = ref<number | null>(parseFocusId(route.query.focus))
  const directory = ref<Map<number, SeatRef> | null>(null)
  const reservations = ref<Map<number, Reservation>>(new Map())

  /** FR-024：本人申诉记录与处理结果 */
  const appeals = ref<ViolationAppeal[]>([])
  const appealsLoading = ref(true)
  const appealsError = ref('')

  /** FR-024：提交申诉弹窗状态 */
  const appealDialogVisible = ref(false)
  const appealTarget = ref<Violation | null>(null)
  const appealSubmitting = ref(false)

  const threshold = BOOKING_RULES.violationThreshold
  const appealDays = BOOKING_RULES.appealDays
  const count = computed(() => auth.user?.violation_count ?? 0)
  const remaining = computed(() => Math.max(0, threshold - count.value))
  const percent = computed(() => Math.min(100, Math.round((count.value / threshold) * 100)))
  /** 接近阈值变色：达到阈值 → 红；差 1 次 → 黄；其余 → 绿 */
  const tone = computed<'ok' | 'warn' | 'danger'>(() => {
    if (count.value >= threshold) return 'danger'
    return count.value >= threshold - 1 ? 'warn' : 'ok'
  })
  const progressStatus = computed<'success' | 'warning' | 'exception'>(() => {
    if (tone.value === 'danger') return 'exception'
    return tone.value === 'warn' ? 'warning' : 'success'
  })
  const accountStatus = computed(() => auth.user?.account_status ?? '—')
  const restricted = computed(() => accountStatus.value === '受限')
  const disabled = computed(() => accountStatus.value === '停用')
  const restrictUntil = computed(() => restrictUntilText(auth.user?.restrict_until ?? ''))

  function reservationLabel(reservationId: number): string {
    const record = reservations.value.get(reservationId)
    if (!record) return `预约单 #${reservationId}`
    return `#${record.id} · ${record.reserve_date} ${timeRangeText(
      record.start_time,
      record.end_time,
    )} · ${seatDisplayName(directory.value, record.seat_id)}`
  }

  /** NFR-006：不展示他人姓名，只显示操作者编号。 */
  function operatorLabel(item: Violation): string {
    return item.operator_id === null ? '系统自动记录' : `管理员 #${item.operator_id}`
  }

  /** FR-024：某条记录当前是否可申诉（界面预检，最终以服务端为准）。 */
  function canAppeal(item: Violation): boolean {
    return appealEligibility(item, now.value).eligible
  }

  /** 行内提示：可申诉时给出截止时间，不可申诉时给出原因。 */
  function appealHint(item: Violation): string {
    return appealEligibility(item, now.value).reason
  }

  function appealAction(item: Violation): string {
    return appealActionText(item)
  }

  async function load(): Promise<void> {
    loading.value = true
    errorMessage.value = ''
    try {
      const result = await listMyViolations({ page: page.value, page_size: pageSize.value })
      items.value = result.items
      total.value = result.total
    } catch (caught) {
      errorMessage.value = toBookingFailure(caught).message
      items.value = []
      total.value = 0
    } finally {
      loading.value = false
    }
  }

  /** 申诉记录与处理结果：失败不阻塞违约记录本身的展示。 */
  async function loadAppeals(): Promise<void> {
    appealsLoading.value = true
    appealsError.value = ''
    try {
      const result = await listMyViolationAppeals({ page: 1, page_size: 50 })
      appeals.value = result.items
    } catch (caught) {
      appealsError.value = toBookingFailure(caught).message
      appeals.value = []
    } finally {
      appealsLoading.value = false
    }
  }

  /** 关联预约与座位目录：只为把 `reservation_id` 渲染成人能读的一行，失败可降级。 */
  async function loadContext(): Promise<void> {
    if (directory.value === null) {
      directory.value = await loadSeatDirectory().catch(() => null)
    }
    try {
      const list = await fetchAllMyReservations()
      reservations.value = new Map(list.map((item) => [item.id, item]))
    } catch {
      reservations.value = new Map()
    }
  }

  async function bootstrap(): Promise<void> {
    await Promise.all([
      load(),
      loadAppeals(),
      loadContext(),
      auth.fetchMe().catch(() => undefined),
    ])
  }

  /** 刷新按钮：同时刷新账户状态（管理员审核申诉后违约次数与账户状态会变化）。 */
  async function refresh(): Promise<void> {
    refreshing.value = true
    try {
      await bootstrap()
    } finally {
      refreshing.value = false
    }
  }

  function openAppeal(item: Violation): void {
    const info = appealEligibility(item, now.value)
    if (!info.eligible) {
      ElMessage.warning(info.reason)
      return
    }
    appealTarget.value = item
    appealDialogVisible.value = true
  }

  async function submitAppeal(reason: string): Promise<boolean> {
    const target = appealTarget.value
    if (target === null) return false
    const cleaned = reason.trim()
    if (cleaned === '') {
      ElMessage.warning('请填写申诉理由')
      return false
    }
    appealSubmitting.value = true
    try {
      await submitViolationAppeal(target.id, { reason: cleaned })
      ElMessage.success(`违约记录 #${target.id} 的申诉已提交，等待管理员审核`)
      appealDialogVisible.value = false
      appealTarget.value = null
      await bootstrap()
      return true
    } catch (caught) {
      ElMessage.error(toBookingFailure(caught).message)
      return false
    } finally {
      appealSubmitting.value = false
    }
  }

  function onPageChange(next: number): void {
    page.value = next
    focusId.value = null
    void load()
  }

  function onPageSizeChange(next: number): void {
    pageSize.value = next
    page.value = 1
    void load()
  }

  return {
    items,
    total,
    page,
    pageSize,
    loading,
    refreshing,
    errorMessage,
    focusId,
    threshold,
    appealDays,
    count,
    remaining,
    percent,
    tone,
    progressStatus,
    accountStatus,
    restricted,
    disabled,
    restrictUntil,
    appeals,
    appealsLoading,
    appealsError,
    appealDialogVisible,
    appealTarget,
    appealSubmitting,
    reservationLabel,
    operatorLabel,
    canAppeal,
    appealHint,
    appealAction,
    load,
    loadAppeals,
    refresh,
    bootstrap,
    openAppeal,
    submitAppeal,
    onPageChange,
    onPageSizeChange,
  }
}
