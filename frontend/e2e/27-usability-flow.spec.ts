/** 全站易用性收口：保存语义、未保存保护、停用场景与详情深链。 */
import { expect, test, type Locator, type Page } from '@playwright/test'
import { api, assertHealthy, attachHealth, data } from './helpers'

const button = (scope: Page | Locator, name: string | RegExp, exact = false) =>
  scope.getByRole('button', { name, exact }).first()
const visibleDialog = (page: Page) => page.locator('.el-dialog:visible').last()

function stamp(): string {
  return `${Date.now()}-${Math.floor(Math.random() * 1000)}`
}

async function newProject(name: string): Promise<number> {
  const project = data(await api('POST', '/projects', { code: `E2E-USE-${stamp()}`, name }))
  expect(project?.id, '创建隔离项目失败').toBeGreaterThan(0)
  return project.id
}

async function switchProject(page: Page, name: string): Promise<void> {
  await page.locator('.project-switcher__select').click()
  await page.locator('.el-select-dropdown__item', { hasText: name }).click()
}

async function openPage(page: Page, route: string): Promise<ReturnType<typeof attachHealth>> {
  const health = attachHealth(page)
  await page.goto(route, { waitUntil: 'commit', timeout: 60_000 })
  await expect(page.locator('.page')).toBeVisible({ timeout: 90_000 })
  return health
}

/** 侧边菜单默认按业务域折叠，子项要点开分组才可见（SPA 跳转必须走菜单点击）。 */
async function expandMenuGroups(page: Page): Promise<void> {
  const groups = page.locator('.aitp-menu > li.el-sub-menu')
  const count = await groups.count()
  for (let index = 0; index < count; index++) {
    const group = groups.nth(index)
    const panel = group.locator('> ul.el-menu')
    if (await panel.isVisible().catch(() => false)) continue
    await group.locator('> .el-sub-menu__title').click()
    await panel.waitFor({ state: 'visible', timeout: 3_000 }).catch(() => {})
  }
}

test('轮次用例详情支持手工执行保存且首次加载不重复请求', async ({ page }) => {
  const projectName = `E2E 单用例执行 ${stamp()}`
  const projectId = await newProject(projectName)
  const testCase = data(await api('POST', '/test-cases', {
    projectId,
    title: '订单提交-缺货时阻止下单',
    caseType: 'functional',
    priority: 'P1',
    preconditions: '购物车已有一件缺货商品',
    steps: [{ action: '点击提交订单', expected: '提示商品缺货且不生成订单' }],
    expectedResult: '订单创建失败',
  }))
  const run = data(await api('POST', '/test-runs', {
    projectId, name: '单用例手工执行轮次', caseIds: [testCase.id],
  }))
  const runId = Number(run.id)
  const detailRequests: string[] = []
  page.on('request', (request) => {
    if (request.method() === 'GET' && new RegExp(`/api/v1/test-runs/${runId}\\?`).test(request.url())) {
      detailRequests.push(request.url())
    }
  })

  const health = await openPage(page, '/test-plans')
  await switchProject(page, projectName)
  await page.goto(`/test-runs/${runId}`, { waitUntil: 'commit' })
  const row = page.locator('.el-table__row', { hasText: testCase.title })
  await expect(row).toBeVisible({ timeout: 60_000 })
  expect(detailRequests, '首次进入轮次详情只应请求一次，避免重复加载与重复报错').toHaveLength(1)

  await row.getByRole('button', { name: testCase.title }).click()
  const drawer = page.locator('.el-drawer:visible')
  await expect(drawer).toContainText('订单提交-缺货时阻止下单')
  await expect(drawer).toContainText('购物车已有一件缺货商品')
  await expect(drawer).toContainText('提示商品缺货且不生成订单')
  await drawer.locator('.el-select').click()
  await page.locator('.el-select-dropdown:visible .el-select-dropdown__item', { hasText: '失败' }).click()
  await drawer.getByPlaceholder('按实际操作填写现象；失败或阻塞时建议写明复现步骤').fill('页面仍创建了订单')
  await drawer.getByPlaceholder('可补充风险、证据说明或待跟进事项').fill('需要检查库存校验')
  await drawer.getByRole('button', { name: '取消' }).click()
  await expect(page.locator('.el-message-box')).toContainText('尚未保存')
  await page.locator('.el-message-box').getByRole('button', { name: '继续编辑' }).click()
  await expect(drawer.getByPlaceholder('按实际操作填写现象；失败或阻塞时建议写明复现步骤')).toHaveValue('页面仍创建了订单')
  await drawer.getByRole('button', { name: '保存执行结果' }).click()
  await expect(drawer).toHaveCount(0)

  const runCases = data(await api('GET', `/test-runs/${runId}/cases?projectId=${projectId}`))
  const saved = (runCases?.list ?? runCases)[0]
  expect(saved.result).toBe('failed')
  expect(saved.actualResult).toBe('页面仍创建了订单')
  expect(saved.remark).toBe('需要检查库存校验')
  await expect(row.locator('.el-select__wrapper').first()).toContainText('失败')

  await row.getByRole('button', { name: testCase.title }).click()
  await expect(drawer.getByPlaceholder('按实际操作填写现象；失败或阻塞时建议写明复现步骤')).toHaveValue('页面仍创建了订单')
  await drawer.getByRole('button', { name: '取消' }).click()
  await expect(drawer).toHaveCount(0)
  assertHealthy(health)
})

