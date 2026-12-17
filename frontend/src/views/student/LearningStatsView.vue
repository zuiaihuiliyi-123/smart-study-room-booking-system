<script setup lang="ts">
/**
 * F05 个人学习数据中心（学生端个人中心二级页）。
 *
 * - 仅展示当前登录学生本人数据（统计对象由后端鉴权确定，前端不传用户 ID）；
 * - 首屏与切换区间各请求一次（不做定时轮询）；
 * - 指标口径固定为任务书 §3，页面底部给出完整规则说明。
 */
import { computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'

import EmptyState from '@/components/EmptyState.vue'
import LearningCalendar from '@/components/learning/LearningCalendar.vue'
import LearningRules from '@/components/learning/LearningRules.vue'
import LearningSummaryCards from '@/components/learning/LearningSummaryCards.vue'
import LearningTopRooms from '@/components/learning/LearningTopRooms.vue'
import LearningTrendChart from '@/components/learning/LearningTrendChart.vue'
import LoadingBlock from '@/components/LoadingBlock.vue'
import PageHeader from '@/components/PageHeader.vue'
import { formatDateTime } from '@/utils/format'
import {
  isFutureMonth,
  isoDateOf,
  type LearningRangeMode,
} from '@/utils/learningStats'
import { useLearningStats } from '@/utils/useLearningStats'

const router = useRouter()
const {
  mode,
  month,
  today,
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
} = useLearningStats()

const rangeLabel = computed(() =>
  data.value ? `${data.value.start_date} 至 ${data.value.end_date}` : '正在读取统计区间…',
)
const asOfLabel = computed(() => (data.value ? formatDateTime(data.value.as_of) : ''))

function disabledMonth(value: Date): boolean {
  return isFutureMonth(isoDateOf(value).slice(0, 7), today.value)
}

function onModeChange(value: unknown): void {
  if (value === '7d' || value === '30d' || value === 'month') {
    setMode(value as LearningRangeMode)
  }
}

function onMonthChange(value: unknown): void {
  if (typeof value === 'string') setMonth(value)
}

function goBooking(): void {
  void router.push('/student/booking')
}

onMounted(() => {
  void load()
})
</script>

<template>
  <div class="page learning-page">
    <PageHeader
      title="学习数据"
      subtitle="查看本人最近的学习时长、学习天数、完成与履约情况（仅统计本人数据）"
    />

    <section class="ssr-card range-bar" aria-label="统计区间">
      <div class="range-bar__info">
        <span class="range-bar__dates">{{ rangeLabel }}</span>
        <span class="ssr-text-muted range-bar__meta">
          <template v-if="asOfLabel">数据截至 {{ asOfLabel }} · </template>
          按预约使用日期（reserve_date）归组，区间两端自然日均含；仅统计本人数据
        </span>
      </div>
      <div class="range-bar__controls">
        <el-radio-group :model-value="mode" aria-label="切换统计区间" @update:model-value="onModeChange">
          <el-radio-button value="7d">近 7 天</el-radio-button>
          <el-radio-button value="30d">近 30 天</el-radio-button>
          <el-radio-button value="month">按月</el-radio-button>
        </el-radio-group>
        <el-date-picker
          v-if="mode === 'month'"
          class="range-bar__picker"
          :model-value="month || today.slice(0, 7)"
          type="month"
          format="YYYY 年 MM 月"
          value-format="YYYY-MM"
          placeholder="选择月份"
          aria-label="选择统计月份"
          :clearable="false"
          :disabled-date="disabledMonth"
          @update:model-value="onMonthChange"
        />
      </div>
    </section>

    <div v-if="loading" class="learning-skeleton" aria-busy="true">
      <div class="summary-grid skeleton-grid">
        <LoadingBlock v-for="index in 4" :key="index" :rows="2" text="读取中" />
      </div>
      <LoadingBlock :rows="8" text="正在统计学习数据…" min-height="320px" />
    </div>

    <section v-else-if="errorMessage" class="ssr-card error-panel" role="alert">
      <el-alert type="error" :closable="false" show-icon title="学习数据读取失败">
        <p>{{ errorMessage }}</p>
      </el-alert>
      <el-button type="primary" plain @click="retry">重试</el-button>
    </section>

    <template v-else-if="isEmpty">
      <EmptyState
        description="这段时间还没有已完成或已违约的预约"
        action-text="去选座"
        @action="goBooking"
      />
    </template>

    <template v-else-if="data">
      <LearningSummaryCards :summary="data.summary" />

      <section class="ssr-card section-card">
        <LearningTrendChart :daily="data.daily" />
      </section>

      <div class="learning-grid">
        <section class="ssr-card calendar-card">
          <LearningCalendar
            :daily="data.daily"
            :start="data.start_date"
            :end="data.end_date"
            :today="today"
            :selected-date="selectedDate"
            @update:selected-date="selectDate"
          />
        </section>
        <section class="ssr-card side-card">
          <LearningTopRooms
            :rooms="data.top_rooms"
            :completed-count="data.summary.completed_count"
            :violated-count="data.summary.violated_count"
          />
        </section>
      </div>
    </template>

    <section class="ssr-card section-card rules-card">
      <LearningRules />
    </section>
  </div>
</template>

<style scoped>
.range-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 12px 20px;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 16px;
}

.range-bar__info {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}

.range-bar__dates {
  color: var(--ssr-ink);
  font-size: 16px;
  font-weight: 600;
}

.range-bar__meta {
  line-height: 1.6;
}

.range-bar__controls {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
}

.range-bar__picker {
  width: 170px;
}

.skeleton-grid {
  margin-bottom: 14px;
}

.error-panel {
  display: flex;
  flex-direction: column;
  gap: 10px;
  align-items: flex-start;
}

.error-panel p {
  margin: 0;
}

.section-card {
  margin-bottom: 16px;
}

.learning-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.6fr) minmax(280px, 1fr);
  gap: 16px;
  align-items: start;
  margin-bottom: 16px;
}

.learning-grid .ssr-card {
  margin-bottom: 0;
}

.rules-card {
  margin-bottom: 0;
}

@media (max-width: 1000px) {
  .learning-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 720px) {
  .range-bar__controls {
    width: 100%;
  }

  .range-bar__picker {
    flex: 1 1 150px;
    width: auto;
  }

  .calendar-card,
  .side-card {
    min-width: 0;
  }
}

@media (max-width: 420px) {
  .learning-page {
    padding: 12px;
  }
}
</style>
