/**
 * 需求→用例流水线「全屏审阅工作台」专项（迁移 099）。
 * 覆盖：
 *   1) 快乐路径：逐条认可 → 手补澄清并同步需求 → 新增验收标准 → 草稿行内修改/手补 →
 *      通过并采纳（校验正式用例数与来源）→ 带修订重跑（第 2 轮 + 差异）→ 需求页回看增补；
 *   2) 非快乐路径：豁免不填理由被拦、驳回后不可采纳。
 * 全程隔离后端 + 本地 mock 模型（18790/18791），不烧云端额度，不碰正式 8760。
 */
import { expect, test, type Locator, type Page } from '@playwright/test'
import { api, assertHealthy, attachHealth, data, type Health } from './helpers'

const MOCK_CASE_COUNT = 8

function stamp(): string {
  return `${Date.now()}-${Math.floor(Math.random() * 1000)}`
}

async function newProject(name: string): Promise<number> {
  const project = data(await api('POST', '/projects', { code: `E2E-REVIEW-${stamp()}`, name }))
  expect(project?.id, '创建隔离项目失败').toBeGreaterThan(0)
  return project.id
}

async function newRequirement(projectId: number, title: string): Promise<number> {
  const req = data(await api('POST', '/requirements', {
    projectId,
    title,
    content: '用户输入手机号获取短信验证码，校验通过后登录并返回 token。',
    priority: 'P0',
    tags: '登录,验证码',
    status: 'approved',
  }))
  expect(req?.id, '创建需求失败').toBeGreaterThan(0)
  return req.id
}

async function switchProject(page: Page, name: string, projectId?: number): Promise<void> {
  // 切换项目会清空需求下拉再异步重拉，等它落地再选需求，避免被随后的清空覆盖
  const reloaded = projectId
    ? page.waitForResponse(
        (res) => res.request().method() === 'GET'
          && res.url().includes('/api/v1/requirements')
          && new URL(res.url()).searchParams.get('projectId') === String(projectId),
        { timeout: 30_000 },
      ).catch(() => undefined)
    : null
  await page.locator('.project-switcher__select').click()
  await page.locator('.el-select-dropdown:visible .el-select-dropdown__item', { hasText: name })
    .last()
    .click()
  if (reloaded) await reloaded
}

async function openPage(page: Page, route: string): Promise<Health> {
  const health = attachHealth(page)
  await page.goto(route, { waitUntil: 'commit', timeout: 60_000 })
  await expect(page.locator('.page')).toBeVisible({ timeout: 90_000 })
  return health
}

/** 在配置面板选择需求并发起，等待该运行进入待审核。 */
async function startRunFromUi(page: Page, requirementTitle: string): Promise<void> {
  const requirementItem = page
    .locator('.el-form-item')
    .filter({ has: page.getByText('需求', { exact: true }) })
  await requirementItem.locator('.el-select').click()
  await page
    .locator('.el-select-dropdown:visible .el-select-dropdown__item', { hasText: requirementTitle })
    .click()
  await expect(page.getByRole('button', { name: '开始生成' })).toBeEnabled()
  await page.getByRole('button', { name: '开始生成' }).click()
  await expect(page.locator('.req-run').first()).toContainText('待审核', { timeout: 120_000 })
}

/** 先建好隔离数据再开页面（项目列表是页面加载时拉取的），跑到待审核并打开全屏审阅。 */
async function prepareWorkbench(page: Page): Promise<{
  health: Health
  projectId: number
  projectName: string
  requirementId: number
  requirementTitle: string
  dialog: Locator
}> {
  const projectName = `E2E 审阅专项 ${stamp()}`
  const projectId = await newProject(projectName)
  const requirementTitle = `审阅专项需求 ${stamp()}`
  const requirementId = await newRequirement(projectId, requirementTitle)
  const health = await openPage(page, '/lab/pipeline')
  await switchProject(page, projectName, projectId)
  await startRunFromUi(page, requirementTitle)
  await page.locator('.req-run').first().click()
  await page.getByRole('button', { name: '全屏审阅' }).click()
  const dialog = page.locator('.el-dialog.rw')
  await expect(dialog).toBeVisible()
  return { health, projectId, projectName, requirementId, requirementTitle, dialog }
}

