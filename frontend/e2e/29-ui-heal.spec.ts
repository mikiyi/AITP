/**
 * V2.9.0 UI 自愈专项：Web 场景定位失效 → 自动重试 → 执行弹层标记 → 人工确认写回元素库。
 * MCP 用 backend/scripts/mock_mcp_server.py（确定性桩，不含 "broken" 的定位器视为可用），
 * 全程走隔离后端 + 临时库，不碰正式 8760，也不烧云端模型额度。
 */
import path from 'node:path'
import { expect, test, type Page } from '@playwright/test'
import { api, assertHealthy, attachHealth, data } from './helpers'

const root = path.resolve(process.cwd(), '..')
const python = path.join(root, '.venv', 'Scripts', 'python.exe')
const mockServer = path.join(root, 'backend', 'scripts', 'mock_mcp_server.py')

function stamp(): string {
  return `${Date.now()}-${Math.floor(Math.random() * 1000)}`
}

async function newProject(name: string): Promise<number> {
  const project = data(await api('POST', '/projects', { code: `E2E-HEAL-${stamp()}`, name }))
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

/** 建一个「点击已改版元素」的 Web 场景，返回场景 id 与步骤名。 */
async function brokenScenario(projectId: number, tag: string): Promise<number> {
  const scenario = data(await api('POST', '/api-scenarios', {
    projectId,
    name: `E2E 自愈场景 ${tag}`,
    scenarioType: 'web',
    steps: [{ name: `点击提交按钮 ${tag}`, type: 'browser', action: 'click', selector: '#brokenBtn' }],
  }))
  expect(scenario?.id, '创建 Web 场景失败').toBeGreaterThan(0)
  return scenario.id
}

test.beforeAll(async () => {
  // 自愈模式与 MCP 命令是全局配置：先固定，避免用例间互相影响
  const settings = await api('PUT', '/exploratory/settings', {
    mcpCommand: `"${python}" "${mockServer}"`,
  })
  expect(settings.code, `配置 MCP 命令失败：${settings.message}`).toBe(200000)
  const mode = await api('PUT', '/ui-heal/mode', { mode: 'auto' })
  expect(mode.code, `切换自愈模式失败：${mode.message}`).toBe(200000)
})

test.afterAll(async () => {
  await api('PUT', '/ui-heal/mode', { mode: 'auto' })
})

test('定位失效自动重试成功：执行弹层标记已自愈，确认写回才改元素库', async ({ page }) => {
  const tag = stamp()
  const projectName = `E2E 自愈写回 ${tag}`
  const projectId = await newProject(projectName)
  const element = data(await api('POST', '/automation/ui-elements', {
    projectId, name: '提交按钮', page: '订单列表', selector: '#brokenBtn',
  }))
  expect(element?.id, '创建元素库记录失败').toBeGreaterThan(0)

  const before = data(await api('GET', `/automation/ui-elements?projectId=${projectId}`))
  expect(before.list[0].selector, '执行前元素库仍是旧定位器').toBe('#brokenBtn')

  const scenarioId = await brokenScenario(projectId, tag)
  const run = data(await api('POST', `/api-scenarios/${scenarioId}/run?projectId=${projectId}`, {}))
  const step = run.runs[0].steps[0]
  expect(step.passed, `步骤应自愈通过，实际：${step.message}`).toBe(true)
  expect(step.healed?.healed, '步骤应带 healed 标记').toBe(true)
  expect(step.healed?.newLocator).toBe('#fixedBtn')
  expect(String(step.message)).toContain('自愈')

  const afterRun = data(await api('GET', `/automation/ui-elements?projectId=${projectId}`))
  expect(afterRun.list[0].selector, '自愈本身不得改动元素库').toBe('#brokenBtn')
  expect(afterRun.list[0].healCount ?? 0, '未确认写回前自愈计数为 0').toBe(0)

  // 场景页执行弹层给出「已自愈」标记与替代定位器
  const health = await openPage(page, '/automation/scenario')
  await switchProject(page, projectName)
  await page.locator('.el-tabs__item', { hasText: 'Web 场景' }).click()
  const row = page.locator('.el-table__row', { hasText: `E2E 自愈场景 ${tag}` })
  await expect(row).toBeVisible({ timeout: 30_000 })
  await row.getByRole('button', { name: '执行' }).click()
  const replay = page.locator('.el-dialog:visible').last()
  await expect(replay).toBeVisible({ timeout: 60_000 })
  await expect(replay.locator('.scenario-replay__step.is-healed')).toContainText('已自愈')
  await expect(replay.locator('.scenario-replay__healed')).toContainText('#fixedBtn')
  await replay.getByRole('button', { name: '关闭', exact: true }).click()
  await expect(replay).toBeHidden({ timeout: 15_000 })

  // 自愈事件页：状态、候选、验证与重试证据齐全，人工确认后才写回
  // （上面执行过两轮：API 一轮 + 页面一轮，同一步骤会产生多条事件，取最新一条处理）
  await page.goto('/ui-heal', { waitUntil: 'commit' })
  await expect(page.locator('.page-title')).toContainText('UI 自愈')
  const eventRow = page
    .locator('.el-table__row')
    .filter({ hasText: `点击提交按钮 ${tag}` })
    .first()
  await expect(eventRow).toBeVisible({ timeout: 30_000 })
  await expect(eventRow).toContainText('已自愈')
  await expect(eventRow).toContainText('#fixedBtn')
  await eventRow.getByRole('button', { name: '详情' }).click()
  const drawer = page.locator('.el-drawer', { hasText: '自愈事件详情' })
  await expect(drawer).toBeVisible()
  await expect(drawer).toContainText('定位器失效')
  await expect(drawer.locator('.detail-note')).toContainText('元素库尚未改动')
  await expect(drawer.getByText('#fixedBtn').first()).toBeVisible()
  await drawer.getByRole('button', { name: '确认写回元素库' }).click()
  const confirmBox = page.locator('.el-message-box')
  await expect(confirmBox).toBeVisible()
  await confirmBox.getByRole('button', { name: '确定' }).click()
  await expect(page.locator('.el-message', { hasText: '已写回元素库' })).toBeVisible({ timeout: 15_000 })

  const afterConfirm = data(await api('GET', `/automation/ui-elements?projectId=${projectId}`))
  expect(afterConfirm.list[0].selector, '确认写回后元素库换成新定位器').toBe('#fixedBtn')
  expect(afterConfirm.list[0].healCount, '写回后自愈计数 +1').toBe(1)
  const events = data(await api('GET', `/ui-heal?projectId=${projectId}&status=accepted`))
  expect(events.list.some((item: any) => item.stepName === `点击提交按钮 ${tag}`),
    '写回后事件应进入已写回状态').toBe(true)
  assertHealthy(health)
})

test('模式切到关闭后刷新仍生效，且关闭期间不再自愈', async ({ page }) => {
  const tag = stamp()
  const projectId = await newProject(`E2E 自愈开关 ${tag}`)
  const scenarioId = await brokenScenario(projectId, tag)

  const health = await openPage(page, '/ui-heal')
  await switchProject(page, `E2E 自愈开关 ${tag}`)
  await page.locator('.heal-mode .el-radio-button', { hasText: '关闭' }).click()
  await expect(page.locator('.el-message', { hasText: '自愈模式已保存' })).toBeVisible({ timeout: 15_000 })

  await page.goto('/ui-heal', { waitUntil: 'commit' })
  await expect(page.locator('.heal-mode .el-radio-button', { hasText: '关闭' }).locator('input'))
    .toBeChecked()
  const persisted = data(await api('GET', '/ui-heal/mode'))
  expect(persisted.mode, '模式应持久化为 off').toBe('off')

  const run = data(await api('POST', `/api-scenarios/${scenarioId}/run?projectId=${projectId}`, {}))
  const step = run.runs[0].steps[0]
  expect(step.passed, '关闭自愈后步骤维持原失败行为').toBe(false)
  expect(step.healed ?? null, '关闭自愈后不应带 healed 标记').toBeNull()

  await page.locator('.heal-mode .el-radio-button', { hasText: '自动验证后重试' }).click()
  await expect(page.locator('.el-message', { hasText: '自愈模式已保存' })).toBeVisible({ timeout: 15_000 })
  const restored = data(await api('GET', '/ui-heal/mode'))
  expect(restored.mode, '切回应恢复 auto').toBe('auto')
  assertHealthy(health)
})

test('建议档只留建议不重试，驳回后进入终态且不再改动元素库', async ({ page }) => {
  const tag = stamp()
  const projectId = await newProject(`E2E 自愈建议 ${tag}`)
  const element = data(await api('POST', '/automation/ui-elements', {
    projectId, name: '结算按钮', page: '结算页', selector: '#brokenBtn',
  }))
  expect(element?.id).toBeGreaterThan(0)

  const mode = await api('PUT', '/ui-heal/mode', { mode: 'suggest' })
  expect(mode.code).toBe(200000)
  try {
    const scenarioId = await brokenScenario(projectId, tag)
    const run = data(await api('POST', `/api-scenarios/${scenarioId}/run?projectId=${projectId}`, {}))
    const step = run.runs[0].steps[0]
    expect(step.passed, '建议档不自动重试，步骤应失败').toBe(false)
    expect(step.healed?.status).toBe('suggested')
    expect(String(step.message), '失败信息应说明已给出建议').toContain('自愈建议')

    const health = await openPage(page, '/ui-heal')
    await switchProject(page, `E2E 自愈建议 ${tag}`)
    const eventRow = page.locator('.el-table__row', { hasText: `点击提交按钮 ${tag}` })
    await expect(eventRow).toBeVisible({ timeout: 30_000 })
    await expect(eventRow).toContainText('待确认建议')
    await eventRow.getByRole('button', { name: '驳回' }).click()
    const promptBox = page.locator('.el-message-box')
    await expect(promptBox).toBeVisible()
    await promptBox.locator('input').fill('用例数据不稳定，先忽略')
    await promptBox.getByRole('button', { name: '驳回' }).click()
    await expect(page.locator('.el-message', { hasText: '已驳回' })).toBeVisible({ timeout: 15_000 })

    const listed = data(await api('GET', `/ui-heal?projectId=${projectId}&status=rejected`))
    const rejected = listed.list.find((item: any) => item.stepName === `点击提交按钮 ${tag}`)
    expect(rejected, '驳回后事件应进入已驳回终态').toBeTruthy()
    expect(rejected.reviewNote, '驳回理由应写入处理意见').toBe('用例数据不稳定，先忽略')
    const elementAfter = data(await api('GET', `/automation/ui-elements?projectId=${projectId}`))
    expect(elementAfter.list[0].selector, '驳回不改动元素库').toBe('#brokenBtn')

    const again = await api('POST', `/ui-heal/${rejected.id}/confirm`, { projectId })
    expect(again.code, '终态事件不可再写回').not.toBe(200000)
    assertHealthy(health)
  } finally {
    await api('PUT', '/ui-heal/mode', { mode: 'auto' })
  }
})

test('脚本定位失败给出元素库建议：指标可见且可批量驳回', async ({ page }) => {
  const tag = stamp()
  const projectName = `E2E 自愈脚本 ${tag}`
  const projectId = await newProject(projectName)
  await api('PUT', '/ui-heal/mode', { mode: 'auto' })
  await api('POST', '/automation/ui-elements', {
    projectId, page: '订单列表', name: '提交按钮', selector: '#brokenScriptBtn',
  })
  await api('POST', '/automation/ui-elements', {
    projectId, page: '订单列表', name: '提交订单按钮', selector: '#fixedScriptBtn',
  })
  const script = data(await api('POST', '/automation/scripts', {
    projectId,
    name: `E2E 自愈脚本 ${tag}`,
    category: 'web',
    content: 'raise RuntimeError(\'locator("#brokenScriptBtn").click: Timeout 30000ms exceeded. '
      + 'waiting for locator("#brokenScriptBtn")\')\n',
  }))
  expect(script?.id, '创建脚本失败').toBeGreaterThan(0)
  const run = data(await api('POST', `/automation/scripts/${script.id}/run`, { projectId }))
  expect(run.status, `脚本应执行失败，实际 ${run.status}`).toBe('failed')
  expect(run.healSuggestion?.status, `应给出待确认建议：${JSON.stringify(run.healSuggestion)}`)
    .toBe('suggested')
  expect(run.healSuggestion?.newLocator, '候选应取同页面名字最接近的元素').toBe('#fixedScriptBtn')

  const events = data(await api('GET', `/ui-heal?projectId=${projectId}&source=script`))
  expect(events.total, '脚本事件可按来源过滤').toBe(1)
  expect(events.list[0].sourceTypeLabel).toBe('自动化脚本')
  expect(events.list[0].stepName).toContain(`E2E 自愈脚本 ${tag}`)
  const elements = data(await api('GET', `/automation/ui-elements?projectId=${projectId}`))
  expect(elements.list.find((item: any) => item.selector === '#brokenScriptBtn')?.selector,
    '脚本建议不自动改元素库').toBe('#brokenScriptBtn')

  const health = await openPage(page, '/ui-heal')
  await switchProject(page, projectName)
  await expect(page.locator('.heal-metrics')).toBeVisible()
  await expect(page.locator('.heal-metrics')).toContainText('事件总数')
  await expect(page.locator('.trend-bars i')).toHaveCount(14)
  const row = page.locator('.el-table__row').filter({ hasText: `E2E 自愈脚本 ${tag}` })
  await expect(row).toContainText('自动化脚本')
  await expect(row).toContainText('待确认建议')
  await row.locator('.el-checkbox').click()
  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: '批量驳回' }).click()
  const promptBox = page.locator('.el-message-box')
  await expect(promptBox).toBeVisible()
  await promptBox.locator('input').fill('脚本已手工修复，驳回')
  await promptBox.getByRole('button', { name: '驳回' }).click()
  await expect(page.locator('.el-message', { hasText: '已驳回 1 条' })).toBeVisible({ timeout: 15_000 })
  const rejected = data(await api('GET', `/ui-heal?projectId=${projectId}&status=rejected`))
  expect(rejected.list[0]?.reviewNote, '批量驳回理由落库').toBe('脚本已手工修复，驳回')
  assertHealthy(health)
})

