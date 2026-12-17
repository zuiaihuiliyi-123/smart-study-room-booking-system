import { describe, expect, it } from 'vitest'

import type { Violation } from '@/types'
import {
  appealActionText,
  appealDeadline,
  appealEligibility,
  appealStatusText,
  canAppealViolation,
} from '@/utils/violationAppeal'

function violation(overrides: Partial<Violation> = {}): Violation {
  return {
    id: 1,
    user_id: 2,
    reservation_id: 3,
    type: '自动违约',
    reason: '超时未签到',
    operator_id: null,
    created_at: '2026-12-10T10:00:00',
    revoked_at: null,
    revoked_by: null,
    revoke_reason: null,
    appeal_id: null,
    appeal_status: null,
    ...overrides,
  }
}

describe('violationAppeal', () => {
  it('记录产生后 7 天内且未申诉、未撤销 → 可申诉', () => {
    const item = violation()
    expect(canAppealViolation(item, '2026-12-12T09:00:00')).toBe(true)
    const info = appealEligibility(item, '2026-12-12T09:00:00')
    expect(info.eligible).toBe(true)
    expect(info.deadlineText).toBe('2026-12-17 10:00')
    expect(info.reason).toContain('2026-12-17 10:00')
  })

  it('恰好第 7 天截止时刻仍可申诉，超过 1 秒即不可申诉', () => {
    const item = violation()
    expect(appealDeadline(item.created_at)?.format('YYYY-MM-DD HH:mm:ss')).toBe(
      '2026-12-17 10:00:00',
    )
    expect(canAppealViolation(item, '2026-12-17T10:00:00')).toBe(true)
    const expired = appealEligibility(item, '2026-12-17T10:00:01')
    expect(expired.eligible).toBe(false)
    expect(expired.reason).toContain('7 天申诉期')
  })

  it('已撤销 / 待审核 / 已通过 / 已驳回均不可再申诉', () => {
    expect(appealEligibility(violation({ revoked_at: '2026-12-11T10:00:00' })).reason).toContain(
      '已被撤销',
    )
    expect(appealEligibility(violation({ appeal_status: '待审核' })).reason).toBe('申诉审核中')
    expect(appealEligibility(violation({ appeal_status: '已通过' })).reason).toBe('申诉已通过')
    const rejected = appealEligibility(violation({ appeal_status: '已驳回' }))
    expect(rejected.eligible).toBe(false)
    expect(rejected.reason).toContain('仅可申诉 1 次')
  })

  it('记录时间异常时不可申诉', () => {
    const info = appealEligibility(violation({ created_at: 'not-a-date' }))
    expect(info.eligible).toBe(false)
    expect(info.deadlineText).toBeNull()
  })

  it('状态文案映射', () => {
    expect(appealActionText(violation())).toBe('不可申诉')
    expect(appealActionText(violation({ appeal_status: '待审核' }))).toBe('审核中')
    expect(appealActionText(violation({ appeal_status: '已通过' }))).toBe('已通过')
    expect(appealActionText(violation({ appeal_status: '已驳回' }))).toBe('已驳回')
    expect(appealStatusText('待审核')).toContain('等待')
    expect(appealStatusText('已通过')).toContain('已撤销')
    expect(appealStatusText('已驳回')).toContain('保持有效')
  })
})
