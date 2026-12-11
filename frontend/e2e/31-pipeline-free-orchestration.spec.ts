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
import type { Locator, Page } from '@playwright/test'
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

/**
 * 在指定步骤卡片里选能力：只认「最新弹出的那个下拉浮层」。
 * 连续开两个步骤时，前一个浮层还在收起动画里，`:visible` 会同时命中它，
 * 于是点到的其实是已选项（is-selected）并被判为不可见——这里用 last() 收口。
 */
async function pickCapability(page: Page, card: Locator, label: string): Promise<void> {
  await card.locator('.el-select').first().click()
  const popper = page.locator('.el-select__popper:visible').last()
  await expect(popper).toBeVisible()
  await popper.locator('.el-select-dropdown__item', { hasText: label }).first().click()
}

/** 自由编排加一个用例生成步骤并填好必填项，供执行类用例复用。 */
async function addCaseStep(page: Page): Promise<void> {
  await page.waitForLoadState('networkidle')
  await page.getByRole('button', { name: '添加步骤' }).click()
  const card = page.locator('.step-card').first()
  await pickCapability(page, card, '用例生成')
  const requirementItem = card.locator('.el-form-item').filter({ has: page.getByText('需求原文', { exact: true }) })
  await requirementItem.locator('textarea').fill('支付回调重复推送要保证只入账一次')
  const projectItem = card.locator('.el-form-item').filter({ has: page.getByText('项目名称', { exact: true }) })
  await projectItem.locator('input').first().fill('E2E 接力项目')
  await page.keyboard.press('Escape')
}

test('顺序执行走异步任务：按步数显示进度，结束后渲染轨迹', async ({ page }) => {
  const health = attachHealth(page)
  let compositeBody: any = null
  let release = false
  await page.route('**/lab/composite/run*', (route) => {
    compositeBody = route.request().postDataJSON()
    return route.fulfill({ json: { code: 200000, data: { queued: true, task: { id: 9101 } } } })
  })
  await page.route('**/tasks/9101*', (route) => {
    const base = {
      id: 9101, kind: 'composite.run', kindLabel: '多入口顺序执行', title: 'E2E 顺序执行',
      priority: 70, attempts: 1, maxAttempts: 1, payload: {}, errorMessage: '',
      startedAt: null, finishedAt: null, createdAt: '', updatedAt: '',
    }
    const payload = release
      ? {
          ...base, status: 'success', statusLabel: '成功', progress: 100, cancelRequested: false,
          result: {
            parentTaskId: 8101,
            sessionId: null,
            status: 'success',
            steps: [{
              order: 1, capability: 'case_generation', label: '用例生成', stepName: '用例生成',
              status: 'success', recordId: 301, model: 'mock', latencyMs: 10, summary: '已生成用例',
            }],
            records: [301],
            parentRecordId: 300,
            output: '## 异步产出\n支付回调需保证幂等。',
            errorMessage: '',
          },
        }
      : {
          ...base, status: 'running', statusLabel: '执行中', progress: 50, cancelRequested: false, result: {},
        }
    return route.fulfill({ json: { code: 200000, data: payload } })
  })

  await page.goto('/lab/pipeline?mode=free', { waitUntil: 'commit', timeout: 60_000 })
  await expect(page.locator('.page')).toBeVisible({ timeout: 90_000 })
  await addCaseStep(page)
  await page.getByRole('button', { name: '顺序执行' }).click()

  // 异步范式：请求带 async，拿任务号后按步数推进进度
  await expect.poll(() => compositeBody?.async, { timeout: 15_000 }).toBe(true)
  expect(compositeBody?.chain, '默认开启接力执行').toBe(true)
  await expect(page.getByText('已完成 50%')).toBeVisible({ timeout: 20_000 })

  release = true
  await expect(page.getByText('## 异步产出')).toBeVisible({ timeout: 20_000 })
  await expect(page.getByText('流水线执行完成')).toBeVisible()
  assertHealthy(health)
})

test('停止顺序执行按任务号取消，不再走全局取消', async ({ page }) => {
  const health = attachHealth(page)
  let cancelUrl = ''
  let globalCancel = 0
  await page.route('**/lab/composite/run*', (route) =>
    route.fulfill({ json: { code: 200000, data: { queued: true, task: { id: 9102 } } } }))
  await page.route('**/lab/composite/cancel*', (route) => {
    globalCancel += 1
    return route.fulfill({ json: { code: 200000, data: { cancelled: 1 } } })
  })
  await page.route('**/tasks/9102/cancel*', (route) => {
    cancelUrl = route.request().url()
    return route.fulfill({
      json: {
        code: 200000,
        data: { id: 9102, status: 'cancelled', cancelRequested: true, progress: 50 },
      },
    })
  })
  await page.route('**/tasks/9102*', (route) =>
    route.fulfill({
      json: {
        code: 200000,
        data: {
          id: 9102, kind: 'composite.run', kindLabel: '多入口顺序执行', title: 'E2E 顺序执行',
          status: 'running', statusLabel: '执行中', priority: 70, attempts: 1, maxAttempts: 1,
          progress: 50, cancelRequested: false, payload: {}, result: {}, errorMessage: '',
          startedAt: null, finishedAt: null, createdAt: '', updatedAt: '',
        },
      },
    }))

  await page.goto('/lab/pipeline?mode=free', { waitUntil: 'commit', timeout: 60_000 })
  await expect(page.locator('.page')).toBeVisible({ timeout: 90_000 })
  await addCaseStep(page)
  await page.getByRole('button', { name: '顺序执行' }).click()
  await expect(page.getByRole('button', { name: '停止' })).toBeVisible({ timeout: 20_000 })
  await page.getByRole('button', { name: '停止' }).click()

  await expect.poll(() => cancelUrl, { timeout: 15_000 }).toContain('/tasks/9102/cancel')
  await expect(page.getByText('已请求停止，当前步骤跑完后结束')).toBeVisible()
  // 全局取消会把同机其它会话的顺序执行一起停掉，这里必须是 0
  expect(globalCancel, '不应回落到全局取消接口').toBe(0)
  assertHealthy(health)
})

