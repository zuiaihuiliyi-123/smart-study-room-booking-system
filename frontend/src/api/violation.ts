import { http, type RequestOptions } from './request'
import type { PageResult, Violation, ViolationAppeal } from '@/types'

/** FR-032：管理员按「类型 / 时间区间 / 学号」查询全部违约记录。 */
export interface ViolationQuery {
  /** 违约类型：自动违约 / 手动违约 */
  type?: string
  /** 违约产生时间区间（含端点），形如 `2026-10-01` */
  created_from?: string
  created_to?: string
  /** 学号精确匹配 */
  student_no?: string
  page?: number
  page_size?: number
}

/** FR-024：管理员查询违约申诉（状态 / 学号 / 提交时间区间）。 */
export interface ViolationAppealQuery {
  status?: string
  student_no?: string
  created_from?: string
  created_to?: string
  page?: number
  page_size?: number
}

export const listMyViolations = (params: { page?: number; page_size?: number }) =>
  http.get<PageResult<Violation>>('/violations/me', params)

export const listAllViolations = (params: ViolationQuery) =>
  http.get<PageResult<Violation>>('/violations', params)

/** FR-023：管理员手动违约登记（仅「使用中」，必填原因，累加违约次数）。 */
export const registerManualViolation = (data: {
  reservation_id: number
  reason: string
}) => http.post<Violation>('/violations/manual', data)

/** FR-024：学生对本人违约记录提交申诉（7 天内 1 次）。 */
export const submitViolationAppeal = (violationId: number, data: { reason: string }) =>
  http.post<ViolationAppeal>(`/violations/${violationId}/appeals`, data)

/** FR-024：学生查看本人申诉及处理结果。 */
export const listMyViolationAppeals = (params: { page?: number; page_size?: number }) =>
  http.get<PageResult<ViolationAppeal>>('/violations/me/appeals', params)

/** FR-024：管理员查询全部违约申诉。 */
export const listAllViolationAppeals = (
  params: ViolationAppealQuery,
  options?: RequestOptions,
) => http.get<PageResult<ViolationAppeal>>('/violations/appeals', params, options)

/** FR-024：管理员审核申诉（通过 / 驳回，审核说明必填）。 */
export const handleViolationAppeal = (
  appealId: number,
  data: { status: '已通过' | '已驳回'; handle_note: string },
) => http.post<ViolationAppeal>(`/violations/appeals/${appealId}/handle`, data)
