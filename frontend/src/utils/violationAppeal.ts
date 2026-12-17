/**
 * FR-024 违约申诉的展示与本地预检口径（仅作界面提示，权威判定在服务端）。
 *
 * - 学生本人对**有效**违约记录，在记录产生后 7 天内可申诉 1 次；
 * - 已撤销 / 已有申诉（待审核、已通过、已驳回）/ 超过 7 天 → 不可申诉；
 * - 申诉通过后撤销违约并重算有效违约次数，低于阈值 3 次时解除自动限制。
 */
import dayjs from 'dayjs'

import type { Violation, ViolationAppealStatus } from '@/types'
import { BOOKING_RULES } from '@/utils/bookingRules'

export interface AppealEligibility {
  eligible: boolean
  /** 不可申诉时的原因或可申诉时的截止时间提示 */
  reason: string
  /** 申诉截止时间（YYYY-MM-DD HH:mm），无法解析时为 null */
  deadlineText: string | null
}

/** 某条违约记录的申诉截止时刻 = 记录产生时间 + 7 天。 */
export function appealDeadline(createdAt: string): dayjs.Dayjs | null {
  const created = dayjs(createdAt)
  if (!created.isValid()) return null
  return created.add(BOOKING_RULES.appealDays, 'day')
}

/** 申诉入口是否可用 + 不可用原因（行内提示）。 */
export function appealEligibility(violation: Violation, now: Date | string = new Date()): AppealEligibility {
  const deadline = appealDeadline(violation.created_at)
  const deadlineText = deadline ? deadline.format('YYYY-MM-DD HH:mm') : null
  if (violation.revoked_at) {
    return { eligible: false, reason: '该违约记录已被撤销', deadlineText }
  }
  if (violation.appeal_status === '待审核') {
    return { eligible: false, reason: '申诉审核中', deadlineText }
  }
  if (violation.appeal_status === '已通过') {
    return { eligible: false, reason: '申诉已通过', deadlineText }
  }
  if (violation.appeal_status === '已驳回') {
    return { eligible: false, reason: '申诉已驳回（每条记录仅可申诉 1 次）', deadlineText }
  }
  if (!deadline) {
    return { eligible: false, reason: '记录时间异常，无法申诉', deadlineText: null }
  }
  if (dayjs(now).isAfter(deadline)) {
    return { eligible: false, reason: `已超过 ${BOOKING_RULES.appealDays} 天申诉期`, deadlineText }
  }
  return {
    eligible: true,
    reason: `可在 ${deadlineText} 前申诉 1 次`,
    deadlineText,
  }
}

export function canAppealViolation(violation: Violation, now: Date | string = new Date()): boolean {
  return appealEligibility(violation, now).eligible
}

/** 申诉状态 → 列表状态标签的简短文案。 */
export function appealActionText(violation: Violation): string {
  if (violation.appeal_status === '待审核') return '审核中'
  if (violation.appeal_status === '已通过') return '已通过'
  if (violation.appeal_status === '已驳回') return '已驳回'
  return '不可申诉'
}

export function appealStatusText(status: ViolationAppealStatus): string {
  if (status === '待审核') return '等待管理员审核'
  if (status === '已通过') return '已通过，违约记录已撤销'
  return '已驳回，违约记录保持有效'
}
