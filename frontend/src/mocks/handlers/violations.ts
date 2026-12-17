/**
 * 违约 mock：违约记录查询、手动违约登记（FR-023）与违约申诉闭环（FR-024）。
 *
 * - 手动违约登记：仅「使用中」预约、必填原因、记录操作人；
 * - 违约申诉：学生 7 天内可对本人违约记录申诉 1 次 → 管理员通过 / 驳回；
 *   通过时撤销违约并显式重算有效违约次数，低于阈值 3 次时解除自动限制；
 *   全程写入 mock 审计日志与站内消息，与后端口径保持一致。
 */
import { http } from 'msw'

import type { AuditLog, BlacklistEntry, Violation, ViolationAppeal } from '@/types'

import {
  activeBlacklistOf,
  appealOfViolation,
  getDb,
  nextId,
  pushMessage,
  recountViolations,
  restrictUser,
  withAppeal,
} from '../db'
import {
  abort,
  forbidden,
  fromError,
  json,
  pageOf,
  param,
  readBody,
  requireAdmin,
  requireUser,
  safe,
  strParam,
} from '../http'
import { RULES, validateManualViolation } from '../rules'
import { formatDateTime, serverNow } from '../time'

const DAY_MS = 86_400_000

function sortByCreatedDesc<T extends { created_at: string }>(items: readonly T[]): T[] {
  return [...items].sort((left, right) =>
    left.created_at === right.created_at ? 0 : left.created_at < right.created_at ? 1 : -1,
  )
}

function pushAudit(
  input: {
    operatorId: number | null
    actionType: string
    targetType: string
    targetId?: number | null
    reason?: string | null
    before?: unknown
    after?: unknown
  },
): void {
  const db = getDb()
  const log: AuditLog = {
    id: nextId(db.audit_logs),
    operator_id: input.operatorId,
    action_type: input.actionType,
    target_type: input.targetType,
    target_id: input.targetId ?? null,
    reason: input.reason ?? null,
    before_value: input.before === undefined ? null : JSON.stringify(input.before),
    after_value: input.after === undefined ? null : JSON.stringify(input.after),
    created_at: formatDateTime(serverNow()),
  }
  db.audit_logs.push(log)
}

/** 申诉通过后的自动限制解除：只解除自动限制，手动限制不受影响（与后端一致）。 */
function releaseAutoRestrictions(
  user: { id: number; account_status: string },
  adminId: number,
  beforeStatus: string,
): BlacklistEntry[] {
  const reason = `违约申诉通过：撤销违约后累计有效违约低于阈值 ${RULES.violationThreshold} 次，系统解除自动限制（FR-024）`
  const nowIso = formatDateTime(serverNow())
  const released = activeBlacklistOf(user.id).filter((entry) => entry.mode === '自动')
  for (const entry of released) {
    entry.released_at = nowIso
    entry.release_reason = reason
  }
  if (released.length > 0) {
    if (activeBlacklistOf(user.id).length === 0 && user.account_status === '受限') {
      user.account_status = '正常'
    }
    pushAudit({
      operatorId: adminId,
      actionType: 'BLACKLIST_RELEASE',
      targetType: 'USER',
      targetId: user.id,
      reason,
      before: { account_status: beforeStatus },
      after: { account_status: user.account_status },
    })
  }
  return released
}

