<script setup lang="ts">
/**
 * F05 学习日历：周一至周日排列，按自然月分组；范围外日期置灰。
 * 颜色深浅表示当日完成次数，今天有描边；点击或键盘（Enter/Space + 方向键）选择日期，
 * 当日摘要直接取自已加载的 daily 数据，不额外发请求。
 */
import { computed, nextTick, ref } from 'vue'

import type { LearningStatsDaily } from '@/types'
import {
  WEEKDAY_LABELS,
  addDays,
  buildCalendarMonths,
  dayDurationTextOf,
  type LearningCalendarCell,
} from '@/utils/learningStats'

const props = defineProps<{
  daily: LearningStatsDaily[]
  start: string
  end: string
  today: string
  selectedDate: string | null
}>()

const emit = defineEmits<{ (e: 'update:selectedDate', date: string): void }>()

const root = ref<HTMLDivElement>()

const months = computed(() =>
  buildCalendarMonths(props.daily, props.start, props.end, props.today),
)

const selectedDaily = computed(
  () => props.daily.find((item) => item.date === props.selectedDate) ?? null,
)

function cellAriaLabel(cell: LearningCalendarCell): string {
  if (!cell.date) return ''
  const parts = [`${cell.date}`]
  if (cell.isToday) parts.push('今天')
  parts.push(`完成 ${cell.completedCount} 次`)
  if (cell.autoCompletedCount > 0) parts.push(`其中自动结束 ${cell.autoCompletedCount} 次`)
  if (cell.violatedCount > 0) parts.push(`违约 ${cell.violatedCount} 次`)
  if (cell.date === props.selectedDate) parts.push('已选中')
  return parts.join('，')
}

function select(date: string): void {
  emit('update:selectedDate', date)
}

function onKeydown(event: KeyboardEvent, cell: LearningCalendarCell): void {
  if (!cell.date) return
  const offsets: Record<string, number> = {
    ArrowLeft: -1,
    ArrowRight: 1,
    ArrowUp: -7,
    ArrowDown: 7,
  }
  const delta = offsets[event.key]
  if (delta === undefined) return
  event.preventDefault()
  const nextDate = addDays(cell.date, delta)
  if (nextDate < props.start || nextDate > props.end) return
  select(nextDate)
  void nextTick(() => {
    const target = root.value?.querySelector<HTMLButtonElement>(`[data-date="${nextDate}"]`)
    target?.focus()
  })
}

function hasAutoOnly(cell: LearningCalendarCell): boolean {
  return cell.autoCompletedCount > 0 && cell.completedCount === cell.autoCompletedCount
}
</script>

