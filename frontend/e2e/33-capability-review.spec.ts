/**
 * 能力卡产出审核闭环专项（迁移 101 + P0-1/2/3/6 + P1-7/9）。
 * 覆盖：
 *   1) 生成：mock 模型返回含 P0 优先级的用例 JSON → 记录必须需要人工复核，
 *      徽标 review 分区 =1，产出区出现「需人工复核」警示；
 *   2) 驳回带意见：历史产出 → 执行详情 → 驳回 + 备注 → 终态后不能再提交；
 *   3) 重新生成：驳回后能力卡仍可重新执行，产出新记录；
 *   4) 采纳：弹窗自动全选 8 条 → 采纳成功 → 按钮禁用（已采纳）；
 *   5) 重复采纳不重复入库：带同一 recordId 再调采纳接口回传首次结果，
 *      项目用例数不变；徽标 review 归零。
 * 全程隔离后端（8762）+ 本地 mock 模型（18791），不烧云端额度，不碰正式 8760。
 */
import { expect, test, type Page } from '@playwright/test'
import { api, assertHealthy, attachHealth, data, type Health } from './helpers'

function stamp(): string {
  return `${Date.now()}-${Math.floor(Math.random() * 1000)}`
}

async function newProject(name: string): Promise<number> {
  const project = data(await api('POST', '/projects', { code: `E2E-CAP-REVIEW-${stamp()}`, name }))
  expect(project?.id, '创建隔离项目失败').toBeGreaterThan(0)
  return project.id
}

async function switchProject(page: Page, name: string, projectId?: number): Promise<void> {
  const reloaded = projectId
    ? page.waitForResponse(
        (res) => res.request().method() === 'GET'
          && res.url().includes('/api/v1/projects'),
        { timeout: 30_000 },
      ).catch(() => undefined)
    : null
  await page.locator('.project-switcher__select').click()
  await page.locator('.el-select-dropdown__item', { hasText: name }).click()
  if (reloaded) await reloaded
}

async function openPage(page: Page, route: string): Promise<Health> {
  const health = attachHealth(page)
  await page.goto(route, { waitUntil: 'commit', timeout: 60_000 })
  await expect(page.locator('.page')).toBeVisible({ timeout: 90_000 })
  return health
}

/** 填最小必填变量并点执行，等待流式产出收尾（采纳按钮可用）。 */
async function generate(page: Page): Promise<void> {
  const requirement = page.locator('.el-form-item', { hasText: '需求原文' }).first()
  await requirement.locator('textarea').fill('用户输入手机号获取短信验证码，校验通过后登录并返回 token。')
  const projectName = page.locator('.el-form-item', { hasText: '项目名称' }).first()
  await projectName.locator('input').first().fill('示例电商')
  await page.locator('.cap-input').getByRole('button', { name: '执行' }).click()
  // mock 模型 8 条用例含 P0/P1 优先级：done 后「采纳为用例」按钮变为可用
  await expect(page.getByRole('button', { name: '采纳为用例' })).toBeEnabled({ timeout: 180_000 })
}

test.describe.configure({ timeout: 300_000 })

