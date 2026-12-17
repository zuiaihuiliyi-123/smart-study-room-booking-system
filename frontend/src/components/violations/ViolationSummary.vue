<script setup lang="ts">
import { computed } from 'vue'
import { Warning } from '@element-plus/icons-vue'

import { BOOKING_RULES } from '@/utils/bookingRules'

const props = defineProps<{
  /** 累计有效违约次数 */
  count: number
  threshold: number
  percent: number
  progressStatus: 'success' | 'warning' | 'exception'
  tone: 'ok' | 'warn' | 'danger'
  accountStatus: string
  restricted: boolean
  disabled: boolean
  /** 预计解除时间；为空串表示后端未提供该字段 */
  restrictUntil: string
  remaining: number
}>()

const days = BOOKING_RULES.restrictionDays
const appealDays = BOOKING_RULES.appealDays

const consequence = computed(() => {
  if (props.count >= props.threshold) {
    return `累计违约已达阈值 ${props.threshold} 次：账户被限制，期满（限制 ${days} 天）自动解除。`
  }
  if (props.tone === 'warn') {
    return `再发生 ${props.remaining} 次违约即达到阈值 ${props.threshold} 次，届时账户将被限制 ${days} 天。`
  }
  return `累计达到 ${props.threshold} 次违约将触发限制 ${days} 天，期满自动解除。`
})
</script>

<template>
  <section class="summary">
    <div class="summary__meter">
      <div class="summary__head">
        <span class="summary__title">累计违约次数</span>
        <span class="summary__count" :class="`is-${props.tone}`">
          {{ props.count }} / {{ props.threshold }}
        </span>
      </div>
      <el-progress
        :percentage="props.percent"
        :status="props.progressStatus"
        :stroke-width="14"
        :show-text="false"
        striped
      />
      <p class="summary__consequence">{{ consequence }}</p>
      <p class="ssr-text-muted">
        次数按<b>有效</b>违约记录统计。对违约记录有异议的，可在记录产生后
        {{ appealDays }} 天内申诉 1 次；申诉通过后撤销该条违约并重算次数。
      </p>
    </div>

    <el-alert
      v-if="props.restricted || props.disabled"
      class="summary__banner"
      type="error"
      :closable="false"
      show-icon
    >
      <template #title>
        <strong>{{ props.disabled ? '账户已停用' : '账户当前处于受限状态' }}</strong>
      </template>
      <div class="summary__banner-body">
        <p>
          {{
            props.disabled
              ? '停用账户无法登录与创建预约，须由管理员恢复账户。'
              : '受限期间不能创建新预约，但可正常登录并签到使用既有预约；名下已有的未来预约保持原状、不被自动取消。'
          }}
        </p>
        <p v-if="props.restricted">
          <span class="summary__label">预计解除时间：</span>
          <b v-if="props.restrictUntil">{{ props.restrictUntil }}</b>
          <span v-else>管理员手动限制，没有自动解除时间，须由管理员解除</span>
        </p>
        <p class="summary__label">
          限制规则：累计有效违约满 {{ props.threshold }} 次，账户被限制 {{ days }} 天，期满自动解除。
        </p>
        <p class="summary__label">
          申诉通过后：撤销该条违约并重算有效违约次数，低于阈值 {{ props.threshold }} 次时解除自动限制（管理员手动限制不受影响）。
        </p>
      </div>
    </el-alert>

    <div v-else class="summary__banner summary__banner--ok">
      <el-icon class="summary__ok-icon"><Warning /></el-icon>
      <span>
        账户状态：<b>{{ props.accountStatus }}</b>，当前不受限；对违约记录有异议的，可在记录产生后
        {{ appealDays }} 天内申诉 1 次。
      </span>
    </div>
  </section>
</template>

<style scoped>
/*
 * 一块信息一张卡：进度在上、账户状态在下用分隔线隔开。
 * 原来拆成左右两张卡，账户正常时右卡只有一行字，却被拉成和左卡等高，
 * 卡内空出一大片；现在按内容堆叠，没有空栏，窄屏也不用再切列。
 */
.summary {
  display: flex;
  flex-direction: column;
  margin-bottom: 16px;
  overflow: hidden;
  background: var(--ssr-surface);
  border: 1px solid var(--ssr-line);
  border-radius: var(--ssr-radius);
}

.summary__meter,
.summary__banner {
  padding: 14px 16px;
}

/* 宽屏下进度条跟着卡片拉满会显得空，限制一下最长宽度 */
.summary__meter :deep(.el-progress) {
  max-width: 640px;
}

.summary__head {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: baseline;
  justify-content: space-between;
  max-width: 640px;
  margin-bottom: 10px;
}

.summary__title {
  font-size: 15px;
  font-weight: 600;
}

.summary__count {
  font-size: 18px;
  font-weight: 600;
}

.summary__count.is-ok {
  color: var(--ssr-success);
}

.summary__count.is-warn {
  color: var(--ssr-warning-ink);
}

.summary__count.is-danger {
  color: var(--ssr-danger);
}

.summary__consequence {
  margin: 10px 0 4px;
  font-size: var(--ssr-font-note);
  font-weight: 600;
}

.summary__banner {
  border-top: 1px solid var(--ssr-line);
}

/*
 * 受限时这里渲染的是 el-alert：不要改写它的 display / flex-direction，
 * 否则图标会被挤到文字上方并整体居中，看着像一块空白板。
 */
.summary__banner.el-alert {
  padding: 12px 16px;
  border-radius: 0;
}

.summary__banner-body {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.summary__banner-body p {
  margin: 0;
  font-size: var(--ssr-font-note);
  line-height: 1.65;
}

.summary__label {
  color: var(--ssr-muted-ink);
}

.summary__banner--ok {
  display: flex;
  flex-direction: row;
  gap: 8px;
  align-items: flex-start;
  padding: 14px 16px;
  font-size: var(--ssr-font-note);
}

.summary__ok-icon {
  flex: 0 0 auto;
  margin-top: 2px;
  color: var(--ssr-warning);
  font-size: 16px;
}
</style>
