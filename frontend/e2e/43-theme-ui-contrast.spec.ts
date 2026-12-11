/**
 * 个性化主题（黑色 / 赛博朋克 / 初音未来 / 紫气东来）的真实 UI 对比度冒烟。
 *
 * check:theme 只校验 CSS 变量两两组合；这里在浏览器里取「实际渲染色」，
 * 覆盖顶栏、卡片、按钮、侧栏、表格、弹窗与选中态，确认换肤后文字仍然看得见。
 * 黑色皮肤单独保留一份，用于守住深色主色提亮后的回归。
 */
import { expect, test, type Page } from '@playwright/test'
import { assertHealthy, attachHealth } from './helpers'

interface Sample {
  name: string
  ratio: number
  min: number
  fg: string
  bg: string
}

const THEMES = [
  { key: 'black', label: '黑色', dark: true },
  { key: 'cyberpunk', label: '赛博朋克', dark: true },
  { key: 'miku', label: '初音未来', dark: false },
  { key: 'ai', label: '紫气东来', dark: true },
] as const

/** 预设 localStorage 后打开页面，并确认皮肤已落到 <html data-theme>。 */
async function openWithTheme(page: Page, key: string): Promise<void> {
  await page.addInitScript((theme) => {
    try {
      localStorage.setItem('aitp.theme', theme)
    } catch {
      // 隐私模式下写不进去也不影响本次断言
    }
  }, key)
  await page.goto('/', { waitUntil: 'domcontentloaded', timeout: 60_000 })
  await expect(page.locator('.page')).toBeVisible({ timeout: 90_000 })
  await expect(page.locator('html')).toHaveAttribute('data-theme', key)
}

/** 在页面里按「元素实际前景色 / 最近不透明祖先背景色」算对比度；surface/border 模式用于弹窗分层。 */
async function sampleContrast(
  page: Page,
  targets: Array<[string, string, number, ('surface' | 'border')?]>,
): Promise<Sample[]> {
  return page.evaluate((items) => {
    const parse = (raw: string) => {
      // color-mix() 计算后是 color(srgb 0~1 三通道)，与 rgb() 分开解析
      const srgb = raw.match(/color\(srgb\s+([^)]+)\)/)
      if (srgb) {
        const parts = srgb[1].split(/[,/\s]+/).filter(Boolean).map(Number)
        if (parts.length < 3 || parts.some((n) => Number.isNaN(n))) return null
        return {
          r: parts[0] * 255,
          g: parts[1] * 255,
          b: parts[2] * 255,
          a: parts.length > 3 ? parts[3] : 1,
        }
      }
      const m = raw.match(/rgba?\(([^)]+)\)/)
      if (!m) return null
      const parts = m[1].split(/[,/\s]+/).filter(Boolean).map(Number)
      if (parts.length < 3 || parts.some((n) => Number.isNaN(n))) return null
      return { r: parts[0], g: parts[1], b: parts[2], a: parts.length > 3 ? parts[3] : 1 }
    }
    const luminance = (c: { r: number; g: number; b: number }) => {
      const channel = (v: number) => {
        const s = v / 255
        return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4
      }
      return 0.2126 * channel(c.r) + 0.7152 * channel(c.g) + 0.0722 * channel(c.b)
    }
    const contrast = (fg: { r: number; g: number; b: number }, bg: { r: number; g: number; b: number }) => {
      const l1 = luminance(fg)
      const l2 = luminance(bg)
      return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05)
    }
    /** 逐级向上找第一个基本不透明的背景色；全透明则回落到 body。 */
    const backgroundOf = (el: Element) => {
      let node: Element | null = el
      while (node) {
        const bg = parse(getComputedStyle(node).backgroundColor)
        if (bg && bg.a >= 0.95) return bg
        node = node.parentElement
      }
      return parse(getComputedStyle(document.body).backgroundColor)
    }
    return items.map(([name, selector, min, mode]) => {
      const el = document.querySelector(selector)
      if (!el) return { name, ratio: -1, min, fg: '缺少元素', bg: selector }
      const style = getComputedStyle(el)
      if (mode === 'surface') {
        // 浮层底色 vs 页面底色：深色下弹窗/下拉最容易和页面糊成一片
        const fg = parse(style.backgroundColor)
        const pageBg = parse(getComputedStyle(document.body).backgroundColor)
        if (!fg || !pageBg) return { name, ratio: -1, min, fg: style.backgroundColor, bg: '页面底无法解析' }
        return { name, ratio: contrast(fg, pageBg), min, fg: style.backgroundColor, bg: '页面底' }
      }
      if (mode === 'border') {
        // 描边色 vs 自身底色：没有可见描边时弹窗边界会消失
        const fg = parse(style.borderTopColor)
        const bg = parse(style.backgroundColor) ?? backgroundOf(el)
        if (!fg || !bg) return { name, ratio: -1, min, fg: style.borderTopColor, bg: '底色无法解析' }
        return { name, ratio: contrast(fg, bg), min, fg: style.borderTopColor, bg: style.backgroundColor }
      }
      const fg = parse(style.color)
      const bg = backgroundOf(el)
      if (!fg || !bg) return { name, ratio: -1, min, fg: style.color, bg: '背景无法解析' }
      return { name, ratio: contrast(fg, bg), min, fg: style.color, bg: getComputedStyle(el).backgroundColor }
    })
  }, targets)
}

