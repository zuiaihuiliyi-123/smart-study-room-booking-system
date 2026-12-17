/**
 * 候补排队 mock（v0.2.0 工作线 B · 候补排队 MVP）。
 *
 * 仅用于 `VITE_USE_MOCK=true` 的界面演示：路径与响应体对齐
 * `backend/app/api/v1/waitlist.py`；不模拟后台过期任务与优先资格的并发封锁，
 * 真实业务语义以真实后端与后端测试为准。
 */
import { http } from 'msw'

import { getDb, nextId, pushMessage } from '../db'
import { abort, intParam, json, pageOf, readBody, requireUser, safe, strParam } from '../http'
import { availableSeats, validateSeatQuery } from '../rules'
import { formatDateTime, serverNow } from '../time'

type MockWaitlistStatus = '排队中' | '优先中' | '已兑现' | '已过期' | '已取消'

interface MockWaitlistRecord {
  id: number
  user_id: number
  room_id: number
  reserve_date: string
  start_time: string
  end_time: string
  status: MockWaitlistStatus
  granted_seat_id: number | null
  granted_at: string | null
  expires_at: string | null
  created_at: string
}

/** mock 层的候补记录（页面刷新后重置，与 MockDb 内存生命周期一致）。 */
let records: MockWaitlistRecord[] = []

function roomName(roomId: number): string | null {
  return getDb().rooms.find((room) => room.id === roomId)?.name ?? null
}

function seatNo(seatId: number | null): string | null {
  if (seatId === null) return null
  return getDb().seats.find((seat) => seat.id === seatId)?.seat_no ?? null
}

function positionOf(record: MockWaitlistRecord): number | null {
  if (record.status !== '排队中') return null
  const ahead = records.filter(
    (item) =>
      item.status === '排队中' &&
      item.room_id === record.room_id &&
      item.reserve_date === record.reserve_date &&
      item.start_time === record.start_time &&
      item.end_time === record.end_time &&
      item.id < record.id,
  ).length
  return ahead + 1
}

function publicEntry(record: MockWaitlistRecord) {
  return {
    id: record.id,
    room_id: record.room_id,
    room_name: roomName(record.room_id),
    reserve_date: record.reserve_date,
    start_time: record.start_time,
    end_time: record.end_time,
    status: record.status,
    position: positionOf(record),
    granted_seat_id: record.granted_seat_id,
    granted_seat_no: seatNo(record.granted_seat_id),
    granted_at: record.granted_at,
    expires_at: record.expires_at,
    remaining_seconds: null,
    created_at: record.created_at,
  }
}

function slotInput(input: Record<string, unknown>) {
  return {
    room_id: Number(input.room_id),
    reserve_date: String(input.reserve_date ?? ''),
    start_time: String(input.start_time ?? ''),
    end_time: String(input.end_time ?? ''),
  }
}

function queryInput(query: URLSearchParams) {
  return {
    room_id: intParam(query, 'room_id', Number.NaN),
    reserve_date: strParam(query, 'reserve_date'),
    start_time: strParam(query, 'start_time'),
    end_time: strParam(query, 'end_time'),
  }
}

export const waitlistHandlers = [
  http.get('/api/v1/waitlist/slot', ({ request }) =>
    safe(() => {
      const user = requireUser(request)
      const query = new URL(request.url).searchParams
      const input = queryInput(query)
      const db = getDb()
      const plan = validateSeatQuery(db, user, input)
      if (!plan.ok) {
        return json({ enabled: false, full: false, queue_length: 0, my_entry: null })
      }
      const seats = availableSeats(db, user, plan.value)
      const queue = records.filter(
        (item) =>
          (item.status === '排队中' || item.status === '优先中') &&
          item.room_id === input.room_id &&
          item.reserve_date === input.reserve_date &&
          item.start_time === input.start_time &&
          item.end_time === input.end_time,
      )
      const mine = queue.find((item) => item.user_id === user.id) ?? null
      return json({
        enabled: true,
        full: seats.length === 0,
        queue_length: queue.length,
        my_entry: mine ? publicEntry(mine) : null,
      })
    }),
  ),

  http.get('/api/v1/waitlist/me', ({ request }) =>
    safe(() => {
      const user = requireUser(request)
      const query = new URL(request.url).searchParams
      const mine = records.filter((item) => item.user_id === user.id).reverse()
      return json(pageOf(mine.map(publicEntry), query))
    }),
  ),

  http.post('/api/v1/waitlist', ({ request }) =>
    safe(async () => {
      const user = requireUser(request)
      const db = getDb()
      const input = slotInput(await readBody<Record<string, unknown>>(request))

      const existing = records.find(
        (item) =>
          item.user_id === user.id &&
          (item.status === '排队中' || item.status === '优先中') &&
          item.room_id === input.room_id &&
          item.reserve_date === input.reserve_date &&
          item.start_time === input.start_time &&
          item.end_time === input.end_time,
      )
      if (existing) return json(publicEntry(existing))

      const plan = validateSeatQuery(db, user, input)
      if (!plan.ok) {
        return abort(plan.error.status, plan.error.code, plan.error.message)
      }
      const seats = availableSeats(db, user, plan.value)
      if (seats.length > 0) {
        return abort(409, 'WAITLIST_NOT_FULL', '当前时段仍有余座，无需候补，请直接预约')
      }

      const room = db.rooms.find((item) => item.id === input.room_id)
      const now = formatDateTime(serverNow())
      const record: MockWaitlistRecord = {
        id: nextId(records),
        user_id: user.id,
        room_id: input.room_id,
        reserve_date: input.reserve_date,
        start_time: input.start_time,
        end_time: input.end_time,
        status: '排队中',
        granted_seat_id: null,
        granted_at: null,
        expires_at: null,
        created_at: now,
      }
      records.push(record)
      pushMessage(user.id, {
        type: '预约通知',
        title: '已加入候补',
        content: `${room?.name ?? '自习室'} ${record.reserve_date} ${record.start_time.slice(0, 5)}–${record.end_time.slice(0, 5)} 已加入候补，等待座位释放。`,
        relatedType: '候补',
        relatedId: record.id,
      })
      return json(publicEntry(record))
    }),
  ),

  http.post('/api/v1/waitlist/:entryId/cancel', ({ request, params }) =>
    safe(() => {
      const user = requireUser(request)
      const entryId = Number(params.entryId)
      const record = records.find((item) => item.id === entryId && item.user_id === user.id)
      if (!record) return abort(404, 'WAITLIST_ENTRY_NOT_FOUND', '候补记录不存在')
      if (record.status !== '排队中' && record.status !== '优先中') {
        return abort(409, 'WAITLIST_NOT_ACTIVE', '该候补记录已结束，不能取消')
      }
      record.status = '已取消'
      return json({ message: '已退出候补' })
    }),
  ),
]

/** 仅供 mock 重置使用：清空内存中的候补记录。 */
export function resetWaitlistMock(): void {
  records = []
}
