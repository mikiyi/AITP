/**
 * 第四批（体验）回归：
 *   1) 项目新建弹窗：误点取消先确认，继续编辑不丢输入；
 *   2) 需求新建弹窗：同样有未保存确认，放弃后才关闭。
 * 全程隔离后端 + 临时库，不碰正式 8760。
 */
import { expect, test } from '@playwright/test'
import { assertHealthy, open } from './helpers'

test.use({ navigationTimeout: 60_000, actionTimeout: 60_000 })

const dirtyBox = (page: import('@playwright/test').Page) => page.locator('.el-message-box')

test('项目弹窗：取消先确认，继续编辑保留输入', async ({ page }) => {
  const health = await open(page, '/projects')
  await page.getByRole('button', { name: '新建项目' }).click()
  const dialog = page.locator('.el-dialog', { hasText: '新建项目' })
  await expect(dialog).toBeVisible()

  await dialog.locator('.el-form-item', { hasText: '编号' }).locator('input').fill(`EXP-${Date.now()}`)
  await dialog.locator('.el-form-item', { hasText: '名称' }).locator('input').fill('体验批次项目')
  await dialog.getByRole('button', { name: '取消' }).click()

  const box = dirtyBox(page)
  await expect(box).toBeVisible()
  await expect(box).toContainText('未保存')
  await box.getByRole('button', { name: '继续编辑' }).click()
  await expect(dialog).toBeVisible()
  await expect(
    dialog.locator('.el-form-item', { hasText: '名称' }).locator('input'),
  ).toHaveValue('体验批次项目')

  await dialog.getByRole('button', { name: '取消' }).click()
  await expect(box).toBeVisible()
  await box.getByRole('button', { name: '放弃修改' }).click()
  await expect(dialog).toBeHidden()
  assertHealthy(health)
})

test('需求弹窗：脏数据关闭需确认', async ({ page }) => {
  const health = await open(page, '/requirements')
  await page.getByRole('button', { name: '新建需求' }).click()
  const dialog = page.locator('.el-dialog', { hasText: '新建需求' })
  await expect(dialog).toBeVisible()

  await dialog.locator('.el-form-item', { hasText: '标题' }).locator('input').fill('体验批次需求')
  await dialog.getByRole('button', { name: '取消' }).click()

  const box = dirtyBox(page)
  await expect(box).toBeVisible()
  await box.getByRole('button', { name: '放弃修改' }).click()
  await expect(dialog).toBeHidden()
  assertHealthy(health)
})
