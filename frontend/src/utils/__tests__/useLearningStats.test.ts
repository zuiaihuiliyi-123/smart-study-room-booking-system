import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'

import type { CurrentUser, LearningStats } from '@/types'
import { useAuthStore } from '@/stores/auth'
import { addDays } from '@/utils/learningStats'

const mocks = vi.hoisted(() => ({ getLearningStats: vi.fn() }))

vi.mock('@/api/learning', () => ({
  getLearningStats: mocks.getLearningStats,
}))

// 必须在 vi.mock 之后导入，确保组合式拿到被 mock 的 API
import { useLearningStats } from '@/utils/useLearningStats'

function makeStats(start: string, end: string, overrides: Partial<LearningStats['summary']> = {}): LearningStats {
  const total = Math.round(
    (Date.parse(`${end}T00:00:00Z`) - Date.parse(`${start}T00:00:00Z`)) / 86_400_000,
  ) + 1
  const daily = Array.from({ length: total }, (_, index) => ({
    date: addDays(start, index),
    duration_seconds: null,
    duration_sample_count: 0,
    completed_count: 0,
    auto_completed_count: 0,
    violated_count: 0,
    is_study_day: false,
  }))
  return {
    start_date: start,
    end_date: end,
    as_of: `${end}T10:00:00`,
    duration_basis: 'recorded',
    summary: {
      duration_seconds: null,
      duration_sample_count: 0,
      study_days: 0,
      completed_count: 0,
      auto_completed_count: 0,
      violated_count: 0,
      fulfillment_rate: null,
      ...overrides,
    },
    daily,
    top_rooms: [],
  }
}

function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason?: unknown) => void
  const promise = new Promise<T>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

function loginAs(id: number, studentNo = 'S0001'): void {
  const auth = useAuthStore()
  const user: CurrentUser = {
    id,
    name: `学生${id}`,
    student_no: studentNo,
    role: '学生用户',
    account_status: '正常',
    violation_count: 0,
    contact: null,
  }
  auth.user = user
}

