/**
 * 产出物 JSON 归一化：与后端 `output_exporter._try_parse_case_json` 保持同一口径。
 *
 * 模型经常把 JSON 包在 ```json 围栏里，或套一层 `{ "cases": [...] }`。后端导出认这两种，
 * 前端曾经只认裸数组，于是出现「导出 Excel 正常、点采纳提示产出不是合法 JSON」。
 */

const FENCE_RE = /^```[a-zA-Z]*\s*|\s*```$/gm

/** 记录数组允许的外层包装键，顺序与后端一致。 */
const WRAP_KEYS = ['cases', 'list', 'data'] as const

export function stripFences(text: string): string {
  return text.replace(FENCE_RE, '').trim()
}

/** 截出最外层数组片段；没有成对中括号时返回去围栏后的全文。 */
export function extractJsonBlock(text: string): string {
  const raw = stripFences(text)
  const start = raw.indexOf('[')
  const end = raw.lastIndexOf(']')
  return start >= 0 && end > start ? raw.slice(start, end + 1) : raw
}

/**
 * 把产出文本解析成结构化值。先按原文解析，失败再按「去围栏 + 截取数组」解析，
 * 因此对合法 JSON 的行为与 `JSON.parse` 完全一致，只是多兜住两种常见包装。
 */
export function parseStructured(text: string): { ok: boolean; value: unknown } {
  if (!text.trim()) {
    return { ok: false, value: null }
  }
  for (const candidate of [text, extractJsonBlock(text)]) {
    try {
      return { ok: true, value: JSON.parse(candidate) }
    } catch {
      // 两种写法都不是合法 JSON 时按解析失败处理，由调用方决定怎么提示
    }
  }
  return { ok: false, value: null }
}

/** 数组优先；对象时按 cases / list / data 取内层数组。 */
export function unwrapRecords(value: unknown): Record<string, unknown>[] {
  let target = value
  if (!Array.isArray(target) && target && typeof target === 'object') {
    for (const key of WRAP_KEYS) {
      const inner = (target as Record<string, unknown>)[key]
      if (Array.isArray(inner)) {
        target = inner
        break
      }
    }
  }
  if (!Array.isArray(target)) {
    return []
  }
  return target.filter(
    (item): item is Record<string, unknown> =>
      Boolean(item) && typeof item === 'object' && !Array.isArray(item),
  )
}

/** 产出文本 → 可采纳的用例对象数组；拿不到就返回空数组。 */
export function parseCaseArray(text: string): Record<string, unknown>[] {
  const parsed = parseStructured(text)
  return parsed.ok ? unwrapRecords(parsed.value) : []
}
