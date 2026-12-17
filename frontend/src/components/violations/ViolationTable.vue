<script setup lang="ts">
import EmptyState from '@/components/EmptyState.vue'
import LoadingBlock from '@/components/LoadingBlock.vue'
import StatusTag from '@/components/StatusTag.vue'
import type { Violation } from '@/types'
import { formatDateTime } from '@/utils/format'
import { useMobile } from '@/utils/useMobile'

const mobile = useMobile()
const props = defineProps<{
  items: Violation[]
  loading: boolean
  errorMessage: string
  focusId: number | null
  /** 关联预约的可读文案（含座位与时段） */
  reservationLabel: (reservationId: number) => string
  /** 登记人：系统自动 / 管理员 #id（不展示他人姓名，NFR-006） */
  operatorLabel: (item: Violation) => string
}>()

const emit = defineEmits<{ (e: 'retry'): void }>()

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

  <div v-else-if="mobile" class="violation-list">
    <article
      v-for="row in props.items"
      :key="row.id"
      :class="{ 'is-focused': row.id === props.focusId }"
    >
      <header>
        <StatusTag kind="violation" :value="row.type" />
        <time>{{ formatDateTime(row.created_at) }}</time>
      </header>
      <p>{{ row.reason }}</p>
      <router-link
        class="link"
        :to="{ path: '/student/reservations', query: { focus: row.reservation_id } }"
      >
        {{ props.reservationLabel(row.reservation_id) }}
      </router-link>
      <footer>登记人 · {{ props.operatorLabel(row) }}</footer>
    </article>
  </div>

  <div v-else class="table-wrap">
    <el-table
      :data="props.items"
      :row-class-name="rowClass"
      style="min-width: 880px"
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

      <el-table-column label="原因" min-width="240">
        <template #default="{ row }">{{ row.reason }}</template>
      </el-table-column>

      <el-table-column label="关联预约" min-width="240">
        <template #default="{ row }">
          <router-link class="link" :to="`/student/reservations?focus=${row.reservation_id}`">
            {{ props.reservationLabel(row.reservation_id) }}
          </router-link>
        </template>
      </el-table-column>

      <el-table-column label="登记人" width="130">
        <template #default="{ row }">{{ props.operatorLabel(row) }}</template>
      </el-table-column>
    </el-table>
  </div>
</template>

<style scoped>
.violation-list article {
  padding-block: 12px;
  font-size: 14px;
}
.violation-list article + article {
  border-top: 1px solid var(--ssr-line);
}
.violation-list .is-focused {
  background: var(--ssr-primary-light);
  padding-inline: 8px;
  border-radius: var(--ssr-radius-sm);
}
.violation-list header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}
.violation-list p {
  margin: 8px 0 0;
}
.violation-list .link {
  display: flex;
  align-items: center;
  min-height: 44px;
}
.violation-list time,
.violation-list footer {
  font-size: 13px;
  color: var(--ssr-muted-ink);
}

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
</style>
