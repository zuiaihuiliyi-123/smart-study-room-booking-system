<script setup lang="ts">
/**
 * 系统设置（X1 规则参数中心 / FR-064）。
 *
 * 仅系统管理员（R-04）可见：按分类展示全部可在线调整的业务规则参数；
 * 保存前二次确认（立即生效），支持恢复默认值；每次修改与恢复默认均由后端写入审计日志。
 * 部署级配置（预约粒度、连接池、密钥、注册开关等）不在此页，仍由环境变量控制。
 */
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'

import {
  listSystemConfigs,
  resetSystemConfig,
  updateSystemConfig,
  type SystemConfigGroup,
  type SystemConfigItem,
} from '@/api/system'
import EmptyState from '@/components/EmptyState.vue'
import LoadingBlock from '@/components/LoadingBlock.vue'
import PageHeader from '@/components/PageHeader.vue'
import { formatDateTime } from '@/utils/format'

const loading = ref(true)
const errorMessage = ref('')
const groups = ref<SystemConfigGroup[]>([])
const drafts = reactive<Record<string, number | undefined>>({})
const savingKey = ref('')

function errorText(error: unknown): string {
  const message = (error as { response?: { data?: { message?: string } } })?.response?.data
    ?.message
  return message ?? '系统参数读取失败，请稍后重试'
}

function syncDrafts(items: SystemConfigItem[]): void {
  for (const item of items) drafts[item.key] = item.value
}

function replaceItem(updated: SystemConfigItem): void {
  for (const group of groups.value) {
    const index = group.items.findIndex((item) => item.key === updated.key)
    if (index >= 0) {
      group.items[index] = updated
      drafts[updated.key] = updated.value
      return
    }
  }
}

async function load(): Promise<void> {
  loading.value = true
  errorMessage.value = ''
  try {
    const data = await listSystemConfigs({ silent: true })
    groups.value = (data.groups ?? []).map((group) => ({
      ...group,
      items: group.items.map((item) => ({ ...item })),
    }))
    syncDrafts(groups.value.flatMap((group) => group.items))
  } catch (error) {
    errorMessage.value = errorText(error)
  } finally {
    loading.value = false
  }
}

function isDirty(item: SystemConfigItem): boolean {
  return drafts[item.key] !== item.value
}

function rangeHint(item: SystemConfigItem): string {
  const unit = item.unit ? ` ${item.unit}` : ''
  return `范围 ${item.min}～${item.max}${unit} · 默认 ${item.default}${unit}`
}

function draftError(item: SystemConfigItem): string {
  const value = drafts[item.key]
  if (value === undefined || value === null || Number.isNaN(value)) return '请输入数字'
  if (value < item.min || value > item.max) return `须在 ${item.min}～${item.max} 之间`
  return ''
}

async function confirmAction(message: string, title: string): Promise<boolean> {
  try {
    await ElMessageBox.confirm(message, title, {
      type: 'warning',
      confirmButtonText: '确认',
      cancelButtonText: '取消',
    })
    return true
  } catch {
    return false
  }
}

async function onSave(item: SystemConfigItem): Promise<void> {
  const value = drafts[item.key]
  const problem = draftError(item)
  if (problem || value === undefined) {
    ElMessage.warning(`${item.label}：${problem || '请输入数字'}`)
    return
  }
  const unit = item.unit ? ` ${item.unit}` : ''
  const confirmed = await confirmAction(
    `将「${item.label}」由 ${item.value}${unit} 改为 ${value}${unit}？保存后立即生效。`,
    '确认修改系统参数',
  )
  if (!confirmed) return
  savingKey.value = item.key
  try {
    const updated = await updateSystemConfig(item.key, { value, version: item.version })
    replaceItem(updated)
    ElMessage.success('已保存并生效')
  } catch {
    // 拦截器已提示错误（如 409 版本冲突）；重新加载最新值与版本号
    await load()
  } finally {
    savingKey.value = ''
  }
}

async function onReset(item: SystemConfigItem): Promise<void> {
  const unit = item.unit ? ` ${item.unit}` : ''
  const confirmed = await confirmAction(
    `将「${item.label}」恢复为默认值 ${item.default}${unit}？保存后立即生效。`,
    '确认恢复默认值',
  )
  if (!confirmed) return
  savingKey.value = item.key
  try {
    const updated = await resetSystemConfig(item.key)
    replaceItem(updated)
    ElMessage.success('已恢复默认值')
  } catch {
    await load()
  } finally {
    savingKey.value = ''
  }
}

onMounted(() => {
  void load()
})
</script>

