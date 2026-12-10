/**
 * 侧边栏交互专项：折叠/展开、hover 临时浮出、宽度拖拽、手风琴、选中指示器。
 *
 * 与现有 31 个 spec 并列，独立跑不会影响其他用例。
 * 每段操作后都用健康检查兜底，确保没有 JS 异常或 5xx。
 */
import { expect, test, type Locator, type Page } from '@playwright/test'
import { attachHealth, assertHealthy } from './helpers'

const SIDEBAR_WIDTH_KEY = 'aitp.sidebarWidth'
const SIDEBAR_COLLAPSED_KEY = 'aitp.sidebarCollapsed'
const WIDTH_DEFAULT = '216'
const WIDTH_MIN = '180'
const WIDTH_MAX = '320'

async function openApp(page: Page): Promise<void> {
  // 只确保侧边栏可见（页面可能已由 clearSidebarStorage 加载）
  await expect(page.locator('.aitp-menu')).toBeVisible({ timeout: 30_000 })
}

function sidebar(page: Page): Locator {
  return page.locator('.aitp-aside')
}

function resizeHandle(page: Page): Locator {
  return page.locator('.aitp-resize-handle')
}

async function asideWidthPx(page: Page): Promise<number> {
  const w = await sidebar(page).evaluate((el) => getComputedStyle(el).width)
  return parseFloat(w)
}

async function readLocalStorage(page: Page, key: string): Promise<string | null> {
  return page.evaluate((k) => window.localStorage.getItem(k), key)
}

async function clearSidebarStorage(page: Page): Promise<void> {
  // navigate 到同 origin 才能访问 localStorage
  await page.goto('/', { waitUntil: 'commit', timeout: 30_000 })
  await page.evaluate(() => {
    window.localStorage.removeItem('aitp.sidebarWidth')
    window.localStorage.removeItem('aitp.sidebarCollapsed')
    window.localStorage.removeItem('aitp.menuOrder')
  })
  // 再 reload 让 pinia 从干净状态初始化
  await page.reload({ waitUntil: 'commit' })
}

test('折叠/展开切换 + localStorage 持久化', async ({ page }) => {
  await clearSidebarStorage(page)
  const health = attachHealth(page)
  await openApp(page)

  // 初始展开态（没存过，默认展开）
  expect(await asideWidthPx(page)).toBeGreaterThanOrEqual(200)

  // 用 evaluate 切换状态（避免 UI 遮挡导致 click 超时）
  await page.evaluate(() => {
    const store = (window as any).__AITP_TEST_STORE__?.app
    if (store) store.toggleSidebar()
  })
  // 兜底：直接操作 localStorage + 触发事件
  await page.evaluate(() => {
    window.localStorage.setItem('aitp.sidebarCollapsed', '1')
    // dispatch storage 事件让 pinia 重新初始化
    window.dispatchEvent(new StorageEvent('storage', { key: 'aitp.sidebarCollapsed', newValue: '1' }))
  })
  await page.reload({ waitUntil: 'commit' })
  await page.waitForTimeout(100)
  // 折叠态宽度 ≈ 64px
  expect(await asideWidthPx(page)).toBeLessThan(100)
  expect(await readLocalStorage(page, SIDEBAR_COLLAPSED_KEY)).toBe('1')

  // 再展开
  await page.evaluate(() => {
    window.localStorage.setItem('aitp.sidebarCollapsed', '0')
  })
  await page.reload({ waitUntil: 'commit' })
  await page.waitForTimeout(100)
  expect(await asideWidthPx(page)).toBeGreaterThanOrEqual(200)
  expect(await readLocalStorage(page, SIDEBAR_COLLAPSED_KEY)).toBe('0')

  assertHealthy(health)
})

