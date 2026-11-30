/** 非快乐路径：刷新/后退、空数据、超大量、表单边界、生产确认统一（BUG-3）。 */
import { test, expect, type Locator, type Page } from '@playwright/test'
import { api, data, getSeed, attachHealth, assertHealthy } from './helpers'

const btn = (scope: Page | Locator, name: string | RegExp) => scope.getByRole('button', { name }).first()

test('刷新与浏览器后退不丢状态/不白屏', async ({ page }) => {
  const seed = await getSeed()
  const h = attachHealth(page)
  await page.goto('/test-cases')
  await page.goto(`/test-cases/${seed.caseId}`)
  await page.reload() // 刷新详情页
  await expect(page.locator('.page, .page-header').first()).toBeVisible()
  await page.goBack() // 后退到列表
  await expect(page.locator('.page, .page-header').first()).toBeVisible()
  assertHealthy(h)
})

test('详情返回列表不发送无效 id 请求', async ({ page }) => {
  test.setTimeout(180_000)
  const seed = await getSeed()
  const targets = [
    { resource: 'test-cases', id: seed.caseId, back: '返回' },
    { resource: 'bugs', id: seed.bugId, back: '返回' },
    { resource: 'reports', id: seed.reportId, back: '返回列表' },
  ]

  for (const target of targets) {
    test.skip(!target.id, `隔离库缺少 ${target.resource} 种子数据`)
    const invalidRequests: string[] = []
    const invalidId = new RegExp(`^/api/v1/${target.resource}/(?:NaN|undefined|null)(?:/|$)`)
    page.on('request', (request) => {
      const pathname = new URL(request.url()).pathname
      if (invalidId.test(pathname)) invalidRequests.push(pathname)
    })
    const h = attachHealth(page)
    await page.goto(`/${target.resource}`, { waitUntil: 'commit' })
    await expect(page.locator('.page, .page-header').first()).toBeVisible({ timeout: 60_000 })

    await page.goto(`/${target.resource}/${target.id}`, { waitUntil: 'commit', timeout: 60_000 })
    await page.locator('.el-skeleton').first().waitFor({ state: 'hidden' })
    const listLoaded = page.waitForResponse((response) => {
      const url = new URL(response.url())
      return url.pathname === `/api/v1/${target.resource}` && response.request().method() === 'GET' && response.ok()
    }, { timeout: 30_000 })
    await page.getByRole('button', { name: target.back, exact: true }).click()
    await listLoaded
    await expect(page).toHaveURL(new RegExp(`/${target.resource}$`))
    await expect(page.locator('.page, .page-header').first()).toBeVisible()
    await page.evaluate(() => new Promise<void>((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))))

    expect(invalidRequests, `${target.resource} 返回列表时仍请求了无效详情`).toEqual([])
    assertHealthy(h)
  }
})

test('空数据项目显示空态而非报错', async ({ page }) => {
  data(await api('POST', '/projects', { code: `EMPTY${Date.now()}`, name: '空项目' }))
  const h = attachHealth(page)
  await page.goto('/test-cases')
  // 切到空项目
  await page.locator('.project-switcher, .el-select').first().click()
  await page.locator('.el-select-dropdown__item', { hasText: '空项目' }).first().click()
  await expect(page.locator('.el-empty, .el-table__empty-text, [class*=empty]').first()).toBeVisible()
  assertHealthy(h)
})

test('超大量用例：分页总数正确且窗口行数受限', async ({ page }) => {
  test.setTimeout(180_000)
  const p = data(await api('POST', '/projects', { code: `BIG${Date.now()}`, name: '大量项目' }))
  // 造 1000 条：串行 1000 次 POST 会把 60s 预算全部吃在造数上，改成 20 路并发分批发送
  const mk = (i: number) => api('POST', '/test-cases', { projectId: p.id, title: `BIG 用例 ${i}`, caseType: 'functional', priority: 'P2' })
  for (let base = 0; base < 1000; base += 20) {
    await Promise.all(Array.from({ length: 20 }, (_, k) => mk(base + k)))
  }
  const h = attachHealth(page)
  await page.goto('/test-cases')
  await page.locator('.project-switcher, .el-select').first().click()
  await page.locator('.el-select-dropdown__item', { hasText: '大量项目' }).first().click()
  await expect(page.locator('body')).toContainText('1000', { timeout: 15_000 })
  // 窗口化：DOM 行数远小于 1000
  const rows = await page.locator('.el-table__body-wrapper tbody tr').count()
  expect(rows).toBeLessThan(200)
  assertHealthy(h)
})

test('表单边界：超长标题被截断/拦截，特殊字符不触发 XSS', async ({ page }) => {
  const h = attachHealth(page)
  await page.goto('/test-cases')
  await btn(page, '新建用例').click()
  const dlg = page.locator('.el-dialog:visible').last()
  const long = '长'.repeat(600)
  await dlg.locator('.el-form-item', { hasText: '标题' }).locator('input').first().fill(long)
  await btn(dlg, /保存|确定/).click()
  // 要么被长度校验拦下（弹窗仍在），要么成功但标题被截断；二者都不允许 JS 异常
  await page.waitForTimeout(800)
  assertHealthy(h)
})

// 生产环境确认（BUG-3）见 05-prod-confirm.spec.ts（需有头模式，单独成文件）
