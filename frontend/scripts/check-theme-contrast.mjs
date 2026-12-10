#!/usr/bin/env node
/**
 * 十三套皮肤对比度门禁。
 *
 * 直接解析 main.css / theme.css 里的 CSS 变量，按 WCAG 2.1 相对亮度公式
 * 计算关键前景/背景组合的对比度，低于阈值就退出码 1。
 *
 * 用法：node scripts/check-theme-contrast.mjs
 */
import { readFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const stylesDir = resolve(here, '../src/styles')

const DARK_THEMES = new Set(['black', 'tech', 'industry', 'cyberpunk', 'ai'])

/** 去掉 CSS 注释，避免注释里出现的选择器被误当成真实规则块。 */
function stripComments(css) {
  return css.replace(/\/\*[\s\S]*?\*\//g, '')
}

/** 提取 CSS 文本里某个选择器块内的声明。 */
function extractBlock(css, selector) {
  const start = css.indexOf(selector)
  if (start < 0) return ''
  const open = css.indexOf('{', start)
  if (open < 0) return ''
  let depth = 0
  for (let i = open; i < css.length; i += 1) {
    if (css[i] === '{') depth += 1
    else if (css[i] === '}') {
      depth -= 1
      if (depth === 0) return css.slice(open + 1, i)
    }
  }
  return ''
}

/** 把声明块解析成 { name: value }。 */
function parseDecls(block) {
  const map = {}
  const re = /(--[\w-]+)\s*:\s*([^;]+);/g
  let m
  while ((m = re.exec(block)) !== null) {
    map[m[1]] = m[2].trim()
  }
  return map
}

/** 解析颜色：支持 #rgb / #rrggbb / rgb() / rgba()。 */
function parseColor(raw) {
  const v = raw.trim().toLowerCase()
  if (v.startsWith('#')) {
    let hex = v.slice(1)
    if (hex.length === 3) hex = hex.split('').map((c) => c + c).join('')
    if (hex.length !== 6) return null
    return {
      r: parseInt(hex.slice(0, 2), 16),
      g: parseInt(hex.slice(2, 4), 16),
      b: parseInt(hex.slice(4, 6), 16),
      a: 1,
    }
  }
  const rgb = v.match(/^rgba?\(([^)]+)\)$/)
  if (!rgb) return null
  const parts = rgb[1].split(/[,/\s]+/).filter(Boolean).map(Number)
  if (parts.length < 3 || parts.some((n) => Number.isNaN(n))) return null
  return { r: parts[0], g: parts[1], b: parts[2], a: parts.length > 3 ? parts[3] : 1 }
}

/** 把带透明度的前景色合成到背景色上。 */
function composite(fg, bg) {
  const a = fg.a ?? 1
  return {
    r: fg.r * a + bg.r * (1 - a),
    g: fg.g * a + bg.g * (1 - a),
    b: fg.b * a + bg.b * (1 - a),
    a: 1,
  }
}

/** WCAG 相对亮度。 */function luminance(c) {
  const channel = (v) => {
    const s = v / 255
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4
  }
  return 0.2126 * channel(c.r) + 0.7152 * channel(c.g) + 0.0722 * channel(c.b)
}

/** 对比度 1~21。 */
function contrast(fgRaw, bgRaw) {
  const bg = parseColor(bgRaw)
  const fg = parseColor(fgRaw)
  if (!fg || !bg) return null
  const solidBg = bg.a < 1 ? composite(bg, { r: 255, g: 255, b: 255, a: 1 }) : bg
  const solidFg = fg.a < 1 ? composite(fg, solidBg) : fg
  const l1 = luminance(solidFg)
  const l2 = luminance(solidBg)
  return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05)
}

