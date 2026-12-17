/**
 * 「违约申诉审核」页状态机（FR-024）。
 *
 * 队列口径：默认进入「待审核」队列（管理员的实际工作队列），可切换到已通过 / 已驳回 / 全部；
 * 另可按学号、申诉提交时间区间筛选。
 *
 * 审核动作：
 * - 已通过：撤销该条违约 → 显式重算学生累计有效违约次数 → 低于阈值 3 次时解除自动限制
 *   （管理员手动限制不受影响）；
 * - 已驳回：违约记录与违约次数保持不变；
 * - 两种结果都要求填写审核说明，同步给学生并写入审计日志。
 */
import { ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'

import { handleViolationAppeal, listAllViolationAppeals } from '@/api/violation'
import type { ViolationAppeal } from '@/types'
import {
  invalidateAdminDirectory,
  loadAdminDirectory,
  type AdminDirectory,
} from '@/utils/adminData'
import { toBookingFailure } from '@/utils/bookingData'
import { BOOKING_RULES } from '@/utils/bookingRules'
import { useAdminScope } from '@/utils/useAdminScope'

export type AppealStatusFilter = '待审核' | '已通过' | '已驳回' | '全部'
export type AppealDecision = '已通过' | '已驳回'

export function useViolationAppealManage() {
  const scope = useAdminScope()

  const directory = ref<AdminDirectory | null>(null)
  const items = ref<ViolationAppeal[]>([])
  const total = ref(0)
  const loading = ref(true)
  const refreshing = ref(false)
  const errorMessage = ref('')

  const statusFilter = ref<AppealStatusFilter>('待审核')
  const dateRange = ref<string[]>([])
  const studentNo = ref('')
  const page = ref(1)
  const pageSize = ref(20)

  const detailVisible = ref(false)
  const detail = ref<ViolationAppeal | null>(null)
  const submitting = ref(false)

  async function load(force = false): Promise<void> {
    loading.value = true
    errorMessage.value = ''
    try {
      if (force) invalidateAdminDirectory()
      const [result, dir] = await Promise.all([
        listAllViolationAppeals({
          page: page.value,
          page_size: pageSize.value,
          status: statusFilter.value === '全部' ? undefined : statusFilter.value,
          created_from: dateRange.value[0],
          created_to: dateRange.value[1],
          student_no: studentNo.value.trim() === '' ? undefined : studentNo.value.trim(),
        }),
        loadAdminDirectory(force).catch(() => null),
      ])
      items.value = result.items
      total.value = result.total
      directory.value = dir
      if (items.value.length === 0 && page.value > 1) {
        page.value -= 1
        await load()
      }
      void scope.ensureLoaded(force)
    } catch (caught) {
      errorMessage.value = toBookingFailure(caught).message
      items.value = []
      total.value = 0
    } finally {
      loading.value = false
    }
  }

  async function refresh(): Promise<void> {
    refreshing.value = true
    try {
      await load(true)
    } finally {
      refreshing.value = false
    }
  }

  function onSearch(): void {
    page.value = 1
    void load()
  }

  function onReset(): void {
    statusFilter.value = '待审核'
    dateRange.value = []
    studentNo.value = ''
    page.value = 1
    void load()
  }

  function onPageChange(next: number): void {
    page.value = next
    void load()
  }

  function onPageSizeChange(next: number): void {
    pageSize.value = next
    page.value = 1
    void load()
  }

  /** 当前申诉可执行的下一步：只有「待审核」可以审核。 */
  function nextActions(item: ViolationAppeal | null): AppealDecision[] {
    if (item === null) return []
    return item.status === '待审核' ? ['已通过', '已驳回'] : []
  }

  function openDetail(item: ViolationAppeal): void {
    detail.value = item
    detailVisible.value = true
  }

  async function submitHandle(decision: AppealDecision, note: string): Promise<boolean> {
    const target = detail.value
    if (target === null) return false
    if (!nextActions(target).includes(decision)) {
      ElMessage.warning(`「${target.status}」的申诉不能再次审核`)
      return false
    }
    if (note.trim() === '') {
      ElMessage.warning('审核说明 / 驳回理由必填：该内容会同步给申诉人并记入审计日志')
      return false
    }
    const actionText =
      decision === '已通过'
        ? `通过该申诉：将撤销违约记录 #${target.violation_id}，重算学生的累计有效违约次数，低于阈值 ${BOOKING_RULES.violationThreshold} 次时解除自动限制`
        : `驳回该申诉：违约记录 #${target.violation_id} 保持有效，违约次数不变`
    try {
      await ElMessageBox.confirm(
        `将申诉 #${target.id}（违约记录 #${target.violation_id}）审核为「${decision}」。${actionText}。审核说明会同步给申诉人，本次操作将记入审计日志。确认提交？`,
        '确认：违约申诉审核',
        { type: 'warning', confirmButtonText: '确认提交', cancelButtonText: '返回修改' },
      )
    } catch {
      return false
    }
    submitting.value = true
    try {
      const updated = await handleViolationAppeal(target.id, {
        status: decision,
        handle_note: note.trim(),
      })
      ElMessage.success(`申诉 #${updated.id} 已审核为「${updated.status}」`)
      invalidateAdminDirectory()
      await refresh()
      // 通知侧栏角标立即重新计数（不必等下一次轮询）
      window.dispatchEvent(new Event('ssr:appeals-changed'))
      detail.value = updated
      return true
    } catch (caught) {
      ElMessage.error(toBookingFailure(caught).message)
      return false
    } finally {
      submitting.value = false
    }
  }

  return {
    scopeLabel: scope.scopeLabel,
    directory,
    items,
    total,
    loading,
    refreshing,
    errorMessage,
    statusFilter,
    dateRange,
    studentNo,
    page,
    pageSize,
    detailVisible,
    detail,
    submitting,
    load,
    refresh,
    onSearch,
    onReset,
    onPageChange,
    onPageSizeChange,
    openDetail,
    nextActions,
    submitHandle,
  }
}