/** 点「保存并同步到需求」并等请求与回填都落地，避免随后的编辑被 applyRun 覆盖。 */
async function syncToRequirement(page: Page, dialog: Locator): Promise<void> {
  const response = page.waitForResponse(
    (res) => res.request().method() === 'POST' && res.url().includes('/clarifications/sync'),
    { timeout: 30_000 },
  )
  await dialog.getByRole('button', { name: '保存并同步到需求' }).click()
  expect((await response).ok()).toBe(true)
  await expect(dialog.getByRole('button', { name: '保存并同步到需求' })).toBeEnabled()
}

test.describe.configure({ timeout: 240_000 })

test('逐条判定→澄清/验收标准回写→改草稿→通过并采纳→带修订重跑→需求页回看', async ({ page }) => {
  const { health, projectId, projectName, requirementId, requirementTitle, dialog } =
    await prepareWorkbench(page)
  const runsBefore = data(await api(
    'GET', `/lab/pipeline/runs?projectId=${projectId}&requirementId=${requirementId}`))
  const runId = Number(runsBefore.list?.[0]?.id ?? 0)
  expect(runId, '应能查到本次运行').toBeGreaterThan(0)
  await expect(dialog).toContainText('全屏审阅')

  // 0) 可读性：表格整行成条、行内 Markdown 已渲染，不再直接显示 ** 符号
  await expect(dialog.locator('.rw-item').first()).toBeVisible({ timeout: 30_000 })
  await expect(
    dialog.locator('.rw-item__text').filter({ hasText: '完整性' }).first(),
    '问题清单应整行成条',
  ).toContainText('验证码有效期')
  const itemTexts = await dialog.locator('.rw-item__text').allInnerTexts()
  expect(itemTexts.some((text) => text.includes('**')), '评审意见不应残留 Markdown 符号').toBe(false)
  await expect(dialog.locator('.rw-item').first().locator('strong').first()).toBeVisible()

  // 1) 评审意见逐条判定：全局保存按钮固定在页脚
  await dialog.locator('.rw-tabs .el-tabs__item', { hasText: '评审意见' }).click()
  await expect(dialog.getByRole('button', { name: '保存逐条判定' })).toBeVisible()
  await dialog.locator('.rw-item').first().locator('.el-radio-button', { hasText: '认可' }).click()
  await dialog.getByRole('button', { name: '保存逐条判定' }).click()
  await expect(dialog.locator('.rw-chip--ok')).toContainText('认可 1')
  // 保存后不再有未保存标记，统计与后端一致
  await expect(dialog.getByText('未保存', { exact: true })).toHaveCount(0)

  // 2) 手补一条澄清问题并同步回需求正文；页脚按钮随子 tab 切换
  await dialog.locator('.rw-tabs .el-tabs__item', { hasText: '待确认问题' }).click()
  await expect(dialog.getByRole('button', { name: '保存待确认问题' })).toBeVisible()
  await expect(dialog.getByRole('button', { name: '保存逐条判定' })).toHaveCount(0)
  await dialog.getByRole('button', { name: '手补一条' }).click()
  // mock 评审自带两条 AI 澄清，人工补的那条是当前 tab 最后一行
  const manualQuestion = dialog.locator('.rw-row:visible').last()
  await manualQuestion.getByPlaceholder('待确认问题').fill('验证码有效期多长？')
  await manualQuestion.getByPlaceholder('人工补充的澄清答复').fill('5 分钟')
  await manualQuestion.locator('.rw-row__side .el-select').click()
  await page.locator('.el-select-dropdown:visible .el-select-dropdown__item', { hasText: '已澄清' }).click()
  await syncToRequirement(page, dialog)
  await expect(dialog).toContainText('已同步')

  const reqAfter = data(await api('GET', `/requirements/${requirementId}?projectId=${projectId}`))
  expect(reqAfter.content, '澄清应回写到需求正文并带运行号').toContain('流水线澄清与验收标准')
  expect(reqAfter.content).toContain('5 分钟')

  // 3) 人工新增一条验收标准；页脚按钮切成验收标准对应的保存
  await dialog.locator('.rw-tabs .el-tabs__item', { hasText: '验收标准' }).click()
  await expect(dialog.getByRole('button', { name: '保存验收标准' })).toBeVisible()
  await expect(dialog.getByRole('button', { name: '保存待确认问题' })).toHaveCount(0)
  await dialog.getByRole('button', { name: '新增一条' }).click()
  await dialog.locator('.rw-row:visible').last().getByPlaceholder('验收标准')
    .fill('连续输错 6 次锁定 20 分钟')
  // 必须等同步请求与回填都落地：未完成时切 tab 改标题会被 applyRun 覆盖
  await syncToRequirement(page, dialog)
  await expect(dialog).toContainText('人工补充')

  // 4) 草稿行内编辑 + 人工补一条，来源标签由服务端判定；页脚切到保存草稿
  await dialog.locator('.rw-tabs .el-tabs__item', { hasText: '用例草稿' }).click()
  await expect(dialog.getByRole('button', { name: '保存草稿' })).toBeVisible()
  await expect(dialog.getByRole('button', { name: '保存验收标准' })).toHaveCount(0)
  const rows = dialog.locator('.rw-table .el-table__body .el-table__row')
  await expect(rows).toHaveCount(MOCK_CASE_COUNT)
  // 标题在第 3 列（#、来源、标题），按单元格定位比 input.first() 稳，避免打到下拉框的输入框
  const firstTitle = rows.first().locator('td').nth(2).locator('input')
  await firstTitle.fill('验证码登录-人工修订标题')
  await expect(firstTitle).toHaveValue('验证码登录-人工修订标题')
  await dialog.getByRole('button', { name: '手补一条用例' }).click()
  await expect(rows).toHaveCount(MOCK_CASE_COUNT + 1)
  const lastTitle = rows.last().locator('td').nth(2).locator('input')
  await lastTitle.fill('验证码登录-人工补充用例')
  await expect(lastTitle).toHaveValue('验证码登录-人工补充用例')
  await expect(firstTitle).toHaveValue('验证码登录-人工修订标题')
  await dialog.getByRole('button', { name: '保存草稿' }).click()
  await expect(dialog).toContainText('改过 1')
  await expect(dialog).toContainText('人工 1')

  // 5) 通过并采纳：勾选 9 条用例后物化
  await dialog.getByRole('button', { name: '通过并采纳' }).click()
  const adopt = page.locator('.el-dialog:visible').filter({ hasText: '确认采纳' })
  await expect(adopt).toContainText('勾选 9/9 条')
  await adopt.getByRole('button', { name: '确认采纳' }).click()
  await expect(page.locator('.req-detail__head')).toContainText('已采纳', { timeout: 30_000 })
  const adoptedCases = data(await api('GET', `/test-cases?projectId=${projectId}&pageSize=100`))
  expect(adoptedCases.list, '采纳后应有 9 条正式用例（8 AI + 1 人工）').toHaveLength(MOCK_CASE_COUNT + 1)
  expect(adoptedCases.list.some((c: any) => c.source === 'manual'), '人工补充的用例来源应为 manual').toBe(true)

  // 6) 带修订重跑：新运行挂上一轮，同一弹窗切到第 2 轮并可看差异
  await dialog.getByRole('button', { name: '带修订重跑' }).click()
  const rerunBox = page.locator('.el-message-box:visible')
  await rerunBox.getByRole('button', { name: '开始重跑' }).click()
  await expect(page.locator('.req-detail__head')).toContainText('第 2 轮', { timeout: 120_000 })
  // 新轮次沿用上一轮的条目与判定：汇总要能区分出来源，而不是把上轮判定当成本轮结论
  const rerunList = data(await api('GET', `/lab/pipeline/runs?projectId=${projectId}&requirementId=${requirementId}`))
  const latest = [...(rerunList.list ?? [])].sort((left: any, right: any) => right.id - left.id)[0]
  const latestDetail = data(await api(
    'GET', `/lab/pipeline/runs/${latest.id}?projectId=${projectId}`,
  ))
  expect(latestDetail.parentRunId, '新运行应挂在上一轮下面').toBeTruthy()
  expect(latestDetail.decisionSummary.total).toBe(latestDetail.decisionSummary.fromParent)
  expect(latestDetail.decisionSummary.carriedFromParent).toBe(1)
  await dialog.locator('.rw-tabs .el-tabs__item', { hasText: '轮次差异' }).click()
  await expect(dialog).toContainText('用例（')
  await dialog.locator('.rw-footer__right').getByRole('button', { name: '关闭' }).click()

  // 7) 需求页可看到「来自流水线的澄清与验收标准」并回跳
  await page.goto('/requirements', { waitUntil: 'commit' })
  await expect(page.locator('.page')).toBeVisible({ timeout: 60_000 })
  await switchProject(page, projectName, projectId)
  const row = page.locator('.el-table__row', { hasText: requirementTitle })
  await row.getByRole('button', { name: '流水线增补' }).click()
  const pipelineDialog = page.locator('.el-dialog:visible').filter({ hasText: '来自流水线的澄清与验收标准' })
  await expect(pipelineDialog).toContainText('澄清 1 条 · 验收标准 3 条')
  await pipelineDialog.getByRole('button', { name: '查看运行' }).click()
  await expect(page).toHaveURL(/\/lab\/pipeline/)
  // 深链必须落在「需求→用例」模式并选中该运行，而不是停在缓存的自由编排页
  await expect(page.locator('.req-run.is-active')).toHaveCount(1)
  await expect(page.locator('.req-detail__head')).toBeVisible()
  await expect(page).toHaveURL(new RegExp(`requirementId=${requirementId}`))
  assertHealthy(health)
})

