/**
 * 回归清单结构化改造（A 档）专项：列表页只看全局，清单页 /regressions/:id 承担全部操作。
 * 覆盖 4 条真实使用路径：
 *   1) 列表页进度列 + 点标题跳可分享路由 + 删除二次确认（取消不落库）；
 *   2) 清单页手工填写：添加回归点、行内改完即存、刷新后仍在、无证据不能标通过；
 *   3) AI 两段式：变更范围按版本带入（不调模型）→ 草稿 → 追加 / 替换由采纳决定；
 *   4) 自动条目在清单页只读结论，界面不给手填入口。
 * 全程隔离后端 + 本地 mock 模型，不烧云端额度，也不碰正式 8760。
 */
import { expect, test, type Locator, type Page } from '@playwright/test'
import { api, assertHealthy, attachHealth, data } from './helpers'

const btn = (scope: Page | Locator, name: string | RegExp) => scope.getByRole('button', { name }).first()
/** 行内操作按钮按精确名匹配：模糊匹配会命中标题里的同名子串，点到标题反而跳了页。 */
const actBtn = (scope: Page | Locator, name: string) => scope.getByRole('button', { name, exact: true }).first()
const dialog = (page: Page) => page.locator('.el-dialog:visible').last()

// 清单页是新拆出来的路由，冷编译 + 两段式模型调用都要留余量
test.describe.configure({ timeout: 150_000 })

function stamp(): string {
  return `${Date.now()}-${Math.floor(Math.random() * 1000)}`
}

async function newProject(name: string): Promise<number> {
  const created = data(await api('POST', '/projects', { code: `E2E-REG-${stamp()}`, name }))
  expect(created?.id, '创建隔离项目失败').toBeGreaterThan(0)
  return created.id
}

/** 回归类接口按项目口径鉴权，路径统一带 projectId。 */
async function regApi(projectId: number, method: string, path: string, body?: unknown): Promise<any> {
  return api(method, `${path}${path.includes('?') ? '&' : '?'}projectId=${projectId}`, body)
}

async function newVersion(projectId: number): Promise<number> {
  const created = data(await api('POST', '/project-versions', {
    projectId, versionCode: `V1.0-${stamp()}`, name: 'E2E 回归版本',
  }))
  expect(created?.id, '创建项目版本失败').toBeGreaterThan(0)
  return created.id
}

async function newRegression(
  projectId: number, body: Record<string, unknown>,
): Promise<number> {
  const created = data(await regApi(projectId, 'POST', '/regressions', { projectId, ...body }))
  expect(created?.id, '创建回归清单失败').toBeGreaterThan(0)
  return created.id
}

async function addItem(projectId: number, regressionId: number, body: Record<string, unknown>): Promise<number> {
  const created = data(await regApi(
    projectId, 'POST', `/regressions/${regressionId}/items`, body,
  ))
  expect(created?.id, `添加回归点失败：${JSON.stringify(created)}`).toBeGreaterThan(0)
  return created.id
}

async function switchProject(page: Page, name: string): Promise<void> {
  await page.locator('.project-switcher__select').click()
  await page.locator('.el-select-dropdown__item', { hasText: name }).click()
}

/** 清单页「回归点」页签里的某一行。 */
function itemRow(page: Page, title: string): Locator {
  return page.locator('.el-table__row', { hasText: title }).first()
}

/** 行内「结果」下拉：改完即存，不需要任何提交按钮。 */
async function setResult(page: Page, row: Locator, text: string): Promise<void> {
  const popper = page.locator('.el-select__popper:visible')
  const option = popper.locator('.el-select-dropdown__item', { hasText: text }).first()
  for (let attempt = 0; attempt < 3; attempt += 1) {
    await row.locator('.el-select').first().click()
    try {
      // 上一个下拉收起动画期间会同时存在两个可见浮层，等收敛到唯一一个再点
      await expect(popper).toHaveCount(1, { timeout: 3_000 })
      await option.click({ timeout: 3_000 })
      return
    } catch {
      // 列表刷新会把浮层连带关掉，重开一次即可
      await page.keyboard.press('Escape')
    }
  }
  throw new Error(`行内结果下拉没有选中「${text}」`)
}

function resultSelect(row: Locator): Locator {
  return row.locator('.el-select').first()
}