/** 与 CSS color-mix(in srgb, a weightA, b) 等价的混合，返回 rgb() 字符串。 */
function mix(aRaw, bRaw, weightA) {
  const a = parseColor(aRaw)
  const b = parseColor(bRaw)
  if (!a || !b) return aRaw
  const ch = (x, y) => Math.round(x * weightA + y * (1 - weightA))
  return `rgb(${ch(a.r, b.r)}, ${ch(a.g, b.g)}, ${ch(a.b, b.b)})`
}

/**
 * 把半透明前景（例如深色皮肤里的 rgba 主色淡底）叠到实底上，
 * 返回实色 rgb() 字符串，避免 contrast() 默认把半透明底合成到白色。
 */
function overlayOver(fgRaw, bgRaw) {
  const fg = parseColor(fgRaw)
  const bg = parseColor(bgRaw)
  if (!fg || !bg) return null
  const c = composite(fg, bg)
  return `rgb(${Math.round(c.r)}, ${Math.round(c.g)}, ${Math.round(c.b)})`
}

/** 递归解析 var(--x) 引用。 */
function resolveVar(name, vars, depth = 0) {
  if (depth > 10) return null
  const raw = vars[name]
  if (raw === undefined) return null
  const ref = raw.match(/^var\(\s*(--[\w-]+)\s*\)$/)
  if (ref) return resolveVar(ref[1], vars, depth + 1)
  return raw
}

/// ---- 读取变量 ----

const mainCss = stripComments(readFileSync(resolve(stylesDir, 'main.css'), 'utf8'))
const themeCss = stripComments(readFileSync(resolve(stylesDir, 'theme.css'), 'utf8'))

const rootVars = parseDecls(extractBlock(mainCss, ':root'))

const themeNames = [...themeCss.matchAll(/html\[data-theme='([\w-]+)'\]/g)].map((m) => m[1])
const uniqueThemes = [...new Set(themeNames)]

/** 深色共用块：把 --el-* 映射到 --aitp-*，解析时也要叠加。 */
const darkSharedVars = parseDecls(
  extractBlock(
    themeCss,
    [
      "html[data-theme='black'],",
      "html[data-theme='tech'],",
      "html[data-theme='industry'],",
      "html[data-theme='cyberpunk'],",
      "html[data-theme='ai']",
    ].join('\n'),
  ),
)

function varsOf(theme) {
  const own = parseDecls(extractBlock(themeCss, `html[data-theme='${theme}']`))
  return {
    ...rootVars,
    ...own,
    ...(DARK_THEMES.has(theme) ? darkSharedVars : {}),
  }
}