<template>
  <div class="page">
    <PageHeader
      title="系统设置"
      subtitle="调整全局业务规则参数；保存后立即生效并写入审计日志"
    />

    <el-alert class="notice" type="info" :closable="false" show-icon title="关于系统参数">
      <p>修改后立即生效（独立调度进程最多 10 秒内同步）；每次修改与恢复默认都会写入审计日志。</p>
      <p>部署级配置（预约粒度、连接池、密钥、注册开关等）仍由环境变量控制，不在此处修改。</p>
    </el-alert>

    <LoadingBlock v-if="loading" :rows="8" text="正在读取系统参数…" />

    <div v-else-if="errorMessage" class="ssr-card panel">
      <el-alert type="error" :closable="false" show-icon title="系统参数读取失败">
        <p>{{ errorMessage }}</p>
      </el-alert>
      <el-button type="primary" plain @click="load">重试</el-button>
    </div>

    <EmptyState v-else-if="groups.length === 0" description="暂无可配置的系统参数" />

    <template v-else>
      <section
        v-for="group in groups"
        :key="group.category"
        class="ssr-card config-group"
        :aria-label="group.category"
      >
        <header class="config-group__header">
          <h3>{{ group.category }}</h3>
          <span class="config-group__count">{{ group.items.length }} 项</span>
        </header>

        <div v-for="item in group.items" :key="item.key" class="config-item">
          <div class="config-item__main">
            <div class="config-item__title">
              <strong>{{ item.label }}</strong>
              <el-tag v-if="item.customized" type="warning" size="small" effect="light">
                已自定义
              </el-tag>
              <el-tag v-else type="info" size="small" effect="plain">默认值</el-tag>
              <code class="config-item__key">{{ item.key }}</code>
            </div>
            <p class="config-item__desc">{{ item.description }}</p>
            <p class="config-item__hint">{{ rangeHint(item) }}</p>
          </div>

          <div class="config-item__side">
            <div class="config-item__control">
              <el-input-number
                v-model="drafts[item.key]"
                :min="item.min"
                :max="item.max"
                :step="1"
                step-strictly
                :disabled="!item.editable || savingKey === item.key"
                :aria-label="item.label"
                controls-position="right"
              />
              <span class="config-item__unit">{{ item.unit }}</span>
            </div>
            <p v-if="isDirty(item) && draftError(item)" class="config-item__error">
              {{ draftError(item) }}
            </p>
            <div class="config-item__actions">
              <el-button
                type="primary"
                size="small"
                :loading="savingKey === item.key"
                :disabled="!item.editable || !isDirty(item) || Boolean(draftError(item))"
                @click="onSave(item)"
              >
                保存
              </el-button>
              <el-button
                size="small"
                :disabled="!item.customized || savingKey === item.key"
                @click="onReset(item)"
              >
                恢复默认
              </el-button>
            </div>
            <p v-if="item.customized" class="config-item__meta">
              {{ item.updated_by_name || '系统管理员' }} ·
              {{ item.updated_at ? formatDateTime(item.updated_at) : '—' }} · v{{ item.version }}
            </p>
          </div>
        </div>
      </section>
    </template>
  </div>
</template>

<style scoped>
.notice {
  margin-bottom: 12px;
}

.notice p {
  margin: 0 0 4px;
  font-size: var(--ssr-font-note);
  line-height: 1.6;
}

.notice p:last-child {
  margin-bottom: 0;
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

.config-group {
  margin-bottom: 16px;
}

.config-group__header {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  padding-bottom: 8px;
  margin-bottom: 4px;
  border-bottom: 1px solid var(--ssr-border, #ebeef5);
}

.config-group__header h3 {
  margin: 0;
  font-size: 16px;
}

.config-group__count {
  color: var(--ssr-muted-ink);
  font-size: var(--ssr-font-note);
}

.config-item {
  display: flex;
  gap: 24px;
  justify-content: space-between;
  padding: 14px 0;
  border-bottom: 1px dashed var(--ssr-border, #ebeef5);
}

.config-item:last-child {
  border-bottom: none;
}

.config-item__main {
  min-width: 0;
  flex: 1;
}

.config-item__title {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}

.config-item__key {
  color: var(--ssr-muted-ink);
  font-size: 12px;
}

.config-item__desc {
  margin: 6px 0 0;
  font-size: var(--ssr-font-note);
  line-height: 1.6;
}

.config-item__hint {
  margin: 4px 0 0;
  color: var(--ssr-muted-ink);
  font-size: 12px;
}

.config-item__side {
  width: 280px;
  flex-shrink: 0;
  text-align: right;
}

.config-item__control {
  display: flex;
  gap: 8px;
  align-items: center;
  justify-content: flex-end;
}

.config-item__unit {
  min-width: 48px;
  color: var(--ssr-muted-ink);
  font-size: var(--ssr-font-note);
  text-align: left;
}

.config-item__error {
  margin: 4px 0 0;
  color: var(--el-color-danger);
  font-size: 12px;
}

.config-item__actions {
  display: flex;
  gap: 8px;
  justify-content: flex-end;
  margin-top: 8px;
}

.config-item__meta {
  margin: 6px 0 0;
  color: var(--ssr-muted-ink);
  font-size: 12px;
}

@media (max-width: 720px) {
  .config-item {
    flex-direction: column;
    gap: 10px;
  }

  .config-item__side {
    width: 100%;
    text-align: left;
  }

  .config-item__control,
  .config-item__actions {
    justify-content: flex-start;
  }
}
</style>