/** Element Plus 2.9+ 的禁用态挂在 wrapper 上，不在根节点。 */
function resultSelectWrapper(row: Locator): Locator {
  return row.locator('.el-select__wrapper').first()
}

function itemsTab(page: Page, count: number): Locator {
  return page.getByRole('tab', { name: `回归点（${count}）` })
}

/** 冷编译时 vite 首次请求整页会超过默认 20s，先让导航提交，再等业务元素。 */
async function openPage(page: Page, route: string): Promise<ReturnType<typeof attachHealth>> {
  const health = attachHealth(page)
  await page.goto(route, { waitUntil: 'commit', timeout: 60_000 })
  await expect(page.locator('.page')).toBeVisible({ timeout: 90_000 })
  return health
}

/** 清单页可直接刷新/分享，同样按冷编译口径进入。 */
async function gotoDetail(page: Page, regressionId: number): Promise<void> {
  await page.goto(`/regressions/${regressionId}`, { waitUntil: 'commit', timeout: 60_000 })
}

test('列表页只看全局：进度列、点标题进清单页、删除要二次确认', async ({ page }) => {
  const projectName = `E2E 回归列表 ${stamp()}`
  const projectId = await newProject(projectName)
  const keepId = await newRegression(projectId, { title: '留在清单里的回归', riskLevel: 'medium' })
  const dropId = await newRegression(projectId, { title: '待清理的回归' })
  const doneItem = await addItem(projectId, keepId, { title: '进度分母里的已回填项' })
  await regApi(projectId, 'PUT', `/regressions/${keepId}/items/${doneItem}`, { result: 'skipped' })
  await addItem(projectId, keepId, { title: '进度分母里的待执行项' })

  const health = await openPage(page, '/regressions')
  await switchProject(page, projectName)

  const keepRow = page.locator('.el-table__row', { hasText: '留在清单里的回归' })
  await expect(keepRow).toHaveCount(1)
  await expect(keepRow).toContainText('共 2 条')
  await expect(keepRow).toContainText('已回填 1')
  await expect(keepRow).toContainText('待执行 1')
  await expect(keepRow.locator('.el-progress')).toHaveCount(1)
  await expect(keepRow.locator('.el-tag', { hasText: '执行中' })).toBeVisible()
  // 明细操作已经全部搬到清单页，列表页不该再有抽屉；版本也只留一列
  await expect(page.locator('.el-drawer')).toHaveCount(0)
  await expect(page.locator('.el-table__header-wrapper th', { hasText: '版本名称' })).toHaveCount(0)

  // 非快乐路径：删除弹窗取消后数据必须还在
  const dropRow = page.locator('.el-table__row', { hasText: '待清理的回归' })
  await actBtn(dropRow, '删除').click()
  const box = page.locator('.el-message-box')
  await expect(box).toContainText('删除确认')
  await actBtn(box, '取消').click()
  await expect(dropRow).toHaveCount(1)
  await actBtn(dropRow, '删除').click()
  await actBtn(page.locator('.el-message-box'), '确定').click()
  await expect(dropRow).toHaveCount(0)
  expect(data(await regApi(projectId, 'GET', `/regressions/${dropId}`)), '删除是真删').toBeFalsy()

  // 点标题进入可分享、可刷新的清单页
  await btn(keepRow, '留在清单里的回归').click()
  await expect(page).toHaveURL(new RegExp(`/regressions/${keepId}$`), { timeout: 15_000 })
  await expect(page.getByRole('tab', { name: '基本信息' })).toBeVisible()
  await expect(itemsTab(page, 2)).toBeVisible()
  await expect(page.getByRole('tab', { name: '执行结论' })).toBeVisible()
  assertHealthy(health)
})

