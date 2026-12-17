import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'

import type { ViolationAppeal } from '@/types'
import { useViolationAppealManage } from '@/utils/useViolationAppealManage'

const mocks = vi.hoisted(() => ({
  listAllViolationAppeals: vi.fn(),
  handleViolationAppeal: vi.fn(),
  loadAdminDirectory: vi.fn(),
  invalidateAdminDirectory: vi.fn(),
  success: vi.fn(),
  warning: vi.fn(),
  error: vi.fn(),
  confirm: vi.fn(),
  ensureLoaded: vi.fn(),
}))

vi.mock('@/api/violation', () => ({
  listAllViolationAppeals: mocks.listAllViolationAppeals,
  handleViolationAppeal: mocks.handleViolationAppeal,
}))
vi.mock('@/utils/adminData', () => ({
  loadAdminDirectory: mocks.loadAdminDirectory,
  invalidateAdminDirectory: mocks.invalidateAdminDirectory,
}))
vi.mock('@/utils/bookingData', () => ({
  toBookingFailure: () => ({ message: '加载失败' }),
}))
vi.mock('@/utils/useAdminScope', () => ({
  useAdminScope: () => ({
    scopeLabel: ref('全部自习室'),
    ensureLoaded: mocks.ensureLoaded,
  }),
}))
vi.mock('element-plus', () => ({
  ElMessage: { success: mocks.success, warning: mocks.warning, error: mocks.error },
  ElMessageBox: { confirm: mocks.confirm },
}))

function appeal(overrides: Partial<ViolationAppeal> = {}): ViolationAppeal {
  return {
    id: 5,
    violation_id: 8,
    user_id: 2,
    reason: '当天已签到，系统误判',
    status: '待审核',
    handler_id: null,
    handle_note: null,
    handled_at: null,
    created_at: '2026-12-16T10:00:00',
    violation_type: '自动违约',
    violation_reason: '超时未签到',
    violation_created_at: '2026-12-15T10:00:00',
    reservation_id: 3,
    ...overrides,
  }
}

function page(items: ViolationAppeal[], total = items.length) {
  return { items, total, page: 1, page_size: 20 }
}

describe('useViolationAppealManage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.loadAdminDirectory.mockResolvedValue(null)
    mocks.confirm.mockResolvedValue('confirm')
  })

  it('load 默认按「待审核」队列请求并写入列表', async () => {
    mocks.listAllViolationAppeals.mockResolvedValue(page([appeal()], 1))
    const vm = useViolationAppealManage()

    await vm.load()

    expect(mocks.listAllViolationAppeals).toHaveBeenCalledWith(
      expect.objectContaining({ status: '待审核', page: 1, page_size: 20 }),
    )
    expect(vm.items.value).toHaveLength(1)
    expect(vm.total.value).toBe(1)
    expect(vm.loading.value).toBe(false)
    expect(vm.errorMessage.value).toBe('')
  })

  it('load 失败时清空列表并给出可读错误', async () => {
    mocks.listAllViolationAppeals.mockRejectedValue(new Error('boom'))
    const vm = useViolationAppealManage()

    await vm.load()

    expect(vm.items.value).toEqual([])
    expect(vm.total.value).toBe(0)
    expect(vm.errorMessage.value).toBe('加载失败')
    expect(vm.loading.value).toBe(false)
  })

  it('nextActions 只有待审核申诉可继续审核', () => {
    const vm = useViolationAppealManage()
    expect(vm.nextActions(appeal())).toEqual(['已通过', '已驳回'])
    expect(vm.nextActions(appeal({ status: '已通过' }))).toEqual([])
    expect(vm.nextActions(appeal({ status: '已驳回' }))).toEqual([])
    expect(vm.nextActions(null)).toEqual([])
  })

  it('submitHandle 对非待审核申诉不弹确认框', async () => {
    const vm = useViolationAppealManage()
    vm.detail.value = appeal({ status: '已驳回' })

    const ok = await vm.submitHandle('已通过', '理由')

    expect(ok).toBe(false)
    expect(mocks.confirm).not.toHaveBeenCalled()
    expect(mocks.handleViolationAppeal).not.toHaveBeenCalled()
  })

  it('submitHandle 审核说明为空时提示且不提交', async () => {
    const vm = useViolationAppealManage()
    vm.detail.value = appeal()

    const ok = await vm.submitHandle('已驳回', '   ')

    expect(ok).toBe(false)
    expect(mocks.warning).toHaveBeenCalled()
    expect(mocks.confirm).not.toHaveBeenCalled()
    expect(mocks.handleViolationAppeal).not.toHaveBeenCalled()
  })

  it('submitHandle 确认后调用审核接口、刷新并派发角标事件', async () => {
    const updated = appeal({ status: '已通过', handle_note: '核实撤销', handler_id: 9 })
    mocks.listAllViolationAppeals.mockResolvedValue(page([]))
    mocks.handleViolationAppeal.mockResolvedValue(updated)
    const listener = vi.fn()
    window.addEventListener('ssr:appeals-changed', listener)
    const vm = useViolationAppealManage()
    vm.detail.value = appeal()

    const ok = await vm.submitHandle('已通过', '  核实撤销  ')

    expect(ok).toBe(true)
    expect(mocks.confirm).toHaveBeenCalled()
    expect(mocks.handleViolationAppeal).toHaveBeenCalledWith(5, {
      status: '已通过',
      handle_note: '核实撤销',
    })
    expect(mocks.success).toHaveBeenCalled()
    expect(mocks.invalidateAdminDirectory).toHaveBeenCalled()
    expect(vm.detail.value?.status).toBe('已通过')
    expect(listener).toHaveBeenCalled()
    window.removeEventListener('ssr:appeals-changed', listener)
  })

  it('submitHandle 接口失败时提示错误并保留原状态', async () => {
    mocks.listAllViolationAppeals.mockResolvedValue(page([]))
    mocks.handleViolationAppeal.mockRejectedValue(new Error('boom'))
    const vm = useViolationAppealManage()
    const current = appeal()
    vm.detail.value = current

    const ok = await vm.submitHandle('已驳回', '理由不成立')

    expect(ok).toBe(false)
    expect(mocks.error).toHaveBeenCalled()
    expect(vm.detail.value?.status).toBe('待审核')
    expect(vm.submitting.value).toBe(false)
  })
})
