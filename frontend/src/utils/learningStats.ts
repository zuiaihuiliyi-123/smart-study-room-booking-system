/**
 * F05 个人学习数据中心：日期区间、格式化与日历网格等纯函数。
 *
 * 口径与后端 `learning_stats_service.py` 保持一致（详见任务书 §3）：
 * - 所有指标按预约使用日期归组；
 * - `duration_seconds = null` 表示“无可靠主动签退样本”，与数值 0 语义不同；
 * - `fulfillment_rate = null` 表示分母为 0（“暂无数据”），与 0%（只有违约）不同。
 */
import type { LearningStatsDaily, LearningStatsSummary } from '@/types'

export type LearningRangeMode = '7d' | '30d' | 'month'

export interface LearningRange {
  start: string
  end: string
}

export const WEEKDAY_LABELS = ['一', '二', '三', '四', '五', '六', '日'] as const
export const HISTORY_ROOM_NAME = '历史自习室'

function pad2(value: number): string {
  return String(value).padStart(2, '0')
}

/** 本地时区 YYYY-MM-DD（不使用 toISOString，避免 UTC 截取错日）。 */
export function isoDateOf(value: Date): string {
  return `${value.getFullYear()}-${pad2(value.getMonth() + 1)}-${pad2(value.getDate())}`
}

export function parseIsoDate(iso: string): Date {
  const [year, month, day] = iso.split('-').map(Number)
  return new Date(year ?? 1970, (month ?? 1) - 1, day ?? 1)
}

export function addDays(iso: string, delta: number): string {
  const date = parseIsoDate(iso)
  date.setDate(date.getDate() + delta)
  return isoDateOf(date)
}

export function monthEndIso(month: string): string {
  const [year, monthNumber] = month.split('-').map(Number)
  return isoDateOf(new Date(year ?? 1970, monthNumber ?? 1, 0))
}

export function isFutureMonth(month: string, today: string): boolean {
  return month > today.slice(0, 7)
}

/** 解析前端请求区间：近 7 天 / 近 30 天 / 指定自然月（当月截至今天，不选未来月）。 */
export function resolveLearningRange(
  mode: LearningRangeMode,
  month: string | undefined,
  today: string,
): LearningRange {
  if (mode === '7d') return { start: addDays(today, -6), end: today }
  if (mode === '30d') return { start: addDays(today, -29), end: today }

  const currentMonth = today.slice(0, 7)
  const candidate = month && /^\d{4}-\d{2}$/.test(month) ? month : currentMonth
  const target = isFutureMonth(candidate, today) ? currentMonth : candidate
  const start = `${target}-01`
  const end = target === currentMonth ? today : monthEndIso(target)
  return { start, end }
}

/** 秒 → “X 小时 Y 分钟”；正值不足 1 分钟显示“<1 分钟”。 */
export function formatDuration(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds <= 0) return '0 分钟'
  if (seconds < 60) return '<1 分钟'
  const totalMinutes = Math.floor(seconds / 60)
  const hours = Math.floor(totalMinutes / 60)
  const minutes = totalMinutes % 60
  if (hours > 0 && minutes > 0) return `${hours} 小时 ${minutes} 分钟`
  if (hours > 0) return `${hours} 小时`
  return `${minutes} 分钟`
}

/**
 * 摘要卡“记录使用时长”的展示文本：
 * 有可靠主动签退样本 → 格式化时长；有完成单但无样本 → “暂无主动签退记录”；否则“暂无记录”。
 */
export function durationTextOf(
  summary: Pick<
    LearningStatsSummary,
    'duration_seconds' | 'duration_sample_count' | 'completed_count'
  >,
): string {
  if (summary.duration_sample_count > 0 && summary.duration_seconds !== null) {
    return formatDuration(summary.duration_seconds)
  }
  return summary.completed_count > 0 ? '暂无主动签退记录' : '暂无记录'
}

