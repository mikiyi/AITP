/**
 * 设置页「恢复默认」：P0 六个整页/分组点位都要有入口，且
 * 二次确认点「取消」时配置零变化、点「恢复默认」后控件与接口都回到后端默认值。
 * 全程只打隔离后端，不触发任何真实外部服务。
 */
import { expect, test, type Locator, type Page } from '@playwright/test'
import { api, assertHealthy, attachHealth, data } from './helpers'

/** 打开设置页并等待主体渲染。 */
async function openPage(page: Page, route: string): Promise<void> {
  await page.goto(route, { waitUntil: 'commit', timeout: 60_000 })
  await expect(page.locator('.page')).toBeVisible({ timeout: 90_000 })
}

/** 某个分组/页面里的「恢复默认」按钮。 */
function resetButton(page: Page, blockText: string): Locator {
  const block = page.locator('.settings-block', { hasText: blockText })
  return block.getByRole('button', { name: '恢复默认' })
}

/** 确认框：文案固定，按钮名与触发按钮一致。 */
async function confirmRestore(page: Page, action: '取消' | '恢复默认'): Promise<void> {
  const box = page.locator('.el-message-box')
  await expect(box).toBeVisible({ timeout: 10_000 })
  await expect(box).toContainText('恢复为系统内置默认值')
  if (action === '取消') {
    await box.getByRole('button', { name: action }).click()
    return
  }
  // 确认后必须等后端删键请求真的返回，否则紧跟的 API 读取会拿到旧值（高负载下必现）
  const done = page.waitForResponse(
    (resp) => resp.url().includes('/settings/reset/') && resp.request().method() === 'POST',
    { timeout: 15_000 },
  )
  await box.getByRole('button', { name: action }).click()
  await done
}

async function configMap(): Promise<Record<string, string>> {
  const rows = data(await api('GET', '/settings/config')) ?? []
  return Object.fromEntries(rows.map((row: any) => [row.key, row.value ?? '']))
}

test('MCP 服务：取消不动配置，确认后回到全部关闭 + 120 次/分', async ({ page }) => {
  await api('PUT', '/settings/mcp', {
    enabled: true, allowWrite: true, allowExecute: true,
    allowProductionExecute: true, rateLimitPerMin: 6,
  })
  const health = attachHealth(page)
  await openPage(page, '/settings/mcp')

  const button = page.locator('.page-header').getByRole('button', { name: '恢复默认' })
  await button.click()
  await confirmRestore(page, '取消')
  let mcp = data(await api('GET', '/settings/mcp'))
  expect(mcp.enabled, '取消后开关保持原值').toBe(true)
  expect(mcp.rateLimitPerMin, '取消后限流保持原值').toBe(6)

  await button.click()
  await confirmRestore(page, '恢复默认')
  await expect(page.locator('.el-message--success').first()).toBeVisible({ timeout: 15_000 })
  mcp = data(await api('GET', '/settings/mcp'))
  expect(mcp.enabled).toBe(false)
  expect(mcp.allowWrite).toBe(false)
  expect(mcp.allowExecute).toBe(false)
  expect(mcp.allowProductionExecute).toBe(false)
  expect(mcp.rateLimitPerMin).toBe(120)
  await expect(page.locator('.el-form-item', { hasText: '调用限流' }).locator('input')).toHaveValue('120')
  assertHealthy(health)
})

