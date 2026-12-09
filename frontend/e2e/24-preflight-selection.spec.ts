import { expect, test, type Page } from '@playwright/test'
import { assertHealthy, attachHealth } from './helpers'

/**
 * 执行前预检的勾选联动：进度分母、步骤序号、计划步骤数、阻断项与执行按钮
 * 都由同一份「已勾选任务」派生；一个都不勾时隐藏进度、给出醒目提示并禁用执行。
 * 勾选顺序就是执行顺序，可按「排序」列上移/下移调整。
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
  modelLabel: 'E2E Mock（mock-model）',
  ready: false,
  blockers: ['日志排查：缺少必填变量：logContent', '接口测试设计：缺少必填变量：projectName'],
  warnings: ['缺陷分析：可选提示：建议补充复现步骤'],
}

async function mockAnalysis(page: Page, payload: unknown = PREFLIGHT) {
  await page.route('**/lab/route*', (route) => route.fulfill({
    json: {
      code: 200000,
      data: {
        capabilityRoutes: PREFLIGHT.routes,
        moduleRoutes: [{ moduleId: 101, path: '支付/支付回调', score: 0.9, reason: '文本命中' }],
        source: 'fallback',
        effectiveText: TEXT,
      },
    },
  }))
  await page.route('**/lab/preflight*', (route) => route.fulfill({ json: { code: 200000, data: payload } }))
}

/** 调序用例专用：三步都就绪，才能在不触发阻断的情况下验证「顺序决定下发结果」。 */
const PREFLIGHT_READY = {
  ...PREFLIGHT,
  tasks: PREFLIGHT.tasks.map((task) => ({
    ...task,
    required: [],
    missing: [],
    completeness: 1,
    ready: true,
  })),
  overallCompleteness: 1,
  ready: true,
  blockers: [],
  warnings: [],
}