test('清单页手工填写：添加回归点、行内改完即存、刷新后仍在', async ({ page }) => {
  const projectName = `E2E 回归明细 ${stamp()}`
  const projectId = await newProject(projectName)
  const regressionId = await newRegression(projectId, {
    title: '手工回填验收清单',
    changeScope: '支付回调增加重试，退款状态改为异步回写',
  })
  await addItem(projectId, regressionId, { title: '退款状态查询', module: '支付/退款' })
  await addItem(projectId, regressionId, { title: '回调重复通知只入账一次', module: '支付/回调' })

  const health = await openPage(page, '/regressions')
  await switchProject(page, projectName)
  await gotoDetail(page, regressionId)
  await expect(itemsTab(page, 2)).toBeVisible({ timeout: 60_000 })

  // 新建后直接落在清单页，空状态也给下一步指引
  await btn(page, '手工添加回归点').click()
  const addItemDialog = dialog(page)
  await expect(addItemDialog).toContainText('手工添加回归点')
  await addItemDialog.locator('.el-form-item', { hasText: '标题' }).locator('input').first()
    .fill('登录态失效后跳回登录页')
  await addItemDialog.locator('.el-form-item', { hasText: '模块' }).locator('input').first().fill('登录')
  await btn(addItemDialog, '保存').click()
  await expect(itemsTab(page, 3)).toBeVisible()
  await expect(itemRow(page, '登录态失效后跳回登录页')).toHaveCount(1)
  // 状态由回归点算出来：三条都没结论 = 待执行
  await expect(page.locator('.reg-head__tags .el-tag', { hasText: '待执行' })).toBeVisible()

  // 无证据标通过：先被引导去补证据，而不是直接报错
  const refundRow = itemRow(page, '退款状态查询')
  await setResult(page, refundRow, '通过')
  const evidenceDialog = dialog(page)
  await expect(evidenceDialog).toContainText('填执行证据')
  await expect(evidenceDialog).toContainText('标记「通过」必须至少填一项证据')
  await evidenceDialog.locator('.el-form-item', { hasText: '日志摘要' }).locator('textarea')
    .fill('E2E 退款查询日志：refund_status=SUCCESS')
  await btn(evidenceDialog, '保存证据').click()
  await expect(resultSelect(refundRow)).toContainText('通过')
  await expect(refundRow.getByRole('button', { name: /^EV-\d+$/ })).toBeVisible()

  // 行内改完即存：失败结论 + 备注都不需要再点提交
  const callbackRow = itemRow(page, '回调重复通知只入账一次')
  await setResult(page, callbackRow, '失败')
  await expect(page.locator('.save-hint')).toContainText('已保存')
  const loginRow = itemRow(page, '登录态失效后跳回登录页')
  await loginRow.locator('input[placeholder="备注"]').fill('本期手工验证过一轮')
  await loginRow.locator('input[placeholder="备注"]').press('Enter')
  await expect(page.locator('.save-hint')).toContainText('已保存')
  await expect(loginRow.locator('input[placeholder="备注"]')).toHaveValue('本期手工验证过一轮')

  // 刷新（可分享路由必须能原样还原）
  await gotoDetail(page, regressionId)
  await expect(itemsTab(page, 3)).toBeVisible({ timeout: 60_000 })
  await expect(resultSelect(itemRow(page, '退款状态查询'))).toContainText('通过')
  await expect(itemRow(page, '退款状态查询').getByRole('button', { name: /^EV-\d+$/ })).toBeVisible()
  await expect(resultSelect(itemRow(page, '回调重复通知只入账一次'))).toContainText('失败')
  await expect(itemRow(page, '登录态失效后跳回登录页').locator('input[placeholder="备注"]'))
    .toHaveValue('本期手工验证过一轮')

  // 还剩一条没有结论 = 执行中，且「还差什么」点名了那条
  await expect(page.locator('.reg-head__tags .el-tag', { hasText: '执行中' })).toBeVisible()
  await page.getByRole('tab', { name: '执行结论' }).click()
  await expect(page.locator('.blocker-list')).toContainText('还有 1 条回归点没有结论：登录态失效后跳回登录页')
  await expect(page.getByRole('alert').filter({ hasText: '已经闭环' })).toHaveCount(0)

  // 补上最后一个结论 → 状态回推已完成；失败项不会挡住状态，但结论页要继续留提醒
  await page.getByRole('tab', { name: /回归点（3）/ }).click()
  await setResult(page, itemRow(page, '登录态失效后跳回登录页'), '跳过')
  await expect(page.locator('.reg-head__tags .el-tag', { hasText: '已完成' })).toBeVisible()
  await page.getByRole('tab', { name: '执行结论' }).click()
  await expect(page.locator('.blocker-list')).toContainText('有 1 条执行失败')
  await expect(page.locator('.blocker-list')).not.toContainText('没有结论')
  await expect(page.getByRole('alert').filter({ hasText: '已经闭环' })).toHaveCount(0)

  // 失败项改判后清单才算真正闭环：阻塞项清零，出现闭环提示
  await page.getByRole('tab', { name: /回归点（3）/ }).click()
  await setResult(page, itemRow(page, '回调重复通知只入账一次'), '跳过')
  await page.getByRole('tab', { name: '执行结论' }).click()
  await expect(page.locator('.blocker-list')).toHaveCount(0)
  await expect(page.getByRole('alert').filter({ hasText: '已经闭环' })).toBeVisible()

  // 删除回归点同样要二次确认，取消后行还在
  await page.getByRole('tab', { name: /回归点（3）/ }).click()
  await actBtn(itemRow(page, '退款状态查询'), '删除').click()
  await actBtn(page.locator('.el-message-box'), '取消').click()
  await expect(itemsTab(page, 3)).toBeVisible()
  await actBtn(itemRow(page, '退款状态查询'), '删除').click()
  await actBtn(page.locator('.el-message-box'), '确定').click()
  await expect(itemsTab(page, 2)).toBeVisible()
  const rest = data(await regApi(projectId, 'GET', `/regressions/${regressionId}/items`))
  expect(rest.list.map((item: any) => item.title).sort(), '删除只影响这一条')
    .toEqual(['回调重复通知只入账一次', '登录态失效后跳回登录页'])
  assertHealthy(health)
})

