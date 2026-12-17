<script setup lang="ts">
/**
 * 座位管理（FR-003 资源状态查询 / FR-004 资源状态维护 / FR-031 实时占用展示）。
 *
 * 页面范式：FilterBar（自习室 + 分区 + 资源状态 + 时段占用 + 日期时段）→ 操作区（视图切换、
 * 选择与批量调整）→ 网格视图 / 列表视图 → 分页。资源状态调整走 `SeatStatusDrawer`（抽屉，
 * 内含 BR-019 冲突清单与二次确认），不在表格或格子上直接改状态，避免误操作。
 *
 * 口径提醒（需求原文）：FR-003 要求同时呈现**资源状态**与**该时段占用**，两者在不同列 / 不同
 * 标记上分开呈现，不合并成一个「状态」；「已被预约」不改变任何座位状态（AGENTS.md §4）。
 */
import { computed, onMounted, ref } from 'vue'

import SeatGridPanel from '@/components/admin/SeatGridPanel.vue'
import SeatLayoutEditor from '@/components/admin/SeatLayoutEditor.vue'
import SeatListTable from '@/components/admin/SeatListTable.vue'
import SeatStatusDrawer from '@/components/admin/SeatStatusDrawer.vue'
import EmptyState from '@/components/EmptyState.vue'
import FilterBar from '@/components/FilterBar.vue'
import LoadingBlock from '@/components/LoadingBlock.vue'
import PageHeader from '@/components/PageHeader.vue'
import type { SeatOccupancy } from '@/types'
import { invalidateAdminDirectory } from '@/utils/adminData'
import { isBeforeToday } from '@/utils/format'
import { useSeatManage } from '@/utils/useSeatManage'

const {
  scopeLabel,
  rooms,
  roomId,
  areaId,
  statusFilter,
  occupancyFilter,
  view,
  reserveDate,
  startTime,
  endTime,
  directory,
  items,
  loading,
  refreshing,
  errorMessage,
  occupancyNote,
  page,
  pageSize,
  total,
  paged,
  selectedIds,
  selectedSeats,
  availableIds,
  areaOptions,
  gridGroups,
  timeError,
  statusDrawerVisible,
  targetStatus,
  reason,
  conflictFrom,
  conflictTo,
  conflicts,
  conflictsQueried,
  conflictLoading,
  conflictError,
  executing,
  load,
  refresh,
  onSearch,
  onReset,
  onRoomChange,
  onPageChange,
  toggleSeat,
  selectGroup,
  clearSelection,
  openStatusDrawer,
  checkConflicts,
  executeStatusChange,
} = useSeatManage()

/** 只允许查询今天及以后：占用口径与可预约范围（BR-002 提前 7 天）保持一致 */
function disabledDate(value: Date): boolean {
  return isBeforeToday(value)
}

function onPageSizeChange(next: number): void {
  pageSize.value = next
  page.value = 1
}

function onSelectionChange(ids: number[]): void {
  selectedIds.value = ids
}

function onOpenSeat(row: SeatOccupancy): void {
  openStatusDrawer(row.seat)
}

/** 座位布局编辑模式（左键双击新增 / 移动 / 改属性 / 删除，修改即时保存） */
const layoutEditing = ref(false)
const roomSeats = computed(() => items.value.map((item) => item.seat))
const currentRoomName = computed(
  () => rooms.value.find((room) => room.id === roomId.value)?.name ?? '自习室',
)

async function onLayoutChanged(): Promise<void> {
  invalidateAdminDirectory()
  directory.value = null
  await load(true)
}

onMounted(() => {
  void load()
})
</script>

