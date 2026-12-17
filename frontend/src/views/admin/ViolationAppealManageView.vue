<script setup lang="ts">
/**
 * 违约申诉审核（FR-024）。
 *
 * 队列口径：默认「待审核」，可按状态 / 学号 / 申诉提交时间区间筛选。
 * 审核通过后：撤销违约、显式重算学生累计有效违约次数，低于阈值 3 次时解除自动限制；
 * 驳回则维持原违约记录与次数。审核说明必填，同步站内消息并写入审计日志。
 */
import { onMounted } from 'vue'

import ViolationAppealHandleDrawer from '@/components/admin/ViolationAppealHandleDrawer.vue'
import EmptyState from '@/components/EmptyState.vue'
import FilterBar from '@/components/FilterBar.vue'
import LoadingBlock from '@/components/LoadingBlock.vue'
import PageHeader from '@/components/PageHeader.vue'
import StatusTag from '@/components/StatusTag.vue'
import { reservationLabelOf, userLabelOf } from '@/utils/adminData'
import { formatDateTime, isAfterToday } from '@/utils/format'
import { useViolationAppealManage } from '@/utils/useViolationAppealManage'

const {
  scopeLabel,
  directory,
  items,
  total,
  loading,
  refreshing,
  errorMessage,
  statusFilter,
  dateRange,
  studentNo,
  page,
  pageSize,
  detailVisible,
  detail,
  submitting,
  load,
  refresh,
  onSearch,
  onReset,
  onPageChange,
  onPageSizeChange,
  openDetail,
  nextActions,
  submitHandle,
} = useViolationAppealManage()

function disabledDate(value: Date): boolean {
  return isAfterToday(value)
}

onMounted(() => {
  void load()
})
</script>