for (const theme of THEMES) {
  test(`主题 ${theme.label}：首页与表格文字对比度达标`, async ({ page }) => {
    const health = attachHealth(page)
    await openWithTheme(page, theme.key)
    await expect(page.locator('.metric-card').first()).toBeVisible({ timeout: 30_000 })

    const home = await sampleContrast(page, [
      ['顶栏面包屑', '.aitp-header .el-breadcrumb__inner', 3.0],
      ['侧栏组标题', '.aitp-menu .el-sub-menu__title', 3.0],
      ['侧栏叶子项', '.aitp-menu .el-menu-item:not(.is-active)', 3.0],
      ['页面标题', '.home-task-entry h2', 4.5],
      ['卡片说明', '.home-task-entry .muted', 3.0],
      ['任务输入框', '.home-task-entry textarea', 4.5],
      ['状态标签', '.home-task-entry .el-tag', 3.0],
      ['指标卡标签', '.metric-card .metric-label', 3.0],
      ['指标卡数值', '.metric-card .metric-value', 4.5],
      ['侧栏选中项', '.aitp-menu .el-menu-item.is-active', 3.0],
      ['主按钮', '.home-task-entry .el-button--primary', 4.5],
      /* 主色在深色皮肤里同时当文字色：链接按钮、问答入口、选中态实底最容易漏 */
      ['主色链接按钮', '.home-task-entry__examples .el-button--primary', 4.5],
      ['问答入口标签', '.aqe__label', 4.5],
      ['选中页签白字', '.overview-toolbar .el-radio-button.is-active .el-radio-button__inner', 4.5],
    ])
    for (const item of home) {
      expect(item.ratio, `${theme.label} · ${item.name}（${item.fg} on ${item.bg}）`).toBeGreaterThanOrEqual(item.min)
    }

    // 皮肤下拉面板是 teleport 到 body 的，深色下最容易漏掉，单独验一次
    await page.locator('.theme-switch').click()
    await expect(page.locator('.theme-menu .el-dropdown-menu__item').first()).toBeVisible()
    const menuTargets: Array<[string, string, number, ('surface' | 'border')?]> = [
      ['皮肤菜单项', '.theme-menu .el-dropdown-menu__item', 4.5],
    ]
    // 浅色皮肤下白面板叠浅底本身就接近，只对深色皮肤要求浮层与页面底拉开层级
    if (theme.dark) menuTargets.push(['浮层底/页面底', '.theme-menu', 1.3, 'surface'])
    const menu = await sampleContrast(page, menuTargets)
    for (const item of menu) {
      expect(item.ratio, `${theme.label} · ${item.name}（${item.fg} on ${item.bg}）`).toBeGreaterThanOrEqual(item.min)
    }
    await page.keyboard.press('Escape')

    await page.goto('/bugs', { waitUntil: 'domcontentloaded', timeout: 60_000 })
    await expect(page.locator('.el-table__body tr').first()).toBeVisible({ timeout: 90_000 })
    const table = await sampleContrast(page, [
      ['表头文字', '.el-table th.el-table__cell', 3.0],
      ['表格正文', '.el-table td.el-table__cell', 4.5],
    ])
    for (const item of table) {
      expect(item.ratio, `${theme.label} · ${item.name}（${item.fg} on ${item.bg}）`).toBeGreaterThanOrEqual(item.min)
    }

    // 深色主题额外覆盖弹窗：遮罩层与面板色最容易在深色映射里出错
    if (theme.dark) {
      await page.goto('/settings/ai', { waitUntil: 'domcontentloaded', timeout: 60_000 })
      await page.getByRole('button', { name: '新增AI档案' }).click()
      const dialog = page.locator('.el-dialog')
      await expect(dialog).toBeVisible({ timeout: 30_000 })
      const overlay = await sampleContrast(page, [
        ['弹窗标题', '.el-dialog__title', 4.5],
        ['弹窗表单标签', '.el-dialog .el-form-item__label', 3.0],
        ['弹窗输入文字', '.el-dialog .el-input__inner', 4.5],
        ['弹窗底/页面底', '.el-dialog', 1.3, 'surface'],
        ['弹窗描边/弹窗底', '.el-dialog', 1.2, 'border'],
      ])
      for (const item of overlay) {
        expect(item.ratio, `${theme.label} · ${item.name}（${item.fg} on ${item.bg}）`).toBeGreaterThanOrEqual(item.min)
      }
      await dialog.locator('.el-dialog__headerbtn').click()
    }

    assertHealthy(health)
  })
}
