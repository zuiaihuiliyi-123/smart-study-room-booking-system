<script setup lang="ts">
import type { Reservation } from '@/types'
import type { ReservationGating } from '@/utils/useMyReservations'

const props = defineProps<{
  row: Reservation
  gating: ReservationGating
  actingId: number | null
  reviewedIds: Set<number>
}>()

const emit = defineEmits<{
  (e: 'checkin', item: Reservation): void
  (e: 'checkout', item: Reservation): void
  (e: 'cancel', item: Reservation): void
  (e: 'review', item: Reservation): void
}>()
</script>

<template>
  <div class="ops">
    <template v-if="row.status === '待使用'">
      <el-tooltip
        :content="props.gating.checkinTip(row)"
        :disabled="props.gating.canCheckIn(row)"
        placement="top"
      >
        <span>
          <el-button
            type="primary"
            size="small"
            :disabled="!props.gating.canCheckIn(row)"
            :loading="props.actingId === row.id"
            @click="emit('checkin', row)"
          >
            签到
          </el-button>
        </span>
      </el-tooltip>

      <el-tooltip
        :content="props.gating.cancelTip(row)"
        :disabled="props.gating.canCancel(row)"
        placement="top"
      >
        <span>
          <el-button
            size="small"
            :disabled="!props.gating.canCancel(row)"
            :loading="props.actingId === row.id"
            @click="emit('cancel', row)"
          >
            取消
          </el-button>
        </span>
      </el-tooltip>
    </template>

    <el-button
      v-else-if="row.status === '使用中'"
      type="primary"
      size="small"
      :loading="props.actingId === row.id"
      @click="emit('checkout', row)"
    >
      签退
    </el-button>

    <el-tooltip
      v-else-if="row.status === '已完成'"
      content="仅「已完成且尚未评价」的预约可评价，一单一评"
      :disabled="!props.reviewedIds.has(row.id)"
      placement="top"
    >
      <span>
        <el-button
          size="small"
          :disabled="props.reviewedIds.has(row.id)"
          @click="emit('review', row)"
        >
          {{ props.reviewedIds.has(row.id) ? '已评价' : '评价' }}
        </el-button>
      </span>
    </el-tooltip>

    <span v-else class="ssr-text-muted">该状态无可用操作</span>
  </div>
</template>

<style scoped>
.ops {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
}
</style>
