/** 前端枚举常量：与后端 `common/enums.py` 及 `GET /meta/enums` 对齐。

这些值后端有权威源（下拉校验、状态机都按它走），前端各页直接从这里 import，
不要在页面里再写死一份 `['P0','P1','P2']`——那是字典漂移的根源
（回归页就曾因此漏了 P3，和用例页对不上）。
若后端枚举变了，同步改这里一份即可。
 */

/** 用例 / 回归条目优先级，与后端 CASE_PRIORITY 一致 */
export const CASE_PRIORITIES = ['P0', 'P1', 'P2', 'P3'] as const
export type CasePriority = (typeof CASE_PRIORITIES)[number]

/** 优先级下拉选项（label=value），给 el-select / 筛选直接用 */
export const CASE_PRIORITY_OPTIONS = CASE_PRIORITIES.map((p) => ({ label: p, value: p }))

/** 用例类型，与后端 CASE_TYPE 一致；中文标签给下拉与标签展示直接用 */
export const CASE_TYPES = ['functional', 'interface', 'boundary', 'security', 'ui', 'exception'] as const
export type CaseTypeCode = (typeof CASE_TYPES)[number]
export const CASE_TYPE_OPTIONS: Array<{ label: string; value: CaseTypeCode }> = [
  { label: '功能测试', value: 'functional' },
  { label: '接口测试', value: 'interface' },
  { label: '边界测试', value: 'boundary' },
  { label: '安全测试', value: 'security' },
  { label: 'UI 测试', value: 'ui' },
  { label: '异常测试', value: 'exception' },
]
export const CASE_TYPE_LABELS: Record<string, string> = Object.fromEntries(
  CASE_TYPE_OPTIONS.map((item) => [item.value, item.label]),
)

/** 缺陷严重级别，与后端 BUG_SEVERITY 一致 */
export const BUG_SEVERITIES = ['P0', 'P1', 'P2', 'P3'] as const
export type BugSeverity = (typeof BUG_SEVERITIES)[number]
export const BUG_SEVERITY_OPTIONS = BUG_SEVERITIES.map((s) => ({ label: s, value: s }))

/** 缺陷类型，与后端 BUG_TYPE 一致；列表、表单、详情共用一份中文标签。 */
export const BUG_TYPES = [
  'functional',
  'interface',
  'boundary',
  'security',
  'ui',
  'exception',
  'performance',
  'other',
] as const
export type BugTypeCode = (typeof BUG_TYPES)[number]
export const BUG_TYPE_OPTIONS: Array<{ label: string; value: BugTypeCode }> = [
  { label: '功能', value: 'functional' },
  { label: '接口', value: 'interface' },
  { label: '边界', value: 'boundary' },
  { label: '安全', value: 'security' },
  { label: 'UI', value: 'ui' },
  { label: '异常', value: 'exception' },
  { label: '性能', value: 'performance' },
  { label: '其他', value: 'other' },
]
