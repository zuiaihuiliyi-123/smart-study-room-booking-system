<script setup lang="ts">
/**
 * 「我的候补」面板（v0.2.0 工作线 B · 候补排队 MVP）。
 *
 * - 候补开关关闭时接口返回 WAITLIST_DISABLED，面板直接隐藏；
 * - 仅展示排队 / 优先资格状态，系统不会自动代下单，持有人须自行去选座页提交。
 */
import { isAxiosError } from 'axios'
import { ElMessage, ElMessageBox } from 'element-plus'
import { onMounted, ref } from 'vue'

import { cancelWaitlist, listMyWaitlist } from '@/api/waitlist'
import StatusTag from '@/components/StatusTag.vue'
import type { WaitlistEntry } from '@/types'
import { shortTime, timeRangeText } from '@/utils/bookingRules'

const enabled = ref(true)
const loading = ref(false)
const errorMessage = ref('')
const entries = ref<WaitlistEntry[]>([])
const cancellingId = ref<number | null>(null)

async function load(): Promise<void> {
  loading.value = true
  errorMessage.value = ''
  try {
    const result = await listMyWaitlist({ page: 1, page_size: 50 })
    entries.value = result.items
    enabled.value = true
  } catch (error) {
    const code = isAxiosError(error)
      ? (error.response?.data as { code?: string } | undefined)?.code
      : undefined
    if (code === 'WAITLIST_DISABLED') {
      enabled.value = false
      entries.value = []
      return
    }
    errorMessage.value = '候补记录加载失败，请稍后重试'
    entries.value = []
  } finally {
    loading.value = false
  }
}

function roomText(item: WaitlistEntry): string {
  return item.room_name ?? `自习室 #${item.room_id}`
}

function isActive(item: WaitlistEntry): boolean {
  return item.status === '排队中' || item.status === '优先中'
}

function slotText(item: WaitlistEntry): string {
  if (item.status === '排队中') {
    return `第 ${item.position ?? '—'} 位`
  }
  if (item.status === '优先中') {
    const seat = item.granted_seat_no ? `座位 ${item.granted_seat_no} · ` : ''
    return `${seat}${shortTime(item.expires_at)} 前有效`
  }
  if (item.status === '已兑现' && item.granted_seat_no) {
    return `座位 ${item.granted_seat_no}`
  }
  return '—'
}

async function onCancel(item: WaitlistEntry): Promise<void> {
  try {
    await ElMessageBox.confirm(
      item.status === '优先中'
        ? '取消后优先资格会立即顺延给下一位候补用户，确认退出候补？'
        : '确认退出该时段的候补队列？',
      '退出候补',
      {
        confirmButtonText: '确认退出',
        cancelButtonText: '再想想',
        type: 'warning',
      },
    )
  } catch {
    return
  }
  cancellingId.value = item.id
  try {
    await cancelWaitlist(item.id)
    ElMessage.success('已退出候补')
    await load()
  } catch {
    // 失败提示由请求拦截器统一给出
  } finally {
    cancellingId.value = null
  }
}

onMounted(() => {
  void load()
})

defineExpose({ reload: load })
</script>

<template>
  <section v-if="enabled" class="waitlist-panel" aria-label="我的候补">
    <header class="waitlist-panel__head">
      <h3 class="waitlist-panel__title">我的候补</h3>
      <el-button link type="primary" :loading="loading" @click="load">刷新候补</el-button>
    </header>

    <el-alert
      v-if="errorMessage"
      type="error"
      :closable="false"
      show-icon
      :title="errorMessage"
    >
      <el-button type="primary" plain size="small" @click="load">重试</el-button>
    </el-alert>

    <p v-else-if="!loading && entries.length === 0" class="ssr-text-muted waitlist-panel__empty">
      还没有候补记录。选座页时段满员时可加入候补，有人取消后会按排队顺序发放优先资格。
    </p>

    <div v-else class="waitlist-panel__table-wrap">
      <el-table v-loading="loading" :data="entries" border size="small" style="min-width: 760px">
        <el-table-column label="自习室与时段" min-width="240">
          <template #default="{ row }">
            <div>{{ roomText(row) }}</div>
            <div class="ssr-text-muted">
              {{ row.reserve_date }} {{ timeRangeText(row.start_time, row.end_time) }}
            </div>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="96">
          <template #default="{ row }">
            <StatusTag kind="waitlist" :value="row.status" />
          </template>
        </el-table-column>
        <el-table-column label="排位 / 优先资格" min-width="170">
          <template #default="{ row }">{{ slotText(row) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="110" align="right">
          <template #default="{ row }">
            <el-button
              v-if="isActive(row)"
              link
              type="danger"
              :loading="cancellingId === row.id"
              @click="onCancel(row)"
            >
              退出候补
            </el-button>
            <span v-else class="ssr-text-muted">—</span>
          </template>
        </el-table-column>
      </el-table>
    </div>
  </section>
</template>

<style scoped>
.waitlist-panel {
  margin-top: 18px;
  padding: 14px;
  background: var(--ssr-card);
  border: 1px solid var(--ssr-line);
  border-radius: var(--ssr-radius);
}

.waitlist-panel__head {
  display: flex;
  gap: 12px;
  align-items: baseline;
  justify-content: space-between;
  margin-bottom: 8px;
}

.waitlist-panel__title {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
}

.waitlist-panel__empty {
  margin: 4px 0 0;
}

.waitlist-panel__table-wrap {
  overflow-x: auto;
}
</style>
