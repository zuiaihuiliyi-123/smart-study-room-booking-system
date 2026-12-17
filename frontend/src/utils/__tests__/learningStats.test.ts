import { describe, expect, it } from 'vitest'

import type { EChartsOption } from 'echarts'

import type { LearningStatsDaily } from '@/types'
import { learningTrendOptionOf } from '@/utils/learningCharts'
import {
  addDays,
  buildCalendarMonths,
  completionLevel,
  dayDurationTextOf,
  durationTextOf,
  formatDuration,
  formatRate,
  formatShare,
  isFutureMonth,
  isoDateOf,
  monthEndIso,
  parseIsoDate,
  resolveLearningRange,
} from '@/utils/learningStats'

function day(date: string, overrides: Partial<LearningStatsDaily> = {}): LearningStatsDaily {
  return {
    date,
    duration_seconds: null,
    duration_sample_count: 0,
    completed_count: 0,
    auto_completed_count: 0,
    violated_count: 0,
    is_study_day: false,
    ...overrides,
  }
}

describe('日期区间解析', () => {
  const today = '2026-12-17'

  it('近 7 天 / 近 30 天默认截至今天', () => {
    expect(resolveLearningRange('7d', undefined, today)).toEqual({
      start: '2026-12-11',
      end: '2026-12-17',
    })
    expect(resolveLearningRange('30d', undefined, today)).toEqual({
      start: '2026-11-18',
      end: '2026-12-17',
    })
  })

  it('按月：当月截至今天，过去月份取整月，未来月份回落到当月', () => {
    expect(resolveLearningRange('month', '2026-12', today)).toEqual({
      start: '2026-12-01',
      end: '2026-12-17',
    })
    expect(resolveLearningRange('month', '2026-02', today)).toEqual({
      start: '2026-02-01',
      end: '2026-02-28',
    })
    expect(resolveLearningRange('month', '2026-11', today)).toEqual({
      start: '2026-11-01',
      end: '2026-11-30',
    })
    expect(resolveLearningRange('month', '2027-01', today)).toEqual({
      start: '2026-12-01',
      end: '2026-12-17',
    })
    expect(resolveLearningRange('month', undefined, today)).toEqual({
      start: '2026-12-01',
      end: '2026-12-17',
    })
  })

  it('跨月/跨年日期运算不经过 UTC 截取', () => {
    expect(addDays('2026-12-31', 1)).toBe('2027-01-01')
    expect(addDays('2026-03-01', -1)).toBe('2026-02-28')
    expect(monthEndIso('2026-12')).toBe('2026-12-31')
    expect(monthEndIso('2026-02')).toBe('2026-02-28')
    expect(isoDateOf(parseIsoDate('2027-01-05'))).toBe('2027-01-05')
    expect(isFutureMonth('2027-01', '2026-12-17')).toBe(true)
    expect(isFutureMonth('2026-12', '2026-12-17')).toBe(false)
  })
})

describe('时长与比例格式化', () => {
  it('formatDuration 按秒汇总换算小时/分钟，正值不足 1 分钟显示 <1 分钟', () => {
    expect(formatDuration(0)).toBe('0 分钟')
    expect(formatDuration(30)).toBe('<1 分钟')
    expect(formatDuration(59)).toBe('<1 分钟')
    expect(formatDuration(60)).toBe('1 分钟')
    expect(formatDuration(90)).toBe('1 分钟')
    expect(formatDuration(3600)).toBe('1 小时')
    expect(formatDuration(3660)).toBe('1 小时 1 分钟')
    expect(formatDuration(7200)).toBe('2 小时')
    expect(formatDuration(7325)).toBe('2 小时 2 分钟')
  })

  it('null 与 0 语义不同：null 不是 0，0% 不是暂无数据', () => {
    expect(
      durationTextOf({
        duration_seconds: null,
        duration_sample_count: 0,
        completed_count: 2,
      }),
    ).toBe('暂无主动签退记录')
    expect(
      durationTextOf({
        duration_seconds: null,
        duration_sample_count: 0,
        completed_count: 0,
      }),
    ).toBe('暂无记录')
    expect(
      durationTextOf({
        duration_seconds: 7200,
        duration_sample_count: 2,
        completed_count: 3,
      }),
    ).toBe('2 小时')

    expect(formatRate(null)).toBe('暂无数据')
    expect(formatRate(0)).toBe('0.0%')
    expect(formatRate(0.75)).toBe('75.0%')
    expect(formatRate(1)).toBe('100.0%')
    expect(formatShare(0.666667)).toBe('66.7%')
  })

  it('dayDurationTextOf 区分自动结束与时间不完整，不把无样本写成 0 分钟', () => {
    expect(dayDurationTextOf(null)).toBe('无记录')
    expect(
      dayDurationTextOf(
        day('2026-12-13', { completed_count: 1, auto_completed_count: 1 }),
      ),
    ).toBe('无主动签退时长')
    expect(dayDurationTextOf(day('2026-12-14', { completed_count: 1 }))).toBe('暂无完整记录')
    expect(
      dayDurationTextOf(
        day('2026-12-11', {
          completed_count: 2,
          duration_seconds: 7200,
          duration_sample_count: 2,
        }),
      ),
    ).toBe('2 小时')
    expect(dayDurationTextOf(day('2026-12-15'))).toBe('无记录')
  })

  it('完成次数颜色分级', () => {
    expect(completionLevel(0)).toBe(0)
    expect(completionLevel(1)).toBe(1)
    expect(completionLevel(2)).toBe(2)
    expect(completionLevel(3)).toBe(3)
    expect(completionLevel(9)).toBe(3)
  })
})