<template>
  <div class="page">
    <PageHeader
      title="座位管理"
      subtitle="按自习室和时段查看座位，批量调整座位状态，或进入布局编辑修改座位"
    />

    <FilterBar :loading="loading" @search="onSearch" @reset="onReset">
      <label class="filter-field">
        <span class="filter-field__label">自习室</span>
        <el-select v-model="roomId" class="w-160" placeholder="请选择自习室" @change="onRoomChange">
          <el-option v-for="room in rooms" :key="room.id" :label="room.name" :value="room.id" />
        </el-select>
      </label>

      <label class="filter-field">
        <span class="filter-field__label">分区</span>
        <el-select v-model="areaId" class="w-150">
          <el-option label="全部分区" value="all" />
          <el-option v-for="area in areaOptions" :key="area.id" :label="area.name" :value="area.id" />
        </el-select>
      </label>

      <label class="filter-field">
        <span class="filter-field__label">资源状态</span>
        <el-select v-model="statusFilter" class="w-120">
          <el-option label="全部" value="全部" />
          <el-option label="可用" value="可用" />
          <el-option label="维修中" value="维修中" />
          <el-option label="停用" value="停用" />
        </el-select>
      </label>

      <label class="filter-field">
        <span class="filter-field__label">时段占用</span>
        <el-select v-model="occupancyFilter" class="w-130">
          <el-option label="全部" value="全部" />
          <el-option label="可约" value="可约" />
          <el-option label="已被预约" value="已被预约" />
        </el-select>
      </label>

      <label class="filter-field">
        <span class="filter-field__label">占用日期</span>
        <el-date-picker
          v-model="reserveDate"
          class="w-150"
          type="date"
          value-format="YYYY-MM-DD"
          :disabled-date="disabledDate"
          placeholder="选择日期"
        />
      </label>

      <label class="filter-field">
        <span class="filter-field__label">时段</span>
        <el-time-select v-model="startTime" class="w-120" start="06:00" step="00:05" end="23:30" placeholder="开始" />
        <span class="ssr-text-muted">至</span>
        <el-time-select v-model="endTime" class="w-120" start="06:05" step="00:05" end="23:30" placeholder="结束" />
      </label>
    </FilterBar>

    <div class="admin-toolbar">
      <div class="admin-toolbar__buttons">
        <template v-if="!layoutEditing">
          <el-radio-group v-model="view">
            <el-radio-button value="grid">网格视图</el-radio-button>
            <el-radio-button value="list">列表视图</el-radio-button>
          </el-radio-group>
          <el-button type="primary" :disabled="selectedIds.length === 0" @click="openStatusDrawer()">
            调整资源状态（已选 {{ selectedIds.length }}）
          </el-button>
          <el-button :disabled="selectedIds.length === 0" @click="clearSelection">清空选择</el-button>
        </template>
        <el-button
          :type="layoutEditing ? 'warning' : 'primary'"
          plain
          :disabled="roomId === null"
          @click="layoutEditing = !layoutEditing"
        >
          {{ layoutEditing ? '退出布局编辑' : '编辑布局' }}
        </el-button>
        <el-button :loading="refreshing" @click="refresh()">刷新</el-button>
      </div>
      <span class="admin-toolbar__hint">
        {{
          layoutEditing
            ? '布局编辑中：左键双击区域空白新增 / 粘贴座位，左键双击座位可移动、改变属性、修改编号、复制或删除（修改即时保存）'
            : `操作范围：${scopeLabel}`
        }}
      </span>
    </div>

    <el-alert v-if="timeError !== '' && !layoutEditing" class="notice" type="warning" :closable="false" show-icon :title="timeError">
      <p v-if="occupancyNote !== ''">{{ occupancyNote }}</p>
    </el-alert>

    <section class="ssr-card">
      <LoadingBlock v-if="loading" :rows="5" text="正在读取座位与占用…" />

      <div v-else-if="errorMessage" class="panel">
        <el-alert type="error" :closable="false" show-icon title="座位数据读取失败">
          <p>{{ errorMessage }}</p>
        </el-alert>
        <el-button type="primary" plain @click="load">重试</el-button>
      </div>

      <SeatLayoutEditor
        v-else-if="layoutEditing && roomId !== null"
        :room-id="roomId"
        :room-name="currentRoomName"
        :seats="roomSeats"
        :areas="areaOptions"
        @changed="onLayoutChanged"
      />

      <EmptyState
        v-else-if="total === 0"
        description="当前筛选条件下没有座位。可切换自习室 / 分区，或清空「资源状态」「时段占用」筛选"
      />

      <template v-else>
        <SeatGridPanel
          v-if="view === 'grid'"
          :groups="gridGroups"
          :selected-ids="selectedIds"
          @toggle="toggleSeat"
          @select-group="selectGroup"
        />

        <template v-else>
          <SeatListTable
            :items="paged"
            :all-seats="items"
            :directory="directory"
            :selected-ids="selectedIds"
            @update:selected-ids="onSelectionChange"
            @open="onOpenSeat"
          />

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
      </template>
    </section>

    <el-alert class="notice" type="info" :closable="false" show-icon title="提示">
      <p>
        已被预约不会改动座位状态；调整座位状态也不会自动取消任何预约。
        批量调整前会先列出受影响的预约，确认后才执行。
      </p>
      <p>已选 {{ selectedSeats.length }} 个座位；当前时段可约座位 {{ availableIds.size }} 个。</p>
    </el-alert>

    <SeatStatusDrawer
      v-model="statusDrawerVisible"
      v-model:target-status="targetStatus"
      v-model:reason="reason"
      v-model:conflict-from="conflictFrom"
      v-model:conflict-to="conflictTo"
      :scope-label="scopeLabel"
      :directory="directory"
      :seats="selectedSeats"
      :conflicts="conflicts"
      :conflicts-queried="conflictsQueried"
      :conflict-loading="conflictLoading"
      :conflict-error="conflictError"
      :executing="executing"
      @check="checkConflicts"
      @execute="executeStatusChange"
    />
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

.w-160 {
  width: 160px;
}
</style>




