import { expect, test } from '@playwright/test'

/**
 * F05 真实接口 E2E（非 MSW）。
 *
 * 默认跳过；需先按以下步骤启动隔离环境（不接触真实 MySQL / 业务数据）：
 * 1. 生成临时 SQLite 库：
 *    `cd backend && .venv/Scripts/python.exe -m scripts.seed_learning_e2e --db-path ../frontend/.tmp/f05_e2e.sqlite`
 * 2. 启动真实后端（DATABASE_URL 指向该 SQLite 文件，SCHEDULER_ENABLED=false）
 * 3. 启动前端（VITE_USE_MOCK=false，`/api` 代理到后端）
 * 4. 运行：`E2E_BASE_URL=http://127.0.0.1:4174 npx playwright test e2e/learning-stats-real.spec.ts`
 */
test.skip(
  !process.env.E2E_BASE_URL,
  '真实接口 E2E：设置 E2E_BASE_URL 并先启动真实后端与 VITE_USE_MOCK=false 前端',
)

test('F05 真实接口：从个人中心进入学习数据并切换区间', async ({ page }) => {
  await page.goto('/login')
  await page.getByPlaceholder('请输入学号或工号').fill('e2e_student')
  await page.getByPlaceholder('请输入密码').fill('e2e_pass1234')
  const loginResponse = page.waitForResponse(
    (res) => res.url().includes('/api/v1/auth/login') && res.ok(),
  )
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await loginResponse
  await page.waitForURL('**/student/home')

  await page.getByRole('link', { name: '个人中心', exact: true }).click()
  await page.waitForURL('**/student/profile')

  const response7 = page.waitForResponse(
    (res) => res.url().includes('/api/v1/me/learning-stats') && res.ok(),
  )
  await page.getByRole('menuitem', { name: '学习数据', exact: true }).click()
  await page.waitForURL('**/student/learning')
  const body7 = await (await response7).json()

  // 与任务书 §6 一致：在「今天及前 6 天」区间内 2 小时 / 样本 2 / 学习 2 天 / 完成 3 / 自动 1 / 违约 1 / 75.0%
  expect(body7.start_date).toBeTruthy()
  expect(body7.end_date).toBeTruthy()
  expect(body7.duration_basis).toBe('recorded')
  expect(body7.summary).toEqual({
    duration_seconds: 7200,
    duration_sample_count: 2,
    study_days: 2,
    completed_count: 3,
    auto_completed_count: 1,
    violated_count: 1,
    fulfillment_rate: 0.75,
  })
  expect(body7.daily).toHaveLength(7)
  expect(body7.top_rooms.map((room: { room_name: string; completed_count: number }) => [room.room_name, room.completed_count])).toEqual([
    ['学习数据自习室 A', 2],
    ['学习数据自习室 B', 1],
  ])
  // 不返回个人信息 / 明细字段
  const serialized = JSON.stringify(body7)
  expect(serialized).not.toContain('e2e_student')
  expect(serialized).not.toContain('E2E 学生')
  expect(serialized).not.toContain('e2e_other')

  await expect(page.getByText(`${body7.start_date} 至 ${body7.end_date}`)).toBeVisible()
  const card = (text: string) => page.locator('.summary-card').filter({ hasText: text })
  await expect(card('记录使用时长')).toContainText('2 小时')
  await expect(card('记录使用时长')).toContainText('主动签退样本 2 条')
  await expect(card('学习天数')).toContainText('2')
  await expect(card('完成次数')).toContainText('3')
  await expect(card('完成次数')).toContainText('其中自动结束 1 次')
  await expect(card('履约率')).toContainText('75.0%')
  await expect(card('履约率')).toContainText('已完成 3 ÷（已完成 3 + 已违约 1）')

  // 仅自动结束的日期：日历显示完成次数与“自动”，选中后显示“无主动签退时长”
  const autoDay = body7.daily.find(
    (item: { duration_seconds: number | null; auto_completed_count: number }) =>
      item.duration_seconds === null && item.auto_completed_count === 1,
  )
  expect(autoDay).toBeTruthy()
  const autoCell = page.locator(`.calendar-cell--day[data-date="${autoDay.date}"]`)
  await expect(autoCell).toContainText('自动')
  await autoCell.click()
  await expect(page.locator('.calendar-detail')).toContainText(autoDay.date)
  await expect(page.locator('.calendar-detail')).toContainText('无主动签退时长')
  await expect(page.locator('.calendar-detail')).toContainText('其中自动结束 1 次')

  // 切到「近 30 天」：只发一次请求，响应 30 天连续数组
  let statsRequests = 0
  const countListener = (request: import('@playwright/test').Request) => {
    if (request.url().includes('/api/v1/me/learning-stats')) statsRequests += 1
  }
  page.on('request', countListener)
  const response30 = page.waitForResponse(
    (res) =>
      res.url().includes('/api/v1/me/learning-stats') &&
      res.url().includes('start_date=') &&
      res.ok(),
  )
  await page.locator('.el-radio-button').filter({ hasText: '近 30 天' }).click()
  const body30 = await (await response30).json()
  expect(body30.daily).toHaveLength(30)
  await expect(page.getByText(`${body30.start_date} 至 ${body30.end_date}`)).toBeVisible()
  await page.waitForTimeout(200)
  expect(statsRequests).toBe(1)

  // 切到「按月」：出现月份选择器，当月截至今天
  const responseMonth = page.waitForResponse(
    (res) =>
      res.url().includes('/api/v1/me/learning-stats') &&
      res.url().includes('start_date=') &&
      res.ok(),
  )
  await page.locator('.el-radio-button').filter({ hasText: '按月' }).click()
  const bodyMonth = await (await responseMonth).json()
  expect(bodyMonth.start_date.endsWith('-01')).toBe(true)
  expect(bodyMonth.end_date).toBe(body7.end_date)
  await expect(page.locator('.range-bar__picker')).toBeVisible()
  await expect(page.getByText(`${bodyMonth.start_date} 至 ${bodyMonth.end_date}`)).toBeVisible()
  await page.waitForTimeout(200)
  expect(statsRequests).toBe(2)
  page.off('request', countListener)
})
