/**
 * 外发脱敏规则定制：内置默认值 + 手工改占位文本/停用 + 新增自定义字段 + 一键恢复默认。
 * 只打隔离后端与站内预览接口，不发任何真实云端请求。
 */
import { expect, test, type Page } from '@playwright/test'
import { api, assertHealthy, attachHealth, data } from './helpers'

const DEFAULT_CODES = ['id_card', 'phone', 'email', 'bank_card', 'api_key', 'password']

async function openPage(page: Page, route: string): Promise<ReturnType<typeof attachHealth>> {
  const health = attachHealth(page)
  await page.goto(route, { waitUntil: 'commit', timeout: 60_000 })
  await expect(page.locator('.page')).toBeVisible({ timeout: 90_000 })
  return health
}

test('外发脱敏规则：默认值、手工定制与一键恢复默认', async ({ page }) => {
  const health = await openPage(page, '/settings/ai?tab=mask')
  await expect(page.getByText('脱敏字段与占位规则')).toBeVisible()
  await expect(page.getByText('内置 6 类是默认值')).toBeVisible()

  const saved = data(await api('GET', '/settings/mask-rules'))
  const codes: string[] = (saved.list ?? []).map((item: any) => item.code)
  expect(codes, '未定制时应展示内置六类默认规则').toEqual(DEFAULT_CODES)
  expect(saved.customized, '未定制时不应标记已定制').toBe(false)

  const rules = page.locator('.ai-mask-rules')
  const head = page.locator('.ai-mask-actions')
  const row = (index: number) => rules.locator('tr.el-table__row').nth(index)
  const rowIndex = (code: string) => codes.indexOf(code)

  // 1) 改内置规则的占位文本，让结果可核对
  const phoneCell = row(rowIndex('phone')).locator('td').nth(3).locator('input')
  await phoneCell.fill('[E2E手机]')
  // 2) 停用邮箱规则
  await row(rowIndex('email')).locator('.el-switch__core').click()

  // 3) 手工新增自定义字段
  await head.getByRole('button', { name: '新增字段' }).click()
  const custom = row(codes.length)
  await custom.locator('td').nth(0).locator('input').fill('工号')
  await custom.locator('td').nth(1).locator('input').fill('staff_no')
  await custom.locator('td').nth(2).locator('input').fill('EMP-\\d{4}')
  await custom.locator('td').nth(3).locator('input').fill('[工号已脱敏]')
  await expect(custom.locator('.el-tag').first()).toHaveText('自定义')

  await head.getByRole('button', { name: '保存' }).click()
  await expect(page.locator('.el-message--success', { hasText: '脱敏策略与规则已保存' }))
    .toBeVisible({ timeout: 15_000 })

  const customized = data(await api('GET', '/settings/mask-rules'))
  const afterCodes: string[] = (customized.list ?? []).map((item: any) => item.code)
  expect(afterCodes).toContain('staff_no')
  expect(customized.customized, '保存定制后应标记已定制').toBe(true)
  const phoneRule = (customized.list ?? []).find((item: any) => item.code === 'phone')
  expect(phoneRule.replacement, '内置规则改占位文本要落库').toBe('[E2E手机]')
  const emailRule = (customized.list ?? []).find((item: any) => item.code === 'email')
  expect(emailRule.enabled, '停用的内置规则要保留但不再命中').toBe(false)

  // 4) 站内试跑：定制生效、停用项不再命中、自定义字段被识别
  await rules.locator('.ai-mask-preview__input textarea').fill('手机 13800138000，邮箱 qa@example.com，工号 EMP-0001')
  await rules.getByRole('button', { name: '试跑脱敏' }).click()
  const tags = rules.locator('.ai-mask-preview__result .el-tag')
  await expect(tags.filter({ hasText: '工号' })).toHaveCount(1)
  await expect(tags.filter({ hasText: '手机号' })).toHaveCount(1)
  await expect(tags.filter({ hasText: '邮箱' })).toHaveCount(0)
  // 试跑要直接展示脱敏后的文本：命中项被占位替换，停用项保持原样
  const masked = rules.locator('.ai-mask-preview__masked')
  await expect(masked).toContainText('[E2E手机]')
  await expect(masked).toContainText('[工号已脱敏]')
  await expect(masked).not.toContainText('13800138000')
  await expect(masked).toContainText('qa@example.com')
  // 命中占位要高亮，便于直观看出哪几段被替换
  await expect(masked.locator('mark').first()).toBeVisible()

  // 5) 非法正则要报错且不覆盖已生效规则
  await row(afterCodes.indexOf('staff_no')).locator('td').nth(2).locator('input').fill('([')
  await head.getByRole('button', { name: '保存' }).click()
  await expect(page.locator('.el-message--error').first()).toBeVisible({ timeout: 15_000 })
  const kept = data(await api('GET', '/settings/mask-rules'))
  const keptRule = (kept.list ?? []).find((item: any) => item.code === 'staff_no')
  expect(keptRule.pattern, '非法保存不得改写已生效规则').toBe('EMP-\\d{4}')

  // 6) 一键恢复默认：清掉定制与自定义字段
  await head.getByRole('button', { name: '恢复默认' }).click()
  await expect(page.getByText('恢复内置默认规则会清掉当前全部定制')).toBeVisible()
  await page.locator('.el-message-box').getByRole('button', { name: '恢复默认' }).click()
  await expect(page.locator('.el-message--success', { hasText: '已恢复内置默认规则' }))
    .toBeVisible({ timeout: 15_000 })
  const restored = data(await api('GET', '/settings/mask-rules'))
  expect((restored.list ?? []).map((item: any) => item.code)).toEqual(DEFAULT_CODES)
  expect(restored.customized, '恢复默认后不应残留定制标记').toBe(false)

  await page.reload()
  await expect(page.locator('.ai-mask-rules')).toBeVisible()
  assertHealthy(health)
})
