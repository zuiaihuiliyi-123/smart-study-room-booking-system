import { createPinia } from 'pinia'
import { createApp } from 'vue'
import ElementPlus, { ElMessage, messageDefaults } from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'

import 'element-plus/dist/index.css'
// Element Plus 暗色变量（挂在 html.dark 上）；必须排在 index.scss 之前，
// 让 index.scss 第 2 节能用同层选择器 html.dark 覆盖主色与圆角。
import 'element-plus/theme-chalk/dark/css-vars.css'
import '@/assets/styles/index.scss'
import '@/assets/styles/mobile.scss'

import App from './App.vue'
import router from './router'
import { initTheme } from '@/utils/useTheme'

async function bootstrap() {
  // 开发期 mock：仅 DEV + VITE_USE_MOCK=true 时加载。
  // 生产构建下 import.meta.env.DEV 为常量 false，该分支与 msw 都会被摇树移除。
  if (import.meta.env.DEV && import.meta.env.VITE_USE_MOCK === 'true') {
    const { worker } = await import('./mocks/browser')
    await worker.start({ onUnhandledRequest: 'bypass' })
  }

  // 把记住的浅色 / 暗色主题落到 <html>（首屏防闪由 index.html 的内联脚本负责）
  initTheme()

  /*
   * 全局消息条的默认值：默认 3 秒、同文案不合并，连续操作时会在页头堆成一摞，
   * 把下面的按钮挡住。改成 1.6 秒 + 相同文案合并，各处调用点不用逐个改。
   */
  const toastDefaults = messageDefaults as { duration?: number; grouping?: boolean }
  toastDefaults.duration = 1600
  toastDefaults.grouping = true

  const app = createApp(App)

  app.use(createPinia())
  app.use(router)
  app.use(ElementPlus, { locale: zhCn })

  // 全局兜底：事件处理函数 / 异步回调里的异常不会经过 onErrorCaptured，
  // 这里统一记录并给用户一条可恢复的提示；渲染异常由 AppErrorBoundary 接住。
  app.config.errorHandler = (error, _instance, info) => {
    console.error('[ssr] 未捕获的应用异常', error, info)
    ElMessage.error('页面发生异常，请稍后重试')
  }

  app.mount('#app')
}

void bootstrap()