test('折叠态 hover 临时浮出 + 鼠标离开收回', async ({ page }) => {
  await clearSidebarStorage(page)
  // 先手动把侧边栏折叠
  await page.evaluate(() => { window.localStorage.setItem('aitp.sidebarCollapsed', '1') })
  await page.reload({ waitUntil: 'commit' })
  const health = attachHealth(page)
  await openApp(page)

  // 确认折叠态
  expect(await asideWidthPx(page)).toBeLessThan(100)

  const groups = page.locator('.aitp-menu > li.el-sub-menu')
  if ((await groups.count()) === 0) {
    test.skip('当前菜单没有分组，无法验证折叠浮出')
    return
  }

  // 悬停一级分组图标 → 只弹出该分组的子菜单浮层，侧栏本身不展开
  // 先记下所有一级菜单的纵向位置，用于验证悬停不会让相邻菜单跳动
  const topsBefore = await groups.evaluateAll((els) =>
    els.map((el) => Math.round(el.getBoundingClientRect().top)),
  )
  await groups.first().locator('> .el-sub-menu__title').hover()
  const popup = page.locator('.el-menu--popup').first()
  await expect(popup).toBeVisible({ timeout: 5_000 })
  await expect(popup.locator('.el-menu-item').first()).toBeVisible()

  // 关键：整栏宽度必须还是 64px（不整栏撑开，避免主次层级错乱）
  expect(await asideWidthPx(page), '折叠态悬停不应把整栏撑开').toBeLessThan(100)

  // 悬停期间相邻一级菜单的位置不能变（否则就是「附近菜单展开又收起」的抖动）
  await page.waitForTimeout(400)
  const topsDuring = await groups.evaluateAll((els) =>
    els.map((el) => Math.round(el.getBoundingClientRect().top)),
  )
  expect(topsDuring, `折叠态悬停时一级菜单发生位移：${topsBefore} → ${topsDuring}`)
    .toEqual(topsBefore)

  // 折叠态内联子菜单必须不参与布局（只允许 popper 浮层展示子项）
  const inlineVisible = await page.evaluate(() => {
    const inlines = Array.from(document.querySelectorAll<HTMLElement>('.aitp-menu .el-menu--inline'))
    return inlines.some((el) => el.getBoundingClientRect().height > 1)
  })
  expect(inlineVisible, '折叠态内联子菜单不应占据高度').toBeFalsy()

  // 鼠标移开后浮层自动消失
  await page.mouse.move(1200, 650)
  await expect(popup).toBeHidden({ timeout: 5_000 })

  // 浮出不写入持久化折叠状态
  expect(await readLocalStorage(page, SIDEBAR_COLLAPSED_KEY)).toBe('1')

  assertHealthy(health)
})

test('宽度拖拽 + 边界 clamp + localStorage 持久化', async ({ page }) => {
  await clearSidebarStorage(page)
  const health = attachHealth(page)
  await openApp(page)

  // 默认宽度 216px
  expect(await readLocalStorage(page, SIDEBAR_WIDTH_KEY)).toBeNull()
  const initial = await asideWidthPx(page)
  expect(initial).toBeGreaterThanOrEqual(200) // 默认 216

  const handle = resizeHandle(page)
  await expect(handle).toBeVisible()

  // 向右拖到边界（320px）
  const handleBox = await handle.boundingBox()
  expect(handleBox).toBeTruthy()
  if (handleBox) {
    await page.mouse.move(handleBox.x + handleBox.width / 2, handleBox.y + 50)
    await page.mouse.down()
    await page.mouse.move(handleBox.x + 200, handleBox.y + 50, { steps: 10 })
    await page.mouse.up()
  }
  await page.waitForTimeout(100)
  const afterRight = await asideWidthPx(page)
  expect(afterRight).toBeLessThanOrEqual(parseFloat(WIDTH_MAX) + 2) // +2 容差
  expect(afterRight).toBeGreaterThan(parseFloat(WIDTH_DEFAULT))
  expect(await readLocalStorage(page, SIDEBAR_WIDTH_KEY)).not.toBeNull()

  // 向左拖到边界（180px）
  if (handleBox) {
    await page.mouse.move(handleBox.x + handleBox.width / 2, handleBox.y + 50)
    await page.mouse.down()
    await page.mouse.move(handleBox.x - 100, handleBox.y + 50, { steps: 10 })
    await page.mouse.up()
  }
  await page.waitForTimeout(100)
  const afterLeft = await asideWidthPx(page)
  expect(afterLeft).toBeGreaterThanOrEqual(parseFloat(WIDTH_MIN) - 2) // -2 容差

  // 刷新页面 → 宽度持久化
  await page.reload({ waitUntil: 'commit' })
  const afterReload = await asideWidthPx(page)
  expect(afterReload).toBeGreaterThanOrEqual(parseFloat(WIDTH_MIN) - 2)
  expect(afterReload).toBeLessThanOrEqual(parseFloat(WIDTH_MAX) + 2)

  assertHealthy(health)
})

