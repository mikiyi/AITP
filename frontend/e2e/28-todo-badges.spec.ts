import { expect, test, type Page } from '@playwright/test'
import { api, assertHealthy, attachHealth, data, getSeed } from './helpers'

const todoBadge = (page: Page) => page.locator('.aitp-aside [data-badge-section="todos"]')

async function expectBadgeRightOf(page: Page, label: string, count: number): Promise<void> {
  const item = page.locator('.aitp-aside .el-menu-item').filter({ hasText: label })
  const badge = item.locator('[data-badge-section="todos"]')
  if (count === 0) {
    await expect(badge).toHaveCount(0)
    return
  }
  await expect(badge).toHaveText(String(count))
  const labelBox = await item.locator('.menu-item-text').boundingBox()
  const badgeBox = await badge.boundingBox()
  expect(labelBox).not.toBeNull()
  expect(badgeBox).not.toBeNull()
  expect(badgeBox!.x).toBeGreaterThanOrEqual(labelBox!.x + labelBox!.width)
  expect(Math.abs((badgeBox!.y + badgeBox!.height / 2) - (labelBox!.y + labelBox!.height / 2))).toBeLessThan(4)
}

test('任务角标覆盖零值、深蓝、深红及折叠分组位置', async ({ page }) => {
  test.setTimeout(180_000)
  const health = attachHealth(page)
  let count = 0
  let overdue = false
  await page.route(/\/api\/v1\/badges(?:\?|$)/, (route) => route.fulfill({
    json: { code: 200000, data: { items: { todos: count }, overdue: { todos: overdue } } },
  }))

  await page.goto('/todos', { waitUntil: 'commit', timeout: 60_000 })
  await expect(page.locator('.page')).toBeVisible({ timeout: 90_000 })
  await expect(todoBadge(page)).toHaveCount(0)

  count = 6
  await page.reload({ waitUntil: 'commit' })
  await expectBadgeRightOf(page, '我的待办', count)
  await expect(todoBadge(page)).toHaveCSS('background-color', 'rgb(23, 92, 211)')

  overdue = true
  await page.reload({ waitUntil: 'commit' })
  await expectBadgeRightOf(page, '我的待办', count)
  await expect(todoBadge(page)).toHaveCSS('background-color', 'rgb(180, 35, 24)')

  await page.getByRole('button', { name: '收起导航', exact: true }).click()
  const groupTitle = page.locator('.aitp-aside .el-sub-menu__title').filter({ hasText: '任务中心' })
  const groupBadge = groupTitle.locator('[data-badge-section="todos"]')
  await expect(groupBadge).toHaveText(String(count))
  await expect(groupBadge).toBeVisible()
  await expect(groupBadge).toHaveCSS('background-color', 'rgb(180, 35, 24)')
  const titleBox = await groupTitle.boundingBox()
  const groupBox = await groupBadge.boundingBox()
  expect(titleBox).not.toBeNull()
  expect(groupBox).not.toBeNull()
  expect(groupBox!.width).toBeGreaterThan(0)
  expect(groupBox!.height).toBeGreaterThan(0)
  expect(groupBox!.x + groupBox!.width).toBeLessThanOrEqual(titleBox!.x + titleBox!.width)

  await groupTitle.hover()
  const popupBadge = page.locator('.aitp-menu-popper:visible [data-badge-section="todos"]')
  await expect(popupBadge).toHaveText(String(count))
  await expect(popupBadge).toHaveCSS('background-color', 'rgb(180, 35, 24)')
  assertHealthy(health)
})

test('真实待办接口驱动角标，完成后实时递减且进入页面不清零', async ({ page }) => {
  test.setTimeout(180_000)
  // 角标口径：当前项目 + 顶层。造数必须落在当前项目下，子任务不计。
  const { projectId } = await getSeed()
  const badgesPath = `/badges?projectId=${projectId}`
  const before = data(await api('GET', badgesPath))
  const baseline = Number(before.items.todos ?? 0)
  const stamp = Date.now()
  const top = data(await api('POST', '/todos', {
    title: `E2E 角标顶层 ${stamp}`, projectId, dueDate: '2999-01-01',
  }))
  const overdueTop = data(await api('POST', '/todos', {
    title: `E2E 角标顶层逾期 ${stamp}`, projectId, dueDate: '2000-01-01',
  }))
  const child = data(await api('POST', '/todos', {
    title: `E2E 角标子任务 ${stamp}`, projectId, parentId: top.id, dueDate: '2000-01-01',
  }))
  const health = attachHealth(page)

  try {
    await page.goto('/todos', { waitUntil: 'commit', timeout: 60_000 })
    await expect(page.locator('.page')).toBeVisible({ timeout: 90_000 })
    // 仅两条顶层计入；子任务不计入角标
    await expectBadgeRightOf(page, '我的待办', baseline + 2)
    await expect(todoBadge(page)).toHaveCSS('background-color', 'rgb(180, 35, 24)')

    const updated = await api('POST', '/todos/batch-update', {
      ids: [top.id, overdueTop.id, child.id], status: 'done',
    })
    expect(updated.code).toBe(200000)
    await page.reload({ waitUntil: 'commit' })
    await expectBadgeRightOf(page, '我的待办', baseline)
    const after = data(await api('GET', badgesPath))
    expect(after.items.todos).toBe(baseline)
    expect(after.overdue.todos).toBe(Boolean(before.overdue?.todos))
    assertHealthy(health)
  } finally {
    await api('DELETE', `/todos/${child.id}`)
    await api('DELETE', `/todos/${overdueTop.id}`)
    await api('DELETE', `/todos/${top.id}`)
  }
})
