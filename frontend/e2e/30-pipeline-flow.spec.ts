/**
 * V2.9.0 主线 2：需求→用例流水线专项。
 * 固定模板跑 六维需求评审 → 测试点拆解 → 用例生成 → 覆盖审计，模型跑完进人工审核，
 * 评审通过并采纳后才把测试点物化进功能点树、用例草稿转正式用例。
 * 覆盖：
 *   1) 快乐路径：模式切换 → 选需求发起 → 待审核（四类产物 + 门禁指标 + 草稿不落正式库）
 *      → 评审通过 → 采纳落 8 条正式用例与模块 → 刷新可还原；
 *   2) 驳回不物化 + 项目隔离 + 状态过滤；
 *   3) 自由编排/需求模板两种模式互斥，空态只给引导不重复主操作。
 * 全程隔离后端 + 本地 mock 模型（18790/18791），不烧云端额度，不碰正式 8760。
 */
import { expect, test, type Page } from '@playwright/test'
import { api, assertHealthy, attachHealth, data } from './helpers'

const MOCK_CASE_COUNT = 8
const MOCK_LEAF_COUNT = 3

function stamp(): string {
  return `${Date.now()}-${Math.floor(Math.random() * 1000)}`
}

async function newProject(name: string): Promise<number> {
  const project = data(await api('POST', '/projects', { code: `E2E-PIPE-${stamp()}`, name }))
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

/** 切到「需求→用例」固定模板模式。 */
async function switchToRequirementMode(page: Page): Promise<void> {
  await page.locator('.el-radio-button', { hasText: '需求→用例' }).click()
  await expect(page.getByRole('button', { name: '开始生成' })).toBeVisible()
}

/** 在配置面板选择需求并发起，等待该运行进入待审核。 */
async function startRunFromUi(page: Page, requirementTitle: string): Promise<void> {
  await page.locator('.el-form-item', { hasText: '需求' }).locator('.el-select').click()
  await page
    .locator('.el-select-dropdown:visible .el-select-dropdown__item', { hasText: requirementTitle })
    .click()
  await expect(page.getByRole('button', { name: '开始生成' })).toBeEnabled()
  await page.getByRole('button', { name: '开始生成' }).click()
  // 三个能力串行跑 mock 模型，冷启动留足余量
  await expect(page.locator('.req-run').first()).toContainText('待审核', { timeout: 120_000 })
}

test.describe.configure({ timeout: 180_000 })

test('快乐路径：发起→待审核（产物/门禁/草稿不入库）→评审通过→采纳落正式资产→刷新还原', async ({ page }) => {
  const projectName = `E2E 流水线快乐 ${stamp()}`
  const projectId = await newProject(projectName)
  const requirementTitle = `手机号验证码登录 ${stamp()}`
  const requirementId = await newRequirement(projectId, requirementTitle)

  const health = await openPage(page, '/lab/pipeline')
  await switchProject(page, projectName)

  // 默认是自由编排：顺序执行按钮在，需求模板配置不出现
  await expect(page.getByRole('button', { name: '顺序执行' })).toBeVisible()
  await expect(page.getByRole('button', { name: '开始生成' })).toHaveCount(0)
  await switchToRequirementMode(page)
  await expect(page.getByRole('button', { name: '顺序执行' })).toHaveCount(0)

  // 非快乐路径：未选需求时主操作禁用，空态不另放重复主按钮
  await expect(page.getByRole('button', { name: '开始生成' })).toBeDisabled()

  await startRunFromUi(page, requirementTitle)

  // 运行历史只留当前项目这一条，详情头部状态为待审核、评审待处理
  await expect(page.locator('.req-run')).toHaveCount(1)
  await expect(page.locator('.req-detail__head')).toContainText('待审核')
  await expect(page.locator('.req-detail__head')).toContainText('待评审')

  // 固定三步轨迹
  await expect(page.locator('.req-step')).toHaveCount(3)
  await expect(page.locator('.req-step').first()).toContainText('需求评审')

  // 覆盖审计：门禁通过、告警模式、指标与叶子明细都在
  await expect(page.locator('.req-block', { hasText: '覆盖审计' })).toContainText('门禁通过')
  await expect(page.locator('.req-block', { hasText: '覆盖审计' })).toContainText('告警模式')
  await expect(page.locator('.req-metric').filter({ hasText: '叶子覆盖率' })).toContainText('100.00%')

  // 四类产物里可直接看三类：评审 markdown、测试点树、用例草稿表
  const reviewPanel = page.locator('.el-collapse-item').filter({ hasText: '六维需求评审' })
  await expect(reviewPanel.locator('.markdown-body')).toBeVisible()
  const treePanel = page.locator('.el-collapse-item').filter({ hasText: '测试点树' })
  await expect(treePanel).toContainText(`${MOCK_LEAF_COUNT} 个叶子`)
  expect(await treePanel.locator('.el-tree-node').count()).toBeGreaterThan(MOCK_LEAF_COUNT)
  const draftPanel = page.locator('.el-collapse-item').filter({ hasText: '用例草稿' })
  await expect(draftPanel).toContainText(`${MOCK_CASE_COUNT} 条`)
  await expect(draftPanel.locator('.el-table__row')).toHaveCount(MOCK_CASE_COUNT)
  await expect(draftPanel).toContainText('采纳前不写正式用例')

  // 关键约束：待审核阶段正式用例一条都不能有
  const beforeAdopt = data(await api('GET', `/test-cases?projectId=${projectId}&pageSize=100`))
  expect(beforeAdopt.list, '草稿阶段不得写正式用例').toHaveLength(0)

  // 评审通过（意见可选，直接确认）
  await page.getByRole('button', { name: '评审通过' }).click()
  const reviewBox = page.locator('.el-message-box:visible')
  await expect(reviewBox).toContainText('评审通过')
  await reviewBox.getByRole('button', { name: '通过' }).click()
  await expect(page.getByRole('button', { name: '采纳为正式资产' })).toBeVisible({ timeout: 30_000 })
  await expect(page.locator('.req-detail__head')).toContainText('评审通过')

  // 采纳二次确认后才物化
  await page.getByRole('button', { name: '采纳为正式资产' }).click()
  const adoptBox = page.locator('.el-message-box:visible')
  await expect(adoptBox).toContainText('采纳流水线产物')
  await adoptBox.getByRole('button', { name: '采纳' }).click()
  await expect(page.locator('.req-detail__head').locator('.el-tag', { hasText: '已采纳' })).toBeVisible({
    timeout: 30_000,
  })
  await expect(page.locator('.req-block', { hasText: '采纳结论' })).toContainText(
    `正式用例 ${MOCK_CASE_COUNT} 条`,
  )

  // 正式资产核验：8 条用例、来源 AI、状态未执行；需求回链功能点
  const afterAdopt = data(await api('GET', `/test-cases?projectId=${projectId}&pageSize=100`))
  expect(afterAdopt.list, '采纳后用例数与 mock 一致').toHaveLength(MOCK_CASE_COUNT)
  expect(
    afterAdopt.list.every((c: any) => c.source === 'ai_generated' && c.status === 'not_executed'),
    '采纳用例必须是 AI 生成 + 未执行',
  ).toBe(true)
  const reqAfter = data(
    await api('GET', `/requirements/${requirementId}?projectId=${projectId}`),
  )
  expect(reqAfter.moduleId, '需求应回链物化出的功能点').toBeTruthy()

  // 刷新可还原：模式回退到自由编排，重新切回仍能看到已采纳运行与结论
  await page.reload()
  await expect(page.locator('.page')).toBeVisible({ timeout: 60_000 })
  await switchToRequirementMode(page)
  await expect(page.locator('.req-run')).toHaveCount(1)
  await page.locator('.req-run').first().click()
  await expect(page.locator('.req-detail__head').locator('.el-tag', { hasText: '已采纳' })).toBeVisible({
    timeout: 30_000,
  })
  await expect(page.locator('.req-block', { hasText: '采纳结论' })).toContainText(
    `正式用例 ${MOCK_CASE_COUNT} 条`,
  )
  assertHealthy(health)
})

test('驳回不物化 + 项目隔离 + 状态过滤', async ({ page }) => {
  const projectName = `E2E 流水线驳回 ${stamp()}`
  const projectId = await newProject(projectName)
  const requirementTitle = `验证码登录驳回 ${stamp()}`
  const requirementId = await newRequirement(projectId, requirementTitle)
  // 直接走 API 播种一条待审核运行，UI 只负责评审与展示断言
  const run = data(await api('POST', '/lab/pipeline/runs', {
    projectId,
    requirementId,
    gateMode: 'warn',
  }))
  expect(run?.status, '播种运行应进入待审核').toBe('awaiting_review')

  const emptyProjectName = `E2E 流水线空项目 ${stamp()}`
  await newProject(emptyProjectName)

  const health = await openPage(page, '/lab/pipeline')
  await switchProject(page, projectName)
  await switchToRequirementMode(page)
  await expect(page.locator('.req-run')).toHaveCount(1)
  await page.locator('.req-run').first().click()
  await expect(page.locator('.req-detail__head')).toContainText('待审核')

  // 驳回：给意见后确认，详情出现驳回标签与告警，不给采纳入口
  await page.getByRole('button', { name: '评审驳回' }).click()
  const rejectBox = page.locator('.el-message-box:visible')
  await rejectBox.locator('textarea').fill('E2E：测试点粒度太粗，驳回重拆')
  await rejectBox.getByRole('button', { name: '驳回' }).click()
  await expect(page.locator('.req-detail__head').locator('.el-tag', { hasText: '评审驳回' })).toBeVisible({
    timeout: 30_000,
  })
  await expect(page.getByRole('button', { name: '采纳为正式资产' })).toHaveCount(0)
  await expect(page.locator('.el-alert', { hasText: '评审驳回' })).toBeVisible()

  // 驳回不允许物化任何正式资产
  const cases = data(await api('GET', `/test-cases?projectId=${projectId}&pageSize=100`))
  expect(cases.list, '驳回后不得产生正式用例').toHaveLength(0)

  // 项目隔离：切到空项目看不到这条运行，空态只给文案
  await switchProject(page, emptyProjectName)
  await expect(page.locator('.req-run')).toHaveCount(0)
  await expect(page.locator('.req-run-empty')).toContainText('当前项目还没有流水线运行')

  // 切回后用状态过滤：已采纳筛不到（该运行仍是待审核），清空过滤重新出现
  await switchProject(page, projectName)
  await expect(page.locator('.req-run')).toHaveCount(1)
  const filterSelect = page.locator('.panel', { hasText: '运行历史' }).locator('.el-select').first()
  await filterSelect.click()
  await page.locator('.el-select-dropdown:visible .el-select-dropdown__item', { hasText: '已采纳' }).click()
  await expect(page.locator('.req-run')).toHaveCount(0)
  await filterSelect.click()
  await page.locator('.el-select-dropdown:visible .el-select-dropdown__item', { hasText: '待审核' }).click()
  await expect(page.locator('.req-run')).toHaveCount(1)
  assertHealthy(health)
})

test('两种模式互斥：自由编排能力不被需求模板污染', async ({ page }) => {
  const projectName = `E2E 流水线模式 ${stamp()}`
  await newProject(projectName)

  const health = await openPage(page, '/lab/pipeline')
  await switchProject(page, projectName)

  // 默认自由编排：原有步骤编辑与执行能力都在
  await expect(page.getByRole('button', { name: '预检生成步骤' })).toBeVisible()
  await expect(page.getByRole('button', { name: '顺序执行' })).toBeVisible()
  await expect(page.locator('.saved-entry-list')).toBeVisible()

  // 切到需求模板：自由编排整块消失，固定模板配置与空历史出现
  await switchToRequirementMode(page)
  await expect(page.getByRole('button', { name: '顺序执行' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: '预检生成步骤' })).toHaveCount(0)
  await expect(page.locator('.saved-entry-list')).toHaveCount(0)
  await expect(page.locator('.req-run-empty')).toContainText('当前项目还没有流水线运行')
  await expect(page.getByRole('button', { name: '开始生成' })).toBeDisabled()

  // 切回自由编排：原能力原样还原
  await page.locator('.el-radio-button', { hasText: '自由编排' }).click()
  await expect(page.getByRole('button', { name: '顺序执行' })).toBeVisible()
  await expect(page.getByRole('button', { name: '预检生成步骤' })).toBeVisible()
  await expect(page.locator('.saved-entry-list')).toBeVisible()
  assertHealthy(health)
})
