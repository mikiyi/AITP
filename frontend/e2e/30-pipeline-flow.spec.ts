/**
 * V2.9.0 主线 2：需求→用例流水线专项。
 * 固定模板跑 六维需求评审 → 测试点拆解 → 用例生成 → 覆盖审计，模型跑完进人工审核，
 * 评审通过并采纳后才把测试点物化进功能点树、用例草稿转正式用例。
 * 覆盖：
 *   1) 快乐路径：子 tab 默认停在「需求→用例」→ 选需求发起 → 待审核（四类产物 + 门禁指标
 *      + 草稿不落正式库）→ 评审通过 → 采纳落 8 条正式用例与模块 → 刷新可还原；
 *   2) 驳回不物化 + 项目隔离 + 状态过滤；
 *   3) 「需求→用例」/「自由编排」两个子 tab 互斥，空态只给引导不重复主操作；
 *   4) 生成去重：疑似重复默认不勾可一键恢复、勾选子集采纳只落勾选条数，
 *      能力卡展示过程标签（输出校验/生成去重/覆盖评审）。
 * 全程隔离后端 + 本地 mock 模型（18790/18791），不烧云端额度，不碰正式 8760。
 */
import { expect, test, type Page } from '@playwright/test'
import { API, api, assertHealthy, attachHealth, data } from './helpers'

const MOCK_CASE_COUNT = 8
const MOCK_LEAF_COUNT = 3
const PNG = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==',
  'base64',
)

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

async function switchProject(page: Page, name: string, projectId?: number): Promise<void> {
  // 给了 projectId 就等该项目的需求列表刷新落地：切换项目会清空下拉再异步重拉，
  // 不等它完成就选需求，会被随后的清空覆盖（用例里出现过抢跑）。
  const reloaded = projectId
    ? page.waitForResponse(
        (res) => res.request().method() === 'GET'
          && res.url().includes('/api/v1/requirements')
          && new URL(res.url()).searchParams.get('projectId') === String(projectId),
        { timeout: 30_000 },
      ).catch(() => undefined)
    : null
  await page.locator('.project-switcher__select').click()
  await page.locator('.el-select-dropdown__item', { hasText: name }).click()
  if (reloaded) await reloaded
}

async function openPage(page: Page, route: string): Promise<ReturnType<typeof attachHealth>> {
  const health = attachHealth(page)
  await page.goto(route, { waitUntil: 'commit', timeout: 60_000 })
  await expect(page.locator('.page')).toBeVisible({ timeout: 90_000 })
  return health
}

/** 子 tab 选择器：页头下方 el-tabs。 */
const MODE_TABS = '.pipeline-mode-tabs .el-tabs__item'

/** 切到「需求→用例」固定模板子 tab（默认即在此）。 */
async function switchToRequirementMode(page: Page): Promise<void> {
  await page.locator(MODE_TABS, { hasText: '需求→用例' }).click()
  await expect(page.getByRole('button', { name: '开始生成' })).toBeVisible()
}

/** 切到「自由编排」子 tab。 */
async function switchToFreeMode(page: Page): Promise<void> {
  await page.locator(MODE_TABS, { hasText: '自由编排' }).click()
  await expect(page.getByRole('button', { name: '顺序执行' })).toBeVisible()
}

