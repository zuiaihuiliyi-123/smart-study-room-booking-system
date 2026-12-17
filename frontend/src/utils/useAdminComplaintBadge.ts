/**
 * 管理端「待处理投诉 / 待审核申诉」角标（A3 轻量方案 + FR-024）。
 *
 * 不引入管理员站内消息页：把“待处理投诉数”显示在侧栏「投诉处理」菜单上，
 * 把“待审核违约申诉数”显示在「违约申诉」菜单上，让管理员登录后能直接看到待办。
 *
 * 口径：
 * - 只统计 `status=待处理` / `status=待审核`，与两个处理页的默认队列一致；
 * - 后台轮询，失败静默（`silent: true`），不刷 toast、不影响业务页面；
 * - 页面隐藏时暂停请求，恢复可见或路由切换时立即刷新；
 * - 处理成功后由对应 composable 派发 `ssr:complaints-changed` / `ssr:appeals-changed`，角标立即更新。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'

import { listAllComplaints } from '@/api/complaint'
import { listAllViolationAppeals } from '@/api/violation'
import { useAuthStore } from '@/stores/auth'

/** 后台轮询周期：待办提醒不要求秒级实时 */
export const PENDING_COMPLAINT_REFRESH_MS = 60_000

export function useAdminComplaintBadge() {
  const auth = useAuthStore()
  const route = useRoute()

  const pendingCount = ref(0)
  const pendingAppeals = ref(0)
  let timer: number | null = null
  let inFlight = false
  let abortController: AbortController | null = null

  async function refresh(): Promise<void> {
    if (!auth.isAdmin || inFlight) return
    // 页面隐藏时跳过后台轮询；恢复可见由 visibilitychange 立即补一次
    if (document.visibilityState === 'hidden') return
    inFlight = true
    abortController?.abort()
    abortController = new AbortController()
    const { signal } = abortController
    try {
      const [complaints, appeals] = await Promise.allSettled([
        listAllComplaints(
          { status: '待处理', page: 1, page_size: 1 },
          { silent: true, signal },
        ),
        listAllViolationAppeals(
          { status: '待审核', page: 1, page_size: 1 },
          { silent: true, signal },
        ),
      ])
      if (signal.aborted) return
      if (complaints.status === 'fulfilled') pendingCount.value = complaints.value.total
      if (appeals.status === 'fulfilled') pendingAppeals.value = appeals.value.total
    } catch {
      // 角标是辅助信息：失败保留上一次值，不弹提示
    } finally {
      inFlight = false
      if (abortController?.signal === signal) abortController = null
    }
  }

  function stopTimer(): void {
    if (timer !== null) {
      window.clearInterval(timer)
      timer = null
    }
  }

  function startTimer(): void {
    stopTimer()
    timer = window.setInterval(() => {
      void refresh()
    }, PENDING_COMPLAINT_REFRESH_MS)
  }

  function onVisibilityChange(): void {
    if (document.visibilityState === 'visible') void refresh()
  }

  function onComplaintsChanged(): void {
    void refresh()
  }

  function onAppealsChanged(): void {
    void refresh()
  }

  onMounted(() => {
    document.addEventListener('visibilitychange', onVisibilityChange)
    window.addEventListener('ssr:complaints-changed', onComplaintsChanged)
    window.addEventListener('ssr:appeals-changed', onAppealsChanged)
    if (auth.isAdmin) {
      void refresh()
      startTimer()
    }
  })

  // 登录态变化（例如刷新后用户信息稍后到达）时启动或停止轮询
  watch(
    () => auth.isAdmin,
    (isAdmin) => {
      if (isAdmin) {
        void refresh()
        startTimer()
      } else {
        stopTimer()
        pendingCount.value = 0
        pendingAppeals.value = 0
      }
    },
  )

  // 管理端页面切换时刷新，避免必须等 60 秒
  watch(
    () => route.path,
    () => {
      if (auth.isAdmin) void refresh()
    },
  )

  onBeforeUnmount(() => {
    stopTimer()
    abortController?.abort()
    abortController = null
    document.removeEventListener('visibilitychange', onVisibilityChange)
    window.removeEventListener('ssr:complaints-changed', onComplaintsChanged)
    window.removeEventListener('ssr:appeals-changed', onAppealsChanged)
  })

  const badges = computed<Record<string, number>>(() => {
    const result: Record<string, number> = {}
    if (auth.isAdmin && pendingCount.value > 0) {
      result['/admin/complaints'] = pendingCount.value
    }
    if (auth.isAdmin && pendingAppeals.value > 0) {
      result['/admin/appeals'] = pendingAppeals.value
    }
    return result
  })

  return { pendingCount, pendingAppeals, badges, refresh }
}