test('生成→驳回带意见→重新生成→采纳→重复采纳不重复入库', async ({ page }) => {
  const projectName = `E2E 审核闭环 ${stamp()}`
  const projectId = await newProject(projectName)
  const health = await openPage(page, '/lab/case_generation')
  await switchProject(page, projectName, projectId)

  // 1) 第一次生成：产出含 P0 优先级 → 必须人工复核
  // review 分区是全局实时计数，同库其他用例可能已产生待复核记录，用相对差值断言
  const badgeBefore = data(await api('GET', '/badges'))?.items?.review ?? 0
  await generate(page)
  await expect(
    page.locator('.egress-alert', { hasText: '需人工复核' }),
    '产出区要有「需人工复核」警示',
  ).toBeVisible()

  const badges1 = data(await api('GET', '/badges'))
  expect(badges1?.items?.review, '待复核徽标应 +1').toBe(badgeBefore + 1)

  // 2) 历史产出 → 执行详情 → 驳回带意见
  const records = data(await api('GET', '/ai-records?capability=case_generation&pageSize=5'))?.list ?? []
  expect(records.length, '历史记录应已落库').toBeGreaterThan(0)
  const firstRecordId = Number(records[0].id)
  await page.goto(`/lab/records/${firstRecordId}`)
  const rejectRadio = page.locator('.el-radio', { hasText: '驳回' })
  await rejectRadio.click()
  await page.locator('.el-form-item', { hasText: '复核备注' }).locator('textarea')
    .fill('用例只覆盖验证码主流程，缺少边界与异常分支')
  await page.getByRole('button', { name: '提交复核结论' }).click()
  await expect(page.getByText('终态，不能翻案'), '驳回后应显示终态提示').toBeVisible()
  await expect(page.getByRole('button', { name: '提交复核结论' })).toBeDisabled()
  const reviewed = data(await api('GET', `/ai-records/${firstRecordId}`))
  expect(reviewed?.reviewStatus, '记录应为 rejected').toBe('rejected')
  expect(String(reviewed?.reviewNote ?? '')).toContain('边界')

  // 2.1) 深链/刷新重新打开这条已驳回记录：采纳入口按记录真实状态禁用（不依赖内存标记）
  await page.goto(`/lab/case_generation?recordId=${firstRecordId}`)
  await expect(page.getByText(`流水线产出 · 记录 #${firstRecordId}`)).toBeVisible({ timeout: 30_000 })
  await expect(
    page.getByRole('button', { name: '采纳为用例', exact: true }),
    '重新打开已驳回记录时采纳入口仍应禁用',
  ).toBeDisabled()

  // 3) 驳回后待复核徽标回落
  const badges2 = data(await api('GET', '/badges'))
  expect(badges2?.items?.review, '驳回后待复核徽标应回落').toBe(badgeBefore)

  // 4) 重新生成：驳回是终态，能力卡直接再执行产出新记录
  await page.goto('/lab/case_generation')
  await switchProject(page, projectName, projectId)
  await generate(page)
  const records2 = data(await api('GET', '/ai-records?capability=case_generation&pageSize=5'))?.list ?? []
  expect(records2.length, '重新生成应产生第二条记录').toBeGreaterThanOrEqual(2)
  const secondRecordId = Number(records2[0].id)
  expect(secondRecordId).not.toBe(firstRecordId)
  const badges3 = data(await api('GET', '/badges'))
  expect(badges3?.items?.review, '重新生成后待复核徽标应回到 +1').toBe(badgeBefore + 1)

  // 5) 采纳为用例：弹窗自动全选 8 条
  await page.getByRole('button', { name: '采纳为用例' }).click()
  const dialog = page.locator('.el-dialog:visible', { hasText: '采纳为测试用例' })
  await expect(dialog).toBeVisible()
  await expect(dialog.locator('.el-table__row'), 'mock 模型返回 8 条用例').toHaveCount(8)
  // 自动勾选成功的直接证据：确认按钮文案已带条数 8
  const adoptConfirm = dialog.getByRole('button', { name: '采纳 8 条' })
  await expect(adoptConfirm).toBeEnabled({ timeout: 30_000 })
  await adoptConfirm.click()
  await expect(page.getByText(/已采纳 \d+ 条用例/)).toBeVisible({ timeout: 30_000 })
  await expect(page.getByRole('button', { name: '采纳为用例' }), '采纳后按钮应禁用').toBeDisabled()

  // 5.1) 采纳后深链刷新：按记录真实状态还原，采纳入口不复活
  await page.goto(`/lab/case_generation?recordId=${secondRecordId}`)
  await expect(page.getByText(`流水线产出 · 记录 #${secondRecordId}`)).toBeVisible({ timeout: 30_000 })
  await expect(
    page.getByRole('button', { name: '采纳为用例', exact: true }),
    '采纳后重新打开记录时采纳入口不应复活',
  ).toBeDisabled()

  // 6) 幂等：带同一 recordId 重复采纳，不再多建资产
  const firstAdopt = data(await api('POST', '/test-cases/adopt', {
    projectId,
    cases: [{ title: '验证码登录-重复采纳探针', caseType: 'functional', priority: 'P2', steps: [] }],
    recordId: secondRecordId,
  }))
  expect(firstAdopt?.count, '重复采纳回传首次结果（8 条）').toBe(8)
  const cases = data(await api('GET', `/test-cases?projectId=${projectId}&pageSize=50`))?.list ?? []
  expect(cases.length, '项目里只有首次采纳的 8 条').toBe(8)
  expect(cases.filter((c: any) => c.title === '验证码登录-重复采纳探针').length, '探针条目不应入库').toBe(0)

  // 7) 采纳后待复核徽标回落
  const badges4 = data(await api('GET', '/badges'))
  expect(badges4?.items?.review, '采纳后待复核徽标应回落').toBe(badgeBefore)

  assertHealthy(health)
})