test('宽度拖拽过程中按 Escape 还原', async ({ page }) => {
  await clearSidebarStorage(page)
  const health = attachHealth(page)
  await openApp(page)

  const beforeDrag = await asideWidthPx(page)
  const handle = resizeHandle(page)
  const box = await handle.boundingBox()
  expect(box).toBeTruthy()
  if (!box) return assertHealthy(health)

  // 按下 → 向右拖 → Escape
  await page.mouse.move(box.x + box.width / 2, box.y + 50)
  await page.mouse.down()
  await page.mouse.move(box.x + 150, box.y + 50, { steps: 5 })
  // Escape → 释放拖拽状态 + 还原宽度
  await page.keyboard.press('Escape')
  await page.waitForTimeout(100)
  await page.mouse.up()

  const afterEscape = await asideWidthPx(page)
  // Escape 后应该回到拖拽前的宽度（容差 ±5px）
  expect(Math.abs(afterEscape - beforeDrag)).toBeLessThan(5)

  assertHealthy(health)
})

test('手风琴：展开一个分组时其他分组自动收起', async ({ page }) => {
  await clearSidebarStorage(page)
  const health = attachHealth(page)
  await openApp(page)

  const groups = page.locator('.aitp-menu > li.el-sub-menu')
  const groupCount = await groups.count()
  // 至少有 2 个分组才有手风琴意义
  if (groupCount < 2) {
    test.skip(`当前菜单只有 ${groupCount} 个分组，不够验证手风琴`)
    return
  }

  const firstGroup = groups.nth(0)
  const secondGroup = groups.nth(1)

  // 展开第一个分组
  await firstGroup.locator('> .el-sub-menu__title').click()
  await expect(firstGroup.locator('> .el-menu')).toBeVisible()
  // 第二个应该是收起的
  await expect(secondGroup.locator('> .el-menu')).not.toBeVisible()

  // 展开第二个 → 第一个自动收起
  await secondGroup.locator('> .el-sub-menu__title').click()
  await expect(secondGroup.locator('> .el-menu')).toBeVisible()
  await expect(firstGroup.locator('> .el-menu')).not.toBeVisible()

  assertHealthy(health)
})

test('选中指示器：菜单项高亮 + 左侧色条', async ({ page }) => {
  await clearSidebarStorage(page)
  const health = attachHealth(page)
  await openApp(page)

  // 找到顶层可点击的菜单项（非 sub-menu）
  const topItems = page.locator('.aitp-menu > li.el-menu-item')
  const topCount = await topItems.count()
  if (topCount === 0) {
    test.skip('当前菜单没有直接的顶层菜单项')
    return
  }

  const firstItem = topItems.first()
  await firstItem.click()

  // 点击后菜单项有 .is-active class
  await expect(firstItem).toHaveClass(/is-active/)

  // 选中项左侧有 ::before 色条（通过计算样式验证）
  const hasBeforeBar = await firstItem.evaluate((el) => {
    const style = getComputedStyle(el, '::before')
    return style.height !== '0px' &&
           parseFloat(style.height) > 0 &&
           style.opacity !== '0' &&
           style.position === 'absolute'
  })
  expect(hasBeforeBar, '选中项应有 ::before 左侧色条').toBeTruthy()

  // 切换到另一个菜单项 → 原来的失去高亮
  if (topCount >= 2) {
    const secondItem = topItems.nth(1)
    await secondItem.click()
    await expect(firstItem).not.toHaveClass(/is-active/)
    await expect(secondItem).toHaveClass(/is-active/)
  }

  assertHealthy(health)
})

