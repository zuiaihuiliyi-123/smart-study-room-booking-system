/**
 * F05 个人学习数据 mock：GET /api/v1/me/learning-stats。
 *
 * 与 backend/app/services/learning_stats_service.py 保持同一统计口径与响应结构，
 * 仅用于开发/演示（`VITE_USE_MOCK=true`）；真实联调走 FastAPI 接口。
 */
import { http } from 'msw'

import type {
  LearningStats,
  LearningStatsDaily,
  LearningStatsSummary,
  LearningStatsTopRoom,
} from '@/types'
import {
  HISTORY_ROOM_NAME,
  addDays,
  isoDateOf,
  parseIsoDate,
  resolveLearningRange,
} from '@/utils/learningStats'

import { getDb } from '../db'
import { forbidden, json, problem, requireUser, safe } from '../http'
import { formatDate, formatDateTime, serverNow } from '../time'

const INVALID_RANGE_CODE = 'LEARNING_STATS_INVALID_RANGE'

function isValidIsoDate(value: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false
  return isoDateOf(parseIsoDate(value)) === value
}

function dayCountBetween(start: string, end: string): number {
  const [sy, sm, sd] = start.split('-').map(Number)
  const [ey, em, ed] = end.split('-').map(Number)
  const startUtc = Date.UTC(sy ?? 1970, (sm ?? 1) - 1, sd ?? 1)
  const endUtc = Date.UTC(ey ?? 1970, (em ?? 1) - 1, ed ?? 1)
  return Math.round((endUtc - startUtc) / 86_400_000) + 1
}

function parseDateTimeMs(value: string | null): number | null {
  if (!value) return null
  const match = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2}))?/.exec(value)
  if (!match) return null
  const [, y, m, d, hh, mm, ss] = match
  return new Date(
    Number(y),
    Number(m) - 1,
    Number(d),
    Number(hh),
    Number(mm),
    Number(ss ?? 0),
  ).getTime()
}

function round6(value: number): number {
  return Math.round(value * 1_000_000) / 1_000_000
}

