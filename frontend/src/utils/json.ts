/** JSON 文本解析与美化工具（纯前端，不调后端）。 */

export interface JsonParseResult {
  /** 是否为空文本 */
  empty: boolean
  /** 是否为合法 JSON */
  ok: boolean
  /** 解析后的值 */
  value?: unknown
  /** 非法时的人类可读错误 */
  error?: string
}

function jsonErrorText(err: unknown): string {
  const msg = err instanceof Error ? err.message : String(err)
  return `不是合法的 JSON：${msg}`
}

/** 解析 JSON 文本，返回是否为空 / 合法 / 错误信息。 */
export function parseJson(text: string | null | undefined): JsonParseResult {
  const raw = String(text ?? '').trim()
  if (!raw) return { empty: true, ok: false }
  try {
    return { empty: false, ok: true, value: JSON.parse(raw) }
  } catch (err) {
    return { empty: false, ok: false, error: jsonErrorText(err) }
  }
}

/** 美化：合法返回缩进后的文本，非法返回错误信息，空文本标记 empty。 */
export function prettyJson(
  text: string | null | undefined,
): { ok: boolean; empty: boolean; text?: string; error?: string } {
  const parsed = parseJson(text)
  if (parsed.empty) return { ok: false, empty: true }
  if (!parsed.ok) return { ok: false, empty: false, error: parsed.error }
  return { ok: true, empty: false, text: JSON.stringify(parsed.value, null, 2) }
}

/** 判断文本是否为合法 JSON（空文本视为不合法）。 */
export function isValidJson(text: string | null | undefined): boolean {
  return parseJson(text).ok
}