test('轮次先保存本地结果再完成，完成后锁定且摘要可筛选', async ({ page }) => {
  const projectName = `E2E 轮次保存 ${stamp()}`
  const projectId = await newProject(projectName)
  const testCase = data(await api('POST', '/test-cases', {
    projectId, title: '完成前必须先保存的用例', caseType: 'functional', priority: 'P1',
  }))
  const run = data(await api('POST', '/test-runs', {
    projectId, name: '保存语义验收轮次', caseIds: [testCase.id],
  }))
  const runId = Number(run.id)

  const health = await openPage(page, '/test-plans')
  await switchProject(page, projectName)
  await page.goto(`/test-runs/${runId}`, { waitUntil: 'commit' })
  const row = page.locator('.el-table__row', { hasText: '完成前必须先保存的用例' })
  await expect(row).toBeVisible({ timeout: 60_000 })
  await row.locator('.el-select').first().click()
  await page.locator('.el-select-dropdown:visible .el-select-dropdown__item', { hasText: '通过' }).click()
  await row.locator('input[placeholder="备注"]').fill('完成按钮触发前只存在本地草稿')
  await expect(page.getByRole('button', { name: /保存结果（1）/ })).toBeVisible()

  await button(page, '完成轮次').click()
  const confirmation = page.locator('.el-message-box')
  await expect(confirmation).toContainText('完成轮次')
  // 完成动作内部会先批量保存再 complete：必须等两个写请求都结束，
  // 不能用按钮 disabled 判断事务已落库（disabled 在 load() 期间就可能生效）。
  const batchSaved = page.waitForResponse(
    (res) => res.request().method() === 'POST'
      && res.url().includes(`/api/v1/test-runs/${runId}/cases/batch`),
    { timeout: 30_000 },
  )
  const completed = page.waitForResponse(
    (res) => res.request().method() === 'POST'
      && res.url().includes(`/api/v1/test-runs/${runId}/complete`),
    { timeout: 30_000 },
  )
  await button(confirmation, '确定').click()
  expect((await batchSaved).status(), '完成前的批量保存应成功').toBe(200)
  expect((await completed).status(), '完成轮次请求应成功').toBe(200)
  await expect(page.getByRole('button', { name: '完成轮次' })).toBeDisabled({ timeout: 30_000 })

  const runCases = data(await api('GET', `/test-runs/${runId}/cases?projectId=${projectId}`))
  const saved = (runCases?.list ?? runCases)[0]
  expect(saved.result, '完成动作必须先落库，不能把未保存草稿直接冻结').toBe('passed')
  expect(saved.remark).toContain('完成按钮触发前只存在本地草稿')
  await expect(row.locator('.el-select__wrapper').first()).toHaveClass(/is-disabled/)

  await page.locator('.summary-item--filter', { hasText: '通过' }).click()
  await expect(row).toHaveCount(1)
  await page.locator('.summary-item--filter', { hasText: '失败' }).click()
  await expect(row).toHaveCount(0)
  assertHealthy(health)
})

