import { expect, test, type Page } from '@playwright/test'
import { api, assertHealthy, attachHealth, data } from './helpers'

const DRAFT = '根据支付需求生成测试用例'
const PREFLIGHT = {
  source: 'fallback',
  routes: [{ capability: 'case_generation', label: '用例生成', score: 1, reason: '需求关键词' }],
  tasks: [{
    capability: 'case_generation',
    label: '用例生成',
    role: 'primary',
    order: 1,
    score: 1,
    required: ['requirement'],
    optional: ['projectName'],
    provided: [],
    missing: ['requirement'],
    missingOptional: ['projectName'],
    completeness: 0,
    blockers: ['缺少必填变量：requirement'],
    warnings: [],
    ready: false,
  }],
  order: ['case_generation'],
  primary: 'case_generation',
  auxiliary: [],
  overallCompleteness: 0,
  modelReady: true,
  ready: false,
  blockers: ['用例生成：缺少必填变量：requirement'],
  warnings: [],
}

async function mockAnalysis(page: Page) {
  await page.route('**/lab/route*', (route) => route.fulfill({
    json: { code: 200000, data: { capabilityRoutes: PREFLIGHT.routes, moduleRoutes: [], source: 'fallback', effectiveText: DRAFT } },
  }))
  await page.route('**/lab/preflight*', (route) => route.fulfill({ json: { code: 200000, data: PREFLIGHT } }))
}

test('P0：首页一句话自动识别，按计划执行并处理流水线产出', async ({ page }) => {
  test.setTimeout(180_000)
  const health = attachHealth(page)
  await mockAnalysis(page)
  await page.route('**/lab/composite/run*', (route) => route.fulfill({
    json: { code: 200000, data: {
      parentTaskId: 1,
      sessionId: null,
      status: 'success',
      steps: [{
        order: 1,
        capability: 'case_generation',
        label: '用例生成',
        stepName: '用例生成',
        status: 'success',
        recordId: 101,
        model: 'mock',
        latencyMs: 10,
        summary: '已生成需求结论',
      }],
      records: [101],
      parentRecordId: 100,
      output: '## 需求结论\n支付回调需保证幂等。',
      errorMessage: '',
    } },
  }))
  await page.route('**/ai-records/101*', (route) => route.fulfill({
    json: { code: 200000, data: {
      id: 101,
      capability: 'case_generation',
      capabilityLabel: '用例生成',
      model: 'mock',
      summary: '已生成需求结论',
      outputText: '## 需求结论\n支付回调需保证幂等。',
      reviewRequired: false,
      reviewStatus: 'not_required',
      latencyMs: 10,
    } },
  }))
  await page.route('**/ai-records/102*', (route) => route.fulfill({
    json: { code: 200000, data: {
      id: 102,
      capability: 'case_generation',
      capabilityLabel: '用例生成',
      model: 'mock',
      summary: '第二次流水线产出',
      outputText: '## 需求结论\n第二次执行覆盖重复回调。',
      reviewRequired: false,
      reviewStatus: 'not_required',
      latencyMs: 12,
    } },
  }))

  await page.goto('/', { waitUntil: 'domcontentloaded' })
  const composer = page.getByRole('region', { name: '创建智能任务' })
  await composer.waitFor({ timeout: 60_000 })
  await composer.getByRole('button', { name: '开始分析' }).click()
  await expect(page.getByText('先描述你要推进的测试工作')).toBeVisible()

  await composer.locator('textarea').fill(DRAFT)
  await composer.getByRole('button', { name: '开始分析' }).click()
  await expect(page).toHaveURL(/\/lab\?text=/)
  await expect(page.getByText('已识别任务计划')).toBeVisible()
  await expect(page.locator('.smart-entry__plan')).toContainText('用例生成')
  await expect(page.getByText('高级：手动选择单个能力')).toBeVisible()
  await expect(page.locator('.smart-entry__advanced .smart-entry__card').first()).toBeHidden()

  await page.getByRole('button', { name: '按计划执行' }).click()
  await expect(page).toHaveURL(/\/lab\/pipeline\?text=/)
  await expect(page.locator('.step-card')).toHaveCount(1)
  await expect(page.getByRole('textbox', { name: '需求原文' })).toHaveValue(DRAFT)
  const projectInput = page.getByRole('textbox', { name: '项目名称' })
  await expect(projectInput).not.toHaveValue('')
  await expect(page.locator('.page-header .project-switcher')).toContainText(await projectInput.inputValue())
  await page.getByRole('button', { name: '顺序执行' }).click()
  await expect(page.getByText('## 需求结论')).toBeVisible()
  await page.getByRole('button', { name: '处理产出' }).click()
  await expect(page).toHaveURL(/\/lab\/case_generation\?recordId=101/)
  await expect(page.getByText('流水线产出 · 记录 #101')).toBeVisible()
  await expect(page.getByRole('button', { name: '采纳为用例' })).toBeEnabled()
  await expect(page.getByRole('button', { name: '添加缺陷' })).toBeEnabled()
  await expect(page.getByRole('button', { name: '添加回归清单' })).toBeEnabled()
  await expect(page.getByRole('button', { name: '导出 Excel' })).toBeEnabled()
  await expect(page.getByRole('button', { name: '导出 Word' })).toBeEnabled()

  await page.evaluate(() => {
    window.history.pushState({}, '', '/lab/case_generation?recordId=102')
    window.dispatchEvent(new PopStateEvent('popstate'))
  })
  await expect(page.getByText('流水线产出 · 记录 #102')).toBeVisible()
  await expect(page.getByText('第二次执行覆盖重复回调。')).toBeVisible()
  await expect(page.getByText('支付回调需保证幂等。')).toHaveCount(0)

  await page.evaluate(() => {
    window.history.pushState({}, '', '/lab/case_generation')
    window.dispatchEvent(new PopStateEvent('popstate'))
  })
  await expect(page.getByText('流水线产出 · 记录 #102')).toHaveCount(0)
  await expect(page.getByRole('button', { name: '采纳为用例' })).toBeDisabled()
  assertHealthy(health)
})