test('AI 两段式：变更范围按版本带入、草稿不动明细、采纳才分追加/替换', async ({ page }) => {
  const projectName = `E2E 回归 AI ${stamp()}`
  const projectId = await newProject(projectName)
  const versionId = await newVersion(projectId)
  data(await api('POST', '/requirements', {
    projectId, versionId, title: '支付回调增加重试与幂等', content: '回调失败后重试 3 次，重复回调不得重复入账',
  }))
  const regressionId = await newRegression(projectId, { title: 'AI 采纳验收清单', versionId })
  await addItem(projectId, regressionId, { title: '手工写的那条回归点' })

  const health = await openPage(page, '/regressions')
  await switchProject(page, projectName)
  await gotoDetail(page, regressionId)
  await expect(itemsTab(page, 1)).toBeVisible({ timeout: 60_000 })

  // 第一步：变更范围写不出来就按项目版本带入，全程本地拼草稿，不动明细
  await page.getByRole('tab', { name: '基本信息' }).click()
  const scopeBox = page.locator('.el-form-item', { hasText: '变更范围' }).locator('textarea')
  await expect(scopeBox).toHaveValue('')
  await btn(page, '按项目版本带入').click()
  await expect(scopeBox).not.toHaveValue('', { timeout: 15_000 })
  await expect(scopeBox).toHaveValue(/支付回调增加重试与幂等/)
  await expect(page.locator('.reg-form__reasons')).toContainText('草稿依据')
  await btn(page, '保存基本信息').click()
  await expect(page.locator('.reg-form__hint')).toContainText('已保存')
  const saved = data(await regApi(projectId, 'GET', `/regressions/${regressionId}`))
  expect(String(saved.changeScope)).toContain('支付回调增加重试与幂等')

  // 第二步：生成草稿只展示，不落库
  await page.getByRole('tab', { name: /回归点（1）/ }).click()
  await btn(page, 'AI 生成回归点').click()
  const draftDialog = dialog(page)
  await expect(draftDialog).toContainText('AI 先只出草稿，不会直接改这份清单')
  await expect(draftDialog).toContainText('支付回调增加重试与幂等')
  await btn(draftDialog, '生成草稿').click()
  const draftRows = draftDialog.locator('.el-table__row')
  await expect(draftRows).toHaveCount(2, { timeout: 60_000 })
  await expect(draftRows.filter({ hasText: '支付回调重复通知只入账一次' })).toHaveCount(1)
  await expect(draftDialog).toContainText('现有清单 1 条')
  await expect(itemsTab(page, 1), '草稿阶段不动明细').toBeVisible()

  // 追加：手工那条必须留着，AI 两条排在后面
  await btn(draftDialog, '采纳选中的 2 条').click()
  await expect(itemsTab(page, 3)).toBeVisible({ timeout: 60_000 })
  await expect(itemRow(page, '手工写的那条回归点')).toHaveCount(1)
  await expect(itemRow(page, '支付回调重复通知只入账一次')).toHaveCount(1)
  const appended = data(await regApi(projectId, 'GET', `/regressions/${regressionId}/items`))
  expect(appended.list.map((item: any) => item.seq), '追加保留原序号').toEqual([1, 2, 3])
  const afterAdopt = data(await regApi(projectId, 'GET', `/regressions/${regressionId}`))
  expect(afterAdopt.source, '采纳后清单来源标为 AI').toBe('ai')
  await expect(page.locator('.reg-head__tags .el-tag', { hasText: 'AI 生成' })).toBeVisible()

  // 替换：现有清单里有已填证据的条目时先给破坏性提示，确认后序号从头排
  const afterAppend = data(await regApi(projectId, 'GET', `/regressions/${regressionId}/items`))
  const manualItem = (afterAppend.list as any[]).find((item) => item.title === '手工写的那条回归点')
  await regApi(projectId, 'PUT', `/regressions/${regressionId}/items/${manualItem.id}`, {
    result: 'passed', logSummary: 'E2E 手工留痕：回调重放三次只入账一次',
  })
  await btn(page, 'AI 生成回归点').click()
  const replaceDialog = dialog(page)
  await btn(replaceDialog, '生成草稿').click()
  await expect(replaceDialog.locator('.el-table__row')).toHaveCount(2, { timeout: 60_000 })
  await replaceDialog.locator('.el-radio-button', { hasText: '替换整个清单' }).click()
  await expect(replaceDialog).toContainText('替换会软删现有 3 条回归点')
  await expect(replaceDialog).toContainText('连同 1 条已填证据的执行留痕')
  await btn(replaceDialog, '采纳选中的 2 条').click()
  await expect(itemsTab(page, 2)).toBeVisible({ timeout: 60_000 })
  await expect(itemRow(page, '手工写的那条回归点')).toHaveCount(0)
  const replaced = data(await regApi(projectId, 'GET', `/regressions/${regressionId}/items`))
  expect(replaced.list.map((item: any) => item.seq), '替换后序号从头开始').toEqual([1, 2])
  assertHealthy(health)
})