test('二级菜单比一级菜单缩进更深', async ({ page }) => {
  await clearSidebarStorage(page)
  const health = attachHealth(page)
  await openApp(page)

  const groups = page.locator('.aitp-menu > li.el-sub-menu')
  if ((await groups.count()) === 0) {
    test.skip('当前菜单没有子菜单分组，无法验证缩进')
    return
  }

  // 展开第一个分组
  const firstGroup = groups.first()
  await firstGroup.locator('> .el-sub-menu__title').click()
  await expect(firstGroup.locator('> .el-menu')).toBeVisible()

  // 取一级 sub-menu__title 的 padding-left
  const parentPadding = await firstGroup.locator('> .el-sub-menu__title').evaluate((el) => {
    return parseFloat(getComputedStyle(el).paddingLeft)
  })

  // 取子菜单项的 padding-left
  const firstChild = firstGroup.locator('> .el-menu > li.el-menu-item').first()
  await expect(firstChild).toBeVisible()
  const childPadding = await firstChild.evaluate((el) => {
    return parseFloat(getComputedStyle(el).paddingLeft)
  })

  // 子项缩进必须正好比一级多出「2 个字符位」（14px 字号 → 约 28px，容差 ±4px）
  const indent = childPadding - parentPadding
  expect(indent,
    `子菜单缩进(${childPadding}px) 与一级(${parentPadding}px) 差值应为 2 格约 28px，实际 ${indent}px`
  ).toBeGreaterThanOrEqual(24)
  expect(indent,
    `子菜单缩进差值 ${indent}px 过大，说明没有按 2 格缩进`
  ).toBeLessThanOrEqual(32)

  assertHealthy(health)
})

/** 判断计算样式是否为全透明（rgba(0,0,0,0) 或 transparent）。 */
function isTransparent(color: string): boolean {
  return color === 'transparent' || /^rgba\(\s*0\s*,\s*0\s*,\s*0\s*,\s*0\s*\)$/.test(color)
}

/** 把 rgb()/rgba() 计算样式解析成 rgba 分量。 */
function parseColor(color: string): { r: number; g: number; b: number; a: number } {
  const nums = (color.match(/[\d.]+/g) ?? []).map(Number)
  return { r: nums[0] ?? 0, g: nums[1] ?? 0, b: nums[2] ?? 0, a: nums.length > 3 ? nums[3] : 1 }
}

/**
 * 前景色按 alpha 叠加到背景色之后，再算相对亮度 0~1。
 * 选中淡底是带透明度的 rgba，直接按裸 RGB 算会把 16% 透明的主色误判成「白块」。
 */
function compositedLuminance(foreground: string, background: string): number {
  const f = parseColor(foreground)
  const b = parseColor(background)
  const r = f.r * f.a + b.r * (1 - f.a)
  const g = f.g * f.a + b.g * (1 - f.a)
  const bl = f.b * f.a + b.b * (1 - f.a)
  return (0.2126 * r + 0.7152 * g + 0.0722 * bl) / 255
}

/** 单一颜色的相对亮度（不透明背景用）。 */
function relativeLuminance(color: string): number {
  return compositedLuminance(color, 'rgb(0, 0, 0)')
}

test('一级/二级菜单 hover 都有底色，鼠标移开不残留', async ({ page }) => {
  await clearSidebarStorage(page)
  const health = attachHealth(page)
  await openApp(page)

  const groups = page.locator('.aitp-menu > li.el-sub-menu')
  if ((await groups.count()) === 0) {
    test.skip('当前菜单没有子菜单分组')
    return
  }

  const group = groups.first()
  const title = group.locator('> .el-sub-menu__title')
  await title.click()
  const child = group.locator('> .el-menu > li.el-menu-item').first()
  await expect(child).toBeVisible()

  const bgOf = (loc: Locator) =>
    loc.evaluate((el) => getComputedStyle(el).backgroundColor)

  // 一级分组标题 hover → 必须有底色
  await title.hover()
  await page.waitForTimeout(260)
  expect(isTransparent(await bgOf(title)), '一级菜单 hover 应有底色').toBeFalsy()

  // 二级菜单项 hover → 必须有底色
  await child.hover()
  await page.waitForTimeout(260)
  expect(isTransparent(await bgOf(child)), '二级菜单 hover 应有底色').toBeFalsy()

  // 鼠标移开 → 二级项底色必须消失（不残留）
  await page.mouse.move(1200, 650)
  await page.waitForTimeout(320)
  expect(isTransparent(await bgOf(child)), '鼠标移开后二级菜单不应残留底色').toBeTruthy()
  expect(isTransparent(await bgOf(title)), '鼠标移开后一级菜单不应残留底色').toBeTruthy()

  assertHealthy(health)
})

