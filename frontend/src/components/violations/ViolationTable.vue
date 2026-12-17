<script setup lang="ts">
/** FR-032 违约记录表 + FR-024 申诉入口 / 撤销与申诉状态展示。 */
import EmptyState from '@/components/EmptyState.vue'
import LoadingBlock from '@/components/LoadingBlock.vue'
import StatusTag from '@/components/StatusTag.vue'
import type { Violation } from '@/types'
import { formatDateTime } from '@/utils/format'

const props = defineProps<{
  items: Violation[]
  loading: boolean
  errorMessage: string
  focusId: number | null
  /** 关联预约的可读文案（含座位与时段） */
  reservationLabel: (reservationId: number) => string
  /** 登记人：系统自动 / 管理员 #id（不展示他人姓名，NFR-006） */
  operatorLabel: (item: Violation) => string
  /** FR-024：该记录当前是否可申诉 */
  canAppeal: (item: Violation) => boolean
  /** FR-024：不可申诉原因 / 可申诉截止时间提示 */
  appealHint: (item: Violation) => string
  /** FR-024：行内状态文案（审核中 / 已通过 / 已驳回 / 不可申诉） */
  appealAction: (item: Violation) => string
}>()

const emit = defineEmits<{
  (e: 'retry'): void
  (e: 'appeal', item: Violation): void
}>()

function rowClass(data: { row: Violation }): string {
  return props.focusId !== null && data.row.id === props.focusId ? 'ssr-row-focus' : ''
}
</script>

<template>
  <LoadingBlock v-if="props.loading" :rows="6" text="正在读取违约记录…" />

  <div v-else-if="props.errorMessage" class="panel">
    <el-alert type="error" :closable="false" show-icon title="违约记录读取失败">
      <p>{{ props.errorMessage }}</p>
    </el-alert>
    <el-button type="primary" plain @click="emit('retry')">重试</el-button>
  </div>

  <EmptyState
    v-else-if="props.items.length === 0"
    description="没有违约记录，请继续保持按时签到与签退"
  />

  <div v-else class="table-wrap">
    <el-table
      :data="props.items"
      :row-class-name="rowClass"
      style="min-width: 1040px"
      border
      size="small"
    >
      <el-table-column label="违约时间" width="150">
        <template #default="{ row }">
          {{ formatDateTime(row.created_at) }}
        </template>
      </el-table-column>

      <el-table-column label="类型" width="100">
        <template #default="{ row }">
          <StatusTag kind="violation" :value="row.type" />
        </template>
      </el-table-column>

      <el-table-column label="原因" min-width="230">
        <template #default="{ row }">
          <div>{{ row.reason }}</div>
          <div v-if="row.revoked_at" class="revoked-note">
            已撤销（{{ formatDateTime(row.revoked_at) }}）：{{ row.revoke_reason || '申诉通过' }}
          </div>
        </template>
      </el-table-column>

      <el-table-column label="关联预约" min-width="230">
        <template #default="{ row }">
          <router-link class="link" :to="`/student/reservations?focus=${row.reservation_id}`">
            {{ props.reservationLabel(row.reservation_id) }}
          </router-link>
        </template>
      </el-table-column>

      <el-table-column label="登记人" width="130">
        <template #default="{ row }">{{ props.operatorLabel(row) }}</template>
      </el-table-column>

      <el-table-column label="状态" width="130">
        <template #default="{ row }">
          <div class="status-cell">
            <StatusTag kind="violationState" :value="row.revoked_at ? '已撤销' : '有效'" />
            <StatusTag v-if="row.appeal_status" kind="appeal" :value="row.appeal_status" />
          </div>
        </template>
      </el-table-column>

      <el-table-column label="申诉" width="120" fixed="right">
        <template #default="{ row }">
          <el-tooltip :content="props.appealHint(row)" placement="top">
            <el-button
              v-if="props.canAppeal(row)"
              link
              type="primary"
              size="small"
              @click="emit('appeal', row)"
            >
              申请申诉
            </el-button>
            <span v-else class="ssr-text-muted">{{ props.appealAction(row) }}</span>
          </el-tooltip>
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

.panel p {
  margin: 0;
}

.link {
  color: var(--ssr-primary-ink);
}

.revoked-note {
  margin-top: 2px;
  color: var(--ssr-muted-ink);
  font-size: var(--ssr-font-note);
  line-height: 1.5;
}

.status-cell {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}
</style>
