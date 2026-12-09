import { expect, test, type Page } from '@playwright/test'
import { assertHealthy, attachHealth } from './helpers'

/**
 * 执行前预检的勾选联动：进度分母、执行顺序、计划步骤数、阻断项与执行按钮
 * 都由同一份「已勾选任务」派生；一个都不勾时隐藏进度、给出醒目提示并禁用执行。
 * 预检与匹配全部走本地 mock，不调模型。
 */

const TEXT = '分析接口日志并定位原因'

const PREFLIGHT = {
  source: 'fallback',
  routes: [{ capability: 'log_analysis', label: '日志排查', score: 1, reason: '关键词' }],
  tasks: [
    {
      capability: 'log_analysis', label: '日志排查', role: 'primary', order: 1, score: 1,
      required: ['logContent'], optional: [], provided: [],
      missing: ['logContent'], missingOptional: [],
      completeness: 0.5, blockers: [], warnings: [], ready: false,
    },
    {
      capability: 'api_test_design', label: '接口测试设计', role: 'auxiliary', order: 2, score: 0.8,
      required: ['projectName'], optional: [], provided: [],
      missing: ['projectName'], missingOptional: [],
      completeness: 0.25, blockers: [], warnings: [], ready: false,
    },
    {
      capability: 'bug_analysis', label: '缺陷分析', role: 'auxiliary', order: 3, score: 0.6,
      required: [], optional: [], provided: [],
      missing: [], missingOptional: [],
      completeness: 1, blockers: [], warnings: [], ready: true,
    },
  ],
  order: ['log_analysis', 'api_test_design', 'bug_analysis'],
  primary: 'log_analysis',
  auxiliary: ['api_test_design', 'bug_analysis'],
  overallCompleteness: 0.58,
  modelReady: true,
  ready: false,
  blockers: ['日志排查：缺少必填变量：logContent', '接口测试设计：缺少必填变量：projectName'],
  warnings: ['缺陷分析：可选提示：建议补充复现步骤'],
}

async function mockAnalysis(page: Page) {
  await page.route('**/lab/route*', (route) => route.fulfill({
    json: { code: 200000, data: { capabilityRoutes: PREFLIGHT.routes, moduleRoutes: [], source: 'fallback', effectiveText: TEXT } },
  }))
  await page.route('**/lab/preflight*', (route) => route.fulfill({ json: { code: 200000, data: PREFLIGHT } }))
}

test('执行前预检：勾选驱动进度、执行顺序、计划步骤数与执行按钮', async ({ page }) => {
  test.setTimeout(180_000)
  const health = attachHealth(page)
  await mockAnalysis(page)

  await page.goto(`/lab?text=${encodeURIComponent(TEXT)}&auto=1`, { waitUntil: 'domcontentloaded' })
  await expect(page.locator('.smart-entry__plan')).toBeVisible({ timeout: 60_000 })
  const rows = page.locator('.preflight .el-table__row')
  await expect(rows).toHaveCount(3)
  const runButton = page.getByRole('button', { name: '按计划执行' })

  // 默认全选：计划步骤数保持 3；选中未就绪步骤时按钮禁用并提示有阻断项
  await expect(page.locator('.smart-entry__plan')).toContainText('3 个步骤')
  for (const index of [0, 1, 2]) {
    await expect(rows.nth(index).locator('.el-checkbox')).toHaveClass(/is-checked/)
  }
  await expect(page.locator('.smart-entry__group-title .el-tag', { hasText: '有阻断项' })).toBeVisible()
  await expect(runButton, '选中未就绪步骤时不允许按计划执行').toBeDisabled()

  // 取消第一个：计划数、执行顺序节点、阻断项同步
  await rows.nth(0).locator('.el-checkbox').click()
  await expect(page.locator('.smart-entry__plan')).toContainText('已选 2 / 3 个步骤')
  await expect(page.locator('.preflight__order .el-checkbox').nth(0)).not.toHaveClass(/is-checked/)
  await expect(page.locator('.preflight__notes').filter({ hasText: '日志排查' })).toHaveCount(0)
  await expect(runButton, '仍有未就绪步骤时继续禁用').toBeDisabled()

  // 全部取消：隐藏进度、醒目提示、按钮置灰、状态标签为未选择
  await rows.nth(1).locator('.el-checkbox').click()
  await rows.nth(2).locator('.el-checkbox').click()
  await expect(page.getByText('请勾选计划完成的任务项')).toBeVisible()
  await expect(page.locator('.preflight__bar .el-progress')).toHaveCount(0)
  await expect(runButton).toBeDisabled()
  await expect(page.locator('.smart-entry__group-title .el-tag', { hasText: '未选择' })).toBeVisible()

  // 从执行顺序节点勾回第三个：表格与进度同步恢复；只剩就绪步骤，按钮放行
  await page.locator('.preflight__order .el-checkbox').nth(2).click()
  await expect(page.locator('.preflight__bar .el-progress')).toHaveCount(1)
  await expect(rows.nth(2).locator('.el-checkbox')).toHaveClass(/is-checked/)
  await expect(page.locator('.smart-entry__plan')).toContainText('已选 1 / 3 个步骤')
  await expect(runButton).toBeEnabled()

  // 切到别的页面再回来（整页重挂）结果与勾选都还在
  await page.goto('/lab', { waitUntil: 'domcontentloaded' })
  await expect(page.locator('.smart-entry__plan')).toBeVisible({ timeout: 60_000 })
  await expect(page.locator('.smart-entry__plan')).toContainText('已选 1 / 3 个步骤')
  await expect(page.locator('.preflight__bar .el-progress')).toHaveCount(1)
  await expect(page.locator('.preflight .el-table__row').nth(2).locator('.el-checkbox')).toHaveClass(/is-checked/)

  // 执行时只带勾选的步骤
  await page.getByRole('button', { name: '按计划执行' }).click()
  await expect(page).toHaveURL(/capabilities=bug_analysis/)
  assertHealthy(health)
})
