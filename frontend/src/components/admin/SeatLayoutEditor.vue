<script setup lang="ts">
/**
 * 管理端「座位布局编辑」——复用学生端家具地图（桌子 + 椅子 + 分区）。
 *
 * - 直接拖动座位：在地图上自由摆放，松手保存自由坐标（layout_x / layout_y）；
 * - 左键双击座位：移动座位（调整分区并排到该分区末尾）/ 改变属性 / 修改编号 / 复制 / 删除 /
 *   重置位置（清除自由坐标，回到自动排布）；
 * - 左键双击分区空白处：在该分区新增座位 / 粘贴已复制座位；
 * - 靠窗与插座可同时存在；修改即时保存（各操作均调用后端并写审计）；
 * - 布局由 `buildSeatMapLayout` 根据各分区座位顺序生成，座位顺序由 `pos_x / pos_y` 决定。
 */
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'

import { createSeat, deleteSeat, updateSeat } from '@/api/seat'
import SeatMapCanvas from '@/components/booking/SeatMapCanvas.vue'
import type { MatrixCell, MatrixGroup } from '@/components/booking/types'
import type { Area, Seat } from '@/types'
import { groupSeatsByArea, toBookingFailure } from '@/utils/bookingData'
import type { SeatMapZone } from '@/utils/seatMapLayout'

const LAYOUT_COLS = 12
const LAYOUT_ROWS = 10

interface MenuState {
  open: boolean
  x: number
  y: number
  seat: Seat | null
  zoneId: string | null
}

const props = defineProps<{
  roomId: number
  roomName: string
  seats: Seat[]
  areas: Area[]
}>()

const emit = defineEmits<{ (e: 'changed'): void }>()

/** 把管理端座位映射为地图单元格：资源状态直接映射为椅子视觉态 */
const groups = computed<MatrixGroup[]>(() =>
  groupSeatsByArea(props.seats).map((group) => ({
    key: group.key,
    title: group.title,
    note: group.note,
    cells: group.seats.map((seat): MatrixCell => {
      const state = seat.status === '维修中' ? 'fix' : seat.status === '停用' ? 'off' : 'free'
      return { seat, state, occupancy: '', matched: true }
    }),
  })),
)

function areaIdFromZone(zoneId: string | null): number | null {
  if (zoneId === null || zoneId === 'unassigned') return null
  const parsed = Number(zoneId)
  return Number.isInteger(parsed) && parsed > 0 ? parsed : null
}

/** 找一个画布末尾的空闲坐标（让新座位 / 移动后的座位排在该分区末尾） */
function findEndPosition(excludeSeatId?: number): { x: number | null; y: number | null } {
  const used = new Set<string>()
  for (const seat of props.seats) {
    if (seat.id === excludeSeatId) continue
    if (seat.pos_x !== null && seat.pos_y !== null) {
      used.add(`${seat.pos_x},${seat.pos_y}`)
    }
  }
  for (let y = LAYOUT_ROWS - 1; y >= 0; y -= 1) {
    for (let x = LAYOUT_COLS - 1; x >= 0; x -= 1) {
      if (!used.has(`${x},${y}`)) return { x, y }
    }
  }
  return { x: null, y: null }
}

function areaPrefixFor(areaId: number | null | undefined): string {
  if (areaId !== null && areaId !== undefined) {
    const inArea = props.seats.filter((seat) => seat.area_id === areaId)
    for (const seat of inArea) {
      const matched = /^([A-Za-z]+)-\d+$/.exec(seat.seat_no.trim())
      if (matched) return matched[1].toUpperCase()
    }
    const area = props.areas.find((item) => item.id === areaId)
    const letter = area?.name.trim().slice(0, 1).toUpperCase() ?? ''
    if (/^[A-Z]$/.test(letter)) return letter
  }
  return 'A'
}

function nextSeatNoForArea(areaId: number | null | undefined): string {
  const prefix = areaPrefixFor(areaId)
  let max = 0
  for (const seat of props.seats) {
    const matched = /^([A-Za-z]+)-(\d+)$/.exec(seat.seat_no.trim())
    if (matched && matched[1].toUpperCase() === prefix) {
      max = Math.max(max, Number.parseInt(matched[2], 10) || 0)
    }
  }
  return `${prefix}-${String(max + 1).padStart(2, '0')}`
}