test('切项目时旧项目的慢响应不能覆盖版本下拉', async ({ page }) => {
  const stampValue = stamp()
  const oldName = `E2E 选项竞态旧 ${stampValue}`
  const newName = `E2E 选项竞态新 ${stampValue}`
  const oldId = await newProject(oldName)
  const newId = await newProject(newName)
  const oldCode = `OLD-${stampValue}`
  const newCode = `NEW-${stampValue}`
  data(await api('POST', '/project-versions', {
    projectId: oldId, versionCode: oldCode, name: '旧项目版本',
  }))
  data(await api('POST', '/project-versions', {
    projectId: newId, versionCode: newCode, name: '新项目版本',
  }))

  const health = await openPage(page, '/lab/pipeline')

  // 旧项目的版本请求人为挂起，等切到新项目、新版本落地后再放行。
  let releaseOld: () => void = () => undefined
  const oldGate = new Promise<void>((resolve) => { releaseOld = resolve })
  let oldHits = 0
  await page.route('**/api/v1/project-versions?*', async (route) => {
    const url = new URL(route.request().url())
    if (url.searchParams.get('projectId') === String(oldId)) {
      oldHits += 1
      await oldGate
    }
    await route.continue()
  })

  await switchProject(page, oldName)
  await expect.poll(() => oldHits, '旧项目版本请求应已发出并被挂起').toBeGreaterThan(0)
  await expect(page.locator('.project-switcher__select')).toContainText(oldName)

  const newVersions = page.waitForResponse(
    (res) => res.request().method() === 'GET'
      && res.url().includes('/api/v1/project-versions')
      && new URL(res.url()).searchParams.get('projectId') === String(newId),
    { timeout: 30_000 },
  )
  await switchProject(page, newName)
  await expect(page.locator('.project-switcher__select')).toContainText(newName)
  await newVersions
  const versionSelect = page.locator('.req-left .el-form-item', { hasText: '目标版本' })
    .locator('.el-select').first()
  await versionSelect.click()
  let dropdown = page.locator('.el-select-dropdown:visible').last()
  await expect(dropdown.getByText(newCode, { exact: true })).toBeVisible({ timeout: 15_000 })
  releaseOld()
  await page.waitForTimeout(1_000)

  // 旧响应回来后不能把旧版本塞回当前项目的下拉
  await page.keyboard.press('Escape')
  await versionSelect.click()
  dropdown = page.locator('.el-select-dropdown:visible').last()
  await expect(dropdown.getByText(newCode, { exact: true })).toBeVisible()
  await expect(dropdown.getByText(oldCode, { exact: true })).toHaveCount(0)
  assertHealthy(health)
})

test('缺陷编辑有未保存保护，继续编辑不丢内容，放弃才关闭', async ({ page }) => {
  const projectName = `E2E 未保存保护 ${stamp()}`
  const projectId = await newProject(projectName)
  const bug = data(await api('POST', '/bugs', { projectId, title: '未保存保护原始标题' }))

  const health = await openPage(page, '/bugs')
  await switchProject(page, projectName)
  const row = page.locator('.el-table__row', { hasText: '未保存保护原始标题' })
  await button(row, '编辑', true).click()
  const editor = visibleDialog(page)
  const title = editor.locator('.el-form-item', { hasText: '标题' }).locator('input').first()
  await title.fill('尚未保存的新标题')
  await button(editor, '取消').click()

  const warning = page.locator('.el-message-box')
  await expect(warning).toContainText('未保存')
  await button(warning, '继续编辑').click()
  await expect(editor).toBeVisible()
  await expect(title).toHaveValue('尚未保存的新标题')

  await button(editor, '取消').click()
  await button(page.locator('.el-message-box'), '放弃修改').click()
  await expect(editor).toHaveCount(0)
  const unchanged = data(await api('GET', `/bugs/${bug.id}?projectId=${projectId}`))
  expect(unchanged.title).toBe('未保存保护原始标题')
  assertHealthy(health)
})

test('误删项目可筛选恢复，历史资产一并找回', async ({ page }) => {
  const projectName = `E2E 项目恢复 ${stamp()}`
  const projectId = await newProject(projectName)
  const testCase = data(await api('POST', '/test-cases', {
    projectId, title: '恢复后仍存在的用例', caseType: 'functional', priority: 'P2',
  }))

  const health = await openPage(page, '/projects')
  const row = page.locator('.el-table__row', { hasText: projectName })
  await expect(row).toBeVisible()
  await button(row, '删除', true).click()
  const impact = page.locator('.el-message-box')
  await expect(impact).toContainText('用例 1')
  await button(impact, '仍要删除').click()
  await button(page.locator('.el-message-box'), '仍然删除').click()
  await expect(row).toHaveCount(0)

  await page.locator('.toolbar .el-select').click()
  await page.locator('.el-select-dropdown:visible .el-select-dropdown__item', { hasText: '已删除（可恢复）' }).click()
  const deletedRow = page.locator('.el-table__row', { hasText: projectName })
  await expect(deletedRow).toContainText('已删除')
  await button(deletedRow, '恢复', true).click()
  await button(page.locator('.el-message-box'), '恢复项目').click()
  await expect(deletedRow).toHaveCount(0)

  await page.locator('.toolbar .el-select').click()
  await page.locator('.el-select-dropdown:visible .el-select-dropdown__item', { hasText: /^启用$/ }).click()
  await expect(row).toBeVisible()
  await page.reload()
  await expect(page.locator('.el-table__row', { hasText: projectName })).toBeVisible()
  const restoredCase = data(await api('GET', `/test-cases/${testCase.id}?projectId=${projectId}`))
  expect(restoredCase.title).toBe('恢复后仍存在的用例')
  assertHealthy(health)
})

