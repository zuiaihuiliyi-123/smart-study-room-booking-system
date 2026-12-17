import { defineConfig, devices } from '@playwright/test'

/**
 * 默认 E2E 固定使用 MSW（浏览器内 mock），不依赖 FastAPI / MySQL。
 * `.env.e2e` 打开 VITE_USE_MOCK；WebServer 用独立端口避免与本地 dev 冲突。
 *
 * 设置 E2E_BASE_URL 时跳过内置 WebServer，直接访问外部已启动的前端（用于真实接口 E2E，
 * 前端需以 VITE_USE_MOCK=false 启动并代理到真实后端）。
 */
const externalBaseUrl = process.env.E2E_BASE_URL

export default defineConfig({
  testDir: './e2e',
  fullyParallel: false,
  workers: 1,
  timeout: 60_000,
  expect: { timeout: 10_000 },
  reporter: [['list'], ['html', { outputFolder: 'playwright-report', open: 'never' }]],
  use: {
    baseURL: externalBaseUrl ?? 'http://127.0.0.1:4173',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    video: 'retain-on-failure',
  },
  webServer: externalBaseUrl
    ? undefined
    : {
        command: 'npm run dev -- --mode e2e --host 127.0.0.1 --port 4173',
        url: 'http://127.0.0.1:4173',
        reuseExistingServer: !process.env.CI,
        timeout: 120_000,
        env: { VITE_USE_MOCK: 'true' },
      },
  projects: [
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'] },
    },
  ],
})
