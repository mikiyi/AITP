/**
 * 自由编排专项：已保存编排的状态与归档、步骤表单按能力字段类型渲染。
 *
 * 覆盖：
 *   1) 草稿 / 已发布标签与操作差异，归档确认后落「已归档」且锁定载入，
 *      已归档可在状态筛选里找回，编辑接口拒绝终态；
 *   2) 步骤表单把「用例类型 / 项目名称 / 生成条数」渲染成多选、可下拉可输入、
 *      数字输入，而不是清一色文本框；下拉支持输入自定义值。
 * 全程隔离后端 + 本地 mock 模型，不碰正式 8760。
 */
import { expect, test } from '@playwright/test'
import { api, assertHealthy, attachHealth, data } from './helpers'

function stamp(): string {
  return `${Date.now()}-${Math.floor(Math.random() * 1000)}`
}

test.describe.configure({ timeout: 120_000 })

test('已保存编排：草稿/已发布标签与归档终态，可在「已归档」筛选找回', async ({ page }) => {
  const health = attachHealth(page)
  const token = stamp()
  const draftName = `E2E 编排草稿 ${token}`
  const draftCode = `E2E-ORCH-DRAFT-${token}`
  const publishedName = `E2E 编排已发布 ${token}`
  const publishedCode = `E2E-ORCH-PUB-${token}`

  const draft = data(await api('POST', '/workbench/entries', {
    code: draftCode,
    name: draftName,
    capability: 'case_generation',
    workflow: [{ capability: 'case_generation', name: '用例生成', variables: { requirement: '登录流程' } }],
  }))
  expect(draft?.id, '创建草稿编排失败').toBeGreaterThan(0)
  const published = data(await api('POST', '/workbench/entries', {
    code: publishedCode,
    name: publishedName,
    capability: 'case_generation',
    workflow: [{ capability: 'case_generation', name: '用例生成', variables: { requirement: '注册流程' } }],
  }))
  await api('POST', `/workbench/entries/${published.id}/publish`)

  await page.goto('/lab/pipeline?mode=free', { waitUntil: 'commit', timeout: 60_000 })
  await expect(page.locator('.page')).toBeVisible({ timeout: 90_000 })

  // 草稿：标签明确、可载入/发布/归档
  const draftRow = page.locator('.saved-entry').filter({ hasText: draftName })
  await expect(draftRow).toBeVisible()
  await expect(draftRow.locator('.el-tag').first()).toHaveText('草稿')
  await expect(draftRow.getByRole('button', { name: '载入' })).toBeEnabled()
  await expect(draftRow.getByRole('button', { name: '发布' })).toBeVisible()
  await expect(draftRow.getByRole('button', { name: '归档' })).toBeVisible()

  // 已发布：标签明确，锁定载入/发布，但仍可归档
  const publishedRow = page.locator('.saved-entry').filter({ hasText: publishedName })
  await expect(publishedRow).toBeVisible()
  await expect(publishedRow.locator('.el-tag').first()).toHaveText('已发布')
  await expect(publishedRow.getByRole('button', { name: '载入' })).toBeDisabled()
  await expect(publishedRow.getByRole('button', { name: '发布' })).toHaveCount(0)
  await expect(publishedRow.getByRole('button', { name: '归档' })).toBeVisible()

  // 归档草稿：二次确认后状态翻转，载入被锁、归档入口消失
  await draftRow.getByRole('button', { name: '归档' }).click()
  const confirmBox = page.locator('.el-message-box:visible')
  await expect(confirmBox).toContainText('归档编排')
  await confirmBox.getByRole('button', { name: '归档' }).click()
  const archivedRow = page.locator('.saved-entry').filter({ hasText: draftName })
  await expect(archivedRow.locator('.el-tag').first()).toHaveText('已归档', { timeout: 15_000 })
  await expect(archivedRow.getByRole('button', { name: '载入' })).toBeDisabled()
  await expect(archivedRow.getByRole('button', { name: '归档' })).toHaveCount(0)

  // 后端状态：已归档，且编辑接口按终态拒绝
  const listed = data(await api('GET', `/workbench/entries?keyword=${draftCode}&pageSize=100`))
  expect(listed.list[0]?.status, '归档状态未落库').toBe('archived')
  const blocked = await api('PUT', `/workbench/entries/${draft.id}`, { name: '试图改名' })
  expect(blocked.code, '已归档编排不应允许编辑').toBe(140105)

  // 状态筛选「已归档」能找回，已发布被过滤掉
  const statusSelect = page.locator('.saved-panel__filters .el-select').first()
  await statusSelect.click()
  await page.locator('.el-select-dropdown:visible .el-select-dropdown__item', { hasText: '已归档' }).click()
  await expect(page.locator('.saved-entry').filter({ hasText: draftName })).toBeVisible()
  await expect(page.locator('.saved-entry').filter({ hasText: publishedName })).toHaveCount(0)

  // 已发布编排同样可归档
  await statusSelect.click()
  await page.locator('.el-select-dropdown:visible .el-select-dropdown__item', { hasText: '已发布' }).click()
  const publishedAgain = page.locator('.saved-entry').filter({ hasText: publishedName })
  await expect(publishedAgain).toBeVisible()
  await publishedAgain.getByRole('button', { name: '归档' }).click()
  await expect(page.locator('.el-message-box:visible')).toContainText('归档编排')
  await page.locator('.el-message-box:visible').getByRole('button', { name: '归档' }).click()
  await expect.poll(async () =>
    data(await api('GET', `/workbench/entries?keyword=${publishedCode}&pageSize=100`)).list[0]?.status,
  ).toBe('archived')
  assertHealthy(health)
})