<template>
  <header class="ssr-card__head">
    <h3>学习日历</h3>
    <span class="ssr-text-muted">
      颜色越深表示当日完成次数越多；点击或方向键选择日期查看当日摘要
    </span>
  </header>

  <div class="calendar-legend" aria-hidden="true">
    <span class="calendar-legend__label">完成次数</span>
    <span class="calendar-legend__item">
      <i class="calendar-swatch level-0" />0
    </span>
    <span class="calendar-legend__item">
      <i class="calendar-swatch level-1" />1
    </span>
    <span class="calendar-legend__item">
      <i class="calendar-swatch level-2" />2
    </span>
    <span class="calendar-legend__item">
      <i class="calendar-swatch level-3" />3+
    </span>
    <span class="calendar-legend__item">
      <i class="calendar-swatch calendar-swatch--today" />今天
    </span>
    <span class="calendar-legend__item">
      <i class="calendar-swatch calendar-swatch--violation" />有违约
    </span>
  </div>

  <div ref="root" class="calendar-months">
    <section
      v-for="month in months"
      :key="month.month"
      class="calendar-month"
      :aria-label="month.label"
    >
      <h4 class="calendar-month__title">{{ month.label }}</h4>
      <div class="calendar-grid" role="grid" :aria-label="`${month.label} 学习日历`">
        <div
          v-for="label in WEEKDAY_LABELS"
          :key="label"
          class="calendar-weekday"
          role="columnheader"
        >
          {{ label }}
        </div>
        <template v-for="(week, weekIndex) in month.weeks" :key="weekIndex">
          <template v-for="(cell, cellIndex) in week.cells" :key="`${weekIndex}-${cellIndex}`">
            <span
              v-if="!cell.date"
              class="calendar-cell calendar-cell--blank"
              aria-hidden="true"
            />
            <span
              v-else-if="!cell.inRange"
              class="calendar-cell calendar-cell--outside"
              aria-hidden="true"
            >
              {{ cell.day }}
            </span>
            <button
              v-else
              type="button"
              class="calendar-cell calendar-cell--day"
              :class="[
                `level-${cell.level}`,
                { 'is-today': cell.isToday, 'is-selected': cell.date === selectedDate },
              ]"
              :data-date="cell.date"
              :aria-pressed="cell.date === selectedDate"
              :aria-label="cellAriaLabel(cell)"
              @click="select(cell.date)"
              @keydown="onKeydown($event, cell)"
            >
              <span class="calendar-day">{{ cell.day }}</span>
              <span v-if="cell.completedCount > 0" class="calendar-count">
                {{ cell.completedCount }}
              </span>
              <span v-if="hasAutoOnly(cell)" class="calendar-auto">自动</span>
              <span
                v-if="cell.violatedCount > 0"
                class="calendar-violation"
                aria-hidden="true"
              >
                违{{ cell.violatedCount }}
              </span>
            </button>
          </template>
        </template>
      </div>
    </section>
  </div>

  <div class="calendar-detail" role="status" aria-live="polite">
    <template v-if="selectedDate && selectedDaily">
      <div class="calendar-detail__head">
        <strong>{{ selectedDate }}</strong>
        <el-tag v-if="selectedDate === today" size="small" type="primary" effect="plain">
          今天
        </el-tag>
        <span v-if="selectedDaily.is_study_day" class="calendar-detail__tag">学习日</span>
      </div>
      <dl class="calendar-detail__grid">
        <div>
          <dt>记录使用时长</dt>
          <dd>{{ dayDurationTextOf(selectedDaily) }}</dd>
        </div>
        <div>
          <dt>完成次数</dt>
          <dd>
            {{ selectedDaily.completed_count }} 次
            <span v-if="selectedDaily.auto_completed_count > 0" class="ssr-text-muted">
              （其中自动结束 {{ selectedDaily.auto_completed_count }} 次）
            </span>
          </dd>
        </div>
        <div>
          <dt>违约次数</dt>
          <dd>{{ selectedDaily.violated_count }} 次</dd>
        </div>
        <div>
          <dt>学习日</dt>
          <dd>{{ selectedDaily.is_study_day ? '是' : '否' }}</dd>
        </div>
      </dl>
      <p
        v-if="selectedDaily.completed_count > 0 && selectedDaily.duration_sample_count === 0"
        class="calendar-detail__note"
      >
        <template v-if="selectedDaily.auto_completed_count > 0">
          当日完成记录全部/部分来自系统自动结束，没有主动签退时长；完成次数仍正常计入。
        </template>
        <template v-else>
          当日完成记录缺少可靠的签到签退时间，不补造时长；完成次数仍正常计入。
        </template>
      </p>
    </template>
    <p v-else class="ssr-text-muted">点击日历中的日期查看当日摘要。</p>
  </div>
</template>

<style scoped>
.calendar-legend {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 14px;
  align-items: center;
  margin-bottom: 10px;
  color: var(--ssr-muted-ink);
  font-size: 12px;
}

.calendar-legend__label {
  font-size: var(--ssr-font-note);
}

.calendar-legend__item {
  display: inline-flex;
  gap: 5px;
  align-items: center;
}

.calendar-swatch {
  position: relative;
  display: inline-block;
  width: 14px;
  height: 14px;
  overflow: hidden;
  background: var(--ssr-surface);
  border: 1px solid var(--ssr-line);
  border-radius: 3px;
}

.calendar-swatch--today {
  border: 2px solid var(--ssr-warning);
}

.calendar-swatch--violation {
  width: 8px;
  height: 8px;
  background: var(--ssr-danger);
  border: none;
  border-radius: 50%;
}

