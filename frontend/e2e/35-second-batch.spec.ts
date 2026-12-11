/**
 * 第二批（资产闭环）回归：问答助手「加入知识库」必须带当前项目，
 * 审核通过后能在默认「本项目」知识列表中看到，而不是落成全局条目。
 *
 * 使用隔离后端 + 本地 mock 模型，不烧云端额度。
 */
import { expect, test, type Page } from '@playwright/test'
import { api, assertHealthy, attachHealth, data } from './helpers'

function stamp(): string {
  return `${Date.now()}-${Math.floor(Math.random() * 1000)}`
}

async function newProject(name: string): Promise<number> {
  const project = data(await api('POST', '/projects', { code: `E2E-BATCH2-${stamp()}`, name }))
  expect(project?.id, '创建隔离项目失败').toBeGreaterThan(0)
  return project.id
}

async function switchProject(page: Page, name: string): Promise<void> {
  await page.locator('.project-switcher__select').click()
  await page.locator('.el-select-dropdown__item', { hasText: name }).click()
}

test('问答助手加入知识库：带当前项目，审核通过后默认列表可见', async ({ page }) => {
  test.setTimeout(240_000)
  const projectName = `E2E 问答入池 ${stamp()}`
  const projectId = await newProject(projectName)
  const health = attachHealth(page)

  // 先把当前项目切到隔离项目，再进助手页（助手自身不带项目选择器）
  await page.goto('/knowledge', { waitUntil: 'commit' })
  await page.locator('.page').waitFor({ state: 'visible', timeout: 60_000 })
  await switchProject(page, projectName)

  await page.goto('/knowledge/assistant', { waitUntil: 'commit' })
  await page.locator('.assistant').first().waitFor({ state: 'visible', timeout: 60_000 })
  await page
    .locator('.assistant__modes .el-radio-button__inner', { hasText: '基于大模型回答' })
    .click()

  const question = `支付回调幂等怎么排查？（E2E 入池 ${stamp()}）`
  await page.locator('.assistant__input textarea').fill(question)
  await page.getByRole('button', { name: '提问' }).click()
  const addButton = page.getByRole('button', { name: '加入知识库' }).last()
  await expect(addButton).toBeVisible({ timeout: 120_000 })

  const addRequest = page.waitForRequest(
    (req) => req.method() === 'POST' && req.url().includes('/api/v1/knowledge/assistant/add'),
    { timeout: 30_000 },
  )
  const addResponse = page.waitForResponse(
    (resp) => resp.request().method() === 'POST'
      && resp.url().includes('/api/v1/knowledge/assistant/add'),
    { timeout: 30_000 },
  )
  await addButton.click()
  const posted = (await addRequest).postDataJSON() as Record<string, unknown>
  expect(Number(posted.projectId), '加入知识库必须带当前项目 projectId').toBe(projectId)

  const draft = data(await (await addResponse).json())
  expect(draft?.id, '应创建知识待审草稿').toBeGreaterThan(0)
  const reviewed = data(await api('POST', `/knowledge/drafts/${draft.id}/review`, {
    action: 'approve', projectId, reviewer: 'e2e',
  }))
  expect(reviewed?.articleId, '审核通过后应生成正式知识条目').toBeGreaterThan(0)

  const articles = data(await api('GET', `/knowledge/articles?projectId=${projectId}&pageSize=50`))
  const ids = (articles?.list ?? []).map((item: any) => Number(item.id))
  expect(ids, '默认项目知识列表应能看到刚审核通过的条目').toContain(Number(reviewed.articleId))
  assertHealthy(health)
})
