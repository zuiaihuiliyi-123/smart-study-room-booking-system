/**
 * 座位 mock：GET /rooms/{id}/seats、POST /seats、PATCH /seats/{id}/status、
 * PATCH /seats/status（批量）、GET /seats/occupancy（FR-003 / FR-031）、
 * GET /seats/conflicts（BR-019 冲突清单）。
 *
 * 座位只有资源状态（可用 / 维修中 / 停用）；「已预约 / 使用中」是按时段判定的
 * 派生结论，不写进 seat.status（AGENTS.md §4、BR-017）。因此占用接口返回的是
 * `{ seat, occupied, reservation }` 复合结构，而不是往座位里塞状态。
 *
 * 批量接口与占用 / 冲突接口在后端尚未实现（见交付说明的接口缺口清单）。
 */
import { http } from 'msw'

import type { Reservation, Seat, SeatOccupancy, SeatStatusBatchResult } from '@/types'

import { getDb, nextId, publicReservation, type MockDb, type ReservationRecord } from '../db'
import { abort, intParam, json, param, readBody, requireAdmin, safe, strParam } from '../http'
import { RULES, isEffective } from '../rules'
import { serverNow } from '../time'

const SEAT_STATUS: readonly Seat['status'][] = ['可用', '维修中', '停用']
const LAYOUT_COLS = 12
const LAYOUT_ROWS = 10

function deriveSeatType(hasPower: boolean, nearWindow: boolean): string {
  if (nearWindow && hasPower) return '靠窗带电源'
  if (nearWindow) return '靠窗'
  if (hasPower) return '带电源'
  return '普通'
}

/** 校验坐标合法性；返回 null 表示无坐标，非法时直接抛 mock 业务错误。 */
function normalizePos(x: unknown, y: unknown): { x: number | null; y: number | null } {
  const px = x === undefined || x === null ? null : Number(x)
  const py = y === undefined || y === null ? null : Number(y)
  if (px === null && py === null) return { x: null, y: null }
  if (px === null || py === null) {
    abort(422, 'SEAT_POSITION_INVALID', '布局坐标必须同时提供列与行')
  }
  if (
    !Number.isInteger(px) ||
    !Number.isInteger(py) ||
    px < 0 ||
    px >= LAYOUT_COLS ||
    py < 0 ||
    py >= LAYOUT_ROWS
  ) {
    abort(422, 'SEAT_POSITION_INVALID', '座位坐标超出画布范围')
  }
  return { x: px, y: py }
}

function normalizeFreeLayout(
  x: unknown,
  y: unknown,
): { x: number | null; y: number | null } {
  const hasX = x !== undefined && x !== null
  const hasY = y !== undefined && y !== null
  if (!hasX && !hasY) return { x: null, y: null }
  if (!hasX || !hasY) {
    abort(422, 'SEAT_LAYOUT_POSITION_INVALID', '自由布局坐标必须同时提供 X 与 Y')
  }
  const lx = Number(x)
  const ly = Number(y)
  if (!Number.isFinite(lx) || !Number.isFinite(ly) || lx < 0 || lx > 1 || ly < 0 || ly > 1) {
    abort(422, 'SEAT_LAYOUT_POSITION_INVALID', '自由布局坐标必须在 0～1 之间')
  }
  return { x: Math.round(lx * 10000) / 10000, y: Math.round(ly * 10000) / 10000 }
}

function ensurePosFree(
  db: MockDb,
  roomId: number,
  x: number | null,
  y: number | null,
  excludeId?: number,
): void {
  if (x === null || y === null) return
  const hit = db.seats.find(
    (seat) =>
      seat.room_id === roomId &&
      seat.pos_x === x &&
      seat.pos_y === y &&
      seat.id !== excludeId,
  )
  if (hit) {
    abort(409, 'SEAT_POSITION_OCCUPIED', `该位置已存在座位「${hit.seat_no}」，请选择空位`)
  }
}

const MOMENT = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})/

  function parseMoment(value: string): number | null {
  const matched = MOMENT.exec(value.trim())
  if (!matched) return null
  const parsed = new Date(
    Number(matched[1]),
    Number(matched[2]) - 1,
    Number(matched[3]),
    Number(matched[4]),
    Number(matched[5]),
  )
  return Number.isNaN(parsed.getTime()) ? null : parsed.getTime()
}

