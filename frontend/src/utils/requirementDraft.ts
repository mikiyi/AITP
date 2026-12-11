/**
 * 需求原文的短 token 传递。
 *
 * 为什么需要：原文直接拼在地址栏（`?text=...`）会进浏览器历史、日志、分享链接，
 * 也可能被截图带出去。改成 URL 只带一个短 token，原文存在当前标签页
 * （sessionStorage + 内存），页面按 token 取回；关掉标签页即清，不跨设备、不落库。
 *
 * 兼容：旧深链仍可带 `text=`，取文本时 token 优先、`text` 兜底。
 */

const PREFIX = 'aitp.lab.draft.'
const MAX_DRAFTS = 8

/** 一条能力路由出处：落进执行记录后，产物页能回答「这一步是谁选的」。 */
export interface RequirementDraftRoute {
  capability: string
  score?: number
  reason?: string
  source?: 'ai' | 'fallback' | 'manual'
}

export interface RequirementDraftMeta {
  routes?: RequirementDraftRoute[]
}

interface StoredDraft {
  text: string
  meta?: RequirementDraftMeta
}

const memory = new Map<string, StoredDraft>()

/** 存一份原文（可带路由出处），返回短 token；空文本不产生 token。 */
export function saveRequirementDraft(text: string, meta?: RequirementDraftMeta): string {
  const value = text.trim()
  if (!value) return ''
  const token = `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`
  const draft: StoredDraft = { text: value, ...(meta ? { meta } : {}) }
  memory.set(token, draft)
  try {
    sessionStorage.setItem(PREFIX + token, JSON.stringify(draft))
    trimDrafts()
  } catch {
    // 隐私模式禁用存储时只靠内存：刷新后失效，但原文不会漏进 URL
  }
  return token
}

/** 按 token 取回原文；取不到返回空串。 */
export function readRequirementDraft(token: string): string {
  return loadDraft(token)?.text ?? ''
}

/** 按 token 取回路由出处；没有则返回空对象。 */
export function readRequirementDraftMeta(token: string): RequirementDraftMeta {
  return loadDraft(token)?.meta ?? {}
}

/**
 * 从路由查询串里还原原文：`textToken` 优先，旧深链的 `text` 兜底。
 * 原文既不在 URL 里、也取不到时返回空串，由页面提示用户重新输入。
 */
export function resolveRequirementText(query: Record<string, unknown>): string {
  const fromToken = readRequirementDraft(String(query.textToken ?? ''))
  if (fromToken) return fromToken
  return String(query.text ?? '')
}

/** 兼容早期只存纯文本的草稿：先按 JSON 解析，失败就当纯文本。 */
function loadDraft(token: string): StoredDraft | null {
  const key = String(token ?? '').trim()
  if (!key) return null
  const cached = memory.get(key)
  if (cached) return cached
  try {
    const raw = sessionStorage.getItem(PREFIX + key)
    if (!raw) return null
    let draft: StoredDraft
    try {
      const parsed = JSON.parse(raw) as StoredDraft | string
      draft = typeof parsed === 'string'
        ? { text: parsed }
        : { text: String(parsed.text ?? ''), meta: parsed.meta }
    } catch {
      draft = { text: raw }
    }
    memory.set(key, draft)
    return draft
  } catch {
    return null
  }
}

/** 只保留最近的若干份草稿：每次都新建 token，不清理会无限堆积。 */
function trimDrafts(): void {
  const keys: string[] = []
  for (let index = 0; index < sessionStorage.length; index += 1) {
    const key = sessionStorage.key(index)
    if (key?.startsWith(PREFIX)) keys.push(key)
  }
  keys.slice(0, Math.max(0, keys.length - MAX_DRAFTS)).forEach((key) => {
    sessionStorage.removeItem(key)
    memory.delete(key.slice(PREFIX.length))
  })
}
