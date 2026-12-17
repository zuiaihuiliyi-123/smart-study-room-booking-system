<script setup lang="ts">
/** FR-024：学生提交违约申诉弹窗（每条违约记录 7 天内限申诉 1 次）。 */
import { computed, ref, watch } from 'vue'

import type { Violation } from '@/types'
import { BOOKING_RULES } from '@/utils/bookingRules'
import { formatDateTime } from '@/utils/format'
import { appealDeadline } from '@/utils/violationAppeal'

const props = defineProps<{
  modelValue: boolean
  violation: Violation | null
  submitting: boolean
}>()

const emit = defineEmits<{
  (e: 'update:modelValue', value: boolean): void
  (e: 'submit', reason: string): void
}>()

const reason = ref('')

watch(
  () => [props.modelValue, props.violation?.id] as const,
  () => {
    if (props.modelValue) reason.value = ''
  },
  { immediate: true },
)

const deadlineText = computed(() => {
  if (!props.violation) return '—'
  return appealDeadline(props.violation.created_at)?.format('YYYY-MM-DD HH:mm') ?? '—'
})

function submit(): void {
  const text = reason.value.trim()
  if (text === '') return
  emit('submit', text)
}
</script>

<template>
  <el-dialog
    :model-value="props.modelValue"
    :title="props.violation ? `违约申诉 · 记录 #${props.violation.id}` : '违约申诉'"
    width="580px"
    :close-on-click-modal="false"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <template v-if="props.violation">
      <el-alert type="info" :closable="false" show-icon title="申诉规则" class="rule">
        <p>
          每条违约记录仅可申诉 1 次，须在记录产生后 {{ BOOKING_RULES.appealDays }}
          天内提交（本记录截止 {{ deadlineText }}）。
        </p>
        <p>
          管理员审核通过后将撤销该条违约并重算累计有效违约次数；低于阈值
          {{ BOOKING_RULES.violationThreshold }} 次时解除自动限制。
        </p>
      </el-alert>

      <el-descriptions :column="1" border size="small">
        <el-descriptions-item label="违约记录">
          #{{ props.violation.id }} · {{ props.violation.type }}
        </el-descriptions-item>
        <el-descriptions-item label="违约原因">{{ props.violation.reason }}</el-descriptions-item>
        <el-descriptions-item label="记录时间">
          {{ formatDateTime(props.violation.created_at) }}
        </el-descriptions-item>
      </el-descriptions>

      <el-form class="form" label-position="top" @submit.prevent>
        <el-form-item label="申诉理由（必填）">
          <el-input
            v-model="reason"
            type="textarea"
            :rows="4"
            maxlength="500"
            show-word-limit
            placeholder="请说明申诉理由，例如当天已签到但系统未记录、系统误判等，便于管理员核实"
          />
        </el-form-item>
      </el-form>
    </template>

    <template #footer>
      <el-button :disabled="props.submitting" @click="emit('update:modelValue', false)">
        取消
      </el-button>
      <el-button
        type="primary"
        :loading="props.submitting"
        :disabled="reason.trim() === ''"
        @click="submit"
      >
        提交申诉
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.rule {
  margin-bottom: 12px;
}

.rule p {
  margin: 0 0 4px;
  font-size: var(--ssr-font-note);
  line-height: 1.6;
}

.form {
  margin-top: 14px;
}
</style>