test('P0：功能点能力配置失败可直达模块管理并选中该节点', async ({ page }) => {
  test.setTimeout(180_000)
  const stamp = Date.now()
  const projectName = `E2E 模块设置入口 ${stamp}`
  const project = data(await api('POST', '/projects', {
    code: `E2E-MODULE-SETTING-${stamp}`,
    name: projectName,
  }))
  expect(project?.id).toBeGreaterThan(0)
  const module = data(await api('POST', '/modules', {
    projectId: project.id,
    name: `登录功能-${stamp}`,
    nodeType: 'feature',
  }))
  expect(module?.id).toBeGreaterThan(0)

  const health = attachHealth(page)
  await mockAnalysis(page)
  await page.route('**/lab/composite/run*', (route) => route.fulfill({
    json: { code: 200000, data: {
      parentTaskId: 2,
      sessionId: null,
      status: 'failed',
      steps: [{
        order: 1,
        capability: 'case_generation',
        label: '用例生成',
        stepName: '用例生成',
        status: 'failed',
        errorMessage: `功能点「登录功能-${stamp}」未启用「用例生成」能力`,
      }],
      records: [],
      parentRecordId: 200,
      output: '',
      errorMessage: `功能点「登录功能-${stamp}」未启用「用例生成」能力`,
    } },
  }))
  await page.goto('/lab', { waitUntil: 'domcontentloaded' })
  await page.locator('.project-switcher__select').click()
  await page.locator('.el-select-dropdown__item', { hasText: projectName }).click()
  await page.goto(`/lab/pipeline?text=${encodeURIComponent(DRAFT)}&auto=1&moduleId=${module.id}`, {
    waitUntil: 'domcontentloaded',
  })
  await expect(page.locator('.step-card')).toHaveCount(1, { timeout: 60_000 })
  await page.getByRole('button', { name: '顺序执行' }).click()
  await expect(page.getByText(`功能点「登录功能-${stamp}」未启用「用例生成」能力`).last()).toBeVisible({ timeout: 30_000 })
  await page.getByRole('button', { name: '马上去模块管理做设置' }).click()
  await expect(page).toHaveURL(new RegExp(`/settings/modules\\?moduleId=${module.id}`))
  await expect(page.locator('.module-detail__head')).toContainText(`登录功能-${stamp}`)
  await expect(page.locator('.module-tree__row.is-active')).toContainText(`登录功能-${stamp}`)
  await expect(page.locator('.cap-row', { hasText: '用例生成' }).locator('.el-switch')).not.toHaveClass(/is-checked/)
  assertHealthy(health)
})