function startMs(record: ReservationRecord): number {
  return parseMoment(`${record.reserve_date}T${record.start_time}`) ?? 0
}

function endMs(record: ReservationRecord): number {
  return parseMoment(`${record.reserve_date}T${record.end_time}`) ?? 0
  }

  /** 某座位集合在窗口内的有效预约（左闭右开重叠）。 */
  function conflictsOf(
    db: MockDb,
    seatIds: ReadonlySet<number>,
    fromMs: number,
    toMs: number,
  ): ReservationRecord[] {
    return db.reservations.filter(
      (record) =>
          seatIds.has(record.seat_id) &&
          isEffective(record.status) &&
          startMs(record) < toMs &&
          fromMs < endMs(record),
      )
    }

    export const seatHandlers = [
      http.get('/api/v1/rooms/:roomId/seats', ({ params }) =>
          safe(() => {
          const roomId = Number(param(params, 'roomId'))
          if (!Number.isInteger(roomId)) {
            return abort(400, 'INVALID_ARGUMENT', '自习室参数不合法')
          }
          return json(getDb().seats.filter((seat) => seat.room_id === roomId))
        }),
    ),

    /**
     * FR-003 / FR-031：座位资源状态 + 该时段占用，两个维度分别返回。
     * 占用 = 存在与该时段重叠的有效预约（待使用 / 使用中）。
     */
    http.get('/api/v1/seats/occupancy', ({ request }) =>
        safe(() => {
        requireAdmin(request)
        const db = getDb()
        const query = new URL(request.url).searchParams
        const roomId = intParam(query, 'room_id', Number.NaN)
        if (!Number.isFinite(roomId)) {
          return abort(400, 'INVALID_ARGUMENT', '自习室参数不合法')
        }
        const day = strParam(query, 'reserve_date')
        const fromMs = parseMoment(`${day}T${strParam(query, 'start_time')}`)
      const toMs = parseMoment(`${day}T${strParam(query, 'end_time')}`)
          if (fromMs === null || toMs === null || fromMs >= toMs) {
            return abort(400, 'INVALID_ARGUMENT', '查询时段不合法：结束时间必须晚于开始时间')
          }

          const seats = db.seats.filter((seat) => seat.room_id === roomId)
          const seatIds = new Set(seats.map((seat) => seat.id))
          const conflicts = conflictsOf(db, seatIds, fromMs, toMs)

          const items: SeatOccupancy[] = seats.map((seat) => {
            const hit = conflicts.find((record) => record.seat_id === seat.id)
            return {
              seat,
              occupied: hit !== undefined,
              reservation: hit === undefined ? null : publicReservation(hit),
            }
          })
        return json(items)
      }),
  ),

  /** BR-019：列出与「所选座位 + 调整窗口」冲突的有效预约，仅供提示、不自动取消。 */
  http.get('/api/v1/seats/conflicts', ({ request }) =>
      safe(() => {
      requireAdmin(request)
      const db = getDb()
      const query = new URL(request.url).searchParams
      const ids = strParam(query, 'seat_ids')
        .split(',')
        .map((item) => Number(item.trim()))
        .filter((item) => Number.isInteger(item) && item > 0)
      if (ids.length === 0) {
        return abort(400, 'INVALID_ARGUMENT', '请至少选择一个座位')
      }
      const fromMs = parseMoment(strParam(query, 'start_at'))
      const toMs = parseMoment(strParam(query, 'end_at'))
      if (fromMs === null || toMs === null || fromMs >= toMs) {
        return abort(400, 'INVALID_ARGUMENT', '调整窗口不合法：结束时间必须晚于开始时间')
      }
      const records: Reservation[] = conflictsOf(db, new Set(ids), fromMs, toMs).map(
        publicReservation,
      )
      return json(records)
    }),
),

http.post('/api/v1/seats', ({ request }) =>
    safe(async () => {
    requireAdmin(request)
    const db = getDb()
    const payload = await readBody<Partial<Seat>>(request)
    const roomId = Number(payload.room_id)
    const seatNo = (payload.seat_no ?? '').trim()
    if (!Number.isInteger(roomId) || seatNo === '') {
      return abort(400, 'INVALID_ARGUMENT', '自习室与座位编号不能为空')
    }
    if (!db.rooms.some((item) => item.id === roomId)) {
      return abort(404, 'ROOM_NOT_FOUND', '自习室不存在')
    }
    if (db.seats.some((item) => item.room_id === roomId && item.seat_no === seatNo)) {
      return abort(400, 'SEAT_EXISTS', `该自习室已存在座位「${seatNo}」`)
      }
      const areaId = typeof payload.area_id === 'number' ? payload.area_id : null
      if (
        areaId !== null &&
        !db.areas.some((item) => item.id === areaId && item.room_id === roomId)
      ) {
        return abort(400, 'AREA_NOT_FOUND', '区域不存在或不属于该自习室')
      }

      const pos = normalizePos(payload.pos_x, payload.pos_y)
      ensurePosFree(db, roomId, pos.x, pos.y)
      const freeLayout = normalizeFreeLayout(payload.layout_x, payload.layout_y)
      const hasPower = payload.has_power === true
      const nearWindow = payload.near_window === true
      const seat: Seat = {
        id: nextId(db.seats),
        room_id: roomId,
        area_id: areaId,
        seat_no: seatNo,
        seat_type:
          hasPower || nearWindow
            ? deriveSeatType(hasPower, nearWindow)
            : (payload.seat_type ?? '普通'),
        has_power: hasPower,
        near_window: nearWindow,
        status: '可用',
        pos_x: pos.x,
        pos_y: pos.y,
        layout_x: freeLayout.x,
        layout_y: freeLayout.y,
      }
      db.seats.push(seat)
      return json(seat, 201)
    }),
  ),

  /**
   * FR-004：单座位资源状态调整。
   * `reason` 为审计事由（NFR-009）——后端 `SeatStatusUpdate.reason` 可选，
         * 本版界面强制填写，理由登记在交付说明中。
         */
          http.patch('/api/v1/seats/:seatId/status', ({ request, params }) =>
            safe(async () => {
            requireAdmin(request)
            const db = getDb()
            const seatId = Number(param(params, 'seatId'))
            const seat = db.seats.find((item) => item.id === seatId)
            if (!seat) return abort(404, 'SEAT_NOT_FOUND', '座位不存在')

            const payload = await readBody<{ status?: Seat['status']; reason?: string }>(request)
            if (payload.status === undefined || !SEAT_STATUS.includes(payload.status)) {
              return abort(400, 'INVALID_ARGUMENT', '座位资源状态只能是「可用 / 维修中 / 停用」')
            }
            const reason = (payload.reason ?? '').trim()
            if (reason === '') {
              return abort(400, 'INVALID_ARGUMENT', '调整座位资源状态必须填写原因')
            }
            seat.status = payload.status
            return json(seat)
          }),
      ),

      /**
       * FR-004 + BR-022：批量调整资源状态。
       * 影响面 > 1 时前端已先列出冲突清单并二次确认；本接口按 BR-019 默认口径
       * **不取消任何预约**，只把冲突清单回给调用方用于持续提示。
       */
      http.patch('/api/v1/seats/status', ({ request }) =>
          safe(async () => {
          requireAdmin(request)
          const db = getDb()
          const payload = await readBody<{
            seat_ids?: number[]
            status?: Seat['status']
            reason?: string
          }>(request)

          const status = payload.status
          if (status === undefined || !SEAT_STATUS.includes(status)) {
            return abort(400, 'INVALID_ARGUMENT', '座位资源状态只能是「可用 / 维修中 / 停用」')
          }
          const reason = (payload.reason ?? '').trim()
          if (reason === '') {
            return abort(400, 'INVALID_ARGUMENT', '调整座位资源状态必须填写原因')
          }
          const ids = Array.isArray(payload.seat_ids) ? payload.seat_ids : []
          if (ids.length === 0) return abort(400, 'INVALID_ARGUMENT', '请至少选择一个座位')

          const targets = db.seats.filter((seat) => ids.includes(seat.id))
          if (targets.length !== ids.length) {
            return abort(404, 'SEAT_NOT_FOUND', '部分座位不存在，请刷新后重试')
          }

          for (const seat of targets) seat.status = status

          const now = serverNow()
          const conflicts =
            status === '可用'
            ? []
            : conflictsOf(
            db,
            new Set(targets.map((seat) => seat.id)),
            now.getTime(),
            now.getTime() + RULES.advanceDays * 86_400_000,
          ).map(publicReservation)

          const body: SeatStatusBatchResult = { updated: targets, conflicts }
          return json(body)
        }),
    ),

  /** 管理端布局编辑：移动 / 改属性 / 改编号或分区。 */
  http.patch('/api/v1/seats/:seatId', ({ request, params }) =>
    safe(async () => {
      requireAdmin(request)
      const db = getDb()
      const seatId = Number(param(params, 'seatId'))
      const seat = db.seats.find((item) => item.id === seatId)
      if (!seat) return abort(404, 'SEAT_NOT_FOUND', '座位不存在')
      const payload = await readBody<Partial<Seat> & { reason?: string }>(request)
      const has = (key: keyof Seat) => Object.prototype.hasOwnProperty.call(payload, key)

      if (has('seat_no')) {
        const seatNo = (payload.seat_no ?? '').trim()
        if (seatNo === '') return abort(422, 'SEAT_NO_REQUIRED', '座位编号不能为空')
        if (
          seatNo !== seat.seat_no &&
          db.seats.some((item) => item.room_id === seat.room_id && item.seat_no === seatNo && item.id !== seat.id)
        ) {
          return abort(409, 'SEAT_NO_DUPLICATED', '该自习室内座位编号已存在')
        }
        seat.seat_no = seatNo
      }

      if (has('area_id')) {
        const areaId = typeof payload.area_id === 'number' ? payload.area_id : null
        if (
          areaId !== null &&
          !db.areas.some((item) => item.id === areaId && item.room_id === seat.room_id)
        ) {
          return abort(404, 'AREA_NOT_IN_ROOM', '区域不存在或不属于该自习室')
        }
        seat.area_id = areaId
      }

      if (has('pos_x') || has('pos_y')) {
        const rawX = has('pos_x') ? payload.pos_x : seat.pos_x
        const rawY = has('pos_y') ? payload.pos_y : seat.pos_y
        const pos = normalizePos(rawX, rawY)
        ensurePosFree(db, seat.room_id, pos.x, pos.y, seat.id)
        seat.pos_x = pos.x
        seat.pos_y = pos.y
      }

      if (has('layout_x') || has('layout_y')) {
        const rawX = has('layout_x') ? payload.layout_x : seat.layout_x
        const rawY = has('layout_y') ? payload.layout_y : seat.layout_y
        const freeLayout = normalizeFreeLayout(rawX, rawY)
        seat.layout_x = freeLayout.x
        seat.layout_y = freeLayout.y
      }

      let attrChanged = false
      if (has('has_power') && typeof payload.has_power === 'boolean') {
        seat.has_power = payload.has_power
        attrChanged = true
      }
      if (has('near_window') && typeof payload.near_window === 'boolean') {
        seat.near_window = payload.near_window
        attrChanged = true
      }
      if (attrChanged) {
        seat.seat_type = deriveSeatType(seat.has_power, seat.near_window)
      } else if (has('seat_type') && typeof payload.seat_type === 'string') {
        seat.seat_type = payload.seat_type
      }
      return json(seat)
    }),
  ),

  /** 删除座位：存在任意预约引用时拒绝并引导使用「停用」。 */
  http.delete('/api/v1/seats/:seatId', ({ request, params }) =>
    safe(() => {
      requireAdmin(request)
      const db = getDb()
      const seatId = Number(param(params, 'seatId'))
      const index = db.seats.findIndex((item) => item.id === seatId)
      if (index < 0) return abort(404, 'SEAT_NOT_FOUND', '座位不存在')
      const count = db.reservations.filter((item) => item.seat_id === seatId).length
      if (count > 0) {
        return abort(
          409,
          'SEAT_HAS_RESERVATIONS',
          `该座位存在 ${count} 条预约记录，不能删除；请改为「停用」`,
          { reservation_count: count },
        )
      }
      db.seats.splice(index, 1)
      return new Response(null, { status: 204 })
    }),
  ),
]