test('产出驳回后：全部采纳入口禁用', async ({ page }) => {
  test.setTimeout(300_000)
  const projectName = `E2E 驳回禁用 ${stamp()}`
  const projectId = await newProject(projectName)
  const health = await openPage(page, '/lab/case_generation')
  await switchProject(page, projectName, projectId)
  await generate(page)

  await page.getByRole('button', { name: '驳回', exact: true }).click()
  const promptBox = page.locator('.el-message-box')
  await expect(promptBox).toBeVisible()
  await promptBox.locator('textarea').fill('结论缺少数据支撑，本轮不采纳')
  await promptBox.getByRole('button', { name: '驳回' }).click()
  await expect(page.locator('.el-message', { hasText: '已驳回，该产出进入终态' }))
    .toBeVisible({ timeout: 30_000 })

  for (const name of ['采纳为用例', '加入知识库', '添加需求', '添加缺陷', '添加回归清单']) {
    await expect(
      page.getByRole('button', { name, exact: true }),
      `驳回后「${name}」入口必须禁用`,
    ).toBeDisabled()
  }
  assertHealthy(health)
})

test('能力卡加入知识库携带 recordId，供后端幂等与记录复核', async ({ page }) => {
  test.setTimeout(300_000)
  const projectName = `E2E 采纳 recordId ${stamp()}`
  const projectId = await newProject(projectName)
  const health = await openPage(page, '/lab/case_generation')
  await switchProject(page, projectName, projectId)
  await generate(page)

  const latest = data(await api('GET', '/ai-records?capability=case_generation&pageSize=1'))
  const recordId = Number(latest?.list?.[0]?.id)
  expect(recordId, '生成后应落一条 AI 执行记录').toBeGreaterThan(0)

  const requestPromise = page.waitForRequest(
    (req) => req.method() === 'POST' && req.url().includes('/api/v1/knowledge/drafts'),
    { timeout: 30_000 },
  )
  const responsePromise = page.waitForResponse(
    (resp) => resp.request().method() === 'POST'
      && resp.url().includes('/api/v1/knowledge/drafts'),
    { timeout: 30_000 },
  )
  await page.getByRole('button', { name: '加入知识库', exact: true }).click()
  const dialog = page.locator('.el-dialog:visible', { hasText: '加入知识库' })
  await expect(dialog).toBeVisible()
  await dialog.locator('.el-form-item', { hasText: '标题' }).locator('input').fill(`E2E 知识 ${stamp()}`)
  await dialog.getByRole('button', { name: '保存' }).click()
  const body = (await requestPromise).postDataJSON() as Record<string, unknown>
  expect(Number(body.recordId), '加入知识库必须携带 recordId').toBe(recordId)
  const saved = await responsePromise
  expect(saved.status(), '加入知识库请求应成功').toBe(200)
  expect((await saved.json()).code, '业务码应为成功').toBe(200000)
  assertHealthy(health)
})