test('验证任务链接直接打开对应任务详情', async ({ page }) => {
  const queued = data(await api('POST', '/validation/run-all', {}))
  const taskId = Number(queued.taskId)
  expect(taskId).toBeGreaterThan(0)

  const health = await openPage(page, `/tasks?taskId=${taskId}`)
  const detail = page.locator('.el-dialog:visible', { hasText: '任务详情' })
  await expect(detail).toContainText(`#${taskId}`)
  await expect(page).not.toHaveURL(/taskId=/)
  assertHealthy(health)
})

test('停用场景按钮不可点，直接调用执行接口也被后端拒绝', async ({ page }) => {
  const projectName = `E2E 停用场景 ${stamp()}`
  const projectId = await newProject(projectName)
  const scenario = data(await api('POST', '/api-scenarios', {
    projectId,
    name: '禁止执行的停用场景',
    scenarioType: 'api',
    status: 'disabled',
    // 场景保存要求至少一步；这里用停用状态验证「不可执行」，步骤不会被真正跑到
    steps: [{ name: '探针请求', type: 'interface', extra: { 请求方式: 'GET', 接口URL: '/health' } }],
  }))
  const rejected = await api('POST', `/api-scenarios/${scenario.id}/run?projectId=${projectId}`, {})
  expect(rejected.code).not.toBe(200000)
  expect(rejected.message).toContain('停用')

  const health = await openPage(page, '/automation/scenario')
  await switchProject(page, projectName)
  const row = page.locator('.el-table__row', { hasText: '禁止执行的停用场景' })
  await expect(row).toContainText('停用')
  await expect(button(row, '执行', true)).toBeDisabled()
  assertHealthy(health)
})

test('设置页配置加载完成前锁定可编辑控件', async ({ page }) => {
  const cases: Array<{
    path: string
    pattern: RegExp
    control: (scope: Page) => Locator
    loading?: (scope: Page) => Locator
  }> = [
    {
      path: '/environments/automation',
      pattern: /\/api\/v1\/settings\/config\?projectId=/,
      control: (scope) => scope.locator('.settings-block').first().getByRole('button', { name: '保存', exact: true }),
    },
    {
      path: '/settings/home-cards',
      pattern: /\/api\/v1\/settings\/home-cards(?:\?|$)/,
      control: (scope) => scope.locator('.panel', { hasText: '卡片清单' }).locator('.el-switch').first(),
      loading: (scope) => scope.locator('.panel', { hasText: '卡片清单' }).locator('.el-loading-mask'),
    },
    {
      path: '/settings/ai',
      pattern: /\/api\/v1\/settings\/config\?projectId=/,
      control: (scope) => scope.locator('.ai-config-panel').getByRole('button', { name: '保存', exact: true }),
    },
  ]

  let health: ReturnType<typeof attachHealth> | undefined
  for (const item of cases) {
    let holdInitialConfig = true
    let releaseInitialConfig = () => {}
    const initialConfigReady = new Promise<void>((resolve) => {
      releaseInitialConfig = resolve
    })
    await page.route(item.pattern, async (route) => {
      if (holdInitialConfig && route.request().method() === 'GET') {
        holdInitialConfig = false
        await initialConfigReady
      }
      await route.continue()
    })

    if (health) {
      await page.goto(item.path, { waitUntil: 'commit' })
      await expect(page.locator('.page')).toBeVisible()
    } else {
      health = await openPage(page, item.path)
    }
    const control = item.control(page)
    try {
      if (item.loading) {
        await expect(item.loading(page)).toBeVisible()
        await expect(control).toHaveCount(0)
      } else {
        await expect(control).toBeDisabled()
      }
    } finally {
      releaseInitialConfig()
    }
    await expect(control).toBeEnabled()
    await page.unroute(item.pattern)
  }
  assertHealthy(health!)
})