test('步骤表单按能力字段类型渲染：多选、可下拉可输入、数字输入', async ({ page }) => {
  const health = attachHealth(page)
  await page.goto('/lab/pipeline?mode=free', { waitUntil: 'commit', timeout: 60_000 })
  await expect(page.locator('.page')).toBeVisible({ timeout: 90_000 })
  await page.waitForLoadState('networkidle')

  await page.getByRole('button', { name: '添加步骤' }).click()
  const card = page.locator('.step-card').first()
  await card.locator('.el-select').first().click()
  await page.locator('.el-select-dropdown:visible .el-select-dropdown__item', { hasText: '用例生成' }).click()

  // 用例类型：多选下拉（默认带已选 tag），不再是逗号分隔文本框
  const typeItem = card.locator('.el-form-item').filter({ has: page.getByText('用例类型', { exact: true }) })
  await expect(typeItem.locator('.el-select')).toBeVisible()
  await expect(typeItem).toContainText('功能测试')
  expect(await typeItem.locator('.el-select .el-tag').count(), '默认应带出常用用例类型').toBeGreaterThan(0)
  expect(await typeItem.locator('input[placeholder*="functional"]').count(), '不应再是文本框').toBe(0)

  // 用例类型支持输入自定义值：候选浮层出现自定义项，回车后折叠计数 +1
  await expect(typeItem).toContainText('+ 3')
  await typeItem.locator('.el-select').click()
  await typeItem.locator('input').first().fill('兼容性测试')
  await expect(page.locator('.el-select__popper:visible').last()).toContainText('兼容性测试')
  await page.keyboard.press('Enter')
  await expect(typeItem).toContainText('+ 4')
  await page.keyboard.press('Escape')

  // 项目名称：可下拉候选，也可直接输入新名称
  const projectItem = card.locator('.el-form-item').filter({ has: page.getByText('项目名称', { exact: true }) })
  const projectInput = projectItem.locator('input').first()
  await expect(projectItem.locator('.el-autocomplete')).toBeVisible()
  await projectInput.click()
  await expect(page.locator('.el-autocomplete-suggestion__list li').first()).toBeVisible()
  await projectInput.fill('E2E 自定义项目')
  await expect(projectInput).toHaveValue('E2E 自定义项目')

  // 生成条数：数字输入；需求原文：多行文本框
  const countItem = card.locator('.el-form-item').filter({ has: page.getByText('生成条数', { exact: true }) })
  await expect(countItem.locator('input')).toHaveAttribute('type', 'number')
  const requirementItem = card.locator('.el-form-item').filter({ has: page.getByText('需求原文', { exact: true }) })
  await expect(requirementItem.locator('textarea')).toBeVisible()

  // 单下拉与联动：自动化脚本的目标类型选接口后，框架候选切到 Requests
  await page.getByRole('button', { name: '添加步骤' }).click()
  const scriptCard = page.locator('.step-card').nth(1)
  await scriptCard.locator('.el-select').first().click()
  await page.locator('.el-select-dropdown:visible .el-select-dropdown__item', { hasText: '自动化脚本生成' }).click()
  const targetItem = scriptCard.locator('.el-form-item').filter({ has: page.getByText('目标类型', { exact: true }) })
  await expect(targetItem.locator('.el-select')).toBeVisible()
  await targetItem.locator('.el-select').click()
  await page.locator('.el-select-dropdown:visible .el-select-dropdown__item')
    .filter({ hasText: /^接口$/ }).click()
  const frameworkItem = scriptCard.locator('.el-form-item')
    .filter({ has: page.getByText('自动化框架', { exact: true }) })
  await frameworkItem.locator('.el-select').click()
  await expect(page.locator('.el-select-dropdown:visible .el-select-dropdown__item', { hasText: 'Requests' }))
    .toBeVisible()
  assertHealthy(health)
})