/**
 * P2 回归（前端侧）：
 *   1) 执行矩阵详情 404 显示空态与返回/重试引导，不再只剩 toast；
 *   2) 知识库「正式库与复用」补充范围说明，切到全局范围文案同步变化；
 *   3) 数据留存归档区「时间跨度 / 创建时间」列正常渲染。
 * 全程隔离后端 + 临时库，不碰正式 8760。
 */
import { expect, test } from '@playwright/test'
import { attachHealth, assertHealthy } from './helpers'

test.use({ navigationTimeout: 60_000, actionTimeout: 60_000 })

test('执行矩阵详情：不存在的 id 显示空态与返回引导', async ({ page }) => {
  const health = attachHealth(page)
  await page.goto('/execution-matrices/999999')

  const missing = page.locator('.detail-missing')
  await expect(missing).toBeVisible()
  await expect(missing).toContainText('执行矩阵不存在或不属于当前项目')
  await expect(page.getByRole('button', { name: '返回列表' })).toBeVisible()
  await expect(page.getByRole('button', { name: '重试' })).toBeVisible()
  // 空态下不应再渲染矩阵对比表格
  await expect(page.locator('.compare-stats')).toHaveCount(0)
  assertHealthy(health)
})

test('知识库正式库：范围说明随筛选切换', async ({ page }) => {
  const health = attachHealth(page)
  await page.goto('/knowledge')
  await page.getByRole('tab', { name: '正式库与复用' }).click()

  const hint = page.locator('.scope-hint').first()
  await expect(hint).toBeVisible()
  await expect(hint).toContainText('本项目自有知识')

  await page.locator('.el-select').filter({ hasText: '本项目 + 已引用' }).first().click()
  await page.locator('.el-select-dropdown__item').filter({ hasText: '全局（可复用）' }).click()
  await expect(hint).toContainText('所有项目提升为全局的知识')
  assertHealthy(health)
})

test('归档区：时间跨度与创建时间列同时存在', async ({ page }) => {
  const health = attachHealth(page)
  await page.goto('/governance/retention')
  await expect(page.getByText('时间跨度')).toBeVisible()
  await expect(page.getByText('创建时间')).toBeVisible()
  assertHealthy(health)
})
