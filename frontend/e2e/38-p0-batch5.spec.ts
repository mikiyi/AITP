/**
 * 第五批 P0 回归（前端侧）：
 *   问答助手请求必须携带当前项目，检索不再跨项目。
 * 全程隔离后端 + 临时库，不碰正式 8760。
 */
import { expect, test } from '@playwright/test'
import { attachHealth, assertHealthy } from './helpers'

test.use({ navigationTimeout: 60_000, actionTimeout: 60_000 })

test('知识问答：请求携带当前项目 projectId', async ({ page }) => {
  const health = attachHealth(page)
  await page.goto('/knowledge/assistant')
  await page.locator('.assistant').first().waitFor({ state: 'visible', timeout: 30_000 })

  const question = `项目作用域回归 ${Date.now()}`
  const requestPromise = page.waitForRequest(
    (request) => request.method() === 'POST'
      && request.url().includes('/knowledge/')
      && request.url().includes('/ask'),
    { timeout: 30_000 },
  )

  await page
    .locator('.assistant__modes .el-radio-button__inner', { hasText: '基于知识库回答' })
    .click()
  await page.locator('.assistant__input textarea').fill(question)
  await page.getByRole('button', { name: '提问' }).click()
  await expect(page.locator('.assistant__msg.is-user').last()).toContainText(question)

  const request = await requestPromise
  const payload = request.postDataJSON()
  expect(typeof payload.projectId, '问答请求应携带当前项目').toBe('number')
  expect(payload.projectId).toBeGreaterThan(0)
  assertHealthy(health)
})