test('性能测试管理：JMeter 配置与并发上限恢复默认', async ({ page }) => {
  await api('PUT', '/settings/config', { items: [
    { key: 'performance.jmeter.home', value: 'D:/e2e/jmeter', valueType: 'string' },
    { key: 'performance.jmeter.args', value: '-Je2e=1', valueType: 'string' },
    { key: 'task.queue.concurrency', value: '5', valueType: 'number' },
    { key: 'automation.auto_bug_mode', value: 'off', valueType: 'string' },
  ]})
  const health = attachHealth(page)
  await openPage(page, '/environments/performance')

  const button = resetButton(page, 'JMeter 启动配置')
  await button.click()
  await confirmRestore(page, '取消')
  expect((await configMap())['performance.jmeter.home'], '取消后配置保持原值').toBe('D:/e2e/jmeter')

  await button.click()
  await confirmRestore(page, '恢复默认')
  await expect(page.locator('.el-form-item', { hasText: 'JMeter 根目录' }).locator('input'))
    .toHaveValue('', { timeout: 15_000 })
  await expect(page.locator('.el-form-item', { hasText: '执行并发上限' }).locator('input'))
    .toHaveValue('2')
  const left = await configMap()
  expect(left['performance.jmeter.home'], '恢复默认要删键而不是写空串').toBeUndefined()
  expect(left['task.queue.concurrency']).toBeUndefined()
  expect(left['automation.auto_bug_mode'], '失败转缺陷回到「待审」默认档').toBe('review')
  assertHealthy(health)
})

test('数据留存：九类天数/动作与自动清理回到默认', async ({ page }) => {
  await api('PUT', '/retention/settings', {
    autoCleanup: false,
    items: [{ dataType: 'test_run', days: 30, action: 'delete' }],
  })
  const health = attachHealth(page)
  await openPage(page, '/governance/retention')

  const button = resetButton(page, '留存期配置')
  await button.click()
  await confirmRestore(page, '取消')
  const kept = data(await api('GET', '/retention/settings'))
  expect(kept.items.find((item: any) => item.dataType === 'test_run').days, '取消后天数不变').toBe(30)

  await button.click()
  await confirmRestore(page, '恢复默认')
  await expect(page.locator('.retention-table tr.el-table__row').first().locator('.el-input-number input'))
    .toHaveValue('0', { timeout: 15_000 })
  const after = data(await api('GET', '/retention/settings'))
  const testRun = after.items.find((item: any) => item.dataType === 'test_run')
  expect(testRun.days).toBe(0)
  expect(testRun.action).toBe('archive')
  expect(after.autoCleanup).toBe(true)
  await expect(page.locator('.retention-actions .el-switch')).toHaveClass(/is-checked/)
  assertHealthy(health)
})

test('自动备份计划：is_system 计划键也能回到每天 02:00 / 7 份', async ({ page }) => {
  await api('PUT', '/settings/backups/auto', {
    enabled: false, frequency: 'weekly', time: '03:30',
    weekday: 5, retention: 30, minFreeMb: 1024,
  })
  const health = attachHealth(page)
  await openPage(page, '/settings/backup')

  const button = resetButton(page, '自动备份')
  await button.click()
  await confirmRestore(page, '取消')
  let plan = data(await api('GET', '/settings/backups')).auto
  expect(plan.frequency, '取消后计划不变').toBe('weekly')

  await button.click()
  await confirmRestore(page, '恢复默认')
  await expect(page.locator('.auto-backup__form .el-form-item', { hasText: '保留份数' }).locator('input'))
    .toHaveValue('7', { timeout: 15_000 })
  plan = data(await api('GET', '/settings/backups')).auto
  expect(plan.enabled).toBe(true)
  expect(plan.frequency).toBe('daily')
  expect(plan.time).toBe('02:00')
  expect(plan.retention).toBe(7)
  expect(plan.minFreeMb).toBe(512)
  assertHealthy(health)
})

test('自动化管理：解释器组与 App 框架组各自独立恢复', async ({ page }) => {
  await api('PUT', '/settings/config', { items: [
    { key: 'automation.python.interpreter', value: '/opt/e2e-py3', valueType: 'string' },
    { key: 'automation.python.timeout', value: '42', valueType: 'number' },
    { key: 'automation.appium.command', value: '/opt/e2e-appium', valueType: 'string' },
  ]})
  const health = attachHealth(page)
  await openPage(page, '/environments/automation')

  const pythonButton = resetButton(page, 'Python 解释器')
  await pythonButton.click()
  await confirmRestore(page, '取消')
  expect((await configMap())['automation.python.interpreter'], '取消后解释器不变').toBe('/opt/e2e-py3')

  await pythonButton.click()
  await confirmRestore(page, '恢复默认')
  await expect(page.locator('.el-form-item', { hasText: '解释器路径' }).locator('input'))
    .toHaveValue('', { timeout: 15_000 })
  let left = await configMap()
  expect(left['automation.python.interpreter']).toBeUndefined()
  expect(left['automation.appium.command'], '解释器组恢复不影响 App 框架组').toBe('/opt/e2e-appium')

  const appButton = resetButton(page, 'App 自动化框架')
  await appButton.click()
  await confirmRestore(page, '恢复默认')
  await expect(page.locator('.el-form-item', { hasText: 'Appium 命令路径' }).locator('input'))
    .toHaveValue('', { timeout: 15_000 })
  left = await configMap()
  expect(left['automation.appium.command']).toBeUndefined()
  assertHealthy(health)
})

