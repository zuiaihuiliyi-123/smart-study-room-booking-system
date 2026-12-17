import { expect, test } from '@playwright/test'

import { FIXED_TIME, login } from './helpers'

test.beforeEach(async ({ page }) => {
  // 与其它 E2E 一致：冻结浏览器时间，保证种子数据与默认区间可复现
  await page.clock.setFixedTime(FIXED_TIME)
})

async function openLearningFromProfile(page: import('@playwright/test').Page) {
  await login(page, 'student')
  const mobile = await page.locator('.phone-tabs').isVisible()
  await page.getByRole('link', { name: mobile ? '我的' : '个人中心', exact: true }).click()
  await page.waitForURL('**/student/profile')
  // 窄屏（≤1024px）侧栏默认折叠，先展开菜单再选择「学习数据」
  const expand = page.getByRole('button', { name: '展开菜单' })
  if (await expand.isVisible().catch(() => false)) await expand.click()
  const firstResponse = page.waitForResponse(
    (res) => res.url().includes('/me/learning-stats') && res.ok(),
  )
  await page.getByRole(mobile ? 'link' : 'menuitem', { name: '学习数据', exact: true }).click()
  await page.waitForURL('**/student/learning')
  await firstResponse
  const collapse = page.getByRole('button', { name: '收起菜单' })
  if (await collapse.isVisible().catch(() => false)) await collapse.click()
  await expect(page.getByRole('heading', { name: '学习数据' })).toBeVisible()
  await expect(page.locator('.summary-grid')).toBeVisible()
}

test('F05：从个人中心进入学习数据并切换区间', async ({ page }) => {
  await openLearningFromProfile(page)

  // 首屏默认近 7 天（固定时间 2026-11-12 → 2026-11-06 至 2026-11-12）
  await expect(page.getByText('2026-11-06 至 2026-11-12')).toBeVisible()
  for (const label of ['记录使用时长', '学习天数', '完成次数', '履约率']) {
    await expect(page.locator('.summary-card__label').filter({ hasText: label })).toBeVisible()
  }
  await expect(page.locator('.base-chart')).toBeVisible()
  await expect(page.getByRole('heading', { name: '学习日历' })).toBeVisible()
  await expect(page.getByRole('heading', { name: '常用自习室 TOP3' })).toBeVisible()
  await expect(page.getByRole('heading', { name: '指标计算规则说明' })).toBeVisible()

  // 切换「近 30 天」：发起一次新请求并更新区间
  const response30 = page.waitForResponse(
    (res) =>
      res.url().includes('/me/learning-stats') &&
      res.url().includes('start_date=2026-10-14') &&
      res.ok(),
  )
  await page.locator('.el-radio-button').filter({ hasText: '近 30 天' }).click()
  await response30
  await expect(page.getByText('2026-10-14 至 2026-11-12')).toBeVisible()

  // 切换「按月」：出现月份选择器，默认当月截至今天
  const monthResponse = page.waitForResponse(
    (res) =>
      res.url().includes('/me/learning-stats') &&
      res.url().includes('start_date=2026-11-01') &&
      res.ok(),
  )
  await page.locator('.el-radio-button').filter({ hasText: '按月' }).click()
  await monthResponse
  await expect(page.locator('.range-bar__picker')).toBeVisible()
  await expect(page.getByText('2026-11-01 至 2026-11-12')).toBeVisible()

  // 点击日历日期展示当日摘要，方向键可切换日期（不额外请求）
  const day = page.locator('.calendar-cell--day[data-date="2026-11-10"]')
  let extraRequests = 0
  page.on('request', (request) => {
    if (request.url().includes('/me/learning-stats')) extraRequests += 1
  })
  await day.click()
  await expect(day).toHaveAttribute('aria-pressed', 'true')
  await expect(page.locator('.calendar-detail')).toContainText('2026-11-10')
  await day.press('ArrowLeft')
  await expect(page.locator('.calendar-cell--day[data-date="2026-11-09"]')).toHaveAttribute(
    'aria-pressed',
    'true',
  )
  await expect(page.locator('.calendar-detail')).toContainText('2026-11-09')
  expect(extraRequests).toBe(0)
})

test.describe('移动端 375px', () => {
  test.use({ viewport: { width: 375, height: 800 } })

  test('F05：摘要卡两列排列且页面无横向溢出', async ({ page }) => {
    await openLearningFromProfile(page)

    const boxes = await page.locator('.summary-card').evaluateAll((cards) =>
      cards.map((card) => card.getBoundingClientRect()).map((rect) => ({
        x: rect.x,
        y: rect.y,
        width: rect.width,
      })),
    )
    expect(boxes).toHaveLength(4)
    // 手机两列：第 1、2 张同一行，第 3 张换行
    expect(Math.abs((boxes[0]?.y ?? 0) - (boxes[1]?.y ?? 0))).toBeLessThan(2)
    expect((boxes[2]?.y ?? 0)).toBeGreaterThan((boxes[0]?.y ?? 0))
    expect(Math.abs((boxes[2]?.x ?? 1) - (boxes[0]?.x ?? 0))).toBeLessThan(2)

    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    )
    expect(overflow).toBeLessThanOrEqual(1)
  })
})
