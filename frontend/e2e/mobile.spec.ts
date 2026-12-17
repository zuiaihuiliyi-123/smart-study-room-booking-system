import { expect, test, type Page } from '@playwright/test'

import { bookFirstFreeSeat, closeBookingDrawer, FIXED_TIME, login } from './helpers'

test.use({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true })
test.beforeEach(async ({ page }) => {
  await page.clock.setFixedTime(FIXED_TIME)
})

async function checkWidth(page: Page) {
  await expect(page.locator('.loading-block')).toHaveCount(0)
  if (process.env.MOBILE_SHOTS && [390, 320].includes(page.viewportSize()?.width ?? 0)) {
    await expect(page.locator('.el-message')).toHaveCount(0)
    await page.screenshot({
      path: test.info().outputPath(page.url().split('/').pop() + '.png'),
      animations: 'disabled',
    })
  }
  await expect
    .poll(
      () =>
        page.evaluate(() => {
          const containers = document.querySelectorAll(
            'html, .app-main, .app-header, .phone-tabs, .reserve-card, .el-drawer__body',
          )
          return Array.from(containers)
            .filter((el) => el.scrollWidth > el.clientWidth + 1)
            .map((el) => [location.pathname, el.className, el.scrollWidth, el.clientWidth])
        }),
      { timeout: 3000 },
    )
    .toEqual([])
}

for (const date of ['今天', '明天'] as const) {
  test('手机预约' + date + (date === '今天' ? '并签到签退' : '并取消'), async ({ page }) => {
    await login(page)
    const booked = await bookFirstFreeSeat(page, date)
    await expect(page.locator('.seat-drawer.btt')).toBeVisible()
    await checkWidth(page)
    await closeBookingDrawer(page)
    const [hour, minute] = booked.startTime.split(':').map(Number)
    if (date === '今天') await page.clock.setFixedTime(new Date(2026, 10, 12, hour, minute))
    await page.locator('.phone-tabs').getByText('预约', { exact: true }).tap()
    const card = page
      .locator('.reserve-card')
      .filter({ hasText: booked.reserveDate })
      .filter({ hasText: booked.startTime })
      .first()
    await expect(card).toContainText('待使用')
    await checkWidth(page)
    if (date === '今天') {
      await card.getByRole('button', { name: '签到', exact: true }).tap()
      await expect(card).toContainText('使用中')
      await card.getByRole('button', { name: '签退', exact: true }).tap()
      await expect(card).toContainText('已完成')
    } else {
      await card.getByRole('button', { name: '取消', exact: true }).tap()
      await page.getByRole('button', { name: '确认取消', exact: true }).tap()
      await expect(card).toContainText('已取消')
    }
    for (const width of [768, 1280]) {
      await page.setViewportSize({ width, height: 900 })
      await expect(page.locator('.phone-tabs')).toHaveCount(0)
      await expect(page.locator('.el-table').first()).toContainText(booked.reserveDate)
    }
  })
}

