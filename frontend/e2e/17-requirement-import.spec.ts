/**
 * 四期专项 D：需求批量拆分导入（文档 → AI 拆多条 → 勾选批量采纳）。
 * 全链路走隔离后端 8762 + 本地 mock 模型（按提示词特征回吐三条需求），
 * 不烧云端额度、不碰正式库。
 */
import { expect, test } from '@playwright/test'
import { api, assertHealthy, attachHealth, data, getSeed, open } from './helpers'

const DOC = '登录需求：手机号 + 验证码登录；同一手机号 60 秒内只能发送一次验证码；连续 5 次错误锁定 15 分钟。'

test('文档批量拆分 → 勾选 → 采纳落库为草稿需求', async ({ page }) => {
  const seed = await getSeed()
  const unique = `E2E 拆分登录 ${Date.now()}`
  const health = await open(page, '/requirements')

  await page.getByRole('button', { name: '文档批量导入' }).click()
  const dialog = page.locator('.req-import-dialog')
  await expect(dialog).toBeVisible()
  await expect(dialog).toContainText('AI 只产出拆分建议')

  await dialog.locator('.req-import-text textarea').fill(`${DOC}\n${unique}`)
  await dialog.getByRole('button', { name: '开始拆分' }).click()

  const table = dialog.locator('.req-import-table')
  await expect(table).toBeVisible({ timeout: 20_000 })
  const rows = table.locator('.el-table__body-wrapper tbody tr')
  await expect(rows).toHaveCount(3)

  // 逐行勾选（表头全选在 Element Plus 下点 label 不总是触发，逐行更稳）
  const rowChecks = table.locator('.el-table__body-wrapper tbody tr .el-checkbox')
  for (let index = 0; index < 3; index += 1) {
    await rowChecks.nth(index).click()
  }
  const adoptButton = dialog.getByRole('button', { name: /采纳 \d+ 条/ })
  await expect(adoptButton).toContainText('采纳 3 条')
  await adoptButton.click()

  await expect(page.locator('.el-message', { hasText: '已采纳 3 条需求' })).toBeVisible({
    timeout: 20_000,
  })

  const listed = data(await api(
    'GET',
    `/requirements?projectId=${seed.projectId}&pageSize=50&keyword=${encodeURIComponent('手机号验证码登录')}`,
  ))
  const hit = (listed?.list ?? []).find((item: any) => item.title === '手机号验证码登录')
  expect(hit, '拆分出的需求应已落库').toBeTruthy()
  expect(hit.source).toBe('ai')
  expect(hit.status).toBe('draft')
  expect(String(hit.reqNo)).toMatch(/^REQ-/)
  assertHealthy(health)
})

test('同一文档重复导入被识别，已采纳条目自动跳过', async ({ page }) => {
  const seed = await getSeed()
  const doc = `${DOC}\n重复导入校验 ${Date.now()}`
  const splitResponse = await api('POST', '/requirements/import/split', {
    projectId: seed.projectId,
    text: doc,
    fileName: '登录需求.md',
  })
  expect(splitResponse.code, `首次拆分失败：${splitResponse.message}`).toBe(200000)
  const first = data(splitResponse)
  expect(first.generated).toBe(true)
  expect(first.items).toHaveLength(3)

  const adopted = data(await api('POST', '/requirements/import/adopt', {
    projectId: seed.projectId,
    items: first.items,
    importId: first.importId,
    fingerprint: first.fingerprint,
  }))
  expect(adopted.created).toBe(3)

  const again = data(await api('POST', '/requirements/import/split', {
    projectId: seed.projectId,
    text: doc,
  }))
  expect(again.duplicated, '同一文档应标记为重复导入').toBe(true)
  expect(again.message).toContain('已按当前参数重新拆出')

  const second = data(await api('POST', '/requirements/import/adopt', {
    projectId: seed.projectId,
    items: again.items,
    importId: again.importId,
    fingerprint: again.fingerprint,
  }))
  expect(second.created, '重复条目不应再次落库').toBe(0)
  expect(second.skipped).toBe(3)

  const health = await open(page, '/requirements')
  await page.getByRole('button', { name: '文档批量导入' }).click()
  await expect(page.locator('.req-import-dialog')).toContainText('已采纳的条目会自动跳过')
  assertHealthy(health)
})