test('AI 成本与预算：软阈值与告警比例恢复默认', async ({ page }) => {
  await api('PUT', '/lab/cost/budget', {
    dailyMicros: 5_000_000, monthlyMicros: 50_000_000, warnRatio: 95,
  })
  const health = attachHealth(page)
  await openPage(page, '/settings/ai?tab=llm')

  const panel = page.locator('.ai-cost-panel')
  const button = panel.getByRole('button', { name: '恢复默认', exact: true })
  await expect(button).toBeVisible()
  await button.click()
  await confirmRestore(page, '取消')
  let budget = data(await api('GET', '/lab/cost/budget')).budget
  expect(budget.warnRatio, '取消后告警比例不变').toBe(95)

  await button.click()
  await confirmRestore(page, '恢复默认')
  await expect(panel.locator('.el-form-item', { hasText: '提前告警比例' }).locator('input'))
    .toHaveValue('80', { timeout: 15_000 })
  budget = data(await api('GET', '/lab/cost/budget')).budget
  expect(budget.warnRatio).toBe(80)
  expect(budget.dailyYuan).toBe(0)
  expect(budget.monthlyYuan).toBe(0)
  assertHealthy(health)
})

test('知识库设置：目录/文件模式/重建索引/助手模式整页恢复', async ({ page }) => {
  await api('PUT', '/knowledge/storage', {
    fileMode: 'db_only', autoReindex: true, assistantDefaultMode: 'kb',
  })
  const health = attachHealth(page)
  await openPage(page, '/knowledge/settings')

  const button = page.locator('.page-header').getByRole('button', { name: '恢复默认' })
  await button.click()
  await confirmRestore(page, '取消')
  let storage = data(await api('GET', '/knowledge/storage'))
  expect(storage.fileMode, '取消后文件模式不变').toBe('db_only')

  await button.click()
  await confirmRestore(page, '恢复默认')
  storage = data(await api('GET', '/knowledge/storage'))
  expect(storage.fileMode).toBe('mirror')
  expect(storage.autoReindex).toBe(false)
  expect(storage.assistantDefaultMode).toBe('hybrid')
  await expect(page.locator('.el-radio', { hasText: '双写文件' })).toHaveClass(/is-checked/)
  assertHealthy(health)
})

test('备份内容：缺陷截图包含开关单项恢复默认', async ({ page }) => {
  await api('PUT', '/settings/config', { items: [
    { key: 'backup.include_bug_screenshots', value: 'true', valueType: 'boolean' },
  ]})
  const health = attachHealth(page)
  await openPage(page, '/settings/backup')

  const button = resetButton(page, '备份内容')
  await expect(button).toBeVisible()
  await button.click()
  await confirmRestore(page, '取消')
  expect((await configMap())['backup.include_bug_screenshots'], '取消后开关配置不变').toBe('true')

  await button.click()
  await confirmRestore(page, '恢复默认')
  await expect(
    page.locator('.settings-block', { hasText: '备份内容' }).locator('.el-switch'),
  ).not.toHaveClass(/is-checked/, { timeout: 15_000 })
  expect((await configMap())['backup.include_bug_screenshots']).toBeUndefined()
  assertHealthy(health)
})