/** 在配置面板选择需求并发起，等待该运行进入待审核。 */
async function startRunFromUi(page: Page, requirementTitle: string): Promise<void> {
  // 标签精确匹配：表单里同时存在「需求」与「需求附件」两个表单项，模糊 hasText 会撞多个节点
  const requirementItem = page
    .locator('.el-form-item')
    .filter({ has: page.getByText('需求', { exact: true }) })
  await requirementItem.locator('.el-select').click()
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

  // 子 tab：「需求→用例」默认激活且排在「自由编排」之前
  const tabs = page.locator(MODE_TABS)
  await expect(tabs).toHaveCount(2)
  await expect(tabs.nth(0)).toHaveText('需求→用例')
  await expect(tabs.nth(1)).toHaveText('自由编排')
  await expect(tabs.nth(0)).toHaveClass(/is-active/)
  await expect(page.getByRole('button', { name: '开始生成' })).toBeVisible()
  await expect(page.getByRole('button', { name: '顺序执行' })).toHaveCount(0)

  await switchProject(page, projectName)

  // 切到自由编排：需求模板配置消失；切回后固定模板还原
  await switchToFreeMode(page)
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
  await expect(page.locator('.req-run').first()).toContainText('评审通过')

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

  // 刷新可还原：默认仍停在「需求→用例」子 tab，已采纳运行与结论可还原
  await page.reload()
  await expect(page.locator('.page')).toBeVisible({ timeout: 60_000 })
  await expect(page.locator(MODE_TABS).first()).toHaveClass(/is-active/)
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
  // 默认就在「需求→用例」子 tab
  await expect(page.locator(MODE_TABS).first()).toHaveClass(/is-active/)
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
  // 运行历史的状态同步翻转，不再停留在「待审核」
  await expect(page.locator('.req-run').first()).toContainText('评审驳回')
  await expect(page.getByRole('button', { name: '采纳为正式资产' })).toHaveCount(0)
  await expect(page.locator('.el-alert', { hasText: '评审驳回' })).toBeVisible()

  // 驳回不允许物化任何正式资产
  const cases = data(await api('GET', `/test-cases?projectId=${projectId}&pageSize=100`))
  expect(cases.list, '驳回后不得产生正式用例').toHaveLength(0)

  // 项目隔离：切到空项目看不到这条运行，空态只给文案
  await switchProject(page, emptyProjectName)
  await expect(page.locator('.req-run')).toHaveCount(0)
  await expect(page.locator('.req-run-empty')).toContainText('当前项目还没有流水线运行')

  // 切回后用状态过滤：已采纳筛不到（该运行已被驳回），按「评审驳回」能重新筛到
  await switchProject(page, projectName)
  await expect(page.locator('.req-run')).toHaveCount(1)
  const filterSelect = page.locator('.panel', { hasText: '运行历史' }).locator('.el-select').first()
  await filterSelect.click()
  await page.locator('.el-select-dropdown:visible .el-select-dropdown__item', { hasText: '已采纳' }).click()
  await expect(page.locator('.req-run')).toHaveCount(0)
  await filterSelect.click()
  await page.locator('.el-select-dropdown:visible .el-select-dropdown__item', { hasText: '评审驳回' }).click()
  await expect(page.locator('.req-run')).toHaveCount(1)
  assertHealthy(health)
})

test('两种子 tab 互斥：自由编排能力不被需求模板污染', async ({ page }) => {
  const projectName = `E2E 流水线模式 ${stamp()}`
  await newProject(projectName)

  const health = await openPage(page, '/lab/pipeline')
  await switchProject(page, projectName)

  // 默认在需求模板子 tab：固定配置与空历史出现，自由编排整块不出现
  await expect(page.getByRole('button', { name: '开始生成' })).toBeVisible()
  await expect(page.getByRole('button', { name: '顺序执行' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: '预检生成步骤' })).toHaveCount(0)
  await expect(page.locator('.saved-entry-list')).toHaveCount(0)
  await expect(page.locator('.req-run-empty')).toContainText('当前项目还没有流水线运行')
  await expect(page.getByRole('button', { name: '开始生成' })).toBeDisabled()

  // 切到自由编排：原有步骤编辑与执行能力都在
  await switchToFreeMode(page)
  await expect(page.getByRole('button', { name: '预检生成步骤' })).toBeVisible()
  await expect(page.getByRole('button', { name: '顺序执行' })).toBeVisible()
  await expect(page.locator('.saved-entry-list')).toBeVisible()

  // 切回需求模板：自由编排整块消失
  await switchToRequirementMode(page)
  await expect(page.getByRole('button', { name: '顺序执行' })).toHaveCount(0)
  await expect(page.locator('.saved-entry-list')).toHaveCount(0)
  assertHealthy(health)
})