test('空文档直接提示，不发起拆分', async ({ page }) => {
  const health = await open(page, '/requirements')
  await page.getByRole('button', { name: '文档批量导入' }).click()
  const dialog = page.locator('.req-import-dialog')
  await dialog.getByRole('button', { name: '开始拆分' }).click()
  await expect(page.locator('.el-message', { hasText: '请先粘贴需求文档，或上传文档/截图' })).toBeVisible()
  await expect(dialog.locator('.req-import-table')).toHaveCount(0)
  assertHealthy(health)
})

test('手工单标签已通过需求可按标签→标题自动建成测试节点', async ({ page }) => {
  const seed = await getSeed()
  const stamp = Date.now()
  const tag = `自动创建标签-${stamp}`
  const title = `手工需求-${stamp}`
  const requirement = data(await api('POST', '/requirements', {
    projectId: seed.projectId,
    title,
    status: 'approved',
    source: '手工录入',
    tags: tag,
  }))
  expect(requirement.id).toBeTruthy()

  const health = await open(page, `/assets/nodes?projectId=${seed.projectId}`)
  await expect(page.getByRole('heading', { name: '测试节点层级', exact: true })).toBeVisible()
  await page.getByRole('button', { name: '按需求自动创建' }).click()
  await expect(page.locator('.el-message', { hasText: '已按需求补全测试节点' })).toBeVisible({ timeout: 20_000 })
  await expect(page.locator('.module-tree')).toContainText(tag)
  await expect(page.locator('.module-tree')).toContainText(title)

  const linked = data(await api('GET', `/requirements/${requirement.id}?projectId=${seed.projectId}`))
  expect(linked.modulePath).toBe(`${tag}/${title}`)
  assertHealthy(health)
})

test('测试节点层级：单个与批量删除级联空目录，子树有数据时拒绝', async ({ page }) => {
  const stamp = Date.now()
  const project = data(await api('POST', '/projects', {
    name: `E2E 删除校验 ${stamp}`,
    code: `E2E-DEL-${stamp}`,
  }))
  const add = async (name: string, parentId?: number) => data(await api('POST', '/modules', {
    projectId: project.id,
    name,
    nodeType: parentId ? 'feature' : 'module',
    parentId,
  }))
  const rootA = await add(`删除A-${stamp}`)
  await add(`删除A子-${stamp}`, rootA.id)
  const rootB = await add(`删除B-${stamp}`)
  await add(`删除B子-${stamp}`, rootB.id)
  const rootC = await add(`删除C-${stamp}`)
  const leafC = await add(`删除C子-${stamp}`, rootC.id)
  const rootD = await add(`删除D-${stamp}`)
  await add(`删除D子-${stamp}`, rootD.id)
  await api('POST', '/test-cases', {
    projectId: project.id,
    title: `删除保护用例-${stamp}`,
    moduleId: leafC.id,
    caseType: 'ui',
    priority: 'P2',
  })

  const health = await open(page, `/assets/nodes?projectId=${project.id}`)
  await expect(page.getByRole('heading', { name: '测试节点层级', exact: true })).toBeVisible()

  const rowA = page.locator('.module-tree__row', { hasText: `删除A-${stamp}` })
  const rowB = page.locator('.module-tree__row', { hasText: `删除B-${stamp}` })
  await rowA.locator('.module-tree__check').click()
  await rowB.locator('.module-tree__check').click()
  const batchButton = page.getByRole('button', { name: /批量删除（2）/ })
  await expect(batchButton).toBeEnabled()
  await batchButton.click()
  await page.locator('.el-message-box').getByRole('button', { name: '确定' }).click()
  await expect(page.locator('.el-message', { hasText: '已删除 4 个节点' })).toBeVisible({
    timeout: 20_000,
  })
  await expect(page.locator('.module-tree')).not.toContainText(`删除A-${stamp}`)
  await expect(page.locator('.module-tree')).not.toContainText(`删除B-${stamp}`)

  await page.locator('.module-tree__name', { hasText: `删除C子-${stamp}` }).click()
  await page.locator('.module-detail').getByRole('button', { name: '删除', exact: true }).click()
  await page.locator('.el-message-box').getByRole('button', { name: '确定' }).click()
  await expect(page.locator('.el-message', { hasText: '无法删除' })).toBeVisible({ timeout: 20_000 })
  await expect(page.locator('.module-tree')).toContainText(`删除C子-${stamp}`)

  await page.locator('.module-tree__name', { hasText: `删除D-${stamp}` }).click()
  await page.locator('.module-detail').getByRole('button', { name: '删除', exact: true }).click()
  await page.locator('.el-message-box').getByRole('button', { name: '确定' }).click()
  await expect(page.locator('.el-message', { hasText: '已删除 2 个节点' })).toBeVisible({
    timeout: 20_000,
  })
  await expect(page.locator('.module-tree')).not.toContainText(`删除D-${stamp}`)
  assertHealthy(health)
})

