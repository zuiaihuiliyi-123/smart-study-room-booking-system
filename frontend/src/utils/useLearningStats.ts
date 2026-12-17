/**
 * F05 学习数据页状态机：首屏与切换区间各请求一次（不做定时轮询）。
 *
 * - 请求序号防竞态：快速切换区间时，旧请求的迟到响应/失败被忽略，不覆盖新结果；
 * - 切换账号（auth.user.id 变化）清空旧数据并重新加载；
 * - 初始请求省略日期，由后端按其“今天”返回近 7 天，后续区间以响应的 end_date 为基准。
 */
import { computed, ref, watch } from 'vue'

import { getLearningStats, type LearningStatsQuery } from '@/api/learning'
import { useAuthStore } from '@/stores/auth'
import type { LearningStats } from '@/types'
import { toBookingFailure } from '@/utils/bookingData'
import {
  isFutureMonth,
  isoDateOf,
  resolveLearningRange,
  type LearningRangeMode,
} from '@/utils/learningStats'

export function useLearningStats() {
  const auth = useAuthStore()

  const mode = ref<LearningRangeMode>('7d')
  const month = ref('')
  const today = ref('')
  const data = ref<LearningStats | null>(null)
  const loading = ref(true)
  const errorMessage = ref('')
  const selectedDate = ref<string | null>(null)

  let requestSeq = 0

  /** 服务端“今天”未知时（首屏尚未返回）退回本地日期，仅用于切换区间时的兜底。 */
  const effectiveToday = computed(() => today.value || isoDateOf(new Date()))

  const isEmpty = computed(
    () =>
      !loading.value &&
      !errorMessage.value &&
      data.value !== null &&
      data.value.summary.completed_count === 0 &&
      data.value.summary.violated_count === 0,
  )

  function rangeParams(): LearningStatsQuery {
    if (mode.value === '7d' && !today.value) return {}
    const range = resolveLearningRange(mode.value, month.value, effectiveToday.value)
    return { start_date: range.start, end_date: range.end }
  }

  async function load(): Promise<void> {
    requestSeq += 1
    const seq = requestSeq
    loading.value = true
    errorMessage.value = ''
    try {
      const result = await getLearningStats(rangeParams())
      if (seq !== requestSeq) return
      data.value = result
      today.value = result.end_date
      if (mode.value === 'month' && !month.value) month.value = result.end_date.slice(0, 7)
      if (
        selectedDate.value === null ||
        !result.daily.some((item) => item.date === selectedDate.value)
      ) {
        selectedDate.value = result.end_date
      }
    } catch (caught) {
      if (seq !== requestSeq) return
      data.value = null
      selectedDate.value = null
      errorMessage.value = toBookingFailure(caught).message
    } finally {
      if (seq === requestSeq) loading.value = false
    }
  }

  function setMode(next: LearningRangeMode): void {
    if (mode.value === next) return
    mode.value = next
    if (next === 'month' && !month.value) month.value = effectiveToday.value.slice(0, 7)
    void load()
  }

  function setMonth(next: string | null): void {
    const normalized = (next ?? '').slice(0, 7)
    if (!/^\d{4}-\d{2}$/.test(normalized)) return
    if (isFutureMonth(normalized, effectiveToday.value)) return
    if (month.value === normalized) return
    month.value = normalized
    if (mode.value === 'month') void load()
  }

  function selectDate(date: string): void {
    if (!data.value) return
    if (!data.value.daily.some((item) => item.date === date)) return
    selectedDate.value = date
  }

  function retry(): void {
    void load()
  }

  // 切换账号：立即清空旧数据并使在途请求失效，再以新账号重新加载
  watch(
    () => auth.user?.id,
    (newId, oldId) => {
      if (newId === oldId) return
      requestSeq += 1
      data.value = null
      errorMessage.value = ''
      selectedDate.value = null
      mode.value = '7d'
      month.value = ''
      today.value = ''
      loading.value = newId !== undefined && newId !== null
      if (newId !== undefined && newId !== null) void load()
    },
    { flush: 'sync' },
  )

  return {
    mode,
    month,
    today: effectiveToday,
    data,
    loading,
    errorMessage,
    selectedDate,
    isEmpty,
    load,
    setMode,
    setMonth,
    selectDate,
    retry,
  }
}
