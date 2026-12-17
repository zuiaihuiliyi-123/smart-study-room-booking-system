<script setup lang="ts">
/**
 * 违约记录详情抽屉（FR-032 + FR-024）。
 *
 * 只读：展示违约记录本身、关联预约单、登记来源（自动判定 / 手动登记及其操作人），
 * 以及有效性（有效 / 已撤销）、撤销依据与申诉状态。
 * 不含导出（FR-033 已排除）；申诉审核入口在「违约申诉」页。
 */
import StatusTag from '@/components/StatusTag.vue'
import type { Violation } from '@/types'
import { operatorLabelOf, reservationLabelOf, userLabelOf, type AdminDirectory } from '@/utils/adminData'
import { formatDateTime } from '@/utils/format'

const props = defineProps<{
  modelValue: boolean
  violation: Violation | null
  directory: AdminDirectory | null
}>()

const emit = defineEmits<{ (e: 'update:modelValue', value: boolean): void }>()
</script>

<template>
  <el-drawer
    :model-value="props.modelValue"
    :title="props.violation === null ? '违约记录详情' : `违约记录详情 · #${props.violation.id}`"
    size="560px"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <template v-if="props.violation">
      <div class="head">
        <strong>#{{ props.violation.id }}</strong>
        <StatusTag kind="violation" :value="props.violation.type" />
        <StatusTag kind="violationState" :value="props.violation.revoked_at ? '已撤销' : '有效'" />
        <StatusTag
          v-if="props.violation.appeal_status"
          kind="appeal"
          :value="props.violation.appeal_status"
        />
      </div>

      <el-descriptions :column="1" border size="small">
        <el-descriptions-item label="用户">
          {{ userLabelOf(props.directory, props.violation.user_id) }}
        </el-descriptions-item>
        <el-descriptions-item label="违约类型">
          {{ props.violation.type }}
          <span class="ssr-text-muted">
            {{
              props.violation.type === '自动违约'
                ? '（系统在签到截止后自动记录）'
                : '（管理员手动登记）'
            }}
          </span>
        </el-descriptions-item>
        <el-descriptions-item label="违约原因">{{ props.violation.reason }}</el-descriptions-item>
        <el-descriptions-item label="关联预约单">
          {{ reservationLabelOf(props.directory, props.violation.reservation_id) }}
        </el-descriptions-item>
        <el-descriptions-item label="登记人 / 来源">
          {{ operatorLabelOf(props.directory, props.violation.operator_id) }}
        </el-descriptions-item>
        <el-descriptions-item label="记录时间">
          {{ formatDateTime(props.violation.created_at) }}
        </el-descriptions-item>
        <el-descriptions-item label="有效性">
          <span v-if="!props.violation.revoked_at">有效违约，计入累计违约次数与看板统计</span>
          <span v-else>
            已撤销（{{ formatDateTime(props.violation.revoked_at) }}，撤销人：{{
              props.violation.revoked_by === null
                ? '—'
                : userLabelOf(props.directory, props.violation.revoked_by)
            }}）
            <span class="revoke-reason">撤销依据：{{ props.violation.revoke_reason || '—' }}</span>
          </span>
        </el-descriptions-item>
        <el-descriptions-item label="申诉状态">
          <template v-if="props.violation.appeal_status">
            <StatusTag kind="appeal" :value="props.violation.appeal_status" />
            <span class="ssr-text-muted">
              {{
                props.violation.appeal_status === '待审核'
                  ? '等待管理员在「违约申诉」页审核'
                  : `申诉 #${props.violation.appeal_id ?? '-'} 已归档`
              }}
            </span>
          </template>
          <span v-else class="ssr-text-muted">未申诉（学生可在记录产生后 7 天内申诉 1 次）</span>
        </el-descriptions-item>
      </el-descriptions>

      <el-alert class="notice" type="info" :closable="false" show-icon title="处理说明">
        <p>
          累计有效违约次数达到 3 次时，系统会自动限制该账户 7 天，限制到期后自动解除
          （该账户另有管理员手动限制时除外）。
        </p>
        <p>
          学生申诉经管理员审核通过后，该条记录会被撤销、有效违约次数显式重算，
          低于阈值 3 次时解除自动限制；撤销不会物理删除记录，全程保留审计追溯。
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
  margin-top: 12px;
}

.notice p {
  margin: 0 0 4px;
  font-size: var(--ssr-font-note);
  line-height: 1.6;
}

.revoke-reason {
  display: block;
  color: var(--ssr-muted-ink);
  font-size: var(--ssr-font-note);
  line-height: 1.5;
}
</style>