describe('学习日历网格', () => {
  it('近 7 天跨自然月时按月分组，范围外日期保留并置灰，周从周一开始', () => {
    const daily = [
      day('2026-11-28', { completed_count: 1, duration_seconds: 1800, duration_sample_count: 1 }),
      day('2026-11-30', { completed_count: 1, violated_count: 1 }),
      day('2026-12-04', { completed_count: 2 }),
    ]
    const months = buildCalendarMonths(daily, '2026-11-28', '2026-12-04', '2026-12-04')
    expect(months.map((item) => item.month)).toEqual(['2026-11', '2026-12'])
    expect(months.map((item) => item.label)).toEqual(['2026 年 11 月', '2026 年 12 月'])

    for (const month of months) {
      for (const week of month.weeks) {
        expect(week.cells).toHaveLength(7)
      }
    }
    const cells = months.flatMap((month) => month.weeks.flatMap((week) => week.cells))
    const inRangeDates = cells.filter((cell) => cell.inRange).map((cell) => cell.date)
    expect(inRangeDates).toEqual([
      '2026-11-28',
      '2026-11-29',
      '2026-11-30',
      '2026-12-01',
      '2026-12-02',
      '2026-12-03',
      '2026-12-04',
    ])
    const outside = cells.find((cell) => cell.date === '2026-11-27')
    expect(outside?.inRange).toBe(false)
    const target = cells.find((cell) => cell.date === '2026-11-30')
    expect(target?.completedCount).toBe(1)
    expect(target?.violatedCount).toBe(1)
    expect(target?.level).toBe(1)
    const todayCell = cells.find((cell) => cell.date === '2026-12-04')
    expect(todayCell?.isToday).toBe(true)
    expect(todayCell?.level).toBe(2)
  })

  it('按月范围补齐每一天（含月末跨年 31 天）', () => {
    const start = '2026-12-06'
    const end = '2027-01-05'
    const daily: LearningStatsDaily[] = []
    for (let offset = 0; offset < 31; offset += 1) daily.push(day(addDays(start, offset)))
    const months = buildCalendarMonths(daily, start, end, '2027-01-05')
    expect(months.map((item) => item.month)).toEqual(['2026-12', '2027-01'])
    const inRangeDates = months
      .flatMap((month) => month.weeks.flatMap((week) => week.cells))
      .filter((cell) => cell.inRange)
      .map((cell) => cell.date)
    expect(inRangeDates).toHaveLength(31)
    expect(inRangeDates[0]).toBe('2026-12-06')
    expect(inRangeDates[30]).toBe('2027-01-05')
  })
})

describe('趋势图 option', () => {
  it('仅自动结束的日期留空（null）而非画成 0，tooltip 保留完成次数', () => {
    const daily = [
      day('2026-12-11', {
        completed_count: 2,
        duration_seconds: 7200,
        duration_sample_count: 2,
        is_study_day: true,
      }),
      day('2026-12-13', {
        completed_count: 1,
        auto_completed_count: 1,
        is_study_day: true,
      }),
      day('2026-12-14', { violated_count: 1 }),
    ]
    const option = learningTrendOptionOf(daily, 'light') as EChartsOption
    const xAxis = option.xAxis as { data: string[] }
    expect(xAxis.data).toEqual(['12-11', '12-13', '12-14'])
    const series = option.series as { data: (number | null)[] }[]
    expect(series[0]?.data).toEqual([2, null, null])

    const tooltip = option.tooltip as { formatter: (params: unknown) => string }
    const autoText = tooltip.formatter([{ dataIndex: 1 }])
    expect(autoText).toContain('2026-12-13')
    expect(autoText).toContain('无主动签退时长')
    expect(autoText).toContain('完成：1 次（其中自动结束 1 次）')
    expect(autoText).toContain('违约：0 次')

    const manualText = tooltip.formatter([{ dataIndex: 0 }])
    expect(manualText).toContain('记录时长：2 小时')
    const emptyText = tooltip.formatter([{ dataIndex: 2 }])
    expect(emptyText).toContain('记录时长：无记录')
    expect(emptyText).toContain('违约：1 次')
  })
})
