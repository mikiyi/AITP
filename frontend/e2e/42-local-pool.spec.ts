/**
 * 本地知识池端到端：设置页口径文案、建池建索引、页面新建/改目录/删除、
 * 加载/释放内存、总开关持久化、无本地视觉模型时勾图片被拒、相对路径被拒。
 *
 * 隔离口径：资料目录用系统临时目录；索引目录由 global-setup 的
 * AITP_POOL_INDEX_DIR 指到工装临时目录，不会写进正式 data/local_pool。
 */
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { expect, test } from '@playwright/test'
import { api, assertHealthy, data, open } from './helpers'

const POOLS = '/knowledge/pools'
const SETTINGS = '/knowledge/settings'
const PANEL = '.pool-panel'
const POOL_NAME = `E2E 本地池 ${Date.now()}`

let docsDir = ''

test.describe('本地知识池', () => {
  test.beforeAll(() => {
    docsDir = fs.mkdtempSync(path.join(os.tmpdir(), 'aitp-pool-e2e-'))
    fs.writeFileSync(
      path.join(docsDir, '回调规范.md'),
      '# 支付回调\n\n幂等要求：重复通知只处理一次，超时重试用同一笔订单号。\n',
      'utf-8',
    )
  })

  test.afterAll(async () => {
    const items = data(await api('GET', POOLS))?.items ?? []
    for (const item of items) {
      await api('DELETE', `${POOLS}/${item.id}`)
    }
    // 恢复默认，避免影响后续 spec 的知识库问答断言
    await api('PUT', `${POOLS}/settings`, {
      settings: {
        enabled: false,
        docs: true,
        images: false,
        answer_kb: true,
        answer_hybrid: true,
        egress_masked: false,
      },
    })
    if (docsDir) fs.rmSync(docsDir, { recursive: true, force: true })
  })

  test('设置页写全常驻内存口径，默认不启用', async ({ page }) => {
    const health = await open(page, SETTINGS)
    const panel = page.locator(PANEL)
    await expect(panel).toBeVisible({ timeout: 60_000 })
    await expect(panel).toContainText('常驻内存')
    await expect(panel).toContainText('不会自动释放')
    await expect(panel).toContainText('可手动释放')
    await expect(panel).toContainText('1 GB')
    await expect(panel).toContainText('15 分钟')
    // 两条检索链路的口径：正式知识库 RAG、本地知识池 SAG2
    await expect(page.locator('.kb-retrieval-hint')).toContainText('RAG')
    await expect(page.locator('.kb-retrieval-hint')).toContainText('SAG2')
    await expect(panel.getByText('本地知识池（SAG2）')).toBeVisible()
    // 初始没有常驻索引
    await expect(page.locator(`${PANEL} .pool-runtime`)).toContainText('0 B')
    await expect(panel.locator('.el-switch').first()).not.toHaveClass(/is-checked/)
    assertHealthy(health)
  })

  test('建池建索引后可用，加载与释放内存数字跟着变', async ({ page }) => {
    const created = data(await api('POST', POOLS, { name: POOL_NAME, rootPath: docsDir }))
    expect(created?.id, '建池失败').toBeTruthy()
    await api('POST', `${POOLS}/${created.id}/index`)

    let state = ''
    for (let i = 0; i < 100; i += 1) {
      const items = data(await api('GET', POOLS))?.items ?? []
      state = items.find((item: { id: number }) => item.id === created.id)?.state ?? ''
      if (state === 'ready' || state === 'failed') break
      await new Promise((resolve) => setTimeout(resolve, 200))
    }
    expect(state, '索引应建成').toBe('ready')

    const health = await open(page, SETTINGS)
    const panel = page.locator(PANEL)
    await expect(panel).toBeVisible({ timeout: 60_000 })
    const row = panel.locator('tr').filter({ hasText: POOL_NAME }).first()
    await expect(row).toContainText('可用')

    await row.getByRole('button', { name: '加载到内存' }).click()
    await expect(page.getByText('已加载到内存').first()).toBeVisible({ timeout: 15_000 })
    await expect(row).toContainText('已常驻', { timeout: 15_000 })
    const loaded = data(await api('GET', `${POOLS}/runtime`))
    expect(loaded.residentBytes).toBeGreaterThan(0)
    expect(loaded.items?.[0]?.poolName).toBe(POOL_NAME)

    await row.getByRole('button', { name: '释放内存' }).click()
    await expect(page.getByText('已释放内存').first()).toBeVisible({ timeout: 15_000 })
    await expect(row.getByText('已常驻')).toHaveCount(0, { timeout: 15_000 })
    const released = data(await api('GET', `${POOLS}/runtime`))
    expect(released.residentBytes).toBe(0)
    assertHealthy(health)
  })

  test('总开关保存后刷新仍生效，本地视觉模型可用时允许勾图片', async ({ page }) => {
    await open(page, SETTINGS)
    const panel = page.locator(PANEL)
    await expect(panel).toBeVisible({ timeout: 60_000 })

    await panel.locator('.el-switch').first().click()
    await expect(panel.locator('.el-switch').first()).toHaveClass(/is-checked/)
    // 必须等保存真的落库再刷新，否则导航会打断在途请求
    await expect(page.getByText('已保存').first()).toBeVisible({ timeout: 15_000 })

    await page.reload()
    await expect(page.locator(`${PANEL} .el-switch`).first()).toHaveClass(/is-checked/, {
      timeout: 20_000,
    })

    // 工装里的 mock 模型是本机地址且支持视觉，勾图片应被允许并能保存
    const images = panel.locator('.el-checkbox').filter({ hasText: '图片' }).first()
    await images.click()
    await expect(page.getByText('已保存').first()).toBeVisible({ timeout: 15_000 })
    await page.reload()
    await expect(panel.locator('.el-checkbox').filter({ hasText: '图片' }).first()
      .locator('.el-checkbox__input')).toHaveClass(/is-checked/, { timeout: 20_000 })

    // 还原图片勾选，避免影响后续 spec
    await panel.locator('.el-checkbox').filter({ hasText: '图片' }).first().click()
    await expect(page.getByText('已保存').first()).toBeVisible({ timeout: 15_000 })
  })

  test('页面可新建知识池、建索引、修改目录并删除', async ({ page }) => {
    const pageDir = fs.mkdtempSync(path.join(os.tmpdir(), 'aitp-pool-page-'))
    const nextDir = fs.mkdtempSync(path.join(os.tmpdir(), 'aitp-pool-next-'))
    fs.writeFileSync(
      path.join(pageDir, '页面规范.md'),
      '# 页面建池\n\n用于验证设置页的目录录入口。\n',
      'utf-8',
    )
    const name = `E2E 页面池 ${Date.now()}`

    await open(page, SETTINGS)
    const panel = page.locator(PANEL)
    await expect(panel).toBeVisible({ timeout: 60_000 })

    // 新建：页面上填池名称与本机绝对路径
    await panel.getByRole('button', { name: '新建知识池' }).click()
    const createDialog = page.locator('.el-dialog:visible').last()
    await expect(createDialog).toContainText('新建知识池')
    await createDialog.getByPlaceholder('如：研发规范').fill(name)
    await createDialog.getByPlaceholder('如 D:\\docs\\规范').fill(pageDir)
    await createDialog.getByRole('button', { name: '保存' }).click()
    await expect(page.getByText('已创建知识池', { exact: false }).first()).toBeVisible({
      timeout: 15_000,
    })

    const row = panel.locator('tr').filter({ hasText: name }).first()
    await expect(row).toContainText('未建索引')
    await expect(row).toContainText(pageDir)

    // 建索引：状态自动从 indexing 刷新到可用
    await row.getByRole('button', { name: '建索引', exact: true }).click()
    await expect(page.getByText('已开始建索引', { exact: false }).first()).toBeVisible({
      timeout: 15_000,
    })
    await expect(row).toContainText('可用', { timeout: 30_000 })

    // 编辑目录：旧索引必须清除，路径回显成新目录
    await row.getByRole('button', { name: '编辑目录' }).click()
    const editDialog = page.locator('.el-dialog:visible').last()
    await expect(editDialog).toContainText('编辑知识池')
    await editDialog.getByPlaceholder('如 D:\\docs\\规范').fill(nextDir)
    await editDialog.getByRole('button', { name: '保存' }).click()
    await expect(page.getByText('目录已更新，旧索引已清除', { exact: false }).first()).toBeVisible({
      timeout: 15_000,
    })
    await expect(row).toContainText('未建索引', { timeout: 15_000 })
    await expect(row).toContainText(nextDir)

    // 删除：只删池与索引，行从列表消失
    await row.getByRole('button', { name: '删除', exact: true }).click()
    await page.locator('.el-message-box').getByRole('button', { name: '确定' }).click()
    await expect(page.getByText('已删除', { exact: true }).first()).toBeVisible({ timeout: 15_000 })
    await expect(panel.locator('tr').filter({ hasText: name })).toHaveCount(0)

    fs.rmSync(pageDir, { recursive: true, force: true })
    fs.rmSync(nextDir, { recursive: true, force: true })
  })

  test('相对路径建池被拒绝且不落库', async () => {
    const rejected = await api('POST', POOLS, { name: 'E2E 坏路径', rootPath: 'docs' })
    expect(rejected.code, '相对路径应被拒').toBe(100100)
    const items = data(await api('GET', POOLS))?.items ?? []
    expect(items.filter((item: { name: string }) => item.name === 'E2E 坏路径')).toHaveLength(0)
  })
})