test('测试节点 AI 能力：角色×能力矩阵恢复为默认全开', async ({ page }) => {
  const roles = data(await api('GET', '/modules/role-capabilities')).roles as Array<{ role: string }>
  const cleared = Object.fromEntries(roles.map((item) => [item.role, []]))
  await api('PUT', '/modules/role-capabilities', { bindings: cleared })
  const health = attachHealth(page)
  await openPage(page, '/settings/ai?tab=node-capabilities')

  const button = page.locator('.node-cap-toolbar').getByRole('button', { name: '恢复默认' })
  await expect(button).toBeVisible()
  await button.click()
  await confirmRestore(page, '取消')
  let bindings = data(await api('GET', '/modules/role-capabilities')).bindings
  expect(Object.values(bindings).every((values: any) => values.length === 0), '取消后仍为全关').toBe(true)

  await button.click()
  await confirmRestore(page, '恢复默认')
  await expect
    .poll(async () => {
      const current = data(await api('GET', '/modules/role-capabilities')).bindings
      return Object.values(current).every((values: any) => values.length > 0)
    }, { timeout: 15_000, message: '恢复后回到默认全开' })
    .toBe(true)
  assertHealthy(health)
})

test('AI 嵌入模型与调用参数：两个分组各自恢复默认', async ({ page }) => {
  await api('PUT', '/settings/config', { items: [
    { key: 'ai.degrade.enabled', value: 'false', valueType: 'bool' },
    { key: 'ai.timeout.default', value: '120', valueType: 'int' },
    { key: 'ai.embedding.protocol', value: 'openai_compat', valueType: 'string' },
    { key: 'ai.embedding.baseUrl', value: 'http://10.0.0.9:11434', valueType: 'string' },
    { key: 'ai.embedding.model', value: 'nomic-embed-text', valueType: 'string' },
  ]})
  const health = attachHealth(page)
  await openPage(page, '/settings/ai?tab=llm')

  const embeddingPanel = page.locator('.panel', { hasText: '向量模型（语义检索）' })
  const embeddingButton = embeddingPanel.getByRole('button', { name: '恢复默认', exact: true })
  await expect(embeddingButton).toBeVisible()
  await embeddingButton.click()
  await confirmRestore(page, '取消')
  expect((await configMap())['ai.embedding.model'], '取消后嵌入模型不变').toBe('nomic-embed-text')

  await embeddingButton.click()
  await confirmRestore(page, '恢复默认')
  // 恢复默认删掉 ai.embedding.baseUrl 后，表单回填后端给的本机默认地址（不写库），
  // 保证「拉取模型列表」还能用；模型仍为空，语义检索保持关闭。
  const embeddingAddr = embeddingPanel.locator('.el-form-item', { hasText: '接口地址' }).locator('input')
  await expect(embeddingAddr).toHaveValue('http://127.0.0.1:11434', { timeout: 15_000 })
  await expect(
    embeddingPanel.locator('.el-form-item', { hasText: '模型' }).locator('input').first(),
  ).toHaveValue('')
  let left = await configMap()
  expect(left['ai.embedding.protocol']).toBeUndefined()
  expect(left['ai.embedding.model']).toBeUndefined()

  // 空表单不落库：地址清空后拉取模型列表给中文提示，不发请求
  await embeddingAddr.fill('')
  await embeddingPanel.getByRole('button', { name: '拉取模型列表' }).click()
  await expect(page.locator('.el-message', { hasText: '请先填写接口地址' }).last()).toBeVisible()
  // 模型为空时保存被拦，配置表不该出现空值，也不能假报「已保存」
  await embeddingPanel.getByRole('button', { name: '保存配置' }).click()
  await expect(page.locator('.el-message', { hasText: '请先填写接口地址与模型' }).last()).toBeVisible()
  left = await configMap()
  expect(left['ai.embedding.baseUrl']).toBeUndefined()
  expect(left['ai.embedding.model']).toBeUndefined()

  const paramPanel = page.locator('.ai-config-panel')
  const paramButton = paramPanel.getByRole('button', { name: '恢复默认', exact: true })
  await paramButton.click()
  await confirmRestore(page, '恢复默认')
  await expect(paramPanel.locator('.el-form-item', { hasText: '默认超时' }).locator('input'))
    .toHaveValue('60', { timeout: 15_000 })
  await expect(paramPanel.locator('.el-radio', { hasText: '开启' })).toHaveClass(/is-checked/)
  left = await configMap()
  expect(left['ai.timeout.default']).toBeUndefined()
  expect(left['ai.degrade.enabled']).toBeUndefined()
  assertHealthy(health)
})