describe('useLearningStats', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    mocks.getLearningStats.mockReset()
    loginAs(1)
  })

  it('首屏只请求一次（省略日期，由后端默认近 7 天），切换区间各请求一次且同区间不重复请求', async () => {
    const week = makeStats('2026-12-11', '2026-12-17', { completed_count: 1 })
    mocks.getLearningStats.mockResolvedValueOnce(week)
    const state = useLearningStats()
    await state.load()

    expect(mocks.getLearningStats).toHaveBeenCalledTimes(1)
    expect(mocks.getLearningStats).toHaveBeenLastCalledWith({})
    expect(state.data.value?.start_date).toBe('2026-12-11')
    expect(state.selectedDate.value).toBe('2026-12-17')
    expect(state.today.value).toBe('2026-12-17')

    // 没有定时轮询：等待一个宏任务后请求数仍为 1
    await new Promise((resolve) => window.setTimeout(resolve, 20))
    expect(mocks.getLearningStats).toHaveBeenCalledTimes(1)

    const month30 = makeStats('2026-11-18', '2026-12-17')
    mocks.getLearningStats.mockResolvedValueOnce(month30)
    state.setMode('30d')
    await vi.waitFor(() => expect(state.data.value?.start_date).toBe('2026-11-18'))
    expect(mocks.getLearningStats).toHaveBeenLastCalledWith({
      start_date: '2026-11-18',
      end_date: '2026-12-17',
    })

    // 重复点击同一区间不重复请求
    state.setMode('30d')
    expect(mocks.getLearningStats).toHaveBeenCalledTimes(2)

    const month = makeStats('2026-12-01', '2026-12-17')
    mocks.getLearningStats.mockResolvedValueOnce(month)
    state.setMode('month')
    await vi.waitFor(() => expect(state.data.value?.start_date).toBe('2026-12-01'))
    expect(state.month.value).toBe('2026-12')
    expect(mocks.getLearningStats).toHaveBeenLastCalledWith({
      start_date: '2026-12-01',
      end_date: '2026-12-17',
    })

    // 切换到过去整月：结束日期取该月最后一天
    const november = makeStats('2026-11-01', '2026-11-30')
    mocks.getLearningStats.mockResolvedValueOnce(november)
    state.setMonth('2026-11')
    await vi.waitFor(() => expect(state.data.value?.start_date).toBe('2026-11-01'))
    expect(mocks.getLearningStats).toHaveBeenLastCalledWith({
      start_date: '2026-11-01',
      end_date: '2026-11-30',
    })

    // 未来月份/非法格式被忽略，不触发请求
    const callsBefore = mocks.getLearningStats.mock.calls.length
    state.setMonth('2027-01')
    state.setMonth('bad-month')
    expect(mocks.getLearningStats).toHaveBeenCalledTimes(callsBefore)
  })

  it('请求失败显示页内错误并可重试，重试成功后清除错误', async () => {
    mocks.getLearningStats.mockRejectedValueOnce(new Error('network down'))
    const state = useLearningStats()
    await state.load()

    expect(state.loading.value).toBe(false)
    expect(state.data.value).toBeNull()
    expect(state.errorMessage.value).not.toBe('')

    mocks.getLearningStats.mockResolvedValueOnce(makeStats('2026-12-11', '2026-12-17'))
    state.retry()
    await vi.waitFor(() => expect(state.data.value).not.toBeNull())
    expect(state.errorMessage.value).toBe('')
    expect(state.loading.value).toBe(false)
    expect(mocks.getLearningStats).toHaveBeenCalledTimes(2)
  })

  it('快速切换区间时旧请求的迟到响应不会覆盖新结果', async () => {
    mocks.getLearningStats.mockResolvedValueOnce(makeStats('2026-12-11', '2026-12-17'))
    const state = useLearningStats()
    await state.load()

    const slow30 = deferred<LearningStats>()
    const fastMonth = deferred<LearningStats>()
    mocks.getLearningStats
      .mockReturnValueOnce(slow30.promise)
      .mockReturnValueOnce(fastMonth.promise)

    state.setMode('30d')
    state.setMode('month')
    expect(state.loading.value).toBe(true)

    fastMonth.resolve(makeStats('2026-12-01', '2026-12-17'))
    await vi.waitFor(() => expect(state.data.value?.start_date).toBe('2026-12-01'))
    expect(state.loading.value).toBe(false)

    // 旧请求后返回：不得覆盖当前结果
    slow30.resolve(makeStats('2026-11-18', '2026-12-17'))
    await new Promise((resolve) => window.setTimeout(resolve, 10))
    expect(state.data.value?.start_date).toBe('2026-12-01')
    expect(state.mode.value).toBe('month')
  })

  it('旧请求迟到失败同样被忽略，不覆盖新结果也不显示错误', async () => {
    mocks.getLearningStats.mockResolvedValueOnce(makeStats('2026-12-11', '2026-12-17'))
    const state = useLearningStats()
    await state.load()

    const slow30 = deferred<LearningStats>()
    const fastMonth = deferred<LearningStats>()
    mocks.getLearningStats
      .mockReturnValueOnce(slow30.promise)
      .mockReturnValueOnce(fastMonth.promise)

    state.setMode('30d')
    state.setMode('month')
    fastMonth.resolve(makeStats('2026-12-01', '2026-12-17'))
    await vi.waitFor(() => expect(state.data.value?.start_date).toBe('2026-12-01'))

    slow30.reject(new Error('late failure'))
    await new Promise((resolve) => window.setTimeout(resolve, 10))
    expect(state.data.value?.start_date).toBe('2026-12-01')
    expect(state.errorMessage.value).toBe('')
    expect(state.loading.value).toBe(false)
  })

  it('切换账号立即清空旧数据并以新账号重新加载', async () => {
    mocks.getLearningStats.mockResolvedValueOnce(
      makeStats('2026-12-11', '2026-12-17', { completed_count: 3 }),
    )
    const state = useLearningStats()
    await state.load()
    expect(state.data.value?.summary.completed_count).toBe(3)

    const nextUser = deferred<LearningStats>()
    mocks.getLearningStats.mockReturnValueOnce(nextUser.promise)
    loginAs(2, 'S0002')

    // 同步清空旧账号数据，进入加载态
    expect(state.data.value).toBeNull()
    expect(state.loading.value).toBe(true)
    expect(state.selectedDate.value).toBeNull()
    expect(state.mode.value).toBe('7d')
    expect(mocks.getLearningStats).toHaveBeenCalledTimes(2)

    nextUser.resolve(makeStats('2026-12-11', '2026-12-17', { completed_count: 1 }))
    await vi.waitFor(() => expect(state.data.value).not.toBeNull())
    expect(state.data.value?.summary.completed_count).toBe(1)
  })

  it('isEmpty 仅在区间内既无完成也无违约时为真；仅违约不为空', async () => {
    mocks.getLearningStats.mockResolvedValueOnce(makeStats('2026-12-11', '2026-12-17'))
    const empty = useLearningStats()
    await empty.load()
    expect(empty.isEmpty.value).toBe(true)

    setActivePinia(createPinia())
    loginAs(3)
    mocks.getLearningStats.mockResolvedValueOnce(
      makeStats('2026-12-11', '2026-12-17', { violated_count: 1, fulfillment_rate: 0 }),
    )
    const violatedOnly = useLearningStats()
    await violatedOnly.load()
    expect(violatedOnly.isEmpty.value).toBe(false)
  })

  it('selectDate 只接受当前区间内的日期', async () => {
    mocks.getLearningStats.mockResolvedValueOnce(makeStats('2026-12-11', '2026-12-17'))
    const state = useLearningStats()
    await state.load()
    state.selectDate('2026-12-13')
    expect(state.selectedDate.value).toBe('2026-12-13')
    state.selectDate('2026-12-20')
    expect(state.selectedDate.value).toBe('2026-12-13')
  })
})