test('自动条目在清单页只读结论：不给手填结果与证据的入口', async ({ page }) => {
  const projectName = `E2E 回归自动项 ${stamp()}`
  const projectId = await newProject(projectName)
  const regressionId = await newRegression(projectId, {
    title: '自动项只读验收', changeScope: '接口 /pay/callback 增加重试',
  })
  const caseId = data(await api('POST', '/test-cases', {
    projectId, title: 'E2E 回调幂等接口用例', caseType: 'interface', priority: 'P1',
  }))?.id
  expect(caseId, '创建接口用例失败').toBeGreaterThan(0)
  await addItem(projectId, regressionId, {
    title: '回调接口幂等自动回归', execMode: 'auto', caseId,
  })
  await addItem(projectId, regressionId, { title: '人工看板的对账口径', execMode: 'manual' })

  const health = await openPage(page, '/regressions')
  await switchProject(page, projectName)
  await gotoDetail(page, regressionId)
  await expect(itemsTab(page, 2)).toBeVisible({ timeout: 60_000 })

  const autoRow = itemRow(page, '回调接口幂等自动回归')
  await expect(autoRow.locator('.el-tag', { hasText: '自动' })).toBeVisible()
  await expect(resultSelectWrapper(autoRow)).toHaveClass(/is-disabled/)
  await expect(autoRow).toContainText('真跑后生成')
  await expect(autoRow.getByRole('button', { name: '填证据' })).toHaveCount(0)

  const manualRow = itemRow(page, '人工看板的对账口径')
  await expect(manualRow.locator('.el-tag', { hasText: '手工' })).toBeVisible()
  await expect(resultSelectWrapper(manualRow)).not.toHaveClass(/is-disabled/)
  await expect(manualRow.getByRole('button', { name: '填证据' })).toBeVisible()

  // 真跑入口按自动条目条数计数，没有自动项时禁用
  await expect(btn(page, /真跑自动项（1）/)).toBeEnabled()
  assertHealthy(health)
})