test('模型档案单价：恢复默认后清零并回落 CNY', async ({ page }) => {
  const created = data(await api('POST', '/settings/ai/profiles', {
    name: `E2E价格复位-${Date.now()}`,
    provider: 'ollama',
    baseUrl: 'http://127.0.0.1:11434',
    isLocal: false,
    priceInputMicros: 100,
    priceOutputMicros: 200,
    priceCurrency: 'USD',
  }))
  const health = attachHealth(page)
  await openPage(page, '/settings/ai?tab=llm')

  const button = page.locator('.ai-cost-price-title').getByRole('button', { name: '恢复默认单价' })
  await button.click()
  const box = page.locator('.el-message-box')
  await expect(box).toBeVisible({ timeout: 10_000 })
  await box.getByRole('button', { name: '恢复默认' }).click()
  await expect(page.locator('.el-message--success').first()).toBeVisible({ timeout: 15_000 })

  const profiles = data(await api('GET', '/settings/ai/profiles'))
  const row = profiles.find((item: any) => Number(item.id) === Number(created.id))
  expect(row.priceInputMicros).toBe(0)
  expect(row.priceOutputMicros).toBe(0)
  expect(row.priceCurrency).toBe('CNY')
  await api('DELETE', `/settings/ai/profiles/${created.id}`)
  assertHealthy(health)
})

test('探索性测试设置：日志来源组恢复为空草稿', async ({ page }) => {
  await api('PUT', '/exploratory/settings', {
    logSources: [{ name: 'E2E 日志', path: '/tmp/e2e.log', source: 'file' }],
  })
  const health = attachHealth(page)
  await openPage(page, '/environments/exploratory')

  const group = page.locator('.settings-block__head', { hasText: '日志来源' })
  await expect(page.locator('.settings-block table tr.el-table__row').first()).toBeVisible()
  await group.getByRole('button', { name: '恢复默认' }).click()
  await expect(page.getByText('未配置日志来源')).toBeVisible({ timeout: 10_000 })

  const saved = data(await api('GET', '/exploratory/settings'))
  expect(saved.logSources?.length, '草稿恢复不落库，已保存来源仍在').toBe(1)
  assertHealthy(health)
})

test('场景自动化：App 执行配置弹窗恢复草稿，取消不落库', async ({ page }) => {
  await api('PUT', '/settings/app-driver', {
    adbCommand: '/opt/adb-e2e', deviceSerial: 'E2E-SERIAL', commandTimeout: 30,
  })
  const health = attachHealth(page)
  await openPage(page, '/automation/scenario')

  await page.getByRole('tab', { name: 'App 场景' }).click()
  await page.getByRole('button', { name: 'App 执行配置' }).click()
  const dialog = page.locator('.el-dialog', { hasText: 'App 执行配置' })
  await expect(dialog).toBeVisible()
  await dialog.locator('.el-form-item', { hasText: 'adb 命令' }).locator('input').fill('/tmp/adhoc')
  await dialog.getByRole('button', { name: '恢复默认' }).click()
  await expect(dialog.locator('.el-form-item', { hasText: 'adb 命令' }).locator('input'))
    .toHaveValue('adb')
  await expect(dialog.locator('.el-form-item', { hasText: '默认设备' }).locator('input'))
    .toHaveValue('')
  await dialog.getByRole('button', { name: '取消' }).click()

  const saved = data(await api('GET', '/settings/app-driver'))
  expect(saved.adbCommand, '取消后已保存配置不变').toBe('/opt/adb-e2e')
  expect(saved.commandTimeout).toBe(30)
  assertHealthy(health)
})

