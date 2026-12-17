import { http, type RequestOptions } from '@/api/request'

/** 系统规则参数（X1 参数中心 / FR-064）：仅系统管理员 R-04 可读写 */
export interface SystemConfigItem {
  key: string
  category: string
  label: string
  description: string
  value_type: string
  unit: string
  min: number
  max: number
  editable: boolean
  default: number
  value: number
  customized: boolean
  version: number
  updated_by_id: number | null
  updated_by_name: string | null
  updated_at: string | null
}

export interface SystemConfigGroup {
  category: string
  items: SystemConfigItem[]
}

export interface SystemConfigList {
  groups: SystemConfigGroup[]
}

export function listSystemConfigs(options?: RequestOptions) {
  return http.get<SystemConfigList>('/system/configs', undefined, options)
}

export function updateSystemConfig(
  key: string,
  payload: { value: number; version: number },
  options?: RequestOptions,
) {
  return http.put<SystemConfigItem>(
    `/system/configs/${encodeURIComponent(key)}`,
    payload,
    options,
  )
}

export function resetSystemConfig(key: string, options?: RequestOptions) {
  return http.post<SystemConfigItem>(
    `/system/configs/${encodeURIComponent(key)}/reset`,
    undefined,
    options,
  )
}