.calendar-months {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.calendar-month__title {
  margin: 0 0 6px;
  color: var(--ssr-ink);
  font-size: var(--ssr-font-note);
  font-weight: 600;
}

.calendar-grid {
  display: grid;
  grid-template-columns: repeat(7, minmax(0, 1fr));
  gap: 4px;
}

.calendar-weekday {
  padding-bottom: 2px;
  color: var(--ssr-muted-ink);
  font-size: 12px;
  text-align: center;
}

.calendar-cell {
  position: relative;
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  min-width: 0;
  height: 46px;
  padding: 4px 5px;
  overflow: hidden;
  background: var(--ssr-surface);
  border: 1px solid var(--ssr-line);
  border-radius: var(--ssr-radius-sm);
  font-size: 12px;
  line-height: 1.2;
}

.calendar-cell.level-0 {
  --level-opacity: 0;
}

.calendar-cell.level-1,
.calendar-swatch.level-1 {
  --level-opacity: 0.12;
}

.calendar-cell.level-2,
.calendar-swatch.level-2 {
  --level-opacity: 0.24;
}

.calendar-cell.level-3,
.calendar-swatch.level-3 {
  --level-opacity: 0.38;
}

.calendar-cell.level-1::before,
.calendar-cell.level-2::before,
.calendar-cell.level-3::before,
.calendar-swatch.level-1::before,
.calendar-swatch.level-2::before,
.calendar-swatch.level-3::before {
  position: absolute;
  inset: 0;
  pointer-events: none;
  content: '';
  background: var(--ssr-primary);
  opacity: var(--level-opacity);
}

.calendar-cell--blank {
  visibility: hidden;
  border-color: transparent;
}

.calendar-cell--outside {
  color: var(--ssr-muted);
  background: var(--ssr-bg);
  border-style: dashed;
}

.calendar-cell--day {
  color: var(--ssr-ink);
  cursor: pointer;
  transition: border-color 0.15s ease;
}

.calendar-cell--day:hover {
  border-color: var(--ssr-line-strong);
}

.calendar-cell--day:focus-visible {
  outline: 2px solid var(--ssr-primary);
  outline-offset: 1px;
}

.calendar-cell.is-today {
  border: 2px solid var(--ssr-warning);
}

.calendar-cell.is-selected {
  border-color: var(--ssr-primary);
  box-shadow: 0 0 0 1px var(--ssr-primary);
}

.calendar-day {
  position: relative;
  z-index: 1;
  font-weight: 500;
}

.calendar-count {
  position: relative;
  z-index: 1;
  padding: 0 4px;
  color: var(--ssr-primary-ink);
  font-weight: 700;
  background: var(--ssr-surface);
  border-radius: 999px;
}

.calendar-auto {
  position: absolute;
  right: 4px;
  bottom: 4px;
  z-index: 1;
  color: var(--ssr-warning);
  font-size: 10px;
}

.calendar-violation {
  position: absolute;
  bottom: 4px;
  left: 4px;
  z-index: 1;
  color: var(--ssr-danger);
  font-size: 10px;
  font-weight: 600;
}

.calendar-detail {
  padding: 12px 14px;
  margin-top: 12px;
  background: var(--ssr-bg);
  border: 1px solid var(--ssr-line);
  border-radius: var(--ssr-radius-sm);
}

.calendar-detail__head {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-bottom: 8px;
}

.calendar-detail__tag {
  padding: 1px 6px;
  color: var(--ssr-success);
  font-size: 12px;
  background: var(--ssr-success-bg);
  border-radius: 999px;
}

.calendar-detail__grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
  margin: 0;
}

.calendar-detail__grid dt {
  color: var(--ssr-muted-ink);
  font-size: 12px;
}

.calendar-detail__grid dd {
  margin: 4px 0 0;
  color: var(--ssr-ink);
  font-size: var(--ssr-font-note);
  line-height: 1.5;
}

.calendar-detail__note {
  margin: 10px 0 0;
  color: var(--ssr-muted-ink);
  font-size: 12px;
  line-height: 1.6;
}

@media (max-width: 720px) {
  .calendar-cell {
    height: 42px;
    padding: 3px 4px;
  }

  .calendar-detail__grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .calendar-violation,
  .calendar-auto {
    font-size: 9px;
  }
}

@media (max-width: 420px) {
  .calendar-grid {
    gap: 3px;
  }

  .calendar-cell {
    height: 38px;
  }

  .calendar-count {
    padding: 0 3px;
    font-size: 11px;
  }
}
</style>
