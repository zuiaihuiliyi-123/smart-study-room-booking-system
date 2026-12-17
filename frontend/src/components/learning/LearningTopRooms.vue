<script setup lang="ts">
/**
 * F05 常用自习室 TOP3 横条 + 履约明细入口。
 * 比例 = 该自习室完成次数 ÷ 区间全部完成次数；链接页不支持日期筛选，已明确说明。
 */
import { computed } from 'vue'

import type { LearningStatsTopRoom } from '@/types'
import { formatShare } from '@/utils/learningStats'

const props = defineProps<{
  rooms: LearningStatsTopRoom[]
  completedCount: number
  violatedCount: number
}>()

const maxCount = computed(() =>
  Math.max(1, ...props.rooms.map((room) => room.completed_count)),
)

function barWidth(count: number): string {
  return `${Math.max(8, Math.round((count / maxCount.value) * 100))}%`
}
</script>

<template>
  <header class="ssr-card__head">
    <h3>常用自习室 TOP3</h3>
    <span class="ssr-text-muted">按区间内本人已完成预约次数排序</span>
  </header>

  <div v-if="rooms.length === 0" class="top-rooms__empty">
    区间内暂无已完成预约，暂无法统计常用自习室。
  </div>
  <ol v-else class="top-rooms">
    <li
      v-for="(room, index) in rooms"
      :key="room.room_id ?? 'history'"
      class="top-room"
    >
      <div class="top-room__head">
        <span class="top-room__rank">{{ index + 1 }}</span>
        <span class="top-room__name">{{ room.room_name }}</span>
        <span class="top-room__count">
          {{ room.completed_count }} 次 · {{ formatShare(room.share) }}
        </span>
      </div>
      <div class="top-room__track" aria-hidden="true">
        <div class="top-room__bar" :style="{ width: barWidth(room.completed_count) }" />
      </div>
    </li>
  </ol>

  <p class="top-rooms__note">
    比例 = 该自习室完成次数 ÷ 区间全部完成次数（{{ completedCount }} 次）；关联缺失的历史记录显示为「历史自习室」，
    不同房间 ID 的同名自习室分别统计。
  </p>

  <div class="fulfillment">
    <h4>履约明细</h4>
    <p class="fulfillment__counts">
      已完成 <b>{{ completedCount }}</b> 次 · 已违约 <b>{{ violatedCount }}</b> 次
    </p>
    <p class="fulfillment__links">
      <router-link to="/student/reservations">查看我的预约</router-link>
      <span aria-hidden="true">·</span>
      <router-link to="/student/violations">查看我的违约</router-link>
    </p>
    <p class="ssr-text-muted fulfillment__note">
      以上链接打开的是全部记录页，不会按当前统计区间自动筛选。
    </p>
  </div>
</template>

<style scoped>
.top-rooms__empty {
  padding: 12px 0;
  color: var(--ssr-muted-ink);
  font-size: var(--ssr-font-note);
}

.top-rooms {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 0;
  margin: 0;
  list-style: none;
}

.top-room__head {
  display: flex;
  gap: 8px;
  align-items: baseline;
  margin-bottom: 6px;
}

.top-room__rank {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 20px;
  color: var(--ssr-primary-ink);
  font-size: 12px;
  font-weight: 700;
  background: var(--ssr-primary-light);
  border-radius: 50%;
  flex-shrink: 0;
}

.top-room__name {
  min-width: 0;
  overflow: hidden;
  color: var(--ssr-ink);
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.top-room__count {
  margin-left: auto;
  color: var(--ssr-muted-ink);
  font-size: var(--ssr-font-note);
  white-space: nowrap;
}

.top-room__track {
  height: 8px;
  overflow: hidden;
  background: var(--ssr-primary-light);
  border-radius: 999px;
}

.top-room__bar {
  height: 100%;
  background: var(--ssr-primary);
  border-radius: 999px;
  transition: width 0.2s ease;
}

.top-rooms__note {
  margin: 12px 0 0;
  color: var(--ssr-muted-ink);
  font-size: 12px;
  line-height: 1.6;
}

.fulfillment {
  padding-top: 12px;
  margin-top: 14px;
  border-top: 1px dashed var(--ssr-line);
}

.fulfillment h4 {
  margin: 0 0 6px;
  color: var(--ssr-ink);
  font-size: var(--ssr-font-note);
  font-weight: 600;
}

.fulfillment__counts {
  margin: 0;
  font-size: var(--ssr-font-note);
}

.fulfillment__links {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: 8px 0 0;
  font-size: var(--ssr-font-note);
}

.fulfillment__links a {
  color: var(--ssr-primary-ink);
  font-weight: 600;
}

.fulfillment__note {
  margin: 6px 0 0;
  line-height: 1.6;
}
</style>