/* ---------------- 左键双击菜单 ---------------- */

const menu = reactive<MenuState>({
  open: false,
  x: 0,
  y: 0,
  seat: null,
  zoneId: null,
})

function closeMenu(): void {
  menu.open = false
}

function openMenuAt(event: MouseEvent, seat: Seat | null, zoneId: string | null): void {
  menu.open = true
  menu.x = Math.min(event.clientX, window.innerWidth - 190)
  menu.y = Math.min(event.clientY, window.innerHeight - 250)
  menu.seat = seat
  menu.zoneId = zoneId
}

function onSeatDblClick(cell: MatrixCell, event: MouseEvent): void {
  openMenuAt(event, cell.seat, null)
}

function onZoneDblClick(zone: SeatMapZone, event: MouseEvent): void {
  openMenuAt(event, null, zone.id)
}

/* ---------------- 改变属性 ---------------- */

const attrVisible = ref(false)
const attrSeat = ref<Seat | null>(null)
const attrForm = reactive({ near_window: false, has_power: false })
const attrSubmitting = ref(false)

function openAttrDialog(seat: Seat): void {
  closeMenu()
  attrSeat.value = seat
  attrForm.near_window = seat.near_window
  attrForm.has_power = seat.has_power
  attrVisible.value = true
}

function setPlainAttr(): void {
  attrForm.near_window = false
  attrForm.has_power = false
}

async function submitAttr(): Promise<void> {
  const seat = attrSeat.value
  if (!seat) return
  attrSubmitting.value = true
  try {
    await updateSeat(seat.id, {
      near_window: attrForm.near_window,
      has_power: attrForm.has_power,
      reason: '修改座位属性（布局编辑）',
    })
    ElMessage.success(`座位「${seat.seat_no}」属性已更新`)
    attrVisible.value = false
    emit('changed')
  } catch (caught) {
    ElMessage.error(toBookingFailure(caught).message)
  } finally {
    attrSubmitting.value = false
  }
}

/* ---------------- 移动座位（调整分区 / 排到分区末尾） ---------------- */

const moveVisible = ref(false)
const moveSeat = ref<Seat | null>(null)
const moveTargetAreaId = ref<number | null>(null)
const moveSubmitting = ref(false)

function openMoveDialog(seat: Seat): void {
  closeMenu()
  moveSeat.value = seat
  moveTargetAreaId.value = seat.area_id
  moveVisible.value = true
}

async function submitMove(): Promise<void> {
  const seat = moveSeat.value
  if (!seat) return
  moveSubmitting.value = true
  try {
    const targetArea = moveTargetAreaId.value ?? null
    const end = findEndPosition(seat.id)
    await updateSeat(seat.id, {
      area_id: targetArea,
      pos_x: end.x,
      pos_y: end.y,
      layout_x: null,
      layout_y: null,
      reason: '移动座位（布局编辑）',
    })
    ElMessage.success(`座位「${seat.seat_no}」已移动`)
    moveVisible.value = false
    emit('changed')
  } catch (caught) {
    ElMessage.error(toBookingFailure(caught).message)
  } finally {
    moveSubmitting.value = false
  }
}

/** 拖动结束：保存归一化自由坐标（松手即持久化） */
async function onSeatDragEnd(seat: Seat, x: number, y: number): Promise<void> {
  try {
    await updateSeat(seat.id, {
      layout_x: x,
      layout_y: y,
      reason: '拖动座位（布局编辑）',
    })
    ElMessage.success(`座位「${seat.seat_no}」位置已保存`)
    emit('changed')
  } catch (caught) {
    ElMessage.error(toBookingFailure(caught).message)
    emit('changed')
  }
}

/** 清除自由坐标，回到分区自动排布 */
async function resetSeatPosition(seat: Seat): Promise<void> {
  closeMenu()
  try {
    await updateSeat(seat.id, {
      layout_x: null,
      layout_y: null,
      reason: '重置座位位置（布局编辑）',
    })
    ElMessage.success(`座位「${seat.seat_no}」已恢复自动排布`)
    emit('changed')
  } catch (caught) {
    ElMessage.error(toBookingFailure(caught).message)
  }
}

