<script setup lang="ts">
/**
 * F05 学习时长趋势图：按预约使用日期连续补齐的日柱状图。
 * 仅自动结束的日期在后端返回 duration_seconds=null，图中留空而不是画成 0。
 */
import { computed } from 'vue'

import BaseChart from '@/components/BaseChart.vue'
import type { LearningStatsDaily } from '@/types'
import { learningTrendOptionOf } from '@/utils/learningCharts'
import { useTheme } from '@/utils/useTheme'

const props = defineProps<{
  daily: LearningStatsDaily[]
}>()

const { mode } = useTheme()

const option = computed(() => learningTrendOptionOf(props.daily, mode.value))

const autoOnlyDates = computed(() =>
  props.daily
    .filter((item) => item.duration_sample_count === 0 && item.auto_completed_count > 0)
    .map((item) => item.date.slice(5)),
)

const chartLabel = computed(() => {
  const first = props.daily[0]?.date ?? ''
  const last = props.daily[props.daily.length - 1]?.date ?? ''
  return `学习时长趋势柱状图，${first} 至 ${last}，共 ${props.daily.length} 天；仅统计主动签到至主动签退的记录`
})
</script>

<template>
  <header class="ssr-card__head">
    <h3>学习时长趋势</h3>
    <span class="ssr-text-muted">
      横轴为预约使用日期，纵轴为记录使用时长（小时）；仅统计签到至主动签退的记录
    </span>
  </header>

  <BaseChart :option="option" height="300px" :label="chartLabel" />

  <p v-if="autoOnlyDates.length > 0" class="trend-note">
    <span class="trend-note__dot" aria-hidden="true" />
    仅自动结束、无主动签退时长的日期：{{ autoOnlyDates.join('、') }}；完成次数保留在悬停提示与下方日历中。
  </p>
</template>

<style scoped>
.trend-note {
  display: flex;
  gap: 8px;
  align-items: flex-start;
  margin: 10px 0 0;
  color: var(--ssr-muted-ink);
  font-size: var(--ssr-font-note);
  line-height: 1.6;
}

.trend-note__dot {
  width: 8px;
  height: 8px;
  margin-top: 6px;
  background: var(--ssr-warning);
  border-radius: 50%;
  flex-shrink: 0;
}
</style>