test('需求文件/图片附件与目标版本随流水线一并解析，采纳后用例带版本号', async ({ page }) => {
  const projectName = `E2E 流水线附件 ${stamp()}`
  const projectId = await newProject(projectName)
  const versionCode = `vE2E-${Date.now()}`
  const version = data(await api('POST', '/project-versions', {
    projectId,
    versionCode,
    name: 'E2E 流水线版本',
  }))
  expect(version?.id, '创建项目版本失败').toBeGreaterThan(0)
  const requirementTitle = `附件版本需求 ${stamp()}`
  const req = data(await api('POST', '/requirements', {
    projectId,
    title: requirementTitle,
    content: '对账文件每日凌晨生成，差异超过阈值告警。',
    priority: 'P1',
    tags: '对账,附件',
    status: 'approved',
    versionId: version.id,
  }))
  const requirementId: number = req.id

  // 走与界面同一个业务附件接口播种：一个文本文档、一张图片
  const uploadUrl =
    `${API}/attachments?ownerType=requirement&ownerId=${requirementId}&projectId=${projectId}`
  const docResp = await page.request.post(uploadUrl, {
    multipart: {
      files: {
        name: '需求规格.txt',
        mimeType: 'text/plain',
        buffer: Buffer.from('附件专属标记-E2E：对账文件每日凌晨生成并落盘，差异需人工复核'),
      },
    },
  })
  expect(docResp.ok(), '文档附件上传失败').toBeTruthy()
  const imgResp = await page.request.post(uploadUrl, {
    multipart: {
      files: { name: '界面截图.png', mimeType: 'image/png', buffer: PNG },
    },
  })
  expect(imgResp.ok(), '图片附件上传失败').toBeTruthy()

  const health = await openPage(page, '/lab/pipeline')
  await switchProject(page, projectName)
  await switchToRequirementMode(page)

  // 选需求后：附件计数提示出现，目标版本默认带出需求所属版本
  const requirementItem = page
    .locator('.el-form-item')
    .filter({ has: page.getByText('需求', { exact: true }) })
  await requirementItem.locator('.el-select').click()
  await page
    .locator('.el-select-dropdown:visible .el-select-dropdown__item', { hasText: requirementTitle })
    .click()
  const attachmentItem = page
    .locator('.el-form-item')
    .filter({ has: page.getByText('需求附件', { exact: true }) })
  await expect(attachmentItem).toContainText('1 个文件附件、1 个图片附件')
  const versionItem = page
    .locator('.el-form-item')
    .filter({ has: page.getByText('目标版本', { exact: true }) })
  await expect(versionItem).toContainText(versionCode)

  await page.getByRole('button', { name: '开始生成' }).click()
  await expect(page.locator('.req-run').first()).toContainText('待审核', { timeout: 120_000 })

  // 运行卡片与详情头部带版本，详情给出附件已纳入解析的凭据
  await expect(page.locator('.req-run__meta').first()).toContainText(versionCode)
  await expect(page.locator('.req-detail__head')).toContainText(versionCode)
  const evidence = page.locator('.el-alert', { hasText: '需求附件已一并纳入解析' })
  await expect(evidence).toBeVisible()
  await expect(evidence).toContainText('文件 1 个、图片 1 个')

  // 评审通过并采纳
  await page.getByRole('button', { name: '评审通过' }).click()
  const reviewBox = page.locator('.el-message-box:visible')
  await reviewBox.getByRole('button', { name: '通过' }).click()
  await expect(page.getByRole('button', { name: '采纳为正式资产' })).toBeVisible({ timeout: 30_000 })
  await page.getByRole('button', { name: '采纳为正式资产' }).click()
  const adoptBox = page.locator('.el-message-box:visible')
  await adoptBox.getByRole('button', { name: '采纳' }).click()
  await expect(page.locator('.req-detail__head').locator('.el-tag', { hasText: '已采纳' })).toBeVisible({
    timeout: 30_000,
  })

  // 采纳的正式用例全部挂上目标版本
  const casesAfter = data(await api('GET', `/test-cases?projectId=${projectId}&pageSize=100`))
  expect(casesAfter.list, '采纳用例数与 mock 一致').toHaveLength(MOCK_CASE_COUNT)
  expect(
    casesAfter.list.every((c: any) => c.versionId === version.id),
    '每条用例都应继承流水线的目标版本',
  ).toBe(true)
  assertHealthy(health)
})