/* ---------------- 修改编号 / 复制 / 粘贴 / 删除 ---------------- */

async function renameSeat(seat: Seat): Promise<void> {
  closeMenu()
  try {
    const { value } = await ElMessageBox.prompt('请输入新的座位编号', '修改座位编号', {
      inputValue: seat.seat_no,
      confirmButtonText: '保存',
      cancelButtonText: '取消',
      inputValidator: (raw: string) => {
        const text = (raw ?? '').trim()
        if (text === '') return '座位编号不能为空'
        if (text.length > 20) return '座位编号不能超过 20 个字符'
        return true
      },
    })
    const nextNo = (value ?? '').trim()
    if (nextNo === seat.seat_no) return
    await updateSeat(seat.id, { seat_no: nextNo, reason: '修改座位编号（布局编辑）' })
    ElMessage.success(`座位编号已改为「${nextNo}」`)
    emit('changed')
  } catch (caught) {
    if (caught !== 'cancel' && caught !== 'close') {
      ElMessage.error(toBookingFailure(caught).message)
    }
  }
}

const clipboard = ref<Seat | null>(null)

function copySeat(seat: Seat): void {
  closeMenu()
  clipboard.value = { ...seat }
  ElMessage.success(`已复制座位「${seat.seat_no}」，可在区域空白处左键双击粘贴`)
}

async function pasteSeat(targetAreaId: number | null): Promise<void> {
  const source = clipboard.value
  closeMenu()
  if (!source) return
  const end = findEndPosition()
  try {
    await createSeat({
      room_id: props.roomId,
      area_id: targetAreaId,
      seat_no: nextSeatNoForArea(targetAreaId),
      near_window: source.near_window,
      has_power: source.has_power,
      pos_x: end.x,
      pos_y: end.y,
    })
    ElMessage.success('已粘贴座位')
    emit('changed')
  } catch (caught) {
    ElMessage.error(toBookingFailure(caught).message)
  }
}

