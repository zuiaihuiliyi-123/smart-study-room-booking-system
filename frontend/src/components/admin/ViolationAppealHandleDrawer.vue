<script setup lang="ts">
/**
 * 违约申诉审核抽屉（FR-024）。
 *
 * 只有「待审核」的申诉可审核：通过 / 驳回二选一，审核说明必填。
 * - 通过：撤销违约记录 → 显式重算累计有效违约次数 → 低于阈值 3 次时解除自动限制；
 * - 驳回：违约记录与违约次数保持不变；
 * 审核说明会同步给学生（站内消息）并写入审计日志（NFR-009）。
 */
import { computed, ref, watch } from 'vue'

import AuditNotice from '@/components/admin/AuditNotice.vue'
import StatusTag from '@/components/StatusTag.vue'
import type { ViolationAppeal } from '@/types'
import {
  reservationLabelOf,
  userLabelOf,
  type AdminDirectory,
} from '@/utils/adminData'
import { BOOKING_RULES } from '@/utils/bookingRules'
import { formatDateTime } from '@/utils/format'
import type { AppealDecision } from '@/utils/useViolationAppealManage'

const props = defineProps<{
  modelValue: boolean
  appeal: ViolationAppeal | null
  directory: AdminDirectory | null
  scopeLabel: string
  submitting: boolean
  /** 允许的下一步（由 composable 的 nextActions 计算，界面不自算） */
  actions: AppealDecision[]
}>()

const emit = defineEmits<{
  (e: 'update:modelValue', value: boolean): void
  (e: 'handle', decision: AppealDecision, note: string): void
}>()

const target = ref<AppealDecision | ''>('')
const note = ref('')

const threshold = BOOKING_RULES.violationThreshold

watch(
  () => [props.modelValue, props.appeal?.id] as const,
  () => {
    if (!props.modelValue) return
    target.value = props.actions[0] ?? ''
    note.value = props.appeal?.handle_note ?? ''
  },
  { immediate: true },
)

const title = computed(() =>
  props.appeal === null ? '违约申诉审核' : `违约申诉审核 · #${props.appeal.id}`,
)

const noteLabel = computed(() =>
  target.value === '已驳回' ? '驳回理由（必填）' : '审核说明 / 撤销依据（必填）',
)

const pending = computed(() => props.appeal?.status === '待审核')
</script>

<template>
  <el-drawer
    :model-value="props.modelValue"
    :title="title"
    size="620px"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <template v-if="props.appeal">
      <AuditNotice
        :scope="props.scopeLabel"
        :extra="'审核说明 / 驳回理由必填，会同步给申诉人并记入审计日志。'"
      />

      <div class="head">
        <strong>#{{ props.appeal.id }}</strong>
        <StatusTag kind="appeal" :value="props.appeal.status" />
        <StatusTag
          v-if="props.appeal.violation_type"
          kind="violation"
          :value="props.appeal.violation_type"
        />
      </div>

      <el-descriptions :column="1" border size="small">
        <el-descriptions-item label="申诉学生">
          {{ userLabelOf(props.directory, props.appeal.user_id) }}
        </el-descriptions-item>
        <el-descriptions-item label="违约记录">
          #{{ props.appeal.violation_id }}
          <span class="ssr-text-muted">
            {{ props.appeal.violation_type ?? '—' }} · {{ props.appeal.violation_reason ?? '—' }}
          </span>
        </el-descriptions-item>
        <el-descriptions-item label="违约发生时间">
          {{ formatDateTime(props.appeal.violation_created_at) }}
        </el-descriptions-item>
        <el-descriptions-item label="关联预约单">
          {{
            props.appeal.reservation_id === null
              ? '—'
              : reservationLabelOf(props.directory, props.appeal.reservation_id)
          }}
        </el-descriptions-item>
        <el-descriptions-item label="申诉理由">
          {{ props.appeal.reason }}
        </el-descriptions-item>
        <el-descriptions-item label="申诉提交时间">
          {{ formatDateTime(props.appeal.created_at) }}
        </el-descriptions-item>
        <el-descriptions-item label="当前审核记录">
          <span v-if="props.appeal.handler_id === null" class="ssr-text-muted">尚未审核</span>
          <span v-else>
            {{ props.appeal.handle_note }}
            <span class="ssr-text-muted">
              （审核人：{{ userLabelOf(props.directory, props.appeal.handler_id) }}，{{
                formatDateTime(props.appeal.handled_at)
              }}）
            </span>
          </span>
        </el-descriptions-item>
      </el-descriptions>

      <el-alert class="notice" type="info" :closable="false" show-icon title="审核结果的影响">
        <p>
          通过：撤销该条违约记录并显式重算学生累计有效违约次数；低于阈值
          {{ threshold }} 次时解除自动限制（管理员手动限制不受影响）。
        </p>
        <p>驳回：该违约记录与累计违约次数保持不变；每条违约记录仅可申诉 1 次。</p>
      </el-alert>

      <template v-if="pending && props.actions.length > 0">
        <el-form label-width="150px" @submit.prevent>
          <el-form-item label="审核结果">
            <el-radio-group v-model="target">
              <el-radio v-for="action in props.actions" :key="action" :value="action">
                {{ action === '已通过' ? '通过（撤销违约）' : '驳回（维持违约）' }}
              </el-radio>
            </el-radio-group>
          </el-form-item>

          <el-form-item :label="noteLabel">
            <el-input
              v-model="note"
              type="textarea"
              :rows="3"
              maxlength="500"
              show-word-limit
              placeholder="通过时请写明撤销依据；驳回时请写明驳回理由，便于申诉人理解"
            />
          </el-form-item>
        </el-form>

        <div class="drawer-actions">
          <el-button @click="emit('update:modelValue', false)">取消</el-button>
          <el-button
            type="primary"
            :loading="props.submitting"
            :disabled="target === '' || note.trim() === ''"
            @click="target !== '' && emit('handle', target, note)"
          >
            提交审核结果
          </el-button>
        </div>
      </template>

      <el-alert
        v-else
        class="notice"
        type="warning"
        :closable="false"
        show-icon
        title="该申诉已审核，不能再次处理"
      >
        <p>
          审核结果为「{{ props.appeal.status }}」，学生已通过站内消息收到通知；如需调整结果，请走线下核实流程。
        </p>
      </el-alert>
    </template>
  </el-drawer>
</template>

<style scoped>
.head {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  margin-bottom: 10px;
  font-size: 15px;
}

.notice {
  margin: 12px 0;
}

.notice p {
  margin: 0 0 4px;
  font-size: var(--ssr-font-note);
  line-height: 1.6;
}
</style>