test('层级角色名增减驱动层级类型与测试节点AI能力全局配置', async ({ page }) => {
  const stamp = Date.now()
  const configs = data(await api('GET', '/settings/config'))
  const original = (configs as Array<{ key: string; value: string }>)
    .find((item) => item.key === 'module.default_types')?.value || 'module,submodule,feature'
  const project = data(await api('POST', '/projects', {
    name: `E2E 动态层级 ${stamp}`,
    code: `E2E-DYN-${stamp}`,
  }))
  const roles = ['模块', '子模块', '功能', '场景']
  await api('PUT', '/settings/config', {
    items: [{ key: 'module.default_types', value: roles.join(',') }],
  })
  const health = attachHealth(page)
  try {
    let parent: number | null = null
    for (let index = 0; index < roles.length; index += 1) {
      const body: Record<string, unknown> = {
        projectId: project.id, name: `动态L${index + 1}`, nodeType: roles[index],
      }
      if (parent) body.parentId = parent
      const created = data(await api('POST', '/modules', body))
      expect(created.nodeType, `第 ${index + 1} 层角色应落库`).toBe(roles[index])
      parent = created.id
    }
    const tooDeep = await api('POST', '/modules', {
      projectId: project.id, name: '动态L5', parentId: parent,
    })
    expect(tooDeep.code, '超过配置层级应被拒绝').toBe(140105)

    await page.goto(`/assets/nodes?projectId=${project.id}`)
    await expect(page.getByRole('heading', { name: '测试节点层级', exact: true })).toBeVisible()
    await page.getByRole('button', { name: '新增节点' }).click()
    const dialog = page.locator('.el-dialog:visible').last()
    await dialog.locator('.el-form-item', { hasText: '层级类型' }).locator('.el-select').click()
    await expect(page.locator('.el-select-dropdown:visible').last()).toContainText('场景')
    await page.keyboard.press('Escape')
    await dialog.getByRole('button', { name: '取消' }).click()

    await page.getByRole('button', { name: '测试节点AI能力' }).click()
    await expect(page.getByRole('tab', { name: '测试节点AI能力' })).toHaveClass(/is-active/)
    await page.locator('.el-collapse-item__header', { hasText: '场景' }).click()
    await page.locator('.el-collapse-item').nth(3)
      .locator('.node-cap-row', { hasText: '用例生成' }).locator('.el-switch').click()
    await page.getByRole('button', { name: '保存全局能力' }).click()
    await expect(page.locator('.el-message', { hasText: '已保存' })).toBeVisible({ timeout: 20_000 })

    const saved = data(await api('GET', '/modules/role-capabilities'))
    // 角色未显式配置时默认全开：页面开关初始为开，这里显式关掉「用例生成」并保存，
    // 保存后应从启用列表消失，其余能力仍在列表里
    const savedBindings: string[] = saved.bindings['场景'] ?? []
    expect(savedBindings).not.toContain('case_generation')
    expect(savedBindings.length).toBeGreaterThan(0)

    await page.getByRole('button', { name: '前往测试节点层级' }).click()
    await expect(page).toHaveURL(/\/assets\/nodes/)
  } finally {
    await api('PUT', '/settings/config', {
      items: [{ key: 'module.default_types', value: original }],
    })
    await api('PUT', '/modules/role-capabilities', { bindings: {} })
  }
  assertHealthy(health)
})
