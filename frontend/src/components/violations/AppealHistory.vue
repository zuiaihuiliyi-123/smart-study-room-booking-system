<script setup lang="ts">
/** FR-024：学生查看本人违约申诉记录与管理员处理结果。 */
import EmptyState from '@/components/EmptyState.vue'
import LoadingBlock from '@/components/LoadingBlock.vue'
import StatusTag from '@/components/StatusTag.vue'
import type { ViolationAppeal } from '@/types'
import { formatDateTime } from '@/utils/format'

const props = defineProps<{
  items: ViolationAppeal[]
  loading: boolean
  errorMessage: string
}>()

const emit = defineEmits<{ (e: 'retry'): void }>()
</script>

<template>
  <LoadingBlock v-if="props.loading" :rows="3" text="正在读取申诉记录…" />

  <div v-else-if="props.errorMessage" class="panel">
    <el-alert type="error" :closable="false" show-icon title="申诉记录读取失败">
      <p>{{ props.errorMessage }}</p>
    </el-alert>
    <el-button type="primary" plain @click="emit('retry')">重试</el-button>
  </div>

  <EmptyState
    v-else-if="props.items.length === 0"
    description="你还没有提交过违约申诉；对违约记录有异议时，可在记录产生后 7 天内申诉 1 次"
  />

  <div v-else class="table-wrap">
    <el-table :data="props.items" border size="small" style="min-width: 820px">
      <el-table-column label="违约记录" width="170">
        <template #default="{ row }">
          <span>#{{ row.violation_id }}</span>
          <StatusTag v-if="row.violation_type" class="type-tag" kind="violation" :value="row.violation_type" />
        </template>
      </el-table-column>

      <el-table-column label="申诉理由" min-width="220" show-overflow-tooltip>
        <template #default="{ row }">{{ row.reason }}</template>
      </el-table-column>

      <el-table-column label="状态" width="100">
        <template #default="{ row }">
          <StatusTag kind="appeal" :value="row.status" />
        </template>
      </el-table-column>

      <el-table-column label="审核说明" min-width="240">
        <template #default="{ row }">
          <span v-if="row.handle_note === null" class="ssr-text-muted">等待审核</span>
          <span v-else>
            {{ row.handle_note }}
            <span class="ssr-text-muted">（{{ formatDateTime(row.handled_at) }}）</span>
          </span>
        </template>
      </el-table-column>

      <el-table-column label="申诉时间" width="150">
        <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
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

.type-tag {
  margin-left: 6px;
}
</style>