async function removeSeat(seat: Seat): Promise<void> {
  closeMenu()
  try {
    await ElMessageBox.confirm(
      `确定删除座位「${seat.seat_no}」吗？存在预约记录的座位不能删除，需改用「停用」。`,
      '确认删除座位',
      { type: 'warning', confirmButtonText: '确认删除', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  try {
    await deleteSeat(seat.id)
    ElMessage.success(`座位「${seat.seat_no}」已删除`)
    emit('changed')
  } catch (caught) {
    ElMessage.error(toBookingFailure(caught).message)
  }
}

/* ---------------- 新增座位 ---------------- */

const addVisible = ref(false)
const addSubmitting = ref(false)
const addForm = reactive<{
  seat_no: string
  area_id: number | null
  near_window: boolean
  has_power: boolean
}>({
  seat_no: '',
  area_id: null,
  near_window: false,
  has_power: false,
})

function openAddDialog(areaId: number | null): void {
  closeMenu()
  const picked =
    areaId !== null && props.areas.some((area) => area.id === areaId)
      ? areaId
      : props.areas[0]?.id ?? null
  addForm.area_id = picked
  addForm.seat_no = nextSeatNoForArea(picked)
  addForm.near_window = false
  addForm.has_power = false
  addVisible.value = true
}

function onAddAreaChange(): void {
  addForm.seat_no = nextSeatNoForArea(addForm.area_id)
}

function setPlainAddAttr(): void {
  addForm.near_window = false
  addForm.has_power = false
}

async function submitAdd(): Promise<void> {
  const seatNo = addForm.seat_no.trim()
  if (seatNo === '') {
    ElMessage.warning('请填写座位编号')
    return
  }
  addSubmitting.value = true
  try {
    const end = findEndPosition()
    await createSeat({
      room_id: props.roomId,
      area_id: addForm.area_id ?? null,
      seat_no: seatNo,
      near_window: addForm.near_window,
      has_power: addForm.has_power,
      pos_x: end.x,
      pos_y: end.y,
    })
    ElMessage.success(`已新增座位「${seatNo}」`)
    addVisible.value = false
    emit('changed')
  } catch (caught) {
    ElMessage.error(toBookingFailure(caught).message)
  } finally {
    addSubmitting.value = false
  }
}

/* ---------------- 全局事件 ---------------- */

function onDocumentClick(): void {
  if (menu.open) closeMenu()
}

function onKeydown(event: KeyboardEvent): void {
  if (event.key === 'Escape' && menu.open) closeMenu()
}

watch(
  () => props.roomId,
  () => {
    closeMenu()
    clipboard.value = null
    attrVisible.value = false
    moveVisible.value = false
    addVisible.value = false
  },
)

onMounted(() => {
  document.addEventListener('click', onDocumentClick)
  window.addEventListener('keydown', onKeydown)
})

onBeforeUnmount(() => {
  document.removeEventListener('click', onDocumentClick)
  window.removeEventListener('keydown', onKeydown)
})
</script>

<template>
  <div class="layout-editor">
    <div class="layout-editor__bar">
      <span class="layout-editor__title">{{ props.roomName }} · 布局编辑</span>
      <span class="ssr-text-muted">
        可直接拖动座位自由摆放；左键双击座位可移动、改变属性、修改编号、复制或删除；左键双击区域空白可新增 / 粘贴座位（修改即时保存）
      </span>
      <el-button size="small" type="primary" plain @click="openAddDialog(null)">新增座位</el-button>
    </div>

    <SeatMapCanvas
      :groups="groups"
      :selected-seat-id="null"
      :areas="props.areas"
      editable
      @seat-dblclick="onSeatDblClick"
      @zone-dblclick="onZoneDblClick"
      @seat-drag-end="onSeatDragEnd"
    />

    <div v-if="menu.open" class="layout-menu" :style="{ left: `${menu.x}px`, top: `${menu.y}px` }" role="menu" @click.stop>
      <template v-if="menu.seat === null">
        <button type="button" class="layout-menu__item" @click="openAddDialog(areaIdFromZone(menu.zoneId))">
          在此新增座位
        </button>
        <button
          type="button"
          class="layout-menu__item"
          :disabled="clipboard === null"
          @click="void pasteSeat(areaIdFromZone(menu.zoneId))"
        >
          粘贴座位
        </button>
        <button type="button" class="layout-menu__item is-muted" @click="closeMenu()">取消</button>
      </template>
      <template v-else>
        <button type="button" class="layout-menu__item" @click="openMoveDialog(menu.seat)">移动座位（调整分区）</button>
        <button
          v-if="menu.seat.layout_x !== null || menu.seat.layout_y !== null"
          type="button"
          class="layout-menu__item"
          @click="void resetSeatPosition(menu.seat)"
        >
          重置座位位置
        </button>
        <button type="button" class="layout-menu__item" @click="openAttrDialog(menu.seat)">改变属性</button>
        <button type="button" class="layout-menu__item" @click="void renameSeat(menu.seat)">修改编号</button>
        <button type="button" class="layout-menu__item" @click="copySeat(menu.seat)">复制座位</button>
        <button type="button" class="layout-menu__item is-danger" @click="void removeSeat(menu.seat)">删除座位</button>
        <button type="button" class="layout-menu__item is-muted" @click="closeMenu()">取消</button>
      </template>
    </div>

    <el-dialog v-model="addVisible" title="新增座位" width="460px" :close-on-click-modal="false">
      <el-form label-width="100px" @submit.prevent>
        <el-form-item label="所属分区">
          <el-select v-model="addForm.area_id" clearable placeholder="不分区" class="w-full" @change="onAddAreaChange">
            <el-option v-for="area in props.areas" :key="area.id" :label="area.name" :value="area.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="座位编号">
          <el-input v-model="addForm.seat_no" maxlength="20" placeholder="如 A-11" />
        </el-form-item>
        <el-form-item label="属性">
          <div class="attr-row">
            <el-checkbox v-model="addForm.near_window">靠窗</el-checkbox>
            <el-checkbox v-model="addForm.has_power">插座</el-checkbox>
            <el-button link type="primary" @click="setPlainAddAttr">设为普通</el-button>
          </div>
          <span class="ssr-text-muted">靠窗与插座可同时勾选；都不选即为普通座位</span>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button :disabled="addSubmitting" @click="addVisible = false">取消</el-button>
        <el-button type="primary" :loading="addSubmitting" @click="void submitAdd()">确认新增</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="attrVisible" title="改变属性" width="440px" :close-on-click-modal="false">
      <template v-if="attrSeat">
        <p class="attr-seat">
          座位 <b>{{ attrSeat.seat_no }}</b>（当前：{{
            attrSeat.near_window && attrSeat.has_power
              ? '靠窗 + 插座'
              : attrSeat.near_window
                ? '靠窗'
                : attrSeat.has_power
                  ? '插座'
                  : '普通'
          }}）
        </p>
        <el-form label-width="80px" @submit.prevent>
          <el-form-item label="属性">
            <div class="attr-row">
              <el-checkbox v-model="attrForm.near_window">靠窗</el-checkbox>
              <el-checkbox v-model="attrForm.has_power">插座</el-checkbox>
              <el-button link type="primary" @click="setPlainAttr">设为普通</el-button>
            </div>
            <span class="ssr-text-muted">靠窗与插座可同时存在；都不选即为普通座位</span>
          </el-form-item>
        </el-form>
      </template>
      <template #footer>
        <el-button :disabled="attrSubmitting" @click="attrVisible = false">取消</el-button>
        <el-button type="primary" :loading="attrSubmitting" @click="void submitAttr()">保存属性</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="moveVisible" title="移动座位" width="440px" :close-on-click-modal="false">
      <template v-if="moveSeat">
        <p class="attr-seat">
          座位 <b>{{ moveSeat.seat_no }}</b> 当前属于「{{
            props.areas.find((area) => area.id === moveSeat?.area_id)?.name ?? '未分区'
          }}」。选择目标分区后，座位将排到该分区末尾。
        </p>
        <el-form label-width="90px" @submit.prevent>
          <el-form-item label="目标分区">
            <el-select v-model="moveTargetAreaId" clearable placeholder="不分区" class="w-full">
              <el-option v-for="area in props.areas" :key="area.id" :label="area.name" :value="area.id" />
            </el-select>
          </el-form-item>
        </el-form>
      </template>
      <template #footer>
        <el-button :disabled="moveSubmitting" @click="moveVisible = false">取消</el-button>
        <el-button type="primary" :loading="moveSubmitting" @click="void submitMove()">确认移动</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.layout-editor {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.layout-editor__bar {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 14px;
  align-items: center;
  font-size: var(--ssr-font-note);
}

.layout-editor__title {
  font-weight: 600;
  color: var(--ssr-ink);
}

.layout-editor__bar .ssr-text-muted {
  flex: 1 1 320px;
}

.layout-menu {
  position: fixed;
  z-index: 4000;
  display: flex;
  flex-direction: column;
  min-width: 150px;
  padding: 4px;
  background: var(--ssr-surface);
  border: 1px solid var(--ssr-line-strong);
  border-radius: 8px;
  box-shadow: 0 8px 24px rgb(0 0 0 / 16%);
}

.layout-menu__item {
  padding: 7px 10px;
  color: var(--ssr-ink);
  font-size: var(--ssr-font-note);
  text-align: left;
  cursor: pointer;
  background: transparent;
  border: 0;
  border-radius: 5px;
}

.layout-menu__item:hover:not(:disabled) {
  background: var(--ssr-primary-light);
  color: var(--ssr-primary-ink);
}

.layout-menu__item:disabled {
  color: var(--ssr-muted-ink);
  cursor: not-allowed;
}

.layout-menu__item.is-danger {
  color: var(--ssr-danger);
}

.layout-menu__item.is-muted {
  color: var(--ssr-muted-ink);
  border-top: 1px solid var(--ssr-line);
}

.attr-row {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
}

.attr-seat {
  margin: 0 0 12px;
  font-size: var(--ssr-font-body);
}

.w-full {
  width: 100%;
}
</style>
