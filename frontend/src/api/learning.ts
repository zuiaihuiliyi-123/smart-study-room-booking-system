import { http } from './request'
import type { LearningStats } from '@/types'

export interface LearningStatsQuery {
  /** YYYY-MM-DD（含）；与 end_date 同时省略时后端默认近 7 天 */
  start_date?: string
  end_date?: string
}

/** F05 个人学习数据中心：仅查询当前登录学生本人的统计数据。 */
export const getLearningStats = (params: LearningStatsQuery = {}) =>
  http.get<LearningStats>('/me/learning-stats', params)