test('keep-alive 缓存的自由编排页能被需求页深链切回需求模式并选中运行', async ({ page }) => {
  const projectName = `E2E 深链专项 ${stamp()}`
  const projectId = await newProject(projectName)
  const requirementTitle = `深链需求 ${stamp()}`
  const requirementId = await newRequirement(projectId, requirementTitle)
  const health = await openPage(page, '/lab/pipeline?mode=requirement')
  await switchProject(page, projectName, projectId)
  await startRunFromUi(page, requirementTitle)
  const runs = data(await api(
    'GET', `/lab/pipeline/runs?projectId=${projectId}&requirementId=${requirementId}`))
  const runId = Number(runs.list?.[0]?.id ?? 0)
  expect(runId).toBeGreaterThan(0)

  // 保留旧深链 mode=requirement，再手动切自由编排；URL 必须同步为 free。
  await page.getByRole('tab', { name: '自由编排' }).click()
  await expect(page).toHaveURL(/mode=free/)
  const groups = page.locator('.aitp-menu > li.el-sub-menu')
  for (let index = 0; index < await groups.count(); index += 1) {
    const group = groups.nth(index)
    const panel = group.locator('> ul.el-menu')
    if (await panel.isVisible().catch(() => false)) continue
    await group.locator('> .el-sub-menu__title').click()
    await panel.waitFor({ state: 'visible', timeout: 3_000 }).catch(() => undefined)
  }
  await page.locator('.aitp-menu .el-menu-item', { hasText: /^\s*需求\s*$/ }).first().click()
  await expect(page).toHaveURL(/\/requirements$/)
  await switchProject(page, projectName, projectId)

  // 从需求页返回缓存的流水线：旧 query 不得再把用户手动选择的 free 拉回 requirement。
  await page.goBack()
  await expect(page).toHaveURL(/\/lab\/pipeline.*mode=free/)
  await expect(page.getByRole('tab', { name: '自由编排' })).toHaveAttribute('aria-selected', 'true')
  await page.goForward()
  await expect(page).toHaveURL(/\/requirements$/)

  // 先通过接口回写一条澄清，让需求页「流水线增补」里有可点的运行
  const detail = data(await api('GET', `/lab/pipeline/runs/${runId}?projectId=${projectId}`))
  const questions = (detail.openQuestions ?? []).map((item: any, index: number) =>
    index === 0 ? { ...item, status: 'clarified', answer: '5 分钟' } : item)
  const criteria = (detail.acceptanceCriteria ?? []).map((item: any, index: number) =>
    index === 0 ? { ...item, checked: true } : item)
  data(await api('PUT', `/lab/pipeline/runs/${runId}/clarifications`, {
    projectId, questions, criteria,
  }))
  data(await api('POST', `/lab/pipeline/runs/${runId}/clarifications/sync`, { projectId }))

  // 真实 SPA 路径：需求行「流水线增补」→「查看运行」
  const row = page.locator('.el-table__row', { hasText: requirementTitle })
  const filteredResponse = page.waitForResponse(
    (res) => res.request().method() === 'GET'
      && res.url().includes('/lab/pipeline/runs?')
      && new URL(res.url()).searchParams.get('clarificationSynced') === 'true',
    { timeout: 30_000 },
  )
  await row.getByRole('button', { name: '流水线增补' }).click()
  expect((await filteredResponse).ok()).toBe(true)
  const pipelineDialog = page.locator('.el-dialog:visible')
    .filter({ hasText: '来自流水线的澄清与验收标准' })
  await expect(pipelineDialog).toContainText('澄清 1 条')
  await pipelineDialog.getByRole('button', { name: '查看运行' }).click()
  await expect(page).toHaveURL(/\/lab\/pipeline/)
  await expect(page.locator('.req-run.is-active')).toHaveCount(1, { timeout: 30_000 })
  await expect(page.locator('.req-detail__head')).toBeVisible()
  await expect(page.getByRole('tab', { name: '需求→用例' })).toHaveAttribute('aria-selected', 'true')
  assertHealthy(health)
})