/** 日历选中日的时长文案；只有自动结束的日期明确显示“无主动签退时长”。 */
export function dayDurationTextOf(item: LearningStatsDaily | null): string {
  if (!item) return '无记录'
  if (item.duration_sample_count > 0 && item.duration_seconds !== null) {
    return formatDuration(item.duration_seconds)
  }
  if (item.auto_completed_count > 0) return '无主动签退时长'
  if (item.completed_count > 0) return '暂无完整记录'
  return '无记录'
}

/** 履约率：null → “暂无数据”；0 → “0.0%”（两者语义不同）。 */
export function formatRate(rate: number | null): string {
  if (rate === null || !Number.isFinite(rate)) return '暂无数据'
  return `${(rate * 100).toFixed(1)}%`
}

export function formatShare(share: number): string {
  if (!Number.isFinite(share)) return '0.0%'
  return `${(share * 100).toFixed(1)}%`
}

export type CalendarLevel = 0 | 1 | 2 | 3

export function completionLevel(count: number): CalendarLevel {
  if (count <= 0) return 0
  if (count >= 3) return 3
  return count as 1 | 2
}

export interface LearningCalendarCell {
  /** 非当月填充格为 null */
  date: string | null
  day: number | null
  inRange: boolean
  isToday: boolean
  completedCount: number
  violatedCount: number
  autoCompletedCount: number
  level: CalendarLevel
  daily: LearningStatsDaily | null
}

export interface LearningCalendarWeek {
  cells: LearningCalendarCell[]
}

export interface LearningCalendarMonth {
  month: string
  label: string
  weeks: LearningCalendarWeek[]
}

function emptyCell(): LearningCalendarCell {
  return {
    date: null,
    day: null,
    inRange: false,
    isToday: false,
    completedCount: 0,
    violatedCount: 0,
    autoCompletedCount: 0,
    level: 0,
    daily: null,
  }
}

/**
 * 按周一至周日生成周网格；区间跨月时按月分组，范围外日期保留但标记 inRange=false（置灰）。
 */
export function buildCalendarMonths(
  daily: readonly LearningStatsDaily[],
  start: string,
  end: string,
  today: string,
): LearningCalendarMonth[] {
  const dailyByDate = new Map(daily.map((item) => [item.date, item]))
  const months: LearningCalendarMonth[] = []
  const [startYear, startMonth] = start.split('-').map(Number)
  const [endYear, endMonth] = end.split('-').map(Number)

  let year = startYear ?? 1970
  let month = startMonth ?? 1
  while (year < (endYear ?? 1970) || (year === endYear && month <= (endMonth ?? 1))) {
    const monthKey = `${year}-${pad2(month)}`
    const daysInMonth = new Date(year, month, 0).getDate()
    const leading = (new Date(year, month - 1, 1).getDay() + 6) % 7
    const cells: LearningCalendarCell[] = []
    for (let index = 0; index < leading; index += 1) cells.push(emptyCell())

    for (let day = 1; day <= daysInMonth; day += 1) {
      const date = `${monthKey}-${pad2(day)}`
      const inRange = date >= start && date <= end
      const dayDaily = dailyByDate.get(date) ?? null
      const completedCount = dayDaily?.completed_count ?? 0
      cells.push({
        date,
        day,
        inRange,
        isToday: date === today,
        completedCount,
        violatedCount: dayDaily?.violated_count ?? 0,
        autoCompletedCount: dayDaily?.auto_completed_count ?? 0,
        level: completionLevel(completedCount),
        daily: dayDaily,
      })
    }
    while (cells.length % 7 !== 0) cells.push(emptyCell())

    const weeks: LearningCalendarWeek[] = []
    for (let index = 0; index < cells.length; index += 7) {
      weeks.push({ cells: cells.slice(index, index + 7) })
    }
    months.push({ month: monthKey, label: `${year} 年 ${month} 月`, weeks })

    month += 1
    if (month > 12) {
      month = 1
      year += 1
    }
  }
  return months
}