<template>
  <div class="page">
    <PageHeader
      title="违约申诉审核"
      subtitle="学生 7 天内可对违约记录申诉 1 次；管理员通过或驳回，通过后撤销违约并重算有效违约次数"
    />

    <FilterBar :loading="loading" @search="onSearch" @reset="onReset">
      <label class="filter-field">
        <span class="filter-field__label">审核状态</span>
        <el-select v-model="statusFilter" class="w-140">
          <el-option label="待审核" value="待审核" />
          <el-option label="已通过" value="已通过" />
          <el-option label="已驳回" value="已驳回" />
          <el-option label="全部" value="全部" />
        </el-select>
      </label>

      <label class="filter-field">
        <span class="filter-field__label">申诉时间</span>
        <el-date-picker
          v-model="dateRange"
          class="w-260"
          type="daterange"
          value-format="YYYY-MM-DD"
          range-separator="至"
          start-placeholder="开始日期"
          end-placeholder="结束日期"
          :disabled-date="disabledDate"
        />
      </label>

      <label class="filter-field">
        <span class="filter-field__label">学号</span>
        <el-input
          v-model="studentNo"
          class="w-160"
          clearable
          placeholder="精确匹配学号"
          @keyup.enter="onSearch"
        />
      </label>
    </FilterBar>

    <div class="admin-toolbar">
      <div class="admin-toolbar__buttons">
        <el-button :loading="refreshing" @click="refresh()">刷新</el-button>
      </div>
      <span class="admin-toolbar__hint">操作范围：{{ scopeLabel }} · 共 {{ total }} 条申诉</span>
    </div>

    <section class="ssr-card">
      <LoadingBlock v-if="loading" :rows="6" text="正在读取违约申诉…" />

      <div v-else-if="errorMessage" class="panel">
        <el-alert type="error" :closable="false" show-icon title="违约申诉读取失败">
          <p>{{ errorMessage }}</p>
        </el-alert>
        <el-button type="primary" plain @click="load">重试</el-button>
      </div>

      <EmptyState
        v-else-if="items.length === 0"
        description="当前筛选条件下没有违约申诉。可切换审核状态或清空学号 / 时间筛选"
      />

      <template v-else>
        <div class="table-wrap">
          <el-table :data="items" size="small" border style="min-width: 1200px">
            <el-table-column label="申诉号" width="90">
              <template #default="{ row }">
                <span>#{{ row.id }}</span>
              </template>
            </el-table-column>

            <el-table-column label="申诉学生" min-width="170">
              <template #default="{ row }">{{ userLabelOf(directory, row.user_id) }}</template>
            </el-table-column>

            <el-table-column label="违约记录" min-width="230">
              <template #default="{ row }">
                <div class="violation-cell">
                  <span>#{{ row.violation_id }}</span>
                  <StatusTag
                    v-if="row.violation_type"
                    kind="violation"
                    :value="row.violation_type"
                  />
                </div>
                <div class="ssr-text-muted">{{ row.violation_reason ?? '—' }}</div>
              </template>
            </el-table-column>

            <el-table-column label="申诉理由" min-width="220" show-overflow-tooltip>
              <template #default="{ row }">{{ row.reason }}</template>
            </el-table-column>

            <el-table-column label="关联预约" min-width="200">
              <template #default="{ row }">
                {{
                  row.reservation_id === null
                    ? '—'
                    : reservationLabelOf(directory, row.reservation_id)
                }}
              </template>
            </el-table-column>

            <el-table-column label="提交时间" width="150">
              <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
            </el-table-column>

            <el-table-column label="状态" width="100">
              <template #default="{ row }">
                <StatusTag kind="appeal" :value="row.status" />
              </template>
            </el-table-column>

            <el-table-column label="处理结果" width="120" fixed="right">
              <template #default="{ row }">
                <el-button
                  v-if="row.status === '待审核'"
                  link
                  type="primary"
                  size="small"
                  @click="openDetail(row)"
                >
                  待处理
                </el-button>
                <el-tooltip v-else content="点击查看审核详情" placement="top">
                  <span
                    class="result-link"
                    role="button"
                    tabindex="0"
                    @click="openDetail(row)"
                    @keyup.enter="openDetail(row)"
                  >
                    <StatusTag kind="appeal" :value="row.status" />
                  </span>
                </el-tooltip>
              </template>
            </el-table-column>
          </el-table>
        </div>

        <div class="pager" role="navigation" aria-label="分页">
          <el-pagination
            background
            layout="total, sizes, prev, pager, next"
            :total="total"
            :current-page="page"
            :page-size="pageSize"
            :page-sizes="[20, 50, 100]"
            @current-change="onPageChange"
            @size-change="onPageSizeChange"
          />
        </div>
      </template>
    </section>

    <el-alert class="notice" type="info" :closable="false" show-icon title="关于违约申诉">
      <p>
        操作方式：点击「处理结果」列的「待处理」可查看申诉内容并进行审核；已审核的申诉显示审核结果，点击可查看审核详情。
      </p>
      <p>
        学生本人须在违约记录产生后 7 天内提交申诉，每条记录限 1 次。
        审核通过后：撤销该条违约记录、显式重算累计有效违约次数；低于阈值 3 次时解除自动限制。
      </p>
      <p>看板与违约次数只统计有效违约（未被撤销的记录）；管理员手动加入的黑名单限制不因申诉自动解除。</p>
    </el-alert>

    <ViolationAppealHandleDrawer
      v-model="detailVisible"
      :appeal="detail"
      :directory="directory"
      :scope-label="scopeLabel"
      :submitting="submitting"
      :actions="nextActions(detail)"
      @handle="submitHandle"
    />
  </div>
</template>

<style scoped>
.notice {
  margin-top: 12px;
}

.notice p {
  margin: 0 0 4px;
  font-size: var(--ssr-font-note);
  line-height: 1.6;
}

.panel {
  display: flex;
  flex-direction: column;
  gap: 10px;
  align-items: flex-start;
}

.panel p {
  margin: 0;
}

.pager {
  display: flex;
  justify-content: flex-end;
  padding-top: 12px;
}

.violation-cell {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
}

.result-link {
  display: inline-flex;
  cursor: pointer;
  border-radius: 4px;
}

.result-link:focus-visible {
  outline: 2px solid var(--ssr-primary);
  outline-offset: 2px;
}

.w-260 {
  width: 260px;
}
</style>
