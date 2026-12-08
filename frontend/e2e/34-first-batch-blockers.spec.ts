/**
 * 第一批阻塞问题回归：
 * 1) 已完成轮次冻结后不能再移除/追加用例、执行接口、执行自动化；
 * 2) 未保存的失败结果直接“提缺陷”会先自动保存，不再撞“只有失败用例才能转缺陷”；
 * 3) 轮次回填存在未保存修改时，刷新/返回必须二次确认；
 * 4) 计划“按预设圈选”必须把勾选态同步回表格，避免实际只发起 1 条用例。
 *
 * 全部走隔离后端 + 临时库，不碰正式 8760，也不烧模型额度。
 */
import { expect, test, type Page } from '@playwright/test'
import { api, assertHealthy, attachHealth, data } from './helpers'

function stamp(): string {
  return `${Date.now()}-${Math.floor(Math.random() * 1000)}`
}

async function newProject(name: string): Promise<number> {
  const project = data(await api('POST', '/projects', { code: `E2E-BATCH1-${stamp()}`, name }))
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

async function createCase(
  projectId: number,
  title: string,
  caseType = 'functional',
  priority = 'P1',
): Promise<any> {
  const extra = caseType === 'interface'
    ? { 接口URL: '/api/v1/health', 请求方式: 'GET', 预期状态码: '200' }
    : undefined
  const created = data(await api('POST', '/test-cases', {
    projectId, title, caseType, priority, ...(extra ? { extra } : {}),
  }))
  expect(created?.id, `创建用例失败：${title}`).toBeGreaterThan(0)
  return created
}

async function createRun(projectId: number, name: string, caseIds: number[]): Promise<any> {
  const run = data(await api('POST', '/test-runs', { projectId, name, caseIds }))
  expect(run?.id, '创建测试轮次失败').toBeGreaterThan(0)
  return run
}

async function runCases(runId: number, projectId: number): Promise<any[]> {
  const payload = data(await api('GET', `/test-runs/${runId}/cases?projectId=${projectId}`))
  return payload?.list ?? payload ?? []
}

test('已完成轮次冻结后：移除/追加用例、执行接口、执行自动化都被前后端拦截', async ({ page }) => {
  const projectName = `E2E 冻结轮次 ${stamp()}`
  const projectId = await newProject(projectName)
  const functional = await createCase(projectId, '冻结后不可移除的用例')
  const interfaceCase = await createCase(projectId, '冻结后不可执行的接口用例', 'interface', 'P2')
  const run = await createRun(projectId, '冻结校验轮次', [functional.id, interfaceCase.id])
  const runId = Number(run.id)

  const before = await runCases(runId, projectId)
  const functionRow = before.find((row) => Number(row.caseId) === Number(functional.id))
  const interfaceRow = before.find((row) => Number(row.caseId) === Number(interfaceCase.id))
  expect(functionRow, '轮次内应包含功能用例').toBeTruthy()
  expect(interfaceRow, '轮次内应包含接口用例').toBeTruthy()

  const completed = await api('POST', `/test-runs/${runId}/complete?projectId=${projectId}`, {})
  expect(completed.code, `完成轮次失败：${completed.message}`).toBe(200000)

  // 后端守卫：已完成轮次不能再移除用例
  const removed = await api(
    'DELETE',
    `/test-runs/${runId}/cases/${functionRow.id}?projectId=${projectId}`,
  )
  expect(removed.code, '已完成轮次不应允许移除用例').not.toBe(200000)
  expect(removed.message).toContain('已完成')

  // 后端守卫：已完成后单条/批量接口执行都不能再真发请求
  const singleInterface = await api(
    'POST',
    `/test-runs/${runId}/cases/${interfaceRow.id}/interface-run?projectId=${projectId}`,
    {},
  )
  expect(singleInterface.code, '已完成轮次不应允许单条接口执行').not.toBe(200000)
  expect(singleInterface.message).toContain('已完成')

  const batchInterface = await api(
    'POST',
    `/test-runs/${runId}/interface-run?projectId=${projectId}`,
    { sync: true },
  )
  expect(batchInterface.code, '已完成轮次不应允许批量接口执行').not.toBe(200000)
  expect(batchInterface.message).toContain('已完成')

  // 后端守卫：已完成后不能再挂自动化脚本执行
  const automation = await api(
    'POST',
    `/test-runs/${runId}/automation-run?projectId=${projectId}`,
    { scriptIds: [1] },
  )
  expect(automation.code, '已完成轮次不应允许执行自动化').not.toBe(200000)
  expect(automation.message).toContain('已完成')

  // 后端守卫：已完成后不能再智能加测追加用例（追加后永远无法执行，等于死数据）
  const extraCase = await createCase(projectId, '冻结后不可追加的用例')
  const added = await api('POST', `/test-runs/${runId}/cases?projectId=${projectId}`, {
    caseIds: [extraCase.id],
  })
  expect(added.code, '已完成轮次不应允许追加用例').not.toBe(200000)
  expect(added.message).toContain('已完成')

  // 前端：三处写入口都必须禁用
  const health = await openPage(page, '/test-plans')
  await switchProject(page, projectName)
  await page.goto(`/test-runs/${runId}`, { waitUntil: 'commit' })
  const row = page.locator('.el-table__row', { hasText: functional.title })
  await expect(row).toBeVisible({ timeout: 60_000 })
  await expect(row.getByRole('button', { name: '移除', exact: true })).toBeDisabled()
  await expect(page.getByRole('button', { name: /批量执行接口用例/ })).toBeDisabled()
  await expect(page.getByRole('button', { name: '执行自动化', exact: true })).toBeDisabled()
  await expect(page.getByRole('button', { name: '智能加测', exact: true })).toBeDisabled()

  const after = await runCases(runId, projectId)
  expect(after, '被拦截的移除不应改变轮次用例数').toHaveLength(before.length)
  assertHealthy(health)
})

test('未保存的失败结果直接提缺陷：先自动保存结果，再创建缺陷', async ({ page }) => {
  const projectName = `E2E 提缺陷保存 ${stamp()}`
  const projectId = await newProject(projectName)
  const testCase = await createCase(projectId, '未保存失败结果也能提缺陷')
  const run = await createRun(projectId, '提缺陷前自动保存轮次', [testCase.id])
  const runId = Number(run.id)

  const health = await openPage(page, '/test-plans')
  await switchProject(page, projectName)
  await page.goto(`/test-runs/${runId}`, { waitUntil: 'commit' })
  const row = page.locator('.el-table__row', { hasText: testCase.title })
  await expect(row).toBeVisible({ timeout: 60_000 })

  await row.locator('.el-select').first().click()
  await page.locator('.el-select-dropdown:visible .el-select-dropdown__item', { hasText: '失败' }).click()
  await expect(page.getByRole('button', { name: /保存结果（1）/ })).toBeVisible()

  const batchSaved = page.waitForResponse(
    (res) => res.request().method() === 'POST'
      && res.url().includes(`/api/v1/test-runs/${runId}/cases/batch`),
    { timeout: 30_000 },
  )
  const bugCreated = page.waitForResponse(
    (res) => res.request().method() === 'POST'
      && new RegExp(`/api/v1/test-runs/${runId}/cases/\\d+/bug`).test(res.url()),
    { timeout: 30_000 },
  )
  await row.getByRole('button', { name: '提缺陷', exact: true }).click()
  expect((await batchSaved).status(), '提缺陷前应先保存本地结果').toBe(200)
  const bugResponse = await bugCreated
  expect(bugResponse.status(), '保存后应能正常创建缺陷').toBe(200)
  const bugPayload = await bugResponse.json()
  expect(bugPayload.data?.created ?? bugPayload.data?.bugId, '缺陷应创建成功').toBeTruthy()
  await expect(page.locator('.el-message', { hasText: '已创建缺陷' })).toBeVisible({ timeout: 15_000 })

  const savedRows = await runCases(runId, projectId)
  expect(savedRows[0]?.result, '本地失败结果必须已落库').toBe('failed')
  assertHealthy(health)
})

test('轮次回填有未保存修改：刷新与返回都必须二次确认，取消后修改保留', async ({ page }) => {
  const projectName = `E2E 未保存保护 ${stamp()}`
  const projectId = await newProject(projectName)
  const testCase = await createCase(projectId, '刷新前要确认的用例')
  const run = await createRun(projectId, '未保存保护轮次', [testCase.id])
  const runId = Number(run.id)

  const health = await openPage(page, '/test-plans')
  await switchProject(page, projectName)
  await page.goto(`/test-runs/${runId}`, { waitUntil: 'commit' })
  const row = page.locator('.el-table__row', { hasText: testCase.title })
  await expect(row).toBeVisible({ timeout: 60_000 })

  await row.locator('.el-select').first().click()
  await page.locator('.el-select-dropdown:visible .el-select-dropdown__item', { hasText: '通过' }).click()
  await expect(page.getByRole('button', { name: /保存结果（1）/ })).toBeVisible()

  // 刷新：取消后本地修改必须保留
  await page.getByRole('button', { name: '刷新', exact: true }).first().click()
  let confirmBox = page.locator('.el-message-box')
  await expect(confirmBox).toContainText('未保存的修改')
  await confirmBox.getByRole('button', { name: '继续编辑' }).click()
  await expect(row.locator('.el-select__wrapper').first()).toContainText('通过')
  await expect(page.getByRole('button', { name: /保存结果（1）/ })).toBeVisible()

  // 返回：取消后仍停留在轮次页
  await page.locator('.page-header .title-wrap .el-button').first().click()
  confirmBox = page.locator('.el-message-box')
  await expect(confirmBox).toContainText('未保存的修改')
  await confirmBox.getByRole('button', { name: '继续编辑' }).click()
  await expect(page).toHaveURL(new RegExp(`/test-runs/${runId}`))
  await expect(row.locator('.el-select__wrapper').first()).toContainText('通过')

  // 确认放弃：刷新后回到服务端结果（未执行）
  await page.getByRole('button', { name: '刷新', exact: true }).first().click()
  confirmBox = page.locator('.el-message-box')
  await expect(confirmBox).toContainText('未保存的修改')
  const reloaded = page.waitForResponse(
    (res) => res.request().method() === 'GET'
      && res.url().includes(`/api/v1/test-runs/${runId}`),
    { timeout: 30_000 },
  )
  await confirmBox.getByRole('button', { name: '仍然继续' }).click()
  expect((await reloaded).status(), '确认放弃后应重新拉取轮次').toBe(200)
  await expect(row.locator('.el-select__wrapper').first()).toContainText('未执行')
  await expect(page.getByRole('button', { name: /保存结果（0）/ })).toBeDisabled()
  assertHealthy(health)
})

test('计划按预设圈选：表格勾选态与“已选 N 条”一致，发起轮次数量不缩水', async ({ page }) => {
  const projectName = `E2E 预设圈选 ${stamp()}`
  const projectId = await newProject(projectName)
  const p1a = await createCase(projectId, '冒烟主流程 A', 'functional', 'P1')
  const p1b = await createCase(projectId, '冒烟主流程 B', 'functional', 'P1')
  await createCase(projectId, '非冒烟用例 C', 'functional', 'P2')
  const plan = data(await api('POST', '/test-plans', {
    projectId, name: `预设圈选计划 ${stamp()}`,
  }))
  expect(plan?.id, '创建测试计划失败').toBeGreaterThan(0)

  const health = await openPage(page, '/test-plans?tab=plans')
  await switchProject(page, projectName)
  await page.getByRole('tab', { name: '测试计划' }).click()
  const planRow = page.locator('.el-table__row', { hasText: plan.name })
  await expect(planRow).toBeVisible({ timeout: 30_000 })
  await planRow.getByRole('button', { name: '发起轮次' }).click()

  const dialog = page.locator('.el-dialog:visible').last()
  await expect(dialog).toContainText('发起轮次')
  const typeItem = dialog.locator('.el-form-item', { hasText: '轮次类型' })
  await typeItem.locator('.el-select').first().click()
  await page.locator('.el-select-dropdown:visible .el-select-dropdown__item', { hasText: '冒烟测试' }).click()
  const preview = page.waitForResponse(
    (res) => res.request().method() === 'POST'
      && res.url().includes(`/api/v1/test-plans/${plan.id}/rounds/preview-scope`),
    { timeout: 30_000 },
  )
  await dialog.getByRole('button', { name: '按预设圈选' }).click()
  expect((await preview).status(), '按预设圈选请求应成功').toBe(200)

  await expect(dialog).toContainText('已选 2 条')
  await expect(dialog.locator('.el-table__row .el-checkbox.is-checked')).toHaveCount(2)

  await dialog.getByPlaceholder('例如：登录回归第 1 轮').fill(`冒烟轮次 ${stamp()}`)
  const created = page.waitForResponse(
    (res) => res.request().method() === 'POST'
      && res.url().includes(`/api/v1/test-plans/${plan.id}/runs`),
    { timeout: 30_000 },
  )
  await dialog.getByRole('button', { name: '发起轮次' }).click()
  const createdResponse = await created
  expect(createdResponse.status(), '发起轮次请求应成功').toBe(200)
  const createdPayload = await createdResponse.json()
  expect(createdPayload.data?.total, '按预设圈选 2 条就必须发起 2 条').toBe(2)

  const detail = data(await api('GET', `/test-runs/${createdPayload.data.id}?projectId=${projectId}`))
  const caseIds = (detail.cases ?? []).map((item: any) => Number(item.caseId)).sort()
  expect(caseIds).toEqual([Number(p1a.id), Number(p1b.id)].sort())
  assertHealthy(health)
})