export const learningHandlers = [
  http.get('/api/v1/me/learning-stats', ({ request }) =>
    safe(() => {
      const user = requireUser(request)
      if (user.role !== '学生用户') forbidden('该操作仅限学生用户')

      const query = new URL(request.url).searchParams
      const startRaw = (query.get('start_date') ?? '').trim() || null
      const endRaw = (query.get('end_date') ?? '').trim() || null
      const now = serverNow()
      const today = formatDate(now)

      let start: string
      let end: string
      if (startRaw === null && endRaw === null) {
        const range = resolveLearningRange('7d', undefined, today)
        start = range.start
        end = range.end
      } else {
        if (startRaw === null || endRaw === null) {
          return problem(422, INVALID_RANGE_CODE, '请同时提供开始日期和结束日期')
        }
        if (!isValidIsoDate(startRaw)) {
          return problem(422, 'VALIDATION_ERROR', '开始日期格式不正确，应为日期')
        }
        if (!isValidIsoDate(endRaw)) {
          return problem(422, 'VALIDATION_ERROR', '结束日期格式不正确，应为日期')
        }
        if (startRaw > endRaw) {
          return problem(422, INVALID_RANGE_CODE, '开始日期不能晚于结束日期')
        }
        if (endRaw > today) {
          return problem(422, INVALID_RANGE_CODE, '统计结束日期不能晚于今天')
        }
        if (dayCountBetween(startRaw, endRaw) > 31) {
          return problem(422, INVALID_RANGE_CODE, '统计范围不能超过 31 个自然日')
        }
        start = startRaw
        end = endRaw
      }

      const db = getDb()
      const days = dayCountBetween(start, end)
      const buckets = new Map<string, LearningStatsDaily>()
      for (let offset = 0; offset < days; offset += 1) {
        const date = addDays(start, offset)
        buckets.set(date, {
          date,
          duration_seconds: null,
          duration_sample_count: 0,
          completed_count: 0,
          auto_completed_count: 0,
          violated_count: 0,
          is_study_day: false,
        })
      }
      const rawDuration = new Map<string, number>()
      const roomCounts = new Map<number | null, number>()
      const roomNames = new Map<number | null, string>()

      for (const record of db.reservations) {
        if (record.user_id !== user.id) continue
        if (record.reserve_date < start || record.reserve_date > end) continue
        if (record.status !== '已完成' && record.status !== '已违约') continue
        const bucket = buckets.get(record.reserve_date)
        if (!bucket) continue

        if (record.status === '已违约') {
          bucket.violated_count += 1
          continue
        }

        bucket.completed_count += 1
        const autoCompleted = record.auto_completed === true
        if (autoCompleted) bucket.auto_completed_count += 1

        const checkInMs = parseDateTimeMs(record.check_in_time)
        const checkOutMs = parseDateTimeMs(record.check_out_time)
        const validInterval =
          checkInMs !== null && checkOutMs !== null && checkOutMs > checkInMs
        if (validInterval) {
          bucket.is_study_day = true
          if (!autoCompleted) {
            const seconds = Math.floor((checkOutMs - checkInMs) / 1000)
            rawDuration.set(
              record.reserve_date,
              (rawDuration.get(record.reserve_date) ?? 0) + seconds,
            )
            bucket.duration_sample_count += 1
          }
        }

        const seat = db.seats.find((item) => item.id === record.seat_id)
        const roomKey = seat ? seat.room_id : null
        roomCounts.set(roomKey, (roomCounts.get(roomKey) ?? 0) + 1)
        const room = seat ? db.rooms.find((item) => item.id === seat.room_id) : undefined
        if (room) roomNames.set(roomKey, room.name)
      }

      const daily: LearningStatsDaily[] = [...buckets.values()].map((item) => {
        const sampleCount = item.duration_sample_count
        return {
          ...item,
          duration_seconds:
            sampleCount > 0 ? (rawDuration.get(item.date) ?? 0) : null,
        }
      })

      let durationSeconds = 0
      let durationSamples = 0
      let studyDays = 0
      let completedCount = 0
      let autoCompletedCount = 0
      let violatedCount = 0
      for (const item of daily) {
        if (item.is_study_day) studyDays += 1
        completedCount += item.completed_count
        autoCompletedCount += item.auto_completed_count
        violatedCount += item.violated_count
        durationSamples += item.duration_sample_count
        durationSeconds += item.duration_seconds ?? 0
      }

      const denominator = completedCount + violatedCount
      const summary: LearningStatsSummary = {
        duration_seconds: durationSamples > 0 ? durationSeconds : null,
        duration_sample_count: durationSamples,
        study_days: studyDays,
        completed_count: completedCount,
        auto_completed_count: autoCompletedCount,
        violated_count: violatedCount,
        fulfillment_rate:
          denominator > 0 ? round6(completedCount / denominator) : null,
      }

      const rankedRooms = [...roomCounts.entries()]
        .sort((left, right) => {
          if (left[1] !== right[1]) return right[1] - left[1]
          if (left[0] === null) return 1
          if (right[0] === null) return -1
          return left[0] - right[0]
        })
        .slice(0, 3)
      const topRooms: LearningStatsTopRoom[] = rankedRooms.map(([roomId, count]) => ({
        room_id: roomId,
        room_name: roomNames.get(roomId) ?? HISTORY_ROOM_NAME,
        completed_count: count,
        share: completedCount > 0 ? round6(count / completedCount) : 0,
      }))

      const response: LearningStats = {
        start_date: start,
        end_date: end,
        as_of: formatDateTime(now),
        duration_basis: 'recorded',
        summary,
        daily,
        top_rooms: topRooms,
      }
      return json(response)
    }),
  ),
]