/// ---- 检查项 ----
// min 为硬阈值（低于即失败）；warn 为提示阈值
const CHECKS = [
  { label: '正文/面板', fg: '--aitp-text', bg: '--aitp-panel', min: 4.5 },
  { label: '正文/页面底', fg: '--aitp-text', bg: '--aitp-bg', min: 4.5 },
  { label: '次要文字/面板', fg: '--aitp-text-weak', bg: '--aitp-panel', min: 3.0, warn: 4.5 },
  { label: '占位文字/面板', fg: '--aitp-text-placeholder', bg: '--aitp-panel', min: 2.5, warn: 3.5 },
  /* 深色皮肤里主色同时是文字色（链接、plain 按钮、问答入口标签），必须按正文标准卡 */
  { label: '主色文字/面板', fg: '--el-color-primary', bg: '--aitp-panel', min: 4.5, darkOnly: true },
  { label: '主色/淡底', fg: '--el-color-primary', bg: '--aitp-primary-soft', bgBase: '--aitp-panel', min: 4.5, darkOnly: true },
  { label: '主色/light9', fg: '--el-color-primary', bg: '--el-color-primary-light-9', min: 4.5, darkOnly: true },
  { label: '占位/面板(深)', fg: '--aitp-text-placeholder', bg: '--aitp-panel', min: 4.5, darkOnly: true },
  { label: '主色/面板', fg: '--el-color-primary', bg: '--aitp-panel', min: 3.0 },
  /* 主按钮已与 --el-color-primary 解耦（走下面的 --aitp-primary-strong），
     深色皮肤里主色只当文字/图标色用，所有白字实底都换成 primary-strong；
     这条只用于浅色皮肤兜底，防个别遗留组件把白字压在主色上 */
  { label: '主色白字(组件)', fg: '#ffffff', bg: '--el-color-primary', min: 3.0, lightOnly: true },
  /* light-3 在 Element Plus 里主要当 hover 描边用，检查它与面板的可见度即可 */
  { label: 'hover描边/面板', fg: '--el-color-primary-light-3', bg: '--aitp-panel', min: 1.2 },
  { label: '按钮白字/按钮色', fg: '#ffffff', bg: '--aitp-primary-strong', min: 4.5 },
  { label: '按钮白字/按钮hover', fg: '#ffffff', bg: '--aitp-primary-strong-hover', min: 4.5 },
  { label: '按钮色/面板', fg: '--aitp-primary-strong', bg: '--aitp-panel', min: 2.5 },
  { label: '描边/面板', fg: '--aitp-border', bg: '--aitp-panel', min: 1.2 },
  { label: 'hover底/面板', fg: '--aitp-hover', bg: '--aitp-panel', min: 1.03, warn: 1.08 },
  { label: '主色淡底/面板', fg: '--aitp-primary-soft', bg: '--aitp-panel', min: 1.03, warn: 1.08 },
  /* 深色皮肤的表面分层：卡片靠描边，弹窗/浮层必须比页面底明显亮一档 */
  { label: '面板/页面底', fg: '--aitp-panel', bg: '--aitp-bg', min: 1.05, darkOnly: true },
  { label: '浮层/页面底', fg: '--aitp-overlay', bg: '--aitp-bg', min: 1.3, darkOnly: true },
  { label: '浮层/面板', fg: '--aitp-overlay', bg: '--aitp-panel', min: 1.12, darkOnly: true },
  { label: '浮层描边/浮层', fg: '--aitp-border-light', bg: '--aitp-overlay', min: 1.25, darkOnly: true },
]

const themes = ['default', ...uniqueThemes]
const FAILS = []
const WARNS = []