test('非快乐路径：豁免不填理由被拦，补理由后生效', async ({ page }) => {
  const { health, dialog, projectId, requirementId } = await prepareWorkbench(page)
  const runs = data(await api('GET', `/lab/pipeline/runs?projectId=${projectId}&requirementId=${requirementId}`))
  const runId = runs.list[0].id
  await dialog.locator('.rw-tabs .el-tabs__item', { hasText: '评审意见' }).click()
  const item = dialog.locator('.rw-item').first()
  await item.locator('.el-radio-button', { hasText: '豁免' }).click()
  // 人工改判实时计入统计，但要打「未保存」标记；失败保存不能落库
  await expect(dialog.locator('.rw-chip--waived')).toContainText('豁免 1')
  await expect(dialog.getByText('未保存', { exact: true })).toBeVisible()
  await dialog.getByRole('button', { name: '保存逐条判定' }).click()
  const toast = page.locator('.el-message', { hasText: '豁免必须写明理由' })
  await expect(toast).toBeVisible({ timeout: 10_000 })
  const unsaved = data(await api('GET', `/lab/pipeline/runs/${runId}?projectId=${projectId}`))
  expect(unsaved.decisionSummary.waived, '缺理由的豁免不能落库').toBe(0)

  await item.getByPlaceholder('豁免理由（必填）').fill('第三方依赖未就绪，本期先人工兜底')
  await dialog.getByRole('button', { name: '保存逐条判定' }).click()
  await expect(dialog.locator('.rw-chip--waived')).toContainText('豁免 1')
  await expect(dialog.getByText('未保存', { exact: true })).toHaveCount(0)
  const saved = data(await api('GET', `/lab/pipeline/runs/${runId}?projectId=${projectId}`))
  expect(saved.decisionSummary.waived).toBe(1)
  assertHealthy(health)
})