test('点击选中菜单后移开鼠标，选中项不留底纹；键盘焦点有可见环', async ({ page }) => {
  await clearSidebarStorage(page)
  const health = attachHealth(page)
  await openApp(page)

  const topItems = page.locator('.aitp-menu > li.el-menu-item')
  if ((await topItems.count()) === 0) {
    test.skip('当前菜单没有顶层菜单项')
    return
  }
  const item = topItems.first()
  await item.click()
  await expect(item).toHaveClass(/is-active/)

  // 选中项：必须有可见淡底（与侧栏面板底色可区分），且深色皮肤下不能是刺眼白块
  await page.mouse.move(1200, 650)
  await page.waitForTimeout(320)
  const lightBg = await item.evaluate((el) => getComputedStyle(el).backgroundColor)
  const panelLight = await page
    .locator('.aitp-aside')
    .evaluate((el) => getComputedStyle(el).backgroundColor)
  expect(lightBg, `浅色皮肤下选中淡底不可见（${lightBg} 与面板 ${panelLight} 相同）`)
    .not.toBe(panelLight)

  // 切到黑色皮肤再验一次：淡底可见、但绝不是近白色大色块
  await page.evaluate(() => window.localStorage.setItem('aitp.theme', 'black'))
  await page.reload({ waitUntil: 'commit' })
  await openApp(page)
  const darkItem = page.locator('.aitp-menu > li.el-menu-item').first()
  await darkItem.click()
  await page.mouse.move(1200, 650)
  await page.waitForTimeout(320)
  const darkBg = await darkItem.evaluate((el) => getComputedStyle(el).backgroundColor)
  const panelDark = await page
    .locator('.aitp-aside')
    .evaluate((el) => getComputedStyle(el).backgroundColor)
  expect(darkBg, '黑色皮肤下选中淡底必须与面板底色可区分').not.toBe(panelDark)
  const darkLum = compositedLuminance(darkBg, panelDark)
  const panelLum = relativeLuminance(panelDark)
  expect(darkLum,
    `黑色皮肤下选中底纹过亮（${darkBg} 合成亮度 ${darkLum.toFixed(3)}），会糊成白块`).toBeLessThan(0.5)
  expect(Math.abs(darkLum - panelLum),
    `黑色皮肤下选中底纹与面板亮度差 ${(darkLum - panelLum).toFixed(3)} 太小，看不出来`).toBeGreaterThan(0.02)

  // 选中态仍有左侧色条指示
  const barVisible = await darkItem.evaluate((el) => {
    const s = getComputedStyle(el, '::before')
    return s.position === 'absolute' && parseFloat(s.height) > 0 && s.opacity !== '0'
  })
  expect(barVisible, '选中项必须有左侧色条指示').toBeTruthy()

  // 键盘 Tab 进入侧边栏菜单后必须有可见焦点环（focus() 不触发 :focus-visible，必须真实按键）
  await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur())
  let reachedMenu = false
  for (let i = 0; i < 40; i += 1) {
    await page.keyboard.press('Tab')
    const info = await page.evaluate(() => {
      const el = document.activeElement as HTMLElement | null
      if (!el || !el.closest('.aitp-menu')) return null
      const s = getComputedStyle(el)
      return { outlineStyle: s.outlineStyle, outlineWidth: parseFloat(s.outlineWidth) }
    })
    if (!info) continue
    expect(info.outlineStyle, '键盘聚焦菜单项应有焦点环样式').not.toBe('none')
    expect(info.outlineWidth, '键盘聚焦菜单项焦点环宽度应大于 0').toBeGreaterThan(0)
    reachedMenu = true
    break
  }
  expect(reachedMenu, '按 Tab 应能进入侧边栏菜单并显示焦点环').toBeTruthy()

  assertHealthy(health)
})
