/** V2.9.0 UI 自愈 API（迁移 094）。
 *  单独导出，避免污染 index.ts / types.ts；类型就近定义。
 */
import { get, post, put } from './request'

export type UiHealMode = 'off' | 'suggest' | 'auto'
export type UiHealSource = 'scenario' | 'script'

export interface UiHealOption<T extends string = string> {
  value: T
  label: string
}

export interface UiHealCandidate {
  selector: string
  kind?: string
  score?: number
  source?: string
  name?: string
  text?: string
}

export interface UiHealAttempt {
  locator: string
  source?: string
  confidence?: number
  verify?: Record<string, unknown>
  retry?: { ok: boolean; error?: string }
  reject?: string
}

/** 原定位器在元素库里的匹配项，确认写回时供用户选择具体元素。 */
export interface UiHealElementCandidate {
  id: number
  name: string
  page: string
  selector: string
}

export interface UiHealEvent {
  id: number
  projectId: number
  scenarioId: number | null
  scenarioRunId: number | null
  stepNo: number | null
  stepName: string
  sourceType: UiHealSource
  sourceTypeLabel: string
  sourceRef: string
  pageUrl: string
  pageKey: string
  action: string
  failureKind: string
  failureKindLabel: string
  errorMessage: string
  oldLocator: string
  newLocator: string
  candidates: UiHealCandidate[]
  confidence: number
  verify: Record<string, unknown>
  evidence: { attempts?: UiHealAttempt[] }
  status: string
  statusLabel: string
  mode: UiHealMode
  modeLabel: string
  reviewer: string
  reviewedAt: string
  reviewNote: string
  createdAt: string
  /** 仅详情接口返回：原定位器对应的元素库候选。 */
  elementCandidates?: UiHealElementCandidate[]
}

export interface UiHealPage {
  list: UiHealEvent[]
  total: number
  pageNum: number
  pageSize: number
  statusOptions: UiHealOption[]
  sourceOptions: UiHealOption[]
  modes: UiHealOption[]
  mode: UiHealMode
  counts: Record<string, number>
}

export interface UiHealModeInfo {
  mode: UiHealMode
  modes: UiHealOption<UiHealMode>[]
  writeback: string
  healableActions: string[]
}

export interface UiHealGroupStat {
  total: number
  healed: number
}

export interface UiHealStats {
  mode: UiHealMode
  total: number
  healed: number
  failed: number
  pendingReview: number
  healRate: number
  cacheSize: number
  bySource: (UiHealGroupStat & { source: string; label: string })[]
  byKind: (UiHealGroupStat & { kind: string; label: string })[]
  topPages: (UiHealGroupStat & { pageKey: string })[]
  trend: { date: string; total: number; healed: number; failed: number }[]
}

export interface UiHealBatchResult {
  requested: number
  done: number
  skipped: number
  results: { id: number; ok: boolean; message: string }[]
}

export function getUiHealMode(): Promise<UiHealModeInfo> {
  return get<UiHealModeInfo>('/ui-heal/mode')
}

export function setUiHealMode(mode: UiHealMode): Promise<{ mode: UiHealMode }> {
  return put<{ mode: UiHealMode }>('/ui-heal/mode', { mode })
}

type UiHealQuery = Record<string, string | number | boolean | null | undefined>

export function listUiHealEvents(query: UiHealQuery = {}): Promise<UiHealPage> {
  return get<UiHealPage>('/ui-heal', query)
}

export function getUiHealEvent(id: number): Promise<UiHealEvent> {
  return get<UiHealEvent>(`/ui-heal/${id}`)
}

/** 人工确认：把新定位器写回元素库。自愈本身永不改元素库。 */
export function confirmUiHealEvent(id: number, body: { projectId: number; elementId?: number })
  : Promise<{ written: boolean; event: UiHealEvent; elementId: number }> {
  return post<{ written: boolean; event: UiHealEvent; elementId: number }>(
    `/ui-heal/${id}/confirm`, body,
  )
}

export function rejectUiHealEvent(id: number, body: { projectId: number; note?: string })
  : Promise<{ rejected: boolean; event: UiHealEvent }> {
  return post<{ rejected: boolean; event: UiHealEvent }>(`/ui-heal/${id}/reject`, body)
}

export function batchConfirmUiHeal(ids: number[], body: { projectId: number; note?: string })
  : Promise<UiHealBatchResult> {
  return post<UiHealBatchResult>('/ui-heal/batch-confirm', { ids, ...body })
}

export function batchRejectUiHeal(ids: number[], body: { projectId: number; note?: string })
  : Promise<UiHealBatchResult> {
  return post<UiHealBatchResult>('/ui-heal/batch-reject', { ids, ...body })
}

export function getUiHealStats(): Promise<UiHealStats> {
  return get<UiHealStats>('/ui-heal/stats')
}
