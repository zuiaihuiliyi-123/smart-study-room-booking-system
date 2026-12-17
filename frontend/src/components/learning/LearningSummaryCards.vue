<script setup lang="ts">
/**
 * F05 摘要卡：记录使用时长 / 学习天数 / 完成次数 / 履约率。
 * 所有数值由后端按统一口径聚合，前端只负责格式化与口径说明。
 */
import { computed } from 'vue'

import type { LearningStatsSummary } from '@/types'
import {
  durationTextOf,
  formatRate,
} from '@/utils/learningStats'

const props = defineProps<{
  summary: LearningStatsSummary
}>()

const durationText = computed(() => durationTextOf(props.summary))
const hasDurationSamples = computed(() => props.summary.duration_sample_count > 0)
const durationHint = computed(() => {
  if (hasDurationSamples.value) {
    return `主动签退样本 ${props.summary.duration_sample_count} 条`
  }
  if (props.summary.completed_count > 0) {
    return '区间内有完成单，但暂无可靠主动签退样本（自动结束或时间字段不完整不计入时长）'
  }
  return '区间内暂无已完成预约'
})

const studyDaysHint = '按有签到记录的完成日统计，含自动结束；同日多次记 1 天'
const completedHint = computed(
  () => `其中自动结束 ${props.summary.auto_completed_count} 次（异常记录不补造时长）`,
)

const fulfillmentRateText = computed(() => formatRate(props.summary.fulfillment_rate))
const fulfillmentHint = computed(() => {
  const { completed_count: completed, violated_count: violated } = props.summary
  if (completed + violated === 0) return '分母为 0：区间内暂无已完成或已违约的预约'
  return `已完成 ${completed} ÷（已完成 ${completed} + 已违约 ${violated}）`
})

const cards = computed(() => [
  {
    key: 'duration',
    label: '记录使用时长',
    value: durationText.value,
    hint: durationHint.value,
    footnote: '仅统计签到至主动签退的记录，不能证明全程在座。',
    text: !hasDurationSamples.value,
    tone: 'primary' as const,
  },
  {
    key: 'study-days',
    label: '学习天数',
    value: String(props.summary.study_days),
    unit: '天',
    hint: studyDaysHint,
    footnote: '',
    text: false,
    tone: 'primary' as const,
  },
  {
    key: 'completed',
    label: '完成次数',
    value: String(props.summary.completed_count),
    unit: '次',
    hint: completedHint.value,
    footnote: '包含自动结束及时间字段不完整的已完成单。',
    text: false,
    tone: 'success' as const,
  },
  {
    key: 'fulfillment',
    label: '履约率',
    value: fulfillmentRateText.value,
    unit: '',
    hint: fulfillmentHint.value,
    footnote: '只按预约最终状态计数，不使用累计违约次数或违约明细行数。',
    text: props.summary.fulfillment_rate === null,
    tone: 'warning' as const,
  },
])
</script>

<template>
  <div class="summary-grid" aria-label="学习数据摘要">
    <section
      v-for="card in cards"
      :key="card.key"
      class="summary-card"
      :class="[`summary-card--${card.tone}`, { 'summary-card--text': card.text }]"
    >
      <p class="summary-card__label">{{ card.label }}</p>
      <p class="summary-card__value">
        <span class="summary-card__num">{{ card.value }}</span>
        <span v-if="card.unit" class="summary-card__unit">{{ card.unit }}</span>
      </p>
      <p class="summary-card__hint">{{ card.hint }}</p>
      <p v-if="card.footnote" class="summary-card__footnote">{{ card.footnote }}</p>
    </section>
  </div>
</template>

<style scoped>
.summary-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
  margin-bottom: 16px;
}

.summary-card {
  min-width: 0;
  padding: 16px 18px;
  background: var(--ssr-surface);
  border: 1px solid var(--ssr-line);
  border-radius: var(--ssr-radius);
  transition: border-color 0.15s ease;
}

.summary-card:hover {
  border-color: var(--ssr-line-strong);
}

.summary-card__label {
  margin: 0;
  color: var(--ssr-muted-ink);
  font-size: var(--ssr-font-note);
}

.summary-card__value {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  align-items: baseline;
  margin: 8px 0 0;
}

.summary-card__num {
  color: var(--ssr-primary-ink);
  font-size: 28px;
  font-weight: 700;
  line-height: 1.2;
  letter-spacing: -0.5px;
  word-break: break-word;
}

.summary-card--success .summary-card__num {
  color: var(--ssr-success);
}

.summary-card--warning .summary-card__num {
  color: var(--ssr-warning);
}

.summary-card--text .summary-card__num {
  font-size: 20px;
  font-weight: 600;
  line-height: 1.4;
  letter-spacing: 0;
}

.summary-card__unit {
  color: var(--ssr-muted-ink);
  font-size: var(--ssr-font-note);
}

.summary-card__hint {
  margin: 6px 0 0;
  color: var(--ssr-muted-ink);
  font-size: var(--ssr-font-note);
  line-height: 1.6;
}

.summary-card__footnote {
  margin: 6px 0 0;
  color: var(--ssr-muted-ink);
  font-size: 12px;
  line-height: 1.6;
}

@media (max-width: 900px) {
  .summary-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 10px;
  }

  .summary-card {
    padding: 12px 14px;
  }

  .summary-card__num {
    font-size: 24px;
  }

  .summary-card--text .summary-card__num {
    font-size: 16px;
  }
}
</style>
