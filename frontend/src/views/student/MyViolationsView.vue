<script setup lang="ts">
import { onMounted } from 'vue'

import PageHeader from '@/components/PageHeader.vue'
import AppealHistory from '@/components/violations/AppealHistory.vue'
import ViolationAppealDialog from '@/components/violations/ViolationAppealDialog.vue'
import ViolationSummary from '@/components/violations/ViolationSummary.vue'
import ViolationTable from '@/components/violations/ViolationTable.vue'
import { useMyViolations } from '@/utils/useMyViolations'

const {
  items,
  total,
  page,
  pageSize,
  loading,
  refreshing,
  errorMessage,
  focusId,
  threshold,
  appealDays,
  count,
  remaining,
  percent,
  tone,
  progressStatus,
  accountStatus,
  restricted,
  disabled,
  restrictUntil,
  appeals,
  appealsLoading,
  appealsError,
  appealDialogVisible,
  appealTarget,
  appealSubmitting,
  reservationLabel,
  operatorLabel,
  canAppeal,
  appealHint,
  appealAction,
  load,
  loadAppeals,
  refresh,
  bootstrap,
  openAppeal,
  submitAppeal,
  onPageChange,
} = useMyViolations()

onMounted(() => {
  void bootstrap()
})
</script>

<template>
  <div class="page">
    <PageHeader
      title="我的违约"
      subtitle="查看自己的违约记录、申诉进度与账户状态"
    >
      <template #actions>
        <el-button :loading="refreshing" @click="refresh()">刷新</el-button>
        <el-button type="primary" plain @click="$router.push('/student/complaints')">
          提交问题反馈
        </el-button>
      </template>
    </PageHeader>

    <ViolationSummary
      :count="count"
      :threshold="threshold"
      :percent="percent"
      :progress-status="progressStatus"
      :tone="tone"
      :account-status="accountStatus"
      :restricted="restricted"
      :disabled="disabled"
      :restrict-until="restrictUntil"
      :remaining="remaining"
    />

    <section class="ssr-card">
      <header class="ssr-card__head">
        <h3>违约记录</h3>
        <span class="ssr-text-muted">
          共 {{ total }} 条 · 有效违约记入次数；每条记录可在产生后 {{ appealDays }} 天内申诉 1 次
        </span>
      </header>

      <ViolationTable
        :items="items"
        :loading="loading"
        :error-message="errorMessage"
        :focus-id="focusId"
        :reservation-label="reservationLabel"
        :operator-label="operatorLabel"
        :can-appeal="canAppeal"
        :appeal-hint="appealHint"
        :appeal-action="appealAction"
        @retry="load"
        @appeal="openAppeal"
      />

      <div v-if="!loading && !errorMessage && total > 0" class="pager">
        <el-pagination
          background
          layout="total, prev, pager, next"
          :total="total"
          :current-page="page"
          :page-size="pageSize"
          @current-change="onPageChange"
        />
      </div>
    </section>

    <section class="ssr-card appeals-card">
      <header class="ssr-card__head">
        <h3>我的申诉</h3>
        <span class="ssr-text-muted">
          申诉审核结果会同步到站内消息；申诉通过后违约次数与账户状态自动更新
        </span>
      </header>

      <AppealHistory
        :items="appeals"
        :loading="appealsLoading"
        :error-message="appealsError"
        @retry="loadAppeals"
      />
    </section>

    <ViolationAppealDialog
      v-model="appealDialogVisible"
      :violation="appealTarget"
      :submitting="appealSubmitting"
      @submit="submitAppeal"
    />
  </div>
</template>

<style scoped>
.pager {
  display: flex;
  justify-content: flex-end;
  padding-top: 12px;
}

.appeals-card {
  margin-top: 16px;
}
</style>
