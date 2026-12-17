import { http } from './request'
import type { PageResult, WaitlistEntry, WaitlistSlotStatus } from '@/types'

/** 候补目标时段（自习室 + 日期 + 起止时间，与一次预约的时段完全一致）。 */
export interface WaitlistSlotQuery {
  room_id: number
  reserve_date: string
  start_time: string
  end_time: string
}

/** 加入候补：仅该时段满员时允许；同一用户重复加入返回既有条目。 */
export const joinWaitlist = (data: WaitlistSlotQuery) =>
  http.post<WaitlistEntry>('/waitlist', data)

/** 选座页时段候补状态；开关关闭时返回 `{ enabled: false, ... }`。 */
export const getWaitlistSlotStatus = (params: WaitlistSlotQuery) =>
  http.get<WaitlistSlotStatus>('/waitlist/slot', params, { silent: true })

/** 本人候补记录（分页）；失败由「我的候补」面板内联展示，不弹全局提示。 */
export const listMyWaitlist = (params: {
  status?: string
  page?: number
  page_size?: number
} = {}) => http.get<PageResult<WaitlistEntry>>('/waitlist/me', params, { silent: true })

/** 退出候补；若正持有优先资格，后端会立即把资格顺延给下一位。 */
export const cancelWaitlist = (entryId: number) =>
  http.post<{ message: string }>(`/waitlist/${entryId}/cancel`)