test('非快乐路径：驳回后不可采纳', async ({ page }) => {
  const { health, dialog, projectId } = await prepareWorkbench(page)

  await dialog.locator('.rw-footer__right').getByRole('button', { name: '驳回' }).click()
  const prompt = page.locator('.el-message-box:visible')
  await prompt.locator('input').fill('缺少边界与异常用例，请补充后重跑')
  await prompt.getByRole('button', { name: '驳回' }).click()
  await expect(dialog).toContainText('评审驳回')

  await expect(dialog.getByRole('button', { name: '采纳为正式资产' })).toHaveCount(0)
  await expect(dialog.getByRole('button', { name: '通过并采纳' })).toHaveCount(0)
  await dialog.locator('.rw-footer__right').getByRole('button', { name: '关闭' }).click()
  await expect(page.locator('.req-detail__head')).toContainText('评审驳回')
  // 运行历史的状态同步翻转，不再停留在「待审核」
  await expect(page.locator('.req-run').first()).toContainText('评审驳回')
  await expect(page.getByRole('button', { name: '采纳为正式资产' })).toHaveCount(0)

  const runs = data(await api('GET', `/lab/pipeline/runs?projectId=${projectId}`))
  const runId = Number(runs.list?.[0]?.id ?? 0)
  expect(runId, '应能查到本次运行').toBeGreaterThan(0)
  const blocked = await api('POST', `/lab/pipeline/runs/${runId}/adopt`, { projectId })
  expect(blocked.code, '驳回后后端也应拒绝采纳').not.toBe(0)
  assertHealthy(health)
})