test('测试环境配置：新建环境弹窗恢复默认只回填草稿', async ({ page }) => {
  const health = attachHealth(page)
  await openPage(page, '/environments')

  await page.getByRole('button', { name: '新建环境' }).click()
  const dialog = page.locator('.el-dialog', { hasText: '新建环境' })
  await expect(dialog).toBeVisible()
  const nameInput = dialog.locator('.el-form-item', { hasText: '环境名称' }).locator('input')
  await nameInput.fill('E2E 草稿环境')
  await dialog.getByRole('button', { name: '恢复默认' }).click()
  await expect(nameInput).toHaveValue('')
  await dialog.getByRole('button', { name: '取消' }).click()
  assertHealthy(health)
})

test('测试环境配置：登录态档案角色单项恢复默认', async ({ page }) => {
  const health = attachHealth(page)
  await openPage(page, '/environments')

  const authForm = page.locator('.auth-form')
  const roleInput = authForm.getByPlaceholder('角色，如 admin / user')
  await roleInput.fill('user')
  await authForm.getByRole('button', { name: '恢复默认' }).click()
  await expect(roleInput).toHaveValue('admin')
  assertHealthy(health)
})

test('外部平台导入：连接配置与导入参数各自恢复默认草稿', async ({ page }) => {
  const health = attachHealth(page)
  await openPage(page, '/governance/external-imports')

  const urlInput = page.locator('.el-form-item', { hasText: '禅道地址' }).locator('input')
  await urlInput.fill('https://e2e.example.com')
  await page.locator('.el-form-item').getByRole('button', { name: '恢复默认', exact: true }).click()
  await expect(urlInput).toHaveValue('')

  const firstKind = page.locator('.el-checkbox.is-checked').first()
  await expect(firstKind).toBeVisible()
  const label = (await firstKind.innerText()).trim()
  await firstKind.click()
  await page.locator('.ext-head', { hasText: '导入' }).getByRole('button', { name: '恢复默认' }).click()
  await expect(page.locator('.el-checkbox', { hasText: label }).first()).toHaveClass(/is-checked/)
  assertHealthy(health)
})

test('AI 评测配置：采样参数弹窗恢复默认草稿', async ({ page }) => {
  const health = attachHealth(page)
  await openPage(page, '/settings/ai?tab=eval-config')

  await page.getByRole('button', { name: '新建配置' }).click()
  const dialog = page.locator('.el-dialog', { hasText: '采样参数' })
  await expect(dialog).toBeVisible()
  const maxTokens = dialog.locator('.el-form-item', { hasText: 'maxTokens' }).locator('input')
  await maxTokens.fill('2048')
  await maxTokens.blur()
  await dialog.getByRole('button', { name: '恢复默认' }).click()
  await expect(maxTokens).toHaveValue('4096', { timeout: 10_000 })
  await dialog.getByRole('button', { name: '取消' }).click()
  assertHealthy(health)
})

test('AI 档案弹窗：恢复默认回填档案草稿且取消不留存', async ({ page }) => {
  const health = attachHealth(page)
  await openPage(page, '/settings/ai?tab=llm')

  await page.getByRole('button', { name: '新增AI档案' }).click()
  const dialog = page.locator('.el-dialog:visible')
  const nameInput = dialog.locator('.el-form-item', { hasText: '名称' }).locator('input').first()
  await nameInput.fill('E2E 草稿档案')
  await dialog.getByRole('button', { name: '恢复默认' }).click()
  await expect(nameInput).toHaveValue('')
  await dialog.getByRole('button', { name: '取消' }).click()
  const profiles = data(await api('GET', '/settings/ai/profiles'))
  expect(profiles.some((item: any) => item.name === 'E2E 草稿档案'), '取消后不产生档案').toBe(false)
  assertHealthy(health)
})