for (const width of [320, 375, 390, 430]) {
  test('学生八页导航与宽度 ' + width, async ({ page }) => {
    await page.setViewportSize({ width, height: 740 })
    await login(page)
    for (const path of [
      'home',
      'booking',
      'reservations',
      'profile',
      'learning',
      'messages',
      'complaints',
      'violations',
    ]) {
      await page
        .locator('nav:visible a[href="/student/' + path + '"]')
        .first()
        .tap()
      await page.waitForURL('**/student/' + path)
      await expect(page.locator('.app-main .page')).toBeVisible()
      if (path === 'messages') {
        await expect(page.locator('.types .el-radio-button')).toHaveCount(5)
        await expect(page.locator('.types .el-radio-button').last()).toBeInViewport({ ratio: 0.99 })
      }
      if (path === 'violations') {
        await expect(page.locator('.violation-list .status-cell').first()).toBeVisible()
        await page.getByRole('button', {name:'申请申诉'}).first().tap({timeout:5000})
        await expect(page.getByRole('dialog', {name:/违约申诉/})).toBeVisible()
        await page.keyboard.press('Escape')
        await expect(page.getByRole('dialog', {name:/违约申诉/})).toBeHidden()
      }
      if (path === 'reservations') {
        const rules = page.locator('.phone-rules')
        await expect(rules.locator('p').first()).toBeHidden()
        await rules.locator('summary').tap()
        await expect(rules.locator('p').first()).toBeVisible()
        await rules.locator('summary').tap()
        await page.locator('.app-main').evaluate((el) => (el.scrollTop = 0))
      }
      if (path === 'booking') {
        await expect(page.getByRole('button', { name: '列表' })).toBeVisible()
        await expect(page.locator('.time-range')).toHaveCSS('display', 'grid')
        await expect(page.locator('.date-chip[aria-pressed=true]')).toHaveCount(1)
      }
      await expect(page.locator('.phone-tabs a[aria-current]')).toHaveCount(1)
      await checkWidth(page)
    }
  })
}

test('管理菜单覆盖正文并在切换后关闭', async ({ page }) => {
  await login(page, 'admin')
  for (const [title, path] of [
    ['自习室管理', 'rooms'],
    ['座位管理', 'seats'],
    ['预约管理', 'reservations'],
    ['违约管理', 'violations'],
    ['违约申诉', 'appeals'],
    ['投诉处理', 'complaints'],
    ['评价管理', 'reviews'],
    ['用户管理', 'users'],
    ['黑名单管理', 'blacklist'],
    ['审计日志', 'audit'],
    ['个人资料', 'profile'],
    ['数据看板', 'dashboard'],
  ]) {
    await page.getByRole('button', { name: '展开菜单' }).tap()
    await page
      .getByRole('navigation', { name: '管理菜单' })
      .getByRole('link', { name: title })
      .tap({ timeout: 5000 })
    await page.waitForURL('**/admin/' + path)
    await expect(page.getByRole('navigation', { name: '管理菜单' })).toBeHidden()
    await expect(page.locator('.app-main .page')).toBeVisible()
    await checkWidth(page)
  }
})

test('小屏注册入口与预约日期范围弹层', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 640 })
  await page.goto('/register')
  await expect(page.locator('.reg__submit')).toBeVisible()
  await checkWidth(page)
  await login(page)
  await page.locator('.phone-tabs a[href="/student/reservations"]').tap()
  await page.getByPlaceholder('开始日期').tap()
  const panel = page.locator('.el-date-range-picker:visible')
  await expect(panel).toBeVisible()
  await expect
    .poll(async () => {
      const box = await panel.boundingBox()
      return box && box.x >= 0 && box.x + box.width <= 320
    })
    .toBeTruthy()
  await page.keyboard.press('Escape')
  await expect(panel).toBeHidden()
})

test('地图触控选座与退出详情', async ({ page }) => {
  await login(page)
  await page.locator('.phone-tabs a[href="/student/booking"]').tap()
  await page.getByRole('button', { name: '地图', exact: true }).tap()
  const seats = page.locator('.map-chair[aria-label*="时段可约"]:enabled')
  // 地图可能被视口裁切，选择中心点能实际触达的座位。
  const shell = page.locator('.seat-map__shell')
  await shell.scrollIntoViewIfNeeded()
  const index = await seats.evaluateAll((items) =>
    items.findIndex((item) => {
      const box = item.getBoundingClientRect()
      return item.contains(document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2))
    }),
  )
  expect(index).toBeGreaterThanOrEqual(0)
  const seat = seats.nth(index)
  await expect(seat).toBeVisible()
  await seat.tap({ timeout: 5000 })
  await expect(page.locator('.seat-drawer.btt')).toBeVisible()
  await expect(page.getByRole('button', { name: '提交预约', exact: true })).toBeEnabled()
  await page.keyboard.press('Escape')
  await expect(page.locator('.seat-drawer')).toBeHidden()
})