test('生成去重：疑似默认不勾可恢复、勾选子集采纳只落勾选条数、能力卡过程标签', async ({ page }) => {
  const projectName = `E2E 流水线去重 ${stamp()}`
  const projectId = await newProject(projectName)
  const requirementTitle = `去重需求 ${stamp()}`
  const requirementId = await newRequirement(projectId, requirementTitle)

  // 播种一条与 mock 首条用例同标题的库内基线，让流水线草稿精确命中「疑似重复」
  const seedTitle = '验证码登录-正常场景-输入有效验证码'
  const seed = data(await api('POST', '/test-cases', {
    projectId,
    requirementId,
    title: seedTitle,
    caseType: 'functional',
    priority: 'P0',
  }))
  expect(seed?.id, '播种基线用例失败').toBeGreaterThan(0)

  // 直接走 API 播种待审核运行（与「驳回」用例同款，避开多次 UI 发起的时序抖动）
  const run = data(await api('POST', '/lab/pipeline/runs', {
    projectId,
    requirementId,
    gateMode: 'warn',
  }))
  expect(run?.status, '播种运行应进入待审核').toBe('awaiting_review')

  const health = await openPage(page, '/lab/pipeline')
  await switchProject(page, projectName)
  await switchToRequirementMode(page)

  // 发起表单新增「去重口径」下拉（默认跟随功能点配置）
  await expect(
    page.locator('.el-form-item').filter({ has: page.getByText('去重口径', { exact: true }) }),
  ).toBeVisible()

  // 选中播种的运行，等详情渲染
  await expect(page.locator('.req-run')).toHaveCount(1)
  await page.locator('.req-run').first().click()
  await expect(page.locator('.req-detail__head')).toContainText('待审核')

  // 生成去重结论块：命中库内基线
  const dedupBlock = page.locator('.req-block', { hasText: '生成去重' })
  await expect(dedupBlock).toBeVisible()
  await expect(dedupBlock).toContainText('命中')

  // 草稿表：命中行带「疑似重复」标记；待审核阶段仍只读、无勾选列
  const draftPanel = page.locator('.el-collapse-item').filter({ hasText: '用例草稿' })
  await expect(draftPanel.locator('.el-table__row')).toHaveCount(MOCK_CASE_COUNT)
  const suspectRow = draftPanel.locator('.el-table__row').filter({ hasText: '疑似重复' })
  await expect(suspectRow).toHaveCount(1)
  // 待审核阶段只读：表头没有全选框（勾选列仅在评审通过后可采纳时出现）
  await expect(draftPanel.locator('.el-table__header-wrapper .el-checkbox')).toHaveCount(0)

  // 评审通过后出现逐条勾选：疑似默认不勾，其余默认勾
  await page.getByRole('button', { name: '评审通过' }).click()
  const reviewBox = page.locator('.el-message-box:visible')
  await reviewBox.getByRole('button', { name: '通过' }).click()

  const adoptBtn = page.getByRole('button', { name: '采纳为正式资产' })
  await expect(adoptBtn).toBeVisible({ timeout: 30_000 })
  await expect(adoptBtn).toContainText(`${MOCK_CASE_COUNT - 1}/${MOCK_CASE_COUNT} 条`)

  const suspectRowAfter = draftPanel.locator('.el-table__row').filter({ hasText: '疑似重复' })
  await expect.poll(async () =>
    suspectRowAfter.locator('.el-checkbox__input.is-checked').count(),
  ).toBe(0)
  await expect.poll(async () =>
    draftPanel.locator('.el-checkbox__input.is-checked').count(),
  ).toBe(MOCK_CASE_COUNT - 1)

  // 一键恢复 → 全部勾上；再反向取消 → 回到少一条
  await draftPanel.getByRole('button', { name: /一键恢复/ }).click()
  await expect(adoptBtn).toContainText(`${MOCK_CASE_COUNT}/${MOCK_CASE_COUNT} 条`)
  await draftPanel.getByRole('button', { name: '取消勾选疑似重复' }).click()
  await expect(adoptBtn).toContainText(`${MOCK_CASE_COUNT - 1}/${MOCK_CASE_COUNT} 条`)

  // 采纳：只落 7 条 AI 用例（疑似那条不采纳）
  await adoptBtn.click()
  const adoptBox = page.locator('.el-message-box:visible')
  await expect(adoptBox).toContainText(`本次采纳用例 ${MOCK_CASE_COUNT - 1} 条`)
  await adoptBox.getByRole('button', { name: '采纳' }).click()
  await expect(
    page.locator('.req-detail__head').locator('.el-tag', { hasText: '已采纳' }),
  ).toBeVisible({ timeout: 30_000 })

  const casesAfter = data(await api('GET', `/test-cases?projectId=${projectId}&pageSize=100`))
  const aiCases = casesAfter.list.filter((c: any) => c.source === 'ai_generated')
  expect(aiCases, '只采纳勾选的 7 条').toHaveLength(MOCK_CASE_COUNT - 1)
  expect(casesAfter.list, '基线 1 条 + 采纳 7 条').toHaveLength(MOCK_CASE_COUNT)

  // 能力卡过程标签：用例生成带「输出校验/生成去重」，用例评审带「覆盖评审」
  await page.goto('/lab', { waitUntil: 'commit', timeout: 60_000 })
  await expect(page.locator('.page')).toBeVisible({ timeout: 60_000 })
  const genCard = page.locator('.lab-card[aria-label="用例生成"]')
  await expect(genCard).toBeVisible({ timeout: 30_000 })
  await expect(genCard).toContainText('生成去重')
  await expect(genCard).toContainText('输出校验')
  await expect(page.locator('.lab-card[aria-label="用例评审"]')).toContainText('覆盖评审')
  assertHealthy(health)
})
