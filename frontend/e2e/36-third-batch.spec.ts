/**
 * 第三批（产品完整性）回归：
 *   B1 用例详情提供执行证据入口；
 *   B2 报告生成可选章节模板；
 *   B3 追溯页提供功能点覆盖页签；
 *   C1 数据库脚本页统一说明非关系库语法（MongoDB / Redis / ES / InfluxQL / CQL）；
 *   C2 执行环境 DB 类型标注检查点真实支持范围。
 * 全程隔离后端 + 临时库，不碰正式 8760。
 */
import { expect, test } from '@playwright/test'
import { api, assertHealthy, attachHealth, data, getSeed, open } from './helpers'

test.use({ navigationTimeout: 60_000, actionTimeout: 60_000 })

test('用例详情：执行证据入口可打开抽屉', async ({ page }) => {
  const seed = await getSeed()
  const created = data(await api('POST', '/test-cases', {
    projectId: seed.projectId,
    title: `E2E 证据入口 ${Date.now()}`,
    caseType: 'functional',
    priority: 'P2',
    expectedResult: '页面正常打开',
    steps: [{ action: '打开页面', expected: '' }],
  }))
  expect(created?.id, '创建用例失败').toBeGreaterThan(0)
  const project = data(await api('GET', `/projects/${seed.projectId}`))

  // 全量串行时当前项目可能停在别的用例创建的项目上，先切回用例所属项目再深链
  const health = await open(page, '/test-cases')
  await page.locator('.project-switcher__select').click()
  await page.locator('.el-select-dropdown__item', { hasText: project.name }).click()
  await page.goto(`/test-cases/${created.id}`)
  await expect(page.getByText('执行证据', { exact: true }).first()).toBeVisible()
  await page.getByRole('button', { name: '查看执行证据' }).click()
  const drawer = page.locator('.el-drawer').last()
  await expect(drawer).toBeVisible()
  await expect(drawer).toContainText('执行证据')
  assertHealthy(health)
})

test('报告页：生成弹窗可选章节模板', async ({ page }) => {
  const health = await open(page, '/reports')
  await page.getByRole('button', { name: '按实时数据生成' }).click()
  const dialog = page.locator('.el-dialog', { hasText: '按实时数据生成报告' })
  await expect(dialog).toBeVisible()
  await expect(dialog).toContainText('章节模板')
  assertHealthy(health)
})

test('追溯页：功能点覆盖页签可打开', async ({ page }) => {
  const health = await open(page, '/traceability')
  await page.getByRole('tab', { name: '功能点覆盖' }).click()
  await expect(page.getByText('需求（含子节点）')).toBeVisible()
  await expect(page.getByText('覆盖结论')).toBeVisible()
  assertHealthy(health)
})

test('数据库脚本：非关系库语法说明与统一脚本库', async ({ page }) => {
  const health = await open(page, '/sql-scripts')
  await expect(page.locator('.db-script-tip')).toContainText('MongoDB')
  await expect(page.locator('.db-script-tip')).toContainText('InfluxQL')
  await expect(page.getByRole('tab', { name: /非关系型数据库/ })).toHaveCount(0)
  await page.getByRole('button', { name: '新建脚本' }).click()
  const dialog = page.locator('.el-dialog').last()
  await expect(dialog).toBeVisible()
  await expect(dialog).toContainText('MongoDB')
  await expect(dialog).toContainText('Redis 命令')
  assertHealthy(health)
})

test('执行环境：DB 类型标注检查点支持范围', async ({ page }) => {
  const health = attachHealth(page)
  await page.goto('/environments')
  await page.getByRole('button', { name: '新建环境' }).click()
  const dialog = page.locator('.el-drawer, .el-dialog').last()
  await expect(dialog).toBeVisible()
  await expect(dialog).toContainText('检查点查询支持')
  await expect(dialog).toContainText('Elasticsearch、Cassandra、InfluxDB')
  await expect(dialog).toContainText('MongoDB 与 Redis')
  assertHealthy(health)
})
