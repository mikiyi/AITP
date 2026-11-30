/**
 * 能力总览「智能匹配」结果的会话快照。
 *
 * 为什么需要：结果只存在组件内存里，路由 keep-alive 只保最近 6 个页面，
 * 用户点去别的页面再回来就丢了。这里按标签页存一份快照（sessionStorage），
 * 组件挂载时恢复；关掉标签页即清，不跨设备、不落库。
 */

import type { PreflightResult, RouteResponse } from '@/api/types'

export interface LabSnapshot {
  text: string
  attachmentIds: string[]
  result: RouteResponse
  preflight: PreflightResult | null
  selected: string[]
  savedAt: number
}

const KEY = 'aitp.lab.smartEntry.v1'

export function readLabSnapshot(): LabSnapshot | null {
  try {
    const raw = sessionStorage.getItem(KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw) as LabSnapshot
    if (!parsed?.result) return null
    return {
      text: String(parsed.text ?? ''),
      attachmentIds: Array.isArray(parsed.attachmentIds) ? parsed.attachmentIds : [],
      result: parsed.result,
      preflight: parsed.preflight ?? null,
      selected: Array.isArray(parsed.selected) ? parsed.selected : [],
      savedAt: Number(parsed.savedAt ?? 0),
    }
  } catch {
    return null
  }
}

export function writeLabSnapshot(snapshot: LabSnapshot): void {
  try {
    sessionStorage.setItem(KEY, JSON.stringify(snapshot))
  } catch {
    // 存储配额满时静默放弃：快照只是体验增强，不能影响主流程
  }
}

export function clearLabSnapshot(): void {
  try {
    sessionStorage.removeItem(KEY)
  } catch {
    // 同上
  }
}
