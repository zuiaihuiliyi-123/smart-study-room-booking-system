/**
 * F05 学习时长趋势图 ECharts option（按日柱状图）。
 *
 * 色值来自 `chartTheme.ts` 并按当前主题取色；无可靠主动签退样本的日期
 * 以 null 留空（不画成 0），由 tooltip 与页面说明解释口径。
 */
import type { EChartsOption } from 'echarts'

import type { LearningStatsDaily } from '@/types'
import { chartPaletteOf, chartStylesOf } from '@/utils/chartTheme'
import { dayDurationTextOf, formatDuration } from '@/utils/learningStats'
import type { ThemeMode } from '@/utils/useTheme'

function tooltipLineOf(item: LearningStatsDaily): string {
  const durationText =
    item.duration_sample_count > 0 && item.duration_seconds !== null
      ? formatDuration(item.duration_seconds)
      : dayDurationTextOf(item)
  return [
    `<strong>${item.date}</strong>`,
    `记录时长：${durationText}`,
    `完成：${item.completed_count} 次（其中自动结束 ${item.auto_completed_count} 次）`,
    `违约：${item.violated_count} 次`,
  ].join('<br/>')
}

export function learningTrendOptionOf(
  daily: readonly LearningStatsDaily[],
  mode: ThemeMode,
): EChartsOption {
  const palette = chartPaletteOf(mode)
  const styles = chartStylesOf(mode)
  const labels = daily.map((item) => item.date.slice(5))
  const values = daily.map((item) =>
    item.duration_seconds === null
      ? null
      : Number((item.duration_seconds / 3600).toFixed(2)),
  )

  return {
    tooltip: {
      ...styles.tooltipBase,
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      formatter: (params) => {
        const list = (Array.isArray(params) ? params : [params]) as {
          dataIndex?: number
        }[]
        const index = list[0]?.dataIndex ?? -1
        const item = daily[index]
        return item ? tooltipLineOf(item) : ''
      },
    },
    grid: { left: 8, right: 16, top: 32, bottom: 8, containLabel: true },
    xAxis: {
      type: 'category',
      data: labels,
      axisLabel: { ...styles.axisLabelStyle, hideOverlap: true },
      axisLine: styles.axisLineStyle,
      axisTick: { show: false },
    },
    yAxis: {
      type: 'value',
      name: '小时',
      nameTextStyle: styles.axisLabelStyle,
      min: 0,
      axisLabel: styles.axisLabelStyle,
      axisLine: { show: false },
      splitLine: styles.splitLineStyle,
    },
    series: [
      {
        name: '记录使用时长',
        type: 'bar',
        barMaxWidth: 36,
        itemStyle: {
          color: palette.primary,
          borderRadius: [3, 3, 0, 0],
        },
        data: values,
      },
    ],
    textStyle: { color: palette.ink },
  }
}
