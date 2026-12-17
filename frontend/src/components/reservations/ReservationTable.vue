<script setup lang="ts">
import ReservationActions from '@/components/reservations/ReservationActions.vue'
import { useMobile } from '@/utils/useMobile'
import EmptyState from '@/components/EmptyState.vue'
import LoadingBlock from '@/components/LoadingBlock.vue'
import StatusTag from '@/components/StatusTag.vue'
import type { Reservation } from '@/types'
import { seatDisplayName, type SeatRef } from '@/utils/bookingData'
import { timeRangeText } from '@/utils/bookingRules'
import { formatMonthDayTime } from '@/utils/format'
import type { ReservationGating } from '@/utils/useMyReservations'

const props = defineProps<{
  items: Reservation[]
  loading: boolean
  errorMessage: string
  emptyText: string
  directory: Map<number, SeatRef> | null
  reviewedIds: Set<number>
  actingId: number | null
  /** 从站内消息跳转过来时高亮的记录编号 */
  focusId: number | null
  gating: ReservationGating
}>()

const emit = defineEmits<{
  (e: 'checkin', item: Reservation): void
  (e: 'checkout', item: Reservation): void
  (e: 'cancel', item: Reservation): void
  (e: 'review', item: Reservation): void
  (e: 'retry'): void
}>()

const mobile = useMobile()

function stamp(value: string | null): string {
  return value ? formatMonthDayTime(value) : '—'
}

function rowClass(data: { row: Reservation }): string {
  return props.focusId !== null && data.row.id === props.focusId ? 'ssr-row-focus' : ''
}
</script>

<template>
  <LoadingBlock v-if="props.loading" :rows="6" text="正在读取预约记录…" />

  <div v-else-if="props.errorMessage" class="panel">
    <el-alert type="error" :closable="false" show-icon title="预约记录读取失败">
      <p>{{ props.errorMessage }}</p>
    </el-alert>
    <el-button type="primary" plain @click="emit('retry')">重试</el-button>
  </div>

  <EmptyState v-else-if="props.items.length === 0" :description="props.emptyText" />

  <div v-else-if="mobile" class="reserve-list">
    <article
      v-for="row in props.items"
      :key="row.id"
      class="reserve-card"
      :class="{ 'is-focused': row.id === props.focusId }"
    >
      <header>
        <strong>{{ seatDisplayName(props.directory, row.seat_id) }} <small class="reserve-id">#{{ row.id }}</small></strong>
        <StatusTag kind="reservation" :value="row.status" />
      </header>
      <p class="reserve-time">
        {{ row.reserve_date }} · {{ timeRangeText(row.start_time, row.end_time) }}
      </p>
      <p v-if="row.check_in_time || row.check_out_time" class="reserve-stamps">
        <span v-if="row.check_in_time">签到 {{ stamp(row.check_in_time) }}</span>
        <span v-if="row.check_out_time">签退 {{ stamp(row.check_out_time) }}</span>
      </p>
      <p v-if="row.cancel_reason">
        取消原因：{{ row.cancel_reason }}<span v-if="row.cancel_time"> · {{ stamp(row.cancel_time) }}</span>
      </p>
      <template v-if="row.status === '待使用'">
        <p v-if="!props.gating.canCheckIn(row)">{{ props.gating.checkinTip(row) }}</p>
        <p v-if="!props.gating.canCancel(row)">{{ props.gating.cancelTip(row) }}</p>
      </template>
      <ReservationActions
        v-if="row.status !== '已取消' && row.status !== '已违约'"
        :row="row"
        :gating="props.gating"
        :acting-id="props.actingId"
        :reviewed-ids="props.reviewedIds"
        @checkin="emit('checkin', $event)"
        @checkout="emit('checkout', $event)"
        @cancel="emit('cancel', $event)"
        @review="emit('review', $event)"
      />
    </article>
  </div>
  <div v-else class="table-wrap">
    <el-table
      :data="props.items"
      :row-class-name="rowClass"
      style="min-width: 900px"
      border
      size="small"
    >
      <el-table-column label="预约日期" width="112">
        <template #default="{ row }">
          <div>{{ row.reserve_date }}</div>
          <div class="ssr-text-muted">#{{ row.id }}</div>
        </template>
      </el-table-column>

      <el-table-column label="时段" width="132">
        <template #default="{ row }">{{ timeRangeText(row.start_time, row.end_time) }}</template>
      </el-table-column>

      <el-table-column label="自习室 · 座位号" min-width="160">
        <template #default="{ row }">{{ seatDisplayName(props.directory, row.seat_id) }}</template>
      </el-table-column>

      <el-table-column label="状态" width="118">
        <template #default="{ row }">
          <el-tooltip
            v-if="row.cancel_reason"
            :content="`取消原因：${row.cancel_reason}（${stamp(row.cancel_time)}）`"
            placement="top"
          >
            <span><StatusTag kind="reservation" :value="row.status" /></span>
          </el-tooltip>
          <StatusTag v-else kind="reservation" :value="row.status" />
        </template>
      </el-table-column>

      <el-table-column label="签到 / 签退" width="164">
        <template #default="{ row }">
          <div>签到 {{ stamp(row.check_in_time) }}</div>
          <div>签退 {{ stamp(row.check_out_time) }}</div>
        </template>
      </el-table-column>

      <el-table-column label="操作" min-width="196" fixed="right">
        <template #default="{ row }">
          <ReservationActions
            :row="row"
            :gating="props.gating"
            :acting-id="props.actingId"
            :reviewed-ids="props.reviewedIds"
            @checkin="emit('checkin', $event)"
            @checkout="emit('checkout', $event)"
            @cancel="emit('cancel', $event)"
            @review="emit('review', $event)"
          />
        </template>
      </el-table-column>
    </el-table>
  </div>
</template>

<style scoped>
.panel {
  display: flex;
  flex-direction: column;
  gap: 10px;
  align-items: flex-start;
  padding: 14px 16px;
  background: var(--ssr-surface);
  border: 1px solid var(--ssr-line);
  border-radius: var(--ssr-radius);
}
</style>