test('验证沙箱上次结果标签可回看完整比对数据', async ({ page }) => {
  const name = `E2E 上次结果 ${stamp()}`
  const created = data(await api('POST', '/validation/cases', {
    name,
    inputText: '今天天气怎么样',
    expectedRoutes: ['definitely_not_a_capability'],
    expectedMissing: [],
    expectedRules: [],
    status: 'published',
  }))
  const health = await openPage(page, '/workbench/validation')
  const row = page.locator('.el-table__row', { hasText: name })
  await expect(row).toBeVisible()

  await row.getByRole('button', { name: '运行', exact: true }).click()
  const dialog = visibleDialog(page)
  await expect(dialog).toContainText('差异清单')
  const firstError = await dialog.locator('.plain-list li').first().innerText()
  expect(firstError).toContain('路由未命中')
  await dialog.getByRole('button', { name: '关闭', exact: true }).click()
  await expect(dialog).toBeHidden()

  const tag = row.locator('.last-result-tag', { hasText: '不通过' })
  await expect(tag).toBeVisible()
  await tag.click()
  const replay = page.locator('.el-dialog:visible').last()
  await expect(replay).toContainText('上次运行结果')
  await expect(replay).toContainText('检查时间')
  await expect(replay).toContainText('运行输出')
  await expect(replay.locator('.plain-list li').first()).toHaveText(firstError)

  const saved = data(await api('GET', `/validation/cases/${created.id}`))
  expect(saved.lastResult.passed).toBe(false)
  expect(saved.lastResult.errors.length).toBeGreaterThan(0)
  expect(saved.lastResult.checkedAt).toBeTruthy()
  assertHealthy(health)
})

test('失效深链：已删除的跑批、会话与执行记录落到友好空态，不反复报错', async ({ page }) => {
  const health = await openPage(page, '/evals/runs/999999')
  // 跑批已不存在：只提示一次并自动回列表，URL 不再指向死编号
  await expect(
    page.locator('.el-message', { hasText: '跑批 #999999 已不存在或已被删除' }),
  ).toBeVisible({ timeout: 15_000 })
  await expect(page).toHaveURL(/\/evals(\?|$)/)

  await page.goto('/lab/sessions/999999', { waitUntil: 'commit' })
  await expect(page.locator('.page')).toBeVisible({ timeout: 60_000 })
  await expect(page.getByText('会话不存在，可能已被删除')).toBeVisible()

  await page.goto('/lab/records/999999', { waitUntil: 'commit' })
  await expect(page.locator('.page')).toBeVisible({ timeout: 60_000 })
  await expect(page.getByText('执行记录不存在，可能已被删除')).toBeVisible()
  assertHealthy(health)
})

test('别处新增的需求在返回 AI 流水线时自动进入需求下拉，且不清空已选', async ({ page }) => {
  const projectName = `E2E 流水线需求刷新 ${stamp()}`
  const projectId = await newProject(projectName)
  await api('POST', '/requirements', { projectId, title: '登录页支持手机验证码', priority: 'P1' })

  const health = await openPage(page, '/lab/pipeline')
  await switchProject(page, projectName)
  const reqSelect = page.locator('.req-left .el-select').first()
  await reqSelect.click()
  await expect(page.locator('.el-select-dropdown:visible .el-select-dropdown__item')).toHaveCount(1)
  await page.locator('.el-select-dropdown:visible .el-select-dropdown__item').first().click()
  await expect(reqSelect).toContainText('登录页支持手机验证码')

  // 走侧边菜单跳转（SPA，不重载文档），keep-alive 缓存才会真正生效
  await expandMenuGroups(page)
  await page.locator('.aitp-menu .el-menu-item').filter({ hasText: /^\s*需求\s*$/ }).first().click()
  await expect(page).toHaveURL(/\/requirements$/)
  await button(page, '新建需求').click()
  const dialog = visibleDialog(page)
  await dialog.getByPlaceholder('例如 手机号+验证码登录').fill('导出中心支持按租户隔离')
  await button(dialog, '保存').click()
  await expect(dialog).toHaveCount(0)

  await expandMenuGroups(page)
  await page.locator('.aitp-menu .el-menu-item', { hasText: 'AI 流水线' }).first().click()
  await expect(page).toHaveURL(/\/lab\/pipeline$/)
  await expect(reqSelect, '返回时的增量刷新不能把用户已选的需求清掉').toContainText('登录页支持手机验证码')
  await reqSelect.click()
  const dropdown = page.locator('.el-select-dropdown:visible').last()
  await expect(dropdown.locator('.el-select-dropdown__item', { hasText: '导出中心支持按租户隔离' })).toHaveCount(1)
  await expect(dropdown.locator('.req-select__header')).toContainText('当前项目共 2 条需求')
  await button(dropdown, '刷新').click()
  await expect(dropdown.locator('.el-select-dropdown__item')).toHaveCount(2)
  await page.keyboard.press('Escape')
  assertHealthy(health)
})