/**
 * 造一个两步的草稿编排（用例生成 × 2，必填项已填），界面里「载入」即可直接执行。
 * 走编排而非逐步点「添加步骤」，是为了避开 Element Plus 下拉浮层复用导致的选择抖动。
 */
async function createTwoStepEntry(): Promise<{ id: number; name: string }> {
  const name = `E2E 重跑失败步 ${stamp()}`
  const created = data(await api('POST', '/workbench/entries', {
    code: `E2E-RETRY-${stamp()}`,
    name,
    capability: 'case_generation',
    workflow: [
      {
        capability: 'case_generation',
        name: '第 1 步 用例生成',
        variables: { requirement: '支付回调重复推送要保证只入账一次', projectName: 'E2E 重跑项目' },
      },
      {
        capability: 'case_generation',
        name: '第 2 步 用例生成',
        variables: { requirement: '重复推送不得重复入账', projectName: 'E2E 重跑项目' },
      },
    ],
  }))
  expect(created?.id, `创建重跑用编排失败：${JSON.stringify(created)}`).toBeGreaterThan(0)
  return { id: created.id, name }
}

test('只重跑失败步：复用上次成功步骤产出，只下发失败步', async ({ page }) => {
  const health = attachHealth(page)
  const bodies: any[] = []
  await page.route('**/lab/composite/run*', (route) => {
    bodies.push(route.request().postDataJSON())
    return route.fulfill({ json: { code: 200000, data: { queued: true, task: { id: 9104 } } } })
  })
  await page.route('**/tasks/9104*', (route) => {
    // 第一次执行第二步失败；点了「只重跑失败步」之后返回复用 + 补齐的成功结果
    const retried = bodies.length >= 2
    const base = {
      id: 9104, kind: 'composite.run', kindLabel: '多入口顺序执行', title: 'E2E 重跑失败步',
      priority: 70, attempts: 1, maxAttempts: 1, payload: {}, startedAt: null, finishedAt: null,
      createdAt: '', updatedAt: '', cancelRequested: false,
    }
    const firstStep = {
      order: 1, capability: 'case_generation', label: '用例生成', stepName: '用例生成',
      status: 'success', recordId: 301, taskId: 401,
      model: 'mock-case', modelLabel: 'E2E Mock（mock-case）', latencyMs: 12, summary: '第一步已生成',
    }
    const steps = retried
      ? [
          { ...firstStep, reused: true },
          {
            order: 2, capability: 'case_generation', label: '用例生成', stepName: '用例生成',
            status: 'success', recordId: 302, taskId: 402,
            model: 'mock-case', modelLabel: 'E2E Mock（mock-case）', latencyMs: 9, summary: '第二步补跑完成',
          },
        ]
      : [
          firstStep,
          {
            order: 2, capability: 'case_generation', label: '用例生成', stepName: '用例生成',
            status: 'failed', taskId: 402, errorMessage: '模型超时',
          },
        ]
    const payload = {
      ...base,
      status: retried ? 'success' : 'failed',
      statusLabel: retried ? '成功' : '失败',
      progress: 100,
      errorMessage: retried ? '' : '模型超时',
      result: {
        parentTaskId: 8104,
        sessionId: null,
        status: retried ? 'success' : 'failed',
        steps,
        records: retried ? [302] : [301],
        parentRecordId: 300,
        output: retried ? '【第一步】\n已生成\n\n【第二步】\n补跑完成' : '【第一步】\n已生成',
        errorMessage: retried ? '' : '模型超时',
      },
    }
    return route.fulfill({ json: { code: 200000, data: payload } })
  })

  const entry = await createTwoStepEntry()
  await page.goto('/lab/pipeline?mode=free', { waitUntil: 'commit', timeout: 60_000 })
  await expect(page.locator('.page')).toBeVisible({ timeout: 90_000 })
  const entryRow = page.locator('.saved-entry').filter({ hasText: entry.name })
  await expect(entryRow).toBeVisible({ timeout: 20_000 })
  await entryRow.getByRole('button', { name: '载入' }).click()
  await expect(page.locator('.step-card')).toHaveCount(2, { timeout: 20_000 })
  await page.getByRole('button', { name: '顺序执行' }).click()

  // 失败后给出重跑入口，模型列显示可读标签（档案名 + 模型）
  const retryButton = page.getByRole('button', { name: '只重跑失败步（1）' })
  await expect(retryButton).toBeVisible({ timeout: 30_000 })
  await expect(page.locator('.pipeline-layout')).toContainText('E2E Mock（mock-case）')

  await retryButton.click()
  // 只下发失败步：已成功的第 1 步由后端复用，请求带上一次父任务号
  await expect.poll(() => bodies.at(-1)?.retryOf, { timeout: 20_000 }).toBe(8104)
  await expect(page.locator('.el-table__row').filter({ hasText: '沿用上次' })).toHaveCount(1, { timeout: 20_000 })
  await expect(page.getByText('流水线执行完成')).toBeVisible()
  // 复用步骤不再消耗模型时间，耗时列写「沿用」而不是旧耗时
  await expect(page.locator('.pipeline-layout')).toContainText('沿用')
  assertHealthy(health)
})