export const violationHandlers = [
  http.get('/api/v1/violations/me', ({ request }) =>
    safe(() => {
      const user = requireUser(request)
      const query = new URL(request.url).searchParams
      const mine = getDb()
        .violations.filter((item) => item.user_id === user.id)
        .map(withAppeal)
      return json(pageOf(sortByCreatedDesc(mine), query))
    }),
  ),

  http.get('/api/v1/violations/me/appeals', ({ request }) =>
    safe(() => {
      const user = requireUser(request)
      const query = new URL(request.url).searchParams
      const mine = getDb().violation_appeals.filter((item) => item.user_id === user.id)
      return json(pageOf(sortByCreatedDesc(mine), query))
    }),
  ),

  /** FR-024 管理端申诉列表：状态 / 学号 / 提交时间区间筛选。 */
  http.get('/api/v1/violations/appeals', ({ request }) =>
    safe(() => {
      requireAdmin(request)
      const db = getDb()
      const query = new URL(request.url).searchParams
      const status = strParam(query, 'status')
      const studentNo = strParam(query, 'student_no')
      const from = strParam(query, 'created_from')
      const to = strParam(query, 'created_to')
      const userIds =
        studentNo === ''
          ? null
          : new Set(
              db.users
                .filter((item) => item.student_no === studentNo)
                .map((item) => item.id),
            )
      const filtered = db.violation_appeals.filter((item) => {
        if (status !== '' && item.status !== status) return false
        if (userIds !== null && !userIds.has(item.user_id)) return false
        const day = item.created_at.slice(0, 10)
        if (from !== '' && day < from) return false
        if (to !== '' && day > to) return false
        return true
      })
      return json(pageOf(sortByCreatedDesc(filtered), query))
    }),
  ),

  /** FR-024 管理员审核申诉：通过 / 驳回（审核说明必填）。 */
  http.post('/api/v1/violations/appeals/:appealId/handle', ({ request, params }) =>
    safe(async () => {
      const admin = requireAdmin(request)
      const db = getDb()
      const appealId = Number(param(params, 'appealId'))
      const payload = await readBody<{ status?: string; handle_note?: string }>(request)
      const decision = payload.status ?? ''
      const note = (payload.handle_note ?? '').trim()
      if (decision !== '已通过' && decision !== '已驳回') {
        return abort(422, 'APPEAL_DECISION_INVALID', '审核结果只能为「已通过」或「已驳回」')
      }
      if (note === '') {
        return abort(422, 'APPEAL_NOTE_REQUIRED', '请填写审核说明')
      }
      const appeal = db.violation_appeals.find((item) => item.id === appealId)
      if (!appeal) return abort(404, 'APPEAL_NOT_FOUND', '申诉记录不存在')
      if (appeal.status !== '待审核') {
        return abort(409, 'APPEAL_ALREADY_HANDLED', `该申诉已处理（当前状态：${appeal.status}），不能重复审核`)
      }
      const violation = db.violations.find((item) => item.id === appeal.violation_id)
      if (!violation) return abort(404, 'VIOLATION_NOT_FOUND', '申诉对应的违约记录不存在')
      const user = db.users.find((item) => item.id === violation.user_id)
      if (!user) return abort(404, 'USER_NOT_FOUND', '违约记录对应的用户不存在')

      const nowIso = formatDateTime(serverNow())
      const before = {
        appeal_status: appeal.status,
        violation_revoked: violation.revoked_at !== null,
        violation_count: user.violation_count,
        account_status: user.account_status,
      }
      appeal.status = decision
      appeal.handler_id = admin.id
      appeal.handle_note = note
      appeal.handled_at = nowIso

      if (decision === '已通过') {
        violation.revoked_at = nowIso
        violation.revoked_by = admin.id
        violation.revoke_reason = note
        violation.appeal_status = appeal.status
        violation.appeal_id = appeal.id
        const count = recountViolations(user.id)
        let released: BlacklistEntry[] = []
        if (count < RULES.violationThreshold) {
          released = releaseAutoRestrictions(user, admin.id, before.account_status)
        }
        const after = {
          appeal_status: appeal.status,
          violation_id: violation.id,
          violation_revoked: true,
          violation_count: user.violation_count,
          account_status: user.account_status,
          released_blacklist_ids: released.map((entry) => entry.id),
        }
        pushAudit({
          operatorId: admin.id,
          actionType: 'VIOLATION_REVOKE',
          targetType: 'VIOLATION',
          targetId: violation.id,
          reason: note,
          before: {
            revoked: false,
            violation_count: before.violation_count,
            account_status: before.account_status,
          },
          after: {
            revoked: true,
            violation_count: user.violation_count,
            account_status: user.account_status,
            released_blacklist_ids: after.released_blacklist_ids,
          },
        })
        pushAudit({
          operatorId: admin.id,
          actionType: 'VIOLATION_APPEAL_APPROVE',
          targetType: 'VIOLATION_APPEAL',
          targetId: appeal.id,
          reason: note,
          before,
          after,
        })

        let content = `你对违约记录 #${violation.id} 的申诉已通过，该条违约已撤销。累计有效违约次数已重算为 ${user.violation_count} 次。`
        if (released.length > 0) {
          content += '有效违约次数已低于阈值，账户限制已解除。'
        } else if (user.account_status === '受限') {
          content += '当前仍存在有效限制，账户保持受限状态。'
        }
        pushMessage(user.id, {
          type: '违约通知',
          title: '违约申诉已通过',
          content,
          relatedType: '违约记录',
          relatedId: violation.id,
        })
        for (const entry of released) {
          pushMessage(user.id, {
            type: '系统通知',
            title: '账户限制已解除（违约申诉）',
            content: `因违约申诉通过并撤销违约，你的自动限制（${entry.reason}）已提前解除，当前账户状态：${user.account_status}。`,
            relatedType: '黑名单',
            relatedId: entry.id,
          })
        }
      } else {
        violation.appeal_status = appeal.status
        pushAudit({
          operatorId: admin.id,
          actionType: 'VIOLATION_APPEAL_REJECT',
          targetType: 'VIOLATION_APPEAL',
          targetId: appeal.id,
          reason: note,
          before,
          after: {
            appeal_status: appeal.status,
            violation_id: violation.id,
            violation_revoked: false,
            violation_count: user.violation_count,
            account_status: user.account_status,
          },
        })
        pushMessage(user.id, {
          type: '违约通知',
          title: '违约申诉已驳回',
          content: `你对违约记录 #${violation.id} 的申诉已被驳回。审核说明：${note}。该违约记录保持有效，累计有效违约次数为 ${user.violation_count} 次。`,
          relatedType: '违约记录',
          relatedId: violation.id,
        })
      }
      return json(appeal)
    }),
  ),

  /** FR-032 管理端口径：按「违约类型 / 时间区间 / 学号」筛选全部记录。 */
  http.get('/api/v1/violations', ({ request }) =>
    safe(() => {
      requireAdmin(request)
      const db = getDb()
      const query = new URL(request.url).searchParams
      const type = strParam(query, 'type')
      const studentNo = strParam(query, 'student_no')
      const from = strParam(query, 'created_from')
      const to = strParam(query, 'created_to')
      const userIds =
        studentNo === ''
          ? null
          : new Set(
              db.users.filter((item) => item.student_no === studentNo).map((item) => item.id),
            )

      const filtered = db.violations
        .map(withAppeal)
        .filter((item) => {
          if (type !== '' && item.type !== type) return false
          if (userIds !== null && !userIds.has(item.user_id)) return false
          const day = item.created_at.slice(0, 10)
          if (from !== '' && day < from) return false
          if (to !== '' && day > to) return false
          return true
        })
      return json(pageOf(sortByCreatedDesc(filtered), query))
    }),
  ),

  http.post('/api/v1/violations/manual', ({ request }) =>
    safe(async () => {
      const admin = requireAdmin(request)
      const db = getDb()
      const payload = await readBody<{ reservation_id?: number; reason?: string }>(request)
      const reason = (payload.reason ?? '').trim()
      if (reason === '') {
        return abort(400, 'INVALID_ARGUMENT', '手动违约登记必须填写原因')
      }

      const record = db.reservations.find(
        (item) => item.id === Number(payload.reservation_id),
      )
      if (!record) return abort(404, 'RESERVATION_NOT_FOUND', '预约单不存在')
      const target = db.users.find((item) => item.id === record.user_id)
      if (!target) return abort(404, 'USER_NOT_FOUND', '预约单对应的用户不存在')

      // 违约只适用于学生；管理员账号不参与违约登记。
      if (target.role !== '学生用户') {
        return abort(409, 'VIOLATION_TARGET_NOT_STUDENT', '管理员账号不参与违约登记')
      }

      const result = validateManualViolation(record)
      if (!result.ok) return fromError(result.error)

      record.status = '已违约'
      record.updated_at = formatDateTime(serverNow())

      const violation: Violation = {
        id: nextId(db.violations),
        user_id: target.id,
        reservation_id: record.id,
        type: '手动违约',
        reason,
        operator_id: admin.id,
        created_at: formatDateTime(serverNow()),
        revoked_at: null,
        revoked_by: null,
        revoke_reason: null,
        appeal_id: null,
        appeal_status: null,
      }
      db.violations.push(violation)

      const count = recountViolations(target.id)
      pushMessage(target.id, {
        type: '违约通知',
        title: '违约记录已登记',
        content: `管理员对你的预约（${record.reserve_date} ${record.start_time.slice(0, 5)}–${record.end_time.slice(0, 5)}）登记了手动违约：${reason}。当前累计违约 ${count} 次。`,
        relatedType: '违约记录',
        relatedId: violation.id,
      })

      if (count >= RULES.violationThreshold && target.account_status !== '受限') {
        const entry = restrictUser(
          target,
          `累计有效违约达到 ${RULES.violationThreshold} 次，系统自动限制 ${RULES.restrictionDays} 天`,
        )
        pushMessage(target.id, {
          type: '系统通知',
          title: '账户已被限制',
          content: `你的累计违约已达 ${count} 次，账户自 ${entry.start_at.replace('T', ' ').slice(0, 16)} 起限制 ${RULES.restrictionDays} 天。`,
          relatedType: '黑名单',
          relatedId: entry.id,
        })
      }

      return json(violation)
    }),
  ),

  /** FR-024 学生提交违约申诉：本人记录、7 天内、每条记录限 1 次。 */
  http.post('/api/v1/violations/:violationId/appeals', ({ request, params }) =>
    safe(async () => {
      const user = requireUser(request)
      if (user.role !== '学生用户') {
        return forbidden('该操作仅限学生用户')
      }
      const db = getDb()
      const violationId = Number(param(params, 'violationId'))
      const payload = await readBody<{ reason?: string }>(request)
      const reason = (payload.reason ?? '').trim()
      if (reason === '') {
        return abort(422, 'APPEAL_REASON_REQUIRED', '请填写申诉理由')
      }
      if (reason.length > 500) {
        return abort(422, 'INVALID_ARGUMENT', '申诉理由不能超过 500 字')
      }
      const violation = db.violations.find((item) => item.id === violationId)
      if (!violation) return abort(404, 'VIOLATION_NOT_FOUND', '违约记录不存在')
      if (violation.user_id !== user.id) {
        return abort(403, 'VIOLATION_NOT_OWNER', '只能对本人的违约记录提交申诉')
      }
      if (violation.revoked_at !== null) {
        return abort(409, 'VIOLATION_ALREADY_REVOKED', '该违约记录已被撤销，无需申诉')
      }
      const deadline = new Date(violation.created_at).getTime() + RULES.appealDays * DAY_MS
      if (serverNow().getTime() > deadline) {
        return abort(
          409,
          'APPEAL_WINDOW_EXPIRED',
          `申诉期限已过：违约记录产生后 ${RULES.appealDays} 天内可申诉`,
        )
      }
      const existing = appealOfViolation(violation.id)
      if (existing) {
        return abort(409, 'APPEAL_ALREADY_EXISTS', '该违约记录已申诉过，每条记录仅可申诉 1 次')
      }
      const appeal: ViolationAppeal = {
        id: nextId(db.violation_appeals),
        violation_id: violation.id,
        user_id: user.id,
        reason,
        status: '待审核',
        handler_id: null,
        handle_note: null,
        handled_at: null,
        created_at: formatDateTime(serverNow()),
        violation_type: violation.type,
        violation_reason: violation.reason,
        violation_created_at: violation.created_at,
        reservation_id: violation.reservation_id,
      }
      db.violation_appeals.push(appeal)
      violation.appeal_id = appeal.id
      violation.appeal_status = appeal.status
      pushAudit({
        operatorId: user.id,
        actionType: 'VIOLATION_APPEAL_SUBMIT',
        targetType: 'VIOLATION_APPEAL',
        targetId: appeal.id,
        reason,
        before: undefined,
        after: {
          appeal_status: appeal.status,
          violation_id: violation.id,
          violation_count: user.violation_count,
        },
      })
      return json(appeal, 201)
    }),
  ),
]