for (const theme of themes) {
  const vars = theme === 'default' ? rootVars : varsOf(theme)
  console.log(`\n[${theme}]`)
  for (const check of CHECKS) {
    if (check.darkOnly && !DARK_THEMES.has(theme)) continue
    if (check.lightOnly && DARK_THEMES.has(theme)) continue
    const fg = check.fg.startsWith('#') ? check.fg : resolveVar(check.fg, vars)
    const bg = check.bg.startsWith('#') ? check.bg : resolveVar(check.bg, vars)
    if (!fg || !bg) {
      console.log(`  SKIP  ${check.label}（变量缺失 ${!fg ? check.fg : check.bg}）`)
      continue
    }
    // 半透明底（深色皮肤的 rgba 主色淡底）先叠到实底上再算，否则会被当成白色背景
    const bgBase = check.bgBase ? resolveVar(check.bgBase, vars) : null
    const bgSolid = bgBase ? overlayOver(bg, bgBase) : bg
    const ratio = bgSolid ? contrast(fg, bgSolid) : null
    if (ratio === null) {
      console.log(`  SKIP  ${check.label}（颜色无法解析 ${fg} / ${bgSolid ?? bg}）`)
      continue
    }
    const ok = ratio >= check.min
    const warn = check.warn !== undefined && ratio < check.warn
    const value = ratio.toFixed(2)
    if (!ok) {
      FAILS.push(`${theme} · ${check.label} = ${value} < ${check.min}（${fg} on ${bgSolid}）`)
      console.log(`  FAIL  ${check.label.padEnd(14)} ${value}  < ${check.min}`)
    } else if (warn) {
      WARNS.push(`${theme} · ${check.label} = ${value} < ${check.warn}`)
      console.log(`  WARN  ${check.label.padEnd(14)} ${value}  (目标 ${check.warn})`)
    } else {
      console.log(`  PASS  ${check.label.padEnd(14)} ${value}`)
    }
  }

  /*
   * 状态标签：main.css 里用 color-mix 生成淡底/文字色，
   * 这里用相同的混合比例复算，防止改主题后标签又变成看不清/刺眼。
   */
  const panel = resolveVar('--aitp-panel', vars)
  const textColor = resolveVar('--aitp-text', vars)
  const primary = resolveVar('--el-color-primary', vars)
  if (panel && textColor && primary) {
    const semantic = {
      primary,
      success: '#67c23a',
      warning: '#e6a23c',
      danger: '#f56c6c',
      info: '#909399',
    }
    for (const [name, color] of Object.entries(semantic)) {
      // 浅底态：底 = 语义色 14% 叠面板；字 = 语义色 45% + 正文色 55%
      const softBg = mix(color, panel, 0.14)
      const softText = mix(color, textColor, 0.45)
      const softRatio = contrast(softText, softBg) ?? 0
      // 实底态：底 = 语义色 60% + 黑；字 = 白
      const solidBg = mix(color, '#000000', 0.6)
      const solidRatio = contrast('#ffffff', solidBg) ?? 0
      const label = `标签-${name}`
      if (softRatio < 4.5) {
        FAILS.push(`${theme} · ${label}浅底 = ${softRatio.toFixed(2)} < 4.5（${softText} on ${softBg}）`)
        console.log(`  FAIL  ${label}浅底`.padEnd(16) + ` ${softRatio.toFixed(2)}  < 4.5`)
      } else {
        console.log(`  PASS  ${label}浅底`.padEnd(16) + ` ${softRatio.toFixed(2)}`)
      }
      if (solidRatio < 4.5) {
        FAILS.push(`${theme} · ${label}实底 = ${solidRatio.toFixed(2)} < 4.5（白字 on ${solidBg}）`)
        console.log(`  FAIL  ${label}实底`.padEnd(16) + ` ${solidRatio.toFixed(2)}  < 4.5`)
      } else {
        console.log(`  PASS  ${label}实底`.padEnd(16) + ` ${solidRatio.toFixed(2)}`)
      }
    }

    /*
     * 问答助手的模式标记（红=大模型 / 绿=知识库 / 蓝=混合）：
     * 文字 = 模式色 45% + 正文色，底 = 模式色 12% 叠面板，与 SFC 里的规则一致。
     */
    const modeTones = { llm: '#d32f2f', kb: '#2e7d32', hybrid: '#1976d2' }
    for (const [name, color] of Object.entries(modeTones)) {
      const chipBg = mix(color, panel, 0.12)
      const chipText = mix(color, textColor, 0.45)
      const ratio = contrast(chipText, chipBg) ?? 0
      const label = `模式标记-${name}`
      if (ratio < 4.5) {
        FAILS.push(`${theme} · ${label} = ${ratio.toFixed(2)} < 4.5（${chipText} on ${chipBg}）`)
        console.log(`  FAIL  ${label}`.padEnd(16) + ` ${ratio.toFixed(2)}  < 4.5`)
      } else {
        console.log(`  PASS  ${label}`.padEnd(16) + ` ${ratio.toFixed(2)}`)
      }
    }
  }
}

console.log('')
if (WARNS.length) {
  console.log(`提示 ${WARNS.length} 项略低（不阻断）：`)
  for (const w of WARNS) console.log(`  - ${w}`)
}
if (FAILS.length) {
  console.log(`\n对比度不达标 ${FAILS.length} 项：`)
  for (const f of FAILS) console.log(`  - ${f}`)
  process.exit(1)
}
console.log(`\n全部主题对比度达标（${themes.length} 套皮肤 × ${CHECKS.length + 13} 项）`)
