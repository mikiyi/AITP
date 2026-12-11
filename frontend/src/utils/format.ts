/** 百分数统一格式：入参是 0~100 的百分数，页面展示保留两位小数。 */
export function percentText(value: number): string {
  const num = Number(value)
  return `${(Number.isFinite(num) ? num : 0).toFixed(2)}%`
}

const CASE_TYPE_LABELS: Record<string, string> = {
  functional: '功能测试',
  interface: '接口测试',
  boundary: '边界测试',
  security: '安全测试',
  ui: 'UI 测试',
  exception: '异常测试',
}

/** 用例类型下拉/多选统一候选项：值用后端枚举，展示用中文。 */
export const CASE_TYPE_OPTIONS = Object.entries(CASE_TYPE_LABELS).map(([value, label]) => ({
  value,
  label,
}))

const CASE_SOURCE_LABELS: Record<string, string> = {
  manual: '手工',
  ai_generated: 'AI 生成',
  imported: '导入',
  review: '评审',
}

/** 用例类型展示名，分类一律用中文。 */
export function caseTypeText(value: string): string {
  return CASE_TYPE_LABELS[value] ?? value
}

/** 用例来源展示名，和用例类型一样不要露出英文枚举。 */
export function caseSourceText(value: string): string {
  return CASE_SOURCE_LABELS[value] ?? value
}

/** 缺陷类型：与后端 BUG_TYPE 对齐，页面一律展示中文，不露出 functional 之类的枚举值。 */
const BUG_TYPE_LABELS: Record<string, string> = {
  functional: '功能',
  interface: '接口',
  boundary: '边界',
  security: '安全',
  ui: 'UI',
  exception: '异常',
  performance: '性能',
  other: '其他',
}

export function bugTypeText(value: string): string {
  return BUG_TYPE_LABELS[value] ?? value
}

/**
 * AI 供应商展示名：与后端 `common/constants.py` 的 PROVIDERS.label 保持一致。
 * 页面上不再直接渲染 dashscope / deepseek 这类内部编码。
 */
const PROVIDER_LABELS: Record<string, string> = {
  openai: 'OpenAI',
  dashscope: '通义千问',
  deepseek: 'DeepSeek 深度求索',
  sensenova: '商汤日日新',
  'minimax-cn': 'MiniMax 稀宇（国内）',
  'minimax-global': 'MiniMax（国际）',
  bigmodel: '智谱 BigModel',
  'xiaomi-mimo': '小米 MiMo',
  'kimi-cn': 'Kimi 月之暗面（国内）',
  'kimi-global': 'Kimi 月之暗面（国际）',
  'volcengine-ark': '火山引擎 方舟（豆包）',
  'tencent-hunyuan': '腾讯云 混元',
  siliconflow: '硅基流动 SiliconFlow',
  openrouter: 'OpenRouter',
  moark: '模力方舟（Gitee AI）',
  custom: '自定义兼容接口',
  ollama: '本地大模型 (Ollama)',
}

export function providerText(value: string): string {
  return PROVIDER_LABELS[value] ?? value
}

/** AI 接入协议展示名：openai_compat / ollama_native / anthropic 不外露。 */
const PROTOCOL_LABELS: Record<string, string> = {
  openai_compat: 'OpenAI 兼容',
  ollama_native: 'Ollama 原生',
  anthropic: 'Anthropic 兼容',
}

export function protocolText(value: string): string {
  return PROTOCOL_LABELS[value] ?? value
}

/** 运行平台展示名：Darwin 对用户没有意义，统一显示为 macOS。 */
const PLATFORM_LABELS: Record<string, string> = {
  Windows: 'Windows',
  Linux: 'Linux',
  Darwin: 'macOS',
}

export function platformText(value: string): string {
  return PLATFORM_LABELS[value] ?? value
}

/**
 * 接口返回的时间统一是 UTC ISO（`2026-11-03T10:13:16.275Z`），
 * 页面一律显示成本地时间 `2026-11-03 18:13:16`，不要把 ISO 串直接丢给用户。
 */
export function dateTimeText(value: unknown): string {
  if (value === null || value === undefined || value === '') {
    return '-'
  }
  const raw = String(value)
  const date = new Date(raw)
  if (Number.isNaN(date.getTime())) {
    return raw
  }
  const pad = (num: number) => String(num).padStart(2, '0')
  return (
    `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ` +
    `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
  )
}

/** 风险等级文案：high / low / 其它（无风险）。 */
export function riskLevelText(level: string): string {
  if (level === 'high') return '高风险'
  if (level === 'low') return '低风险'
  return '无风险'
}

/** 风险等级对应的标签色。 */
export function riskLevelTagType(level: string): 'danger' | 'warning' | 'info' {
  if (level === 'high') return 'danger'
  if (level === 'low') return 'warning'
  return 'info'
}