test('文档模板弹窗：恢复默认回填模板草稿', async ({ page }) => {
  const health = attachHealth(page)
  await openPage(page, '/settings/templates')

  await page.getByRole('button', { name: '新增模板' }).click()
  const dialog = page.locator('.el-dialog:visible')
  const nameInput = dialog.locator('.el-form-item', { hasText: '模板名称' }).locator('input')
  await nameInput.fill('E2E 模板草稿')
  await dialog.locator('.el-form-item', { hasText: '说明' }).locator('input').fill('草稿说明')
  const defaultSwitch = dialog.locator('.el-form-item', { hasText: '设为默认' }).locator('.el-switch')
  await defaultSwitch.click()
  await expect(defaultSwitch).toHaveClass(/is-checked/)

  await dialog.getByRole('button', { name: '恢复默认' }).click()
  await expect(nameInput).toHaveValue('')
  await expect(dialog.locator('.el-form-item', { hasText: '说明' }).locator('input')).toHaveValue('')
  await expect(defaultSwitch).not.toHaveClass(/is-checked/)
  await dialog.getByRole('button', { name: '取消' }).click()
  assertHealthy(health)
})

test('断言库弹窗：恢复默认回填断言草稿', async ({ page }) => {
  const health = attachHealth(page)
  await openPage(page, '/assets/assertions')

  await page.getByRole('button', { name: '新增断言' }).click()
  const dialog = page.locator('.el-dialog:visible')
  const nameInput = dialog.locator('.el-form-item', { hasText: '名称' }).locator('input')
  await nameInput.fill('E2E 断言草稿')
  await dialog.locator('.el-form-item', { hasText: '断言规则' }).locator('textarea').fill('json:$.code = 0')
  await dialog.getByRole('button', { name: '恢复默认' }).click()
  await expect(nameInput).toHaveValue('')
  await expect(dialog.locator('.el-form-item', { hasText: '断言规则' }).locator('textarea')).toHaveValue('')
  await dialog.getByRole('button', { name: '取消' }).click()
  assertHealthy(health)
})

test('外部平台导入：映射弹窗「设为默认」恢复默认', async ({ page }) => {
  const health = attachHealth(page)
  await openPage(page, '/governance/external-imports')

  await page.getByRole('button', { name: '新建模板' }).click()
  const dialog = page.locator('.el-dialog:visible')
  const defaultSwitch = dialog.locator('.el-form-item', { hasText: '设为默认' }).locator('.el-switch')
  await defaultSwitch.click()
  await expect(defaultSwitch).toHaveClass(/is-checked/)
  await dialog.getByRole('button', { name: '恢复默认', exact: true }).click()
  await expect(defaultSwitch).not.toHaveClass(/is-checked/)
  await dialog.getByRole('button', { name: '取消' }).click()
  assertHealthy(health)
})

test('发布准入：六项阈值恢复默认读后端接口', async ({ page }) => {
  const health = attachHealth(page)
  await openPage(page, '/traceability')
  await page.getByRole('tab', { name: '发布准入' }).click()

  const passInput = page.locator('.threshold-item', { hasText: '整体通过率' }).locator('input')
  await passInput.fill('55')
  await passInput.blur()
  await page.getByRole('button', { name: '恢复默认', exact: true }).click()
  await expect(passInput).toHaveValue('80', { timeout: 10_000 })
  assertHealthy(health)
})

test('外发脱敏：总开关恢复默认回落到开启', async ({ page }) => {
  await api('PUT', '/settings/config', { items: [
    { key: 'ai.mask.enabled', value: 'false', valueType: 'bool' },
  ]})
  const health = attachHealth(page)
  await openPage(page, '/settings/ai?tab=mask')

  const formItem = page.locator('.el-form-item', { hasText: '外发脱敏' })
  const button = formItem.getByRole('button', { name: '恢复默认', exact: true })
  await expect(button).toBeVisible()
  await button.click()
  await confirmRestore(page, '取消')
  expect((await configMap())['ai.mask.enabled'], '取消后总开关不变').toBe('false')

  await button.click()
  await confirmRestore(page, '恢复默认')
  await expect(formItem.locator('.el-radio', { hasText: '开启' })).toHaveClass(/is-checked/, {
    timeout: 15_000,
  })
  expect((await configMap())['ai.mask.enabled']).toBeUndefined()
  assertHealthy(health)
})