test('执行前预检：勾选驱动进度、步骤序号、计划步骤数与执行按钮', async ({ page }) => {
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
    await expect(rows.nth(index).locator('td').first()).toHaveText(String(index + 1))
  }
  // 模型标签要落到具体档案，只说「模型可用」看不出这次是谁在跑
  await expect(page.locator('.preflight__bar .el-tag')).toContainText('模型可用 · E2E Mock（mock-model）')
  await expect(page.locator('.smart-entry__group-title .el-tag', { hasText: '有阻断项' })).toBeVisible()
  await expect(runButton, '选中未就绪步骤时不允许按计划执行').toBeDisabled()
  // 禁用原因必须就地可见，且不能把英文变量名甩给用户
  const blockedText = page.locator('.smart-entry__plan-blocked')
  await expect(blockedText, '灰按钮旁边要说明为什么不能点').toContainText('缺少必填变量')
  await expect(blockedText).not.toContainText('logContent')

  // 功能点卡片只切换归属、不跳转；切换后预检按新归属重算
  const moduleGroup = page.locator('.smart-entry__group', { hasText: 'AITP 猜测的归属功能点' })
  const preflights: any[] = []
  page.on('request', (request) => {
    if (request.method() === 'POST' && request.url().includes('/lab/preflight')) {
      preflights.push(request.postDataJSON())
    }
  })
  await moduleGroup.locator('.smart-entry__card', { hasText: '支付/支付回调' }).click()
  await expect(page, '点归属卡片不应离开当前页').toHaveURL(/\/lab\?text=/)
  await expect(page.locator('.smart-entry__plan-owner')).toContainText('支付/支付回调')
  await expect.poll(() => preflights.at(-1)?.moduleId).toBe(101)

  // 取消第一个：计划数、步骤序号、阻断项同步
  await rows.nth(0).locator('.el-checkbox').click()
  await expect(page.locator('.smart-entry__plan')).toContainText('已选 2 / 3 个步骤')
  await expect(rows.nth(0).locator('td').first()).toHaveText('—')
  await expect(rows.nth(1).locator('td').first()).toHaveText('1')
  await expect(rows.nth(2).locator('td').first()).toHaveText('2')
  await expect(page.locator('.preflight__notes').filter({ hasText: '日志排查' })).toHaveCount(0)
  await expect(runButton, '仍有未就绪步骤时继续禁用').toBeDisabled()

  // 全部取消：隐藏进度、醒目提示、按钮置灰、状态标签为未选择
  await rows.nth(1).locator('.el-checkbox').click()
  await rows.nth(2).locator('.el-checkbox').click()
  await expect(page.getByText('请勾选要执行的计划步骤')).toBeVisible()
  await expect(page.locator('.preflight__bar .el-progress')).toHaveCount(0)
  await expect(runButton).toBeDisabled()
  await expect(page.locator('.smart-entry__group-title .el-tag', { hasText: '未选择' })).toBeVisible()

  // 从表格勾回第三个：进度同步恢复；只剩就绪步骤，按钮放行
  await rows.nth(2).locator('.el-checkbox').click()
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

test('计划调序：上移/下移改变步骤序号，执行顺序随之改变', async ({ page }) => {
  test.setTimeout(180_000)
  const health = attachHealth(page)
  await mockAnalysis(page, PREFLIGHT_READY)

  await page.goto(`/lab?text=${encodeURIComponent(TEXT)}&auto=1`, { waitUntil: 'domcontentloaded' })
  await expect(page.locator('.smart-entry__plan')).toBeVisible({ timeout: 60_000 })
  const rows = page.locator('.preflight .el-table__row')
  await expect(rows).toHaveCount(3)
  const runButton = page.getByRole('button', { name: '按计划执行' })
  await expect(runButton, '三步都就绪时应放行').toBeEnabled()

  // 默认按路由顺序：第一行已是第 1 步，不能再上移
  await expect(rows.nth(0).locator('td').first()).toHaveText('1')
  await expect(rows.nth(0).locator('button[title="提前执行"]')).toBeDisabled()

  // 把第三行提到最前：序号重排，第一行变成第 2 步
  await rows.nth(2).locator('button[title="提前执行"]').click()
  await rows.nth(2).locator('button[title="提前执行"]').click()
  await expect(rows.nth(2).locator('td').first()).toHaveText('1')
  await expect(rows.nth(0).locator('td').first()).toHaveText('2')
  await expect(rows.nth(1).locator('td').first()).toHaveText('3')
  await expect(rows.nth(2).locator('button[title="提前执行"]')).toBeDisabled()

  // 未勾选的步骤不参与排序：取消后序号变「—」，排序按钮禁用
  await rows.nth(1).locator('.el-checkbox').click()
  await expect(rows.nth(1).locator('td').first()).toHaveText('—')
  await expect(rows.nth(1).locator('button[title="提前执行"]')).toBeDisabled()

  // 调序结果直接决定下发流水线的能力顺序（第 1 步必须在前）
  await runButton.click()
  await expect(page).toHaveURL(/\/lab\/pipeline\?/)
  const order = (new URL(page.url()).searchParams.get('capabilities') ?? '').split(',')
  expect(order, '按下发顺序：先缺陷分析，再日志排查').toEqual(['bug_analysis', 'log_analysis'])
  assertHealthy(health)
})

test('预检失败：就地给出原因并可重试，不静默清空', async ({ page }) => {
  test.setTimeout(180_000)
  const health = attachHealth(page)
  await page.route('**/lab/route*', (route) => route.fulfill({
    json: {
      code: 200000,
      data: {
        capabilityRoutes: PREFLIGHT.routes,
        moduleRoutes: [],
        source: 'fallback',
        effectiveText: TEXT,
        capabilitySource: 'fallback',
        moduleSource: 'none',
      },
    },
  }))
  let remainingFailures = 1
  const preflights: any[] = []
  await page.route('**/lab/preflight*', (route) => {
    preflights.push(route.request().postDataJSON())
    if (remainingFailures > 0) {
      remainingFailures -= 1
      return route.fulfill({
        json: { code: 500000, message: '预检服务暂时不可用', data: null },
      })
    }
    return route.fulfill({ json: { code: 200000, data: PREFLIGHT } })
  })

  await page.goto(`/lab?text=${encodeURIComponent(TEXT)}&auto=1`, { waitUntil: 'domcontentloaded' })
  const errorBox = page.locator('.smart-entry__preflight-error')
  await expect(errorBox, '预检失败要就地说明，不能静默清空').toBeVisible({ timeout: 60_000 })
  await expect(errorBox).toContainText('预检服务暂时不可用')
  await expect(page.getByRole('button', { name: '按计划执行' }), '预检失败不给执行入口').toHaveCount(0)

  await page.getByRole('button', { name: '重试预检' }).click()
  await expect(page.locator('.preflight .el-table__row')).toHaveCount(3)
  await expect(errorBox).toHaveCount(0)
  expect(preflights.length, '重试应重新发起一次预检').toBeGreaterThanOrEqual(2)
  assertHealthy(health)
})

test('路由失败：旧计划与勾选一起清空，不留看得见却执行不了的计划', async ({ page }) => {
  test.setTimeout(180_000)
  const health = attachHealth(page)
  let failRoute = false
  await page.route('**/lab/route*', (route) => {
    if (failRoute) {
      return route.fulfill({ json: { code: 500000, message: '匹配服务暂时不可用', data: null } })
    }
    return route.fulfill({
      json: {
        code: 200000,
        data: {
          capabilityRoutes: PREFLIGHT.routes,
          moduleRoutes: [],
          source: 'fallback',
          effectiveText: TEXT,
        },
      },
    })
  })
  await page.route('**/lab/preflight*', (route) => route.fulfill({ json: { code: 200000, data: PREFLIGHT } }))

  await page.goto(`/lab?text=${encodeURIComponent(TEXT)}&auto=1`, { waitUntil: 'domcontentloaded' })
  await expect(page.locator('.smart-entry__plan')).toBeVisible({ timeout: 60_000 })
  await expect(page.locator('.preflight .el-table__row')).toHaveCount(3)

  // 第二次匹配失败：上一轮的计划卡、进度与勾选必须一起清空
  failRoute = true
  await page.getByRole('button', { name: '重新分析' }).click()
  await expect(page.locator('.smart-entry__plan')).toHaveCount(0)
  await expect(page.locator('.preflight')).toHaveCount(0)
  await expect(page.getByRole('button', { name: '按计划执行' })).toHaveCount(0)
  assertHealthy(health)
})

test('零命中：不生成计划，给出换说法或手动选能力的指引', async ({ page }) => {
  test.setTimeout(180_000)
  const health = attachHealth(page)
  await page.route('**/lab/route*', (route) => route.fulfill({
    json: {
      code: 200000,
      data: {
        capabilityRoutes: [], moduleRoutes: [], source: 'fallback', effectiveText: '随便问问',
        capabilitySource: 'fallback', moduleSource: 'none',
      },
    },
  }))
  await page.route('**/lab/preflight*', (route) => route.fulfill({
    json: {
      code: 200000,
      data: {
        source: 'fallback', routes: [], tasks: [], order: [], primary: '', auxiliary: [],
        overallCompleteness: 0, modelReady: true, ready: false,
        zeroHit: true,
        zeroHitHint: '没匹配到合适的能力：换个说法再试，或在下方手动选择一个能力执行',
        blockers: [], warnings: [],
      },
    },
  }))

  await page.goto(`/lab?text=${encodeURIComponent('随便问问')}&auto=1`, { waitUntil: 'domcontentloaded' })
  const empty = page.locator('.smart-entry__plan--empty')
  await expect(empty, '零命中要给独立提示而不是空计划').toBeVisible({ timeout: 60_000 })
  await expect(empty).toContainText('换个说法')
  await expect(page.getByRole('button', { name: '按计划执行' }), '零命中不给执行入口').toHaveCount(0)
  await expect(page.locator('.smart-entry__group-title .el-tag', { hasText: '未匹配到能力' })).toBeVisible()
  await expect(page.locator('.preflight'), '零命中不渲染空的预检表').toHaveCount(0)
  assertHealthy(health)
})

test('重新生成步骤前先确认，取消时保留已配步骤', async ({ page }) => {
  test.setTimeout(180_000)
  const health = attachHealth(page)
  await mockAnalysis(page)

  await page.goto(`/lab/pipeline?text=${encodeURIComponent(TEXT)}&auto=1&mode=free`, {
    waitUntil: 'domcontentloaded',
  })
  await expect(page.locator('.step-card')).toHaveCount(3, { timeout: 60_000 })

  await page.getByRole('button', { name: '预检生成步骤' }).click()
  const dialog = page.locator('.el-dialog', { hasText: '预检生成步骤' })
  await expect(dialog).toBeVisible()
  await dialog.locator('textarea').fill(TEXT)
  await dialog.getByRole('button', { name: '预检' }).click()

  // 已有 3 个步骤：覆盖前必须问一次，取消后步骤数不变
  const confirmBox = page.locator('.el-message-box', { hasText: '重新生成步骤' })
  await expect(confirmBox, '覆盖已配步骤前应二次确认').toBeVisible()
  await confirmBox.getByRole('button', { name: '取消' }).click()
  await expect(page.locator('.step-card')).toHaveCount(3)
  assertHealthy(health)
})