test('无自愈事件的项目给出可理解的空态，不伪装成加载失败', async ({ page }) => {
  const tag = stamp()
  const projectName = `E2E 自愈空态 ${tag}`
  await newProject(projectName)
  const health = await openPage(page, '/ui-heal')
  await switchProject(page, projectName)
  await expect(page.locator('.el-table__empty-text')).toContainText('暂无自愈事件')
  await expect(page.locator('.heal-mode .el-radio-button', { hasText: '自动验证后重试' })).toBeVisible()
  assertHealthy(health)
})

test('同一原定位器匹配多个元素：确认写回必须先选具体元素', async ({ page }) => {
  const tag = stamp()
  const projectName = `E2E 自愈多元素 ${tag}`
  const projectId = await newProject(projectName)
  await api('PUT', '/ui-heal/mode', { mode: 'auto' })
  const first = data(await api('POST', '/automation/ui-elements', {
    projectId, name: '提交按钮A', page: '订单列表', selector: '#brokenBtn',
  }))
  const second = data(await api('POST', '/automation/ui-elements', {
    projectId, name: '提交按钮B', page: '订单详情', selector: '#brokenBtn',
  }))
  expect(first?.id, '创建元素 A 失败').toBeGreaterThan(0)
  expect(second?.id, '创建元素 B 失败').toBeGreaterThan(0)

  const scenarioId = await brokenScenario(projectId, tag)
  const run = data(await api('POST', `/api-scenarios/${scenarioId}/run?projectId=${projectId}`, {}))
  expect(run.runs[0].steps[0].healed?.healed, '场景应自愈成功并生成待写回事件').toBe(true)

  const health = await openPage(page, '/ui-heal')
  await switchProject(page, projectName)
  const row = page.locator('.el-table__row').filter({ hasText: `点击提交按钮 ${tag}` }).first()
  await expect(row).toBeVisible({ timeout: 30_000 })
  await row.getByRole('button', { name: '确认写回' }).click()

  // 匹配到两条元素：不能再让后端直接报“未唯一匹配”，页面必须让用户选
  const dialog = page.locator('.el-dialog:visible').last()
  await expect(dialog).toContainText('选择要写回的元素')
  await dialog.locator('.el-select').click()
  await page
    .locator('.el-select-dropdown:visible .el-select-dropdown__item', { hasText: '提交按钮B' })
    .click()
  await dialog.getByRole('button', { name: '确认写回' }).click()
  await expect(page.locator('.el-message', { hasText: '已写回元素库' })).toBeVisible({ timeout: 15_000 })

  const after = data(await api('GET', `/automation/ui-elements?projectId=${projectId}`))
  const a = after.list.find((item: any) => Number(item.id) === Number(first.id))
  const b = after.list.find((item: any) => Number(item.id) === Number(second.id))
  expect(a.selector, '未选中的元素必须保持原定位器').toBe('#brokenBtn')
  expect(b.selector, '选中的元素才更新为新定位器').toBe('#fixedBtn')
  expect(b.healCount, '只有选中的元素自愈计数 +1').toBe(1)
  assertHealthy(health)
})

test('非法模式值被后端拒绝且不覆盖已有配置', async () => {
  const bad = await api('PUT', '/ui-heal/mode', { mode: 'yes-please' })
  expect(bad.code, '非法模式应返回参数错误').not.toBe(200000)
  const current = data(await api('GET', '/ui-heal/mode'))
  expect(current.mode, '非法值不应写进配置').toBe('auto')
})
