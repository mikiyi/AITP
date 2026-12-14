import {
  del,
  get,
  getBlob,
  getRequestProjectId,
  post,
  postBlob,
  postLong,
  put,
  request,
  LONG_TIMEOUT_MS,
  type BlobResult,
  type PagePayload,
} from './request'

/** 接口失败时错误提示里带的追踪号响应头：统一请求层读它，这里对外暴露常量。 */
export { TRACE_ID_HEADER } from './request'
import type {
  AdoptCaseItem,
  AiBudgetStatus,
  AiCostSummary,
  AiModelInfo,
  AiPriceTable,
  AiProfile,
  AiProfilePrice,
  AiRecord,
  AiRecordPage,
  AiSession,
  AiStatus,
  AiTask,
  AppDriverProbeResult,
  AppDriverSettings,
  AuditLog,
  AuthSession,
  AuthSessionPrecheck,
  AutomationCategoryInfo,
  AutomationInterpreters,
  AutomationRuntime,
  AutomationRun,
  AutomationRunPage,
  AutomationScript,
  AutomationScriptPage,
  AutoBackupForm,
  AutoBackupPlan,
  BackupListResult,
  BatchDeleteResult,
  BatchReviewResult,
  Bug,
  BugDraft,
  BugDraftList,
  BugLog,
  BugScreenshot,
  BusinessAttachment,
  CapabilitySpec,
  CaseDependency,
  CaseImportApplyResult,
  CaseImportBatch,
  CaseImportPreview,
  CasePatchDetail,
  CasePatchGenerateResult,
  CasePatchItem,
  CasePatchListResult,
  CaseQualityResult,
  CaseStabilityResult,
  CaseTreeNode,
  CiSettings,
  DbBackup,
  DocTemplate,
  DocTemplatePage,
  DocTemplateUpload,
  DocumentAttachment,
  EnvHealthHistoryResult,
  ExecutionEvidence,
  HomeCardItem,
  KnowledgeAnswer,
  AssistantArchiveDetail,
  AssistantArchiveItem,
  AssistantEgress,
  AssistantHistory,
  AssistantPreview,
  KnowledgeArticle,
  KnowledgeCategory,
  KnowledgeDraft,
  KnowledgeMigrateResult,
  KnowledgePool,
  KnowledgePoolLoaded,
  KnowledgePoolReleased,
  KnowledgePoolRuntime,
  KnowledgePoolSettings,
  KnowledgePoolSettingsPayload,
  KnowledgeRef,
  KnowledgeReindexResult,
  KnowledgeStorage,
  KnowledgeVersion,
  FixSuggestion,
  FixSuggestionGenerateResult,
  FixSuggestionPage,
  ImageAttachment,
  KnowledgeEmbeddingStatus,
  MaskInfo,
  MaskPreviewInfo,
  MaskRuleItem,
  MaskRulesResult,
  ModuleCoverageResult,
  ModuleNode,
  ModuleOption,
  NotificationChannel,
  NotificationChannelList,
  NotificationLogPage,
  PipelineCaseDraft,
  PipelineRun,
  PipelineRunDiff,
  PipelineRunList,
  PipelineResult,
  PreflightResult,
  Project,
  ProjectStakeholder,
  ProjectVersion,
  ProjectVersionListResult,
  PromptTemplate,
  QueueTask,
  QueueTaskPage,
  Regression,
  RegressionAdoptResult,
  RegressionDraft,
  RegressionItem,
  RegressionScopeDraft,
  ReleaseGate,
  ReleaseGateResult,
  Report,
  ReportFragment,
  ReportFailureSamples,
  ReportItem,
  ReportStats,
  ReportTrend,
  Requirement,
  RequirementImportAdopt,
  RequirementImportBatch,
  RequirementImportItem,
  RequirementImportSplit,
  RiskSelectionResult,
  SqlAnalysis,
  SqlScript,
  SqlScriptResult,
  RestoreResult,
  RouteResponse,
  SearchResult,
  SelfCheckResult,
  SystemConfigItem,
  TestEnv,
  TestEnvListResult,
  TestEnvProbe,
  TestCase,
  TestDataPreview,
  DataPool,
  EnvDiffResult,
  ApiScenario,
  ApiScenarioRunRecord,
  ApiScenarioRunResult,
  InterfaceBatchResult,
  InterfaceExecution,
  TestDataBatch,
  TestDataBatchPage,
  TestDataCatalog,
  TestDataMaskScheme,
  TestDataSample,
  ProjectPackageImportResult,
  ProjectPackagePreview,
  ExternalImportBatch,
  ExternalImportCatalog,
  ExternalImportConfig,
  ExternalImportMapping,
  ExternalImportPreview,
  ExternalImportResult,
  RoundMeta,
  RoundScopePreview,
  TestPlan,
  TestRun,
  TestRunCase,
  Todo,
  TodoPage,
  TodoStats,
  TraceabilityResult,
  ValidationCase,
  ValidationResult,
  ValidationRunTask,
  VersionCompare,
  WorkbenchEntry,
  WorkbenchOverview,
  XmindParseResult,
  DemoInjectResult,
  OnboardingState,
  ExecutionMatrix,
  MatrixBugResult,
  MatrixCompare,
  MatrixDetail,
  RetentionSettings,
  RetentionCleanupResult,
  ArchiveBundle,
  ArchiveBundleDetail,
  ExploratorySettings,
  ExploratoryMeta,
  ExplorationSession,
  ExplorationSessionDetail,
  FailureClusterResult,
  ImpactResult,
  McpCallLog,
  McpSettings,
  NotificationPreview,
} from './types'

/** 拼接下载类接口的查询串，跳过空值；缺 projectId 时补当前项目。 */
function exportUrl(path: string, query: Record<string, unknown>): string {
  const merged: Record<string, unknown> = { ...query }
  const projectId = getRequestProjectId()
  if (projectId && (merged.projectId === undefined || merged.projectId === null)) {
    merged.projectId = projectId
  }
  const params = new URLSearchParams()
  Object.entries(merged).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== '') {
      params.append(key, String(value))
    }
  })
  const qs = params.toString()
  return qs ? `/api/v1/${path}?${qs}` : `/api/v1/${path}`
}

/** 直接在新窗口打开的下载地址：同样补当前项目，避免绕过归属校验。 */
function scopedUrl(path: string): string {
  const projectId = getRequestProjectId()
  if (!projectId) return path
  return `${path}${path.includes('?') ? '&' : '?'}projectId=${projectId}`
}

/** 删除/批量删除补当前项目，让服务端归属校验真正生效；无当前项目则不加，保持兼容。 */
function projectQuery(): string {
  const projectId = getRequestProjectId()
  return projectId ? `?projectId=${projectId}` : ''
}

/** 同步执行接口/自动化脚本时，按脚本自身超时再留 1 分钟余量。 */
function runTimeout(body: Record<string, unknown>): number {
  const seconds = Number(body.timeoutSeconds)
  const own = Number.isFinite(seconds) && seconds > 0 ? seconds : 300
  return Math.max(LONG_TIMEOUT_MS, own * 1000 + 60_000)
}

/** 工作台概览。 */
export const workbenchApi = {
  /** 首页快捷入口点击上报，用于按使用频率排序。 */
  reportShortcut: (key: string) => post('/workbench/quick-entry/usage', { key }),
  overview: (projectId?: number, versionId?: number) =>
    get<WorkbenchOverview>('/workbench/overview', { projectId, versionId }),
  coverage: (projectId: number) => get('/workbench/coverage', { projectId }),
  entries: (query: Record<string, unknown> = {}) =>
    get<{ list: WorkbenchEntry[]; total: number }>('/workbench/entries', query as never),
  entry: (id: number) => get<WorkbenchEntry>(`/workbench/entries/${id}`),
  createEntry: (body: Record<string, unknown>) =>
    post<WorkbenchEntry>('/workbench/entries', body),
  updateEntry: (id: number, body: Record<string, unknown>) =>
    put<WorkbenchEntry>(`/workbench/entries/${id}`, body),
  publishEntry: (id: number) => post<WorkbenchEntry>(`/workbench/entries/${id}/publish`),
  archiveEntry: (id: number) => post<WorkbenchEntry>(`/workbench/entries/${id}/archive`),
  removeEntry: (id: number) => del(`/workbench/entries/${id}`),
  runEntry: (id: number, body: Record<string, unknown>) =>
    post<PipelineResult & { entryId: number; entryVersion: number }>(
      `/workbench/entries/${id}/run`,
      body,
    ),
}

/** 案例验证沙箱。 */
export const validationApi = {
  cases: (query: Record<string, unknown> = {}) =>
    get<{ list: ValidationCase[]; total: number }>('/validation/cases', query as never),
  case: (id: number) => get<ValidationCase>(`/validation/cases/${id}`),
  createCase: (body: Record<string, unknown>) => post<ValidationCase>('/validation/cases', body),
  updateCase: (id: number, body: Record<string, unknown>) =>
    put<ValidationCase>(`/validation/cases/${id}`, body),
  removeCase: (id: number) => del(`/validation/cases/${id}`),
  runCase: (id: number, body: Record<string, unknown> = {}) =>
    post<ValidationResult>(`/validation/cases/${id}/run`, body),
  runAll: (body: Record<string, unknown> = {}) =>
    post<ValidationRunTask>('/validation/run-all', body),
}

/** 回归清单。 */
export const regressionApi = {
  list: (query: Record<string, unknown> = {}) =>
    get<PagePayload<Regression>>('/regressions', query as never),
  get: (id: number) => get<Regression>(`/regressions/${id}`),
  create: (body: Record<string, unknown>) => post<Regression>('/regressions', body),
  update: (id: number, body: Record<string, unknown>) =>
    put<Regression>(`/regressions/${id}`, body),
  remove: (id: number) => del(`/regressions/${id}${projectQuery()}`),
  generate: (id: number, body: Record<string, unknown> = {}) =>
    postLong<{ id: number; created: number; items: RegressionItem[]; output: string }>(
      `/regressions/${id}/generate`,
      body,
    ),
  /** 按清单挂的项目版本推导「变更范围」草稿（全程本地，不调模型）。 */
  suggestScope: (id: number) => post<RegressionScopeDraft>(`/regressions/${id}/suggest-scope`, {}),
  /** 两段式第一步：只出草稿，不动明细。 */
  generateDraft: (id: number, body: Record<string, unknown> = {}) =>
    postLong<RegressionDraft>(`/regressions/${id}/generate-draft`, body),
  /** 两段式第二步：追加或替换地写进明细。 */
  adopt: (id: number, body: { items: unknown[]; mode: 'append' | 'replace'; output?: string }) =>
    post<RegressionAdoptResult>(`/regressions/${id}/items/adopt`, body),
  items: (id: number) => get<{ list: RegressionItem[] }>(`/regressions/${id}/items`),
  addItem: (id: number, body: Record<string, unknown>) =>
    post<RegressionItem>(`/regressions/${id}/items`, body),
  updateItem: (id: number, itemId: number, body: Record<string, unknown>) =>
    put<RegressionItem>(`/regressions/${id}/items/${itemId}`, body),
  removeItem: (id: number, itemId: number) => del(`/regressions/${id}/items/${itemId}`),
  /** 不带 result 即「服务端真跑取结论」，带 result 即手工回写（手工通过需证据）。 */
  execute: (id: number, results: Array<{ itemId: number; result?: string; remark?: string }>) =>
    post<{
      id: number
      status: string
      updated: number[]
      skipped: number[]
      /** 自动项的服务端真跑结果（GAP-33），条数即本次真跑了多少条。 */
      executed?: Array<Record<string, unknown>>
    }>(
      `/regressions/${id}/execute`,
      { results },
    ),
}

/** 测试计划：定义长期测试范围，可据此发起轮次。 */
export const testPlanApi = {
  list: (query: Record<string, unknown> = {}) =>
    get<PagePayload<TestPlan>>('/test-plans', query as never),
  get: (id: number) => get<TestPlan>(`/test-plans/${id}`),
  create: (body: Record<string, unknown>) => post<TestPlan>('/test-plans', body),
  update: (id: number, body: Record<string, unknown>) => put<TestPlan>(`/test-plans/${id}`, body),
  remove: (id: number) => del(`/test-plans/${id}`),
  createRun: (id: number, body: Record<string, unknown>) =>
    post<TestRun>(`/test-plans/${id}/runs`, body),
  previewScope: (id: number, body: Record<string, unknown>) =>
    post<RoundScopePreview>(`/test-plans/${id}/rounds/preview-scope`, body),
  fromTemplate: (id: number, body: Record<string, unknown>) =>
    post<{ runs: TestRun[] }>(`/test-plans/${id}/rounds/from-template`, body),
}

/** 测试轮次：一次具体执行，含用例快照与逐条结果。 */
export const testRunApi = {
  roundMeta: () => get<RoundMeta>('/test-runs/round-meta'),
  list: (query: Record<string, unknown> = {}) =>
    get<PagePayload<TestRun>>('/test-runs', query as never),
  get: (id: number) => get<TestRun>(`/test-runs/${id}`),
  envDiff: (id: number) => get<EnvDiffResult>(`/test-runs/${id}/env-diff`),
  /** V2.6.0：批量执行前的静态自检（用例范围、环境、登录态、定义与断言）。 */
  precheck: (id: number, body: { envId?: number } = {}) =>
    post<{
      canRun: boolean
      blockers: string[]
      warnings: string[]
      items: Array<{
        key: string
        label: string
        status: 'pass' | 'warn' | 'block'
        detail: string
        fix: string
      }>
      summary: { cases: number; blocked: number; warnings: number }
    }>(`/test-runs/${id}/precheck`, body),
  create: (body: Record<string, unknown>) => post<TestRun>('/test-runs', body),
  update: (id: number, body: Record<string, unknown>) => put<TestRun>(`/test-runs/${id}`, body),
  refreshScope: (id: number) =>
    post<{ runId: number; preset: string; count: number; prevRunId: number | null }>(
      `/test-runs/${id}/refresh-scope`,
    ),
  remove: (id: number) => del(`/test-runs/${id}`),
  addCases: (id: number, body: Record<string, unknown>) =>
    post<{ added: number[]; count: number; skipped: number[] }>(`/test-runs/${id}/cases`, body),
  /**
   * GAP-35 证据下钻：定位参数一次只认一个（evidenceId > runCaseId > bugId > regressionItemId > caseId）。
   * 单份证据直接返回对象，缺陷维度返回 `{ list }`；查不到时后端给 null，前端要降级成中文空态。
   */
  evidence: (query: Record<string, string | number>) =>
    get<ExecutionEvidence | { list: ExecutionEvidence[] } | null>('/test-runs/evidence', query),
  removeCase: (id: number, caseId: number) => del(`/test-runs/${id}/cases/${caseId}`),
  recordCase: (id: number, caseId: number, body: Record<string, unknown>) =>
    put<{ runCase: TestRunCase; run: TestRun }>(`/test-runs/${id}/cases/${caseId}`, body),
  batchRecord: (id: number, entries: unknown[], executedBy = '') =>
    post<{ updated: number[]; skipped: number[]; run: TestRun }>(`/test-runs/${id}/cases/batch`, {
      entries,
      executedBy,
    }),
  createBug: (id: number, caseId: number, body: Record<string, unknown> = {}) =>
    post<{ created: boolean; bugId: number; bugNo: string; runCaseId: number }>(
      `/test-runs/${id}/cases/${caseId}/bug`,
      body,
    ),
  runInterfaceCase: (id: number, caseId: number, body: Record<string, unknown> = {}) =>
    postLong<InterfaceExecution>(
      `/test-runs/${id}/cases/${caseId}/interface-run`,
      body,
      runTimeout(body),
    ),
  runInterfaceBatch: (id: number, body: Record<string, unknown> = {}) =>
    postLong<InterfaceBatchResult | { queued: boolean; task: QueueTask; runId: number; envId: number }>(
      `/test-runs/${id}/interface-run`,
      body,
      runTimeout(body),
    ),
  complete: (id: number, remark = '') => post<TestRun>(`/test-runs/${id}/complete`, { remark }),
  automationRuns: (id: number) =>
    get<{ list: AutomationRun[] }>(`/test-runs/${id}/automation-runs`),
  runAutomation: (id: number, body: Record<string, unknown>) =>
    postLong<
      | { total: number; runs: AutomationRun[]; runId: number }
      | { queued: boolean; tasks: QueueTask[]; runId: number }
    >(`/test-runs/${id}/automation-run`, body, runTimeout(body)),
  exportUrl: (id: number, query: Record<string, unknown>) =>
    exportUrl(`test-runs/${id}/export`, query),
}

/** GAP-43 执行矩阵：定义 → 一次调度 → 跨格对比归因 → 普遍失败转缺陷。 */
export const executionMatrixApi = {
  list: (query: Record<string, unknown>) =>
    get<PagePayload<ExecutionMatrix>>('/execution-matrices', query as never),
  create: (body: Record<string, unknown>) => post<MatrixDetail>('/execution-matrices', body),
  get: (id: number) => get<MatrixDetail>(`/execution-matrices/${id}`),
  remove: (id: number) => del(`/execution-matrices/${id}`),
  run: (id: number, body: Record<string, unknown> = {}) =>
    post<{ queued: boolean; task: QueueTask; prodEnvs: string[] }>(
      `/execution-matrices/${id}/run`, body,
    ),
  compare: (id: number) => get<MatrixCompare>(`/execution-matrices/${id}/compare`),
  createBugs: (id: number, body: Record<string, unknown> = {}) =>
    post<MatrixBugResult>(`/execution-matrices/${id}/bugs`, body),
}

/** 需求追溯矩阵。 */
export const traceabilityApi = {
  get: (query: Record<string, unknown>) =>
    get<TraceabilityResult>('/traceability', query as never),
  modules: (query: { projectId: number; runId?: number }) =>
    get<{
      list: Array<{
        moduleId: number
        parentId: number | null
        name: string
        nodeType: string
        modulePath: string
        requirementCount: number
        subtreeRequirementCount: number
        caseCount: number
        subtreeCaseCount: number
        passed: number
        failed: number
        blocked: number
        notExecuted: number
        executedRate: number
        coverageLabel: string
      }>
      total: number
      runId: number | null
      summary: {
        requirementTotal: number
        caseTotal: number
        unboundRequirements: number
        unboundCases: number
      }
    }>('/traceability/modules', query as never),
  exportUrl: (query: Record<string, unknown>) => exportUrl('traceability/export', query),
}

/** 发布准入 / 质量门禁。 */
export const releaseGateApi = {
  list: (query: Record<string, unknown> = {}) =>
    get<PagePayload<ReleaseGate>>('/release-gates', query as never),
  get: (id: number) => get<ReleaseGate>(`/release-gates/${id}`),
  preview: (body: Record<string, unknown>) =>
    post<ReleaseGateResult>('/release-gates/preview', body),
  create: (body: Record<string, unknown>) => post<ReleaseGate>('/release-gates', body),
  remove: (id: number) => del(`/release-gates/${id}`),
  /** 六项准入阈值的后端默认值，供「恢复默认」读取。 */
  thresholdDefaults: () =>
    get<Record<string, number>>('/release-gates/threshold-defaults'),
}

/** 任务清单。 */export const todoApi = {
  list: (query: Record<string, unknown> = {}) =>
    get<TodoPage>('/todos', query as never),
  get: (id: number) => get<Todo>(`/todos/${id}`),
  create: (body: Record<string, unknown>) => post<Todo>('/todos', body),
  update: (id: number, body: Record<string, unknown>) => put<Todo>(`/todos/${id}`, body),
  toggle: (id: number) => post<Todo>(`/todos/${id}/toggle`),
  remove: (id: number) => del<{ id: number; deleted: boolean; removed: number[] }>(`/todos/${id}`),
  move: (id: number, direction: 'up' | 'down') =>
    post<{ moved: boolean; reason?: string }>(`/todos/${id}/move`, { direction }),
  batchUpdate: (ids: number[], body: Record<string, unknown>) =>
    post<{ updated: number[]; count: number; skipped: number[] }>('/todos/batch-update', {
      ids,
      ...body,
    }),
  batchDelete: (ids: number[]) =>
    post<{ deleted: number[]; count: number; skipped: number[] }>('/todos/batch-delete', { ids }),
  reorder: (ids: number[]) => post<{ ordered: number[]; count: number }>('/todos/reorder', { ids }),
  stats: (query: Record<string, unknown> = {}) => get<TodoStats>('/todos/stats', query as never),
  categories: (query: Record<string, unknown> = {}) =>
    get<{ list: TodoStats['categories'] }>('/todos/categories', query as never),
}

/** 项目。 */
export const projectApi = {
  list: (query: Record<string, unknown> = {}) =>
    get<PagePayload<Project>>('/projects', query as never),
  options: () => get<Project[]>('/projects/options'),
  get: (id: number) => get<Project>(`/projects/${id}`),
  create: (body: Partial<Project>) => post<Project>('/projects', body),
  update: (id: number, body: Partial<Project>) => put<Project>(`/projects/${id}`, body),
  remove: (id: number) => del(`/projects/${id}`),
  restore: (id: number) => post<Project>(`/projects/${id}/restore`),
}

/** 项目版本：一个项目下可建多套版本，各测试资产通过 versionId 关联。 */
export const projectVersionApi = {
  list: (projectId: number) =>
    get<ProjectVersionListResult>('/project-versions', { projectId } as never),
  get: (id: number) => get<ProjectVersion>(`/project-versions/${id}`),
  create: (body: Partial<ProjectVersion>) => post<ProjectVersion>('/project-versions', body),
  update: (id: number, body: Partial<ProjectVersion>) =>
    put<ProjectVersion>(`/project-versions/${id}`, body),
  remove: (id: number) => del(`/project-versions/${id}`),
}

/** 项目干系人：项目与版本页的「项目干系人」子页签。 */
export const projectStakeholderApi = {
  list: (query: Record<string, unknown> = {}) =>
    get<PagePayload<ProjectStakeholder>>('/project-stakeholders', query as never),
  create: (body: Partial<ProjectStakeholder>) =>
    post<ProjectStakeholder>('/project-stakeholders', body),
  update: (id: number, body: Partial<ProjectStakeholder>) =>
    put<ProjectStakeholder>(`/project-stakeholders/${id}`, body),
  remove: (id: number) => del(`/project-stakeholders/${id}`),
}

/** 需求。 */
export const requirementApi = {
  list: (query: Record<string, unknown> = {}) =>
    get<PagePayload<Requirement>>('/requirements', query as never),
  get: (id: number) => get<Requirement>(`/requirements/${id}`),
  create: (body: Partial<Requirement>) => post<Requirement>('/requirements', body),
  update: (id: number, body: Partial<Requirement>) => put<Requirement>(`/requirements/${id}`, body),
  remove: (id: number) => del(`/requirements/${id}${projectQuery()}`),
  batchRemove: (ids: number[]) => post<BatchDeleteResult>('/requirements/batch-delete', { ids, projectId: getRequestProjectId() }),
  batchUpdate: (ids: number[], body: Record<string, unknown>) =>
    post<{ updated: number[]; count: number; skipped: number[] }>('/requirements/batch-update', {
      ids, projectId: getRequestProjectId(), ...body,
    }),
  /** 四期专项 D：需求文档批量拆分（只回勾选建议，不落需求）。 */
  splitImport: (body: {
    projectId: number
    text: string
    fileName?: string
    profileId?: number
    maxItems?: number
    attachmentIds?: string[]
  }) => post<RequirementImportSplit>('/requirements/import/split', body),
  /** 批量采纳勾选的需求建议。 */
  adoptImport: (body: {
    projectId: number
    items: RequirementImportItem[]
    importId?: number
    fingerprint?: string
    fileName?: string
    versionId?: number
  }) => post<RequirementImportAdopt>('/requirements/import/adopt', body),
  /** 最近导入批次。 */
  imports: (projectId: number, limit = 20) =>
    get<{ list: RequirementImportBatch[] }>('/requirements/imports', { projectId, limit }),
  exportUrl: (query: Record<string, unknown>) => exportUrl('requirements/export', query),
}

/** 四级模块树。 */
export const apiScenarioApi = {
  list: (query: Record<string, unknown> = {}) =>
    get<PagePayload<ApiScenario>>('/api-scenarios', query as never),
  get: (id: number) => get<ApiScenario>(`/api-scenarios/${id}`),
  create: (body: Record<string, unknown>) => post<ApiScenario>('/api-scenarios', body),
  update: (id: number, body: Record<string, unknown>) => put<ApiScenario>(`/api-scenarios/${id}`, body),
  remove: (id: number) => del(`/api-scenarios/${id}`),
  copy: (id: number) => post<ApiScenario>(`/api-scenarios/${id}/copy`, {}),
  /** 执行场景：projectId 走 query（服务端作用域校验只读 query 参数）。
   * 传 async=true 走任务队列，立即返回 task；不传则同步返回完整轨迹。 */
  run: (id: number, body: Record<string, unknown> = {}) => {
    const projectId = getRequestProjectId()
    const suffix = projectId ? `?projectId=${projectId}` : ''
    return post<ApiScenarioRunResult | { queued: boolean; task: QueueTask }>(
      `/api-scenarios/${id}/run${suffix}`, body,
    )
  },
  runs: (id: number, query: Record<string, unknown> = {}) =>
    get<PagePayload<ApiScenarioRunRecord>>(`/api-scenarios/${id}/runs`, query as never),
  trend: (id: number) => get<{ points: { runNo: string; passed: boolean; durationMs: number; createdAt: string }[]; total: number; passRate: number | null }>(`/api-scenarios/${id}/trend`),
  toBug: (id: number, runId: number) => post<{ bugId: number; bugNo: string }>(`/api-scenarios/${id}/runs/${runId}/to-bug`, {}),
  reportUrl: (id: number, runId: number) =>
    scopedUrl(`/api/v1/api-scenarios/${id}/runs/${runId}/report`),
  metrics: () => get<{ list: { category: string; categoryLabel: string; total: number; success: number; passRate: number | null; avgDurationMs: number; p95DurationMs: number }[] }>('/automation/metrics'),
}

export const schedulesApi = {
  list: (query: Record<string, unknown> = {}) => get<PagePayload<Record<string, unknown>>>('/schedules', query as never),
  create: (body: Record<string, unknown>) => post<Record<string, unknown>>('/schedules', body),
  update: (id: number, body: Record<string, unknown>) => put<Record<string, unknown>>(`/schedules/${id}`, body),
  remove: (id: number) => del(`/schedules/${id}`),
  trigger: (id: number) => post<{ taskId: number }>(`/schedules/${id}/trigger`, {}),
}

export const moduleApi = {
  tree: (projectId: number) =>
    get<{ projectId: number; tree: ModuleNode[] }>('/modules/tree', { projectId }),
  options: (projectId: number, all = false) =>
    get<ModuleOption[]>('/modules/options', { projectId, all: all ? 1 : undefined }),
  get: (id: number) => get<ModuleNode>(`/modules/${id}`),
  create: (body: Record<string, unknown>) => post<ModuleNode>('/modules', body),
  update: (id: number, body: Record<string, unknown>) => put<ModuleNode>(`/modules/${id}`, body),
  move: (id: number, parentId: number | null) => post(`/modules/${id}/move`, { parentId }),
  remove: (id: number) =>
    del<{ id: number; deleted: boolean; nodes: number }>(`/modules/${id}`),
  batchRemove: (ids: number[], projectId?: number | null) =>
    post<{ roots: number; deleted: number }>('/modules/batch-delete', { ids, projectId }),
  capabilities: (id: number) => get(`/modules/${id}/capabilities`),
  /** 层级角色级全局能力（节点单独配置优先）。 */
  roleCapabilities: () =>
    get<{ roles: Array<{ role: string; label: string }>; bindings: Record<string, string[]> }>(
      '/modules/role-capabilities'),
  setRoleCapabilities: (bindings: Record<string, string[]>) =>
    put<{ roles: Array<{ role: string; label: string }>; bindings: Record<string, string[]> }>(
      '/modules/role-capabilities', { bindings }),
  setCapabilities: (id: number, capabilities: unknown[]) =>
    put(`/modules/${id}/capabilities`, { capabilities }),
  /** 按项目(+版本)需求的建议功能点路径补全功能点树；只追加，不覆盖。 */
  autoCreateFromRequirements: (projectId: number, versionId?: number | null) =>
    post<{ created: number; linked: number; skipped: number; total: number }>(
      '/modules/auto-create', { projectId, versionId }),
}

/** 测试用例。 */
export const caseApi = {
  list: (query: Record<string, unknown> = {}) =>
    get<PagePayload<TestCase>>('/test-cases', query as never),
  get: (id: number) => get<TestCase>(`/test-cases/${id}`),
  create: (body: Record<string, unknown>) => post<TestCase>('/test-cases', body),
  update: (id: number, body: Record<string, unknown>) => put<TestCase>(`/test-cases/${id}`, body),
  remove: (id: number) => del(`/test-cases/${id}${projectQuery()}`),
  previewTestData: (value: string, projectId?: number | null) =>
    post<TestDataPreview>('/test-cases/preview-test-data', { value, projectId }),
  batchRemove: (ids: number[]) => post<BatchDeleteResult>('/test-cases/batch-delete', { ids, projectId: getRequestProjectId() }),
  execute: (id: number, body: Record<string, unknown>) => post(`/test-cases/${id}/execute`, body),
  runInterface: (id: number, body: Record<string, unknown> = {}) =>
    postLong<InterfaceExecution>(`/test-cases/${id}/interface-run`, body, runTimeout(body)),
  coverage: (projectId: number) => get('/test-cases/coverage', { projectId }),
  /** 功能点用例树：树上每个功能点挂自己的用例，未挂功能点的用例单独返回，供用例列表左侧筛选面板。 */
  tree: (projectId: number, versionId?: number | null, pageSize?: number) =>
    get<{
      list: CaseTreeNode[]
      orphans: TestCase[]
      total: number
      /** 未关联功能点的用例总数：orphans 只是单批回传，条数以上限后的这个为准。 */
      orphanCount: number
      /** 单批回传的用例条数上限（后端默认 200）。 */
      pageSize: number
      /** 还有下一批时的游标；为 0 表示本批已取完。 */
      nextCursor: number
      /** 本批实际回传的用例条数。 */
      returned: number
    }>('/test-cases/tree', {
      projectId,
      versionId,
      pageSize,
    }),
  coverageModules: (projectId: number, versionId?: number | null) =>
    get<ModuleCoverageResult>('/test-cases/coverage/modules', { projectId, versionId }),
  /** V2.6.0：用例集体检（缺失项 / 重复 / 可执行性），本地规则计算。 */
  quality: (query: {
    projectId: number
    moduleId?: number
    versionId?: number
  }) => get<CaseQualityResult>('/test-cases/quality', query as never),
  /** V2.6.0：批量取稳定性；不传 caseIds 时后端按项目取前 500 条。 */
  stability: (projectId: number, caseIds: number[] = []) =>
    get<CaseStabilityResult>('/test-cases/stability', {
      projectId,
      caseIds: caseIds.length ? caseIds.join(',') : undefined,
    }),
  /** V2.6.0：按变更范围做风险驱动选测。 */
  riskSelection: (body: {
    projectId: number
    versionId?: number | null
    changeScope: string
    moduleIds?: number[]
    limit?: number
  }) => post<RiskSelectionResult>('/test-cases/risk-selection', body),
  /** V2.6.0：对选中的用例集下达一条修订指令，生成待审 patch；无模型时返回 generated=false。 */
  generatePatch: (body: {
    projectId: number
    caseIds: number[]
    instruction: string
    profileId?: number
    attachmentIds?: string[]
  }) => post<CasePatchGenerateResult>('/test-cases/patches', body),
  /** V2.6.0：最近修订批次。 */
  listPatches: (projectId: number, limit = 20) =>
    get<CasePatchListResult>('/test-cases/patches', { projectId, limit }),
  /** V2.6.0：修订批次详情。 */
  getPatch: (id: number, projectId: number) =>
    get<CasePatchDetail>(`/test-cases/patches/${id}`, { projectId }),
  /** V2.6.0：采纳一条修订，写回目标字段。 */
  adoptPatchItem: (itemId: number, projectId: number) =>
    post<{ applied: boolean; item: CasePatchItem; caseId: number }>(
      `/test-cases/patches/items/${itemId}/adopt`,
      { projectId },
    ),
  /** V2.6.0：忽略一条修订。 */
  dismissPatchItem: (itemId: number, projectId: number) =>
    post<{ dismissed: boolean; item: CasePatchItem }>(
      `/test-cases/patches/items/${itemId}/dismiss`,
      { projectId },
    ),
  /** V2.6.0：最近的导入批次。 */
  listImportBatches: (projectId: number, limit = 20) =>
    get<{ items: CaseImportBatch[] }>('/test-cases/import/batches', { projectId, limit }),
  adopt: (body: {
    projectId: number
    moduleId?: number | null
    requirementId?: number | null
    versionId?: number | null
    cases: AdoptCaseItem[]
    /** AI 执行记录号：与 cases 构成后端幂等键，双击/重试不重复建用例 */
    recordId?: number
  }) =>
    post<{
      created: Array<{ id: number; caseNo: string; origin?: string }>
      count: number
      revision: { total: number; ai: number; aiEdited: number; manual: number; revisionRate: number }
    }>(
      '/test-cases/adopt',
      body,
    ),
  importExcel: (form: FormData) =>
    request<CaseImportPreview | CaseImportApplyResult>('/test-cases/import', {
      method: 'POST',
      body: form,
      timeoutMs: LONG_TIMEOUT_MS,
    }),
  exportUrl: (query: Record<string, unknown>) => exportUrl('test-cases/export', query),
}

/** 独立数据池：项目内共享测试数据，用例 / 场景用 pool:<名称> 引用。 */
export const dataPoolApi = {
  list: (query: Record<string, unknown> = {}) =>
    get<PagePayload<DataPool>>('/data-pools', query as never),
  get: (id: number) => get<DataPool>(`/data-pools/${id}`),
  create: (body: Record<string, unknown>) => post<DataPool>('/data-pools', body),
  update: (id: number, body: Record<string, unknown>) => put<DataPool>(`/data-pools/${id}`, body),
  remove: (id: number) => del(`/data-pools/${id}`),
  preview: (id: number) => post<TestDataPreview>(`/data-pools/${id}/preview`),
}

/** 缺陷。 */
export const bugApi = {
  list: (query: Record<string, unknown> = {}) =>
    get<PagePayload<Bug>>('/bugs', query as never),
  get: (id: number) => get<Bug>(`/bugs/${id}`),
  create: (body: Record<string, unknown>) => post<Bug>('/bugs', body),
  update: (id: number, body: Record<string, unknown>) => put<Bug>(`/bugs/${id}`, body),
  remove: (id: number) => del(`/bugs/${id}${projectQuery()}`),
  batchRemove: (ids: number[]) => post<BatchDeleteResult>('/bugs/batch-delete', { ids, projectId: getRequestProjectId() }),
  transition: (id: number, body: Record<string, unknown>) => post(`/bugs/${id}/transition`, body),
  logs: (id: number) => get<BugLog[]>(`/bugs/${id}/logs`),
  /** GAP-35 缺陷下钻执行证据：直挂本缺陷的快照 + 来源轮次用例的快照合并成一份清单。 */
  evidence: (id: number) =>
    get<{ list: ExecutionEvidence[]; total: number; latest: ExecutionEvidence | null; hint: string }>(
      `/bugs/${id}/evidence`,
    ),
  linkCases: (id: number, caseIds: number[]) => post(`/bugs/${id}/cases`, { caseIds }),
  unlinkCases: (id: number, caseIds: number[]) => del(`/bugs/${id}/cases`, { caseIds }),
  screenshots: (id: number) => get<{ list: BugScreenshot[] }>(`/bugs/${id}/screenshots`),
  uploadScreenshots: (id: number, form: FormData) =>
    request<{ list: BugScreenshot[] }>(`/bugs/${id}/screenshots`, {
      method: 'POST',
      body: form,
      timeoutMs: LONG_TIMEOUT_MS,
    }),
  removeScreenshot: (id: number, shotId: number) =>
    del<{ deleted: boolean; id: number }>(`/bugs/${id}/screenshots/${shotId}`),
  screenshotUrl: (id: number, shotId: number) =>
    scopedUrl(`/api/v1/bugs/${id}/screenshots/${shotId}/file`),
  stats: () => get('/bugs/stats'),
  /** 缺陷待审区：自动化 / 场景 / MCP 提交的候选缺陷。 */
  drafts: (query: Record<string, unknown> = {}) =>
    get<BugDraftList>('/bugs/drafts', query as never),
  /** 确认待审缺陷：生成正式缺陷并回填 draft.bugId。 */
  confirmDraft: (id: number, body: Record<string, unknown> = {}) =>
    post<{ draft: BugDraft; bugId: number; bugNo: string; title: string }>(
      `/bugs/drafts/${id}/confirm`,
      body,
    ),
  /** 忽略待审缺陷：不生成正式缺陷，原因写回草稿描述。 */
  ignoreDraft: (id: number, note = '') =>
    post<{ draft: BugDraft }>(`/bugs/drafts/${id}/ignore`, { note }),
  exportUrl: (query: Record<string, unknown>) => exportUrl('bugs/export', query),
}

/** 业务对象持久附件：缺陷 / 用例 / 轮次 / 探索会话等。 */
export const attachmentApi = {
  list: (ownerType: string, ownerId: number) =>
    get<{ list: BusinessAttachment[]; total: number }>('/attachments', { ownerType, ownerId }),
  upload: (form: FormData) =>
    request<{ list: BusinessAttachment[]; skipped: BusinessAttachment[] }>('/attachments', {
      method: 'POST',
      body: form,
      timeoutMs: LONG_TIMEOUT_MS,
    }),
  remove: (id: number) => del<{ id: number; deleted: boolean }>(`/attachments/${id}`),
  fileUrl: (id: number) => scopedUrl(`/api/v1/attachments/${id}/file`),
}

/** 知识库：待审池 + 正式库。 */
export const knowledgeApi = {
  /** 知识库问答助手：kb 纯本地检索 / llm 纯大模型 / hybrid 检索 + 大模型补强。 */
  ask: (body: {
    question: string
    mode: 'kb' | 'llm' | 'hybrid'
    sessionId?: number | null
    attachmentIds?: string[]
    projectId?: number | null
  }) =>
    postLong<KnowledgeAnswer>('/knowledge/ask', body),
  /** 问答助手历史：默认最近一条会话，页面挂载时回放，换菜单/重启后不丢问答。 */
  assistantHistory: (
    sessionId?: number | null,
    options?: { projectId?: number; beforeId?: number; limit?: number },
  ) =>
    get<AssistantHistory>('/knowledge/assistant/history', {
      ...(sessionId ? { sessionId } : {}),
      ...(options?.projectId ? { projectId: options.projectId } : {}),
      ...(options?.beforeId ? { beforeId: options.beforeId } : {}),
      ...(options?.limit ? { limit: options.limit } : {}),
    }),
  /** 列出指定会话的历史归档（超过 50 轮的对话自动归档）。 */
  assistantArchives: (sessionId: number) =>
    get<{ list: AssistantArchiveItem[] }>('/knowledge/assistant/archives', { sessionId }),
  /** 查看某个归档的完整对话内容。 */
  assistantArchiveDetail: (archiveId: number) =>
    get<AssistantArchiveDetail>(`/knowledge/assistant/archives/${archiveId}`),
  assistantSaveThinking: (body: { sessionId: number; answeredAt: string; text: string }) =>
    post<{ saved: boolean; messageId: number }>('/knowledge/assistant/save-thinking', body),
  /** 把模型回答连同溯源信息加入待审池；同一问同答同时间只入池一次。 */
  addAssistantAnswer: (body: Record<string, unknown>) =>
    post<KnowledgeDraft>('/knowledge/assistant/add', body),
  /** 问答链路外发评估：只看实际会用的首选模型，本地首选不算外发。 */
  assistantEgress: (mode: 'llm' | 'hybrid') =>
    get<AssistantEgress>('/knowledge/assistant/egress', { mode }),
  /** 外发前的站内检查：问答助手来源正式条目的 .md 全文与落盘路径。 */
  assistantPreview: () => get<AssistantPreview>('/knowledge/assistant/preview'),
  /** 发起问答助手来源条目的自动整理，只产出待审版本。 */
  organizeArticle: (id: number, body: Record<string, unknown> = {}) =>
    postLong(`/knowledge/articles/${id}/organize`, body),
  organizeStatus: (id: number) =>
    get<{
      articleId: number
      organizeStatus: '' | 'pending' | 'running' | 'done'
      organizeAt: string | null
      task: { status: string; statusLabel: string; errorMessage: string } | null
    }>(`/knowledge/articles/${id}/organize`),
  /** 分类清单：内置中文分类 + 自定义分类。 */
  categories: () => get<{ list: KnowledgeCategory[] }>('/knowledge/categories'),
  /** 四期专项 B：嵌入通道与向量索引概览。 */
  embeddingStatus: () => get<KnowledgeEmbeddingStatus>('/knowledge/embedding/status'),
  /** 整库增量重建向量索引；无可用嵌入模型时 usable=false（不报错）。 */
  rebuildEmbedding: (projectId?: number) =>
    post<KnowledgeEmbeddingStatus>('/knowledge/embedding/rebuild',
      projectId ? { projectId } : {}),  createCategory: (name: string) => post<KnowledgeCategory>('/knowledge/categories', { name }),
  removeCategory: (id: number) => del(`/knowledge/categories/${id}`),
  listDrafts: (query: Record<string, unknown> = {}) =>
    get<PagePayload<KnowledgeDraft>>('/knowledge/drafts', query as never),
  createDraft: (body: Record<string, unknown>) => post<KnowledgeDraft>('/knowledge/drafts', body),
  updateDraft: (id: number, body: Record<string, unknown>) =>
    put<KnowledgeDraft>(`/knowledge/drafts/${id}`, body),
  reviewDraft: (id: number, action: 'approve' | 'reject', comment = '') =>
    post(`/knowledge/drafts/${id}/review`, { action, comment }),
  batchReview: (draftIds: number[], action: 'approve' | 'reject', comment = '') =>
    post<BatchReviewResult>('/knowledge/drafts/batch-review', { draftIds, action, comment }),
  listArticles: (query: Record<string, unknown> = {}) =>
    get<PagePayload<KnowledgeArticle>>('/knowledge/articles', query as never),
  exportArticlesUrl: (query: Record<string, unknown>) => exportUrl('knowledge/articles/export', query),
  getArticle: (id: number) => get<KnowledgeArticle>(`/knowledge/articles/${id}${projectQuery()}`),
  updateArticle: (id: number, body: Record<string, unknown>) =>
    put<KnowledgeArticle>(`/knowledge/articles/${id}`, body),
  removeArticle: (id: number) => del(`/knowledge/articles/${id}`),
  revokeArticle: (id: number) => post(`/knowledge/articles/${id}/revoke`),
  restoreArticle: (id: number) => post(`/knowledge/articles/${id}/restore`),
  listVersions: (id: number) =>
    get<KnowledgeVersion[]>(`/knowledge/articles/${id}/versions${projectQuery()}`),
  getVersion: (id: number, version: number) =>
    get<KnowledgeVersion>(`/knowledge/articles/${id}/versions/${version}${projectQuery()}`),
  diffVersions: (id: number, from: number, to: number) =>
    get(`/knowledge/articles/${id}/diff`, {
      from, to, ...(getRequestProjectId() ? { projectId: getRequestProjectId() } : {}),
    }),
  reviewVersion: (id: number, version: number, action: 'approve' | 'reject', comment = '') =>
    post(`/knowledge/articles/${id}/versions/${version}/review`, { action, comment }),
  listRefs: (id: number) => get<KnowledgeRef[]>(`/knowledge/articles/${id}/refs${projectQuery()}`),
  /** GAP-42：提升为全局知识，保留来源项目。 */
  promoteArticle: (id: number, operator = '') =>
    post(`/knowledge/articles/${id}/promote`, { operator }),
  listProjectRefs: (id: number) =>
    get<KnowledgeRef[]>(`/knowledge/articles/${id}/references`),
  referenceProject: (id: number, projectId: number, operator = '') =>
    post<{ articleId: number; refs: KnowledgeRef[] }>(
      `/knowledge/articles/${id}/references`,
      { projectId, operator },
    ),
  unreferenceProject: (id: number, projectId: number) =>
    del<{ articleId: number; refs: KnowledgeRef[] }>(
      `/knowledge/articles/${id}/references/${projectId}`,
    ),
  search: (query: Record<string, unknown>) => get('/knowledge/search', query as never),
  tags: () => get<string[]>('/knowledge/tags'),
  storage: () => get<KnowledgeStorage>('/knowledge/storage'),
  updateStorage: (body: Record<string, unknown>) =>
    put<KnowledgeStorage>('/knowledge/storage', body),
  migrateStorage: (body: Record<string, unknown>) =>
    postLong<KnowledgeMigrateResult>('/knowledge/storage/migrate', body),
  reindex: () => postLong<KnowledgeReindexResult>('/knowledge/reindex'),
  /** 本地知识池：列表 / 运行状态 / 增删改 / 建索引 / 加载释放 / 设置项（资料不出本机，不开放 MCP）。 */
  pools: () => get<{ items: KnowledgePool[]; total: number }>('/knowledge/pools'),
  poolCreate: (body: { name: string; rootPath: string; modalities?: string; enabled?: boolean }) =>
    post<KnowledgePool>('/knowledge/pools', body),
  poolUpdate: (
    id: number,
    body: { rootPath?: string; modalities?: string; enabled?: boolean },
  ) => request<KnowledgePool>(`/knowledge/pools/${id}`, { method: 'PATCH', body }),
  poolDelete: (id: number) => del<{ id: number; deleted: boolean }>(`/knowledge/pools/${id}`),
  poolIndex: (id: number) => post<KnowledgePool>(`/knowledge/pools/${id}/index`),
  poolClear: (id: number) => post<KnowledgePool>(`/knowledge/pools/${id}/clear`),
  poolRuntime: () => get<KnowledgePoolRuntime>('/knowledge/pools/runtime'),
  poolLoad: (id: number) => post<KnowledgePoolLoaded>(`/knowledge/pools/${id}/load`),
  poolRelease: (id: number) => post<KnowledgePoolReleased>(`/knowledge/pools/${id}/release`),
  poolReleaseAll: () => post<{ released: number; runtime: KnowledgePoolRuntime }>('/knowledge/pools/release-all'),
  poolSettings: () => get<KnowledgePoolSettingsPayload>('/knowledge/pools/settings'),
  updatePoolSettings: (settings: Partial<KnowledgePoolSettings>) =>
    put<KnowledgePoolSettingsPayload>('/knowledge/pools/settings', { settings }),
}

/** 测试报告。 */
export const reportApi = {
  list: (query: Record<string, unknown> = {}) =>
    get<PagePayload<Report>>('/reports', query as never),
  get: (id: number) => get<Report>(`/reports/${id}`),
  create: (body: Record<string, unknown>) => post<Report>('/reports', body),
  update: (id: number, body: Record<string, unknown>) => put<Report>(`/reports/${id}`, body),
  remove: (id: number) => del(`/reports/${id}${projectQuery()}`),
  items: (id: number) => get<ReportItem[]>(`/reports/${id}/items`),
  /** GAP-35 失败样本下钻：本报告统计范围内真实失败的轮次用例，每条带证据摘要。 */
  failureSamples: (id: number, runCaseIds: number[] = []) =>
    get<ReportFailureSamples>(
      `/reports/${id}/failure-samples`,
      runCaseIds.length ? { runCaseIds: runCaseIds.join(',') } : {},
    ),
  /** 勾选的样本定为报告「所选样本」，详情 / 预览 / 导出随之只带这些；传 [] 回到全量。 */
  selectSamples: (id: number, runCaseIds: number[]) =>
    post<ReportFailureSamples>(`/reports/${id}/failure-samples`, { runCaseIds }),
  setItems: (id: number, items: unknown[]) => put(`/reports/${id}/items`, { items }),
  stats: (id: number) => get<ReportStats>(`/reports/${id}/stats`),
  trends: (query: { projectId: number; granularity?: 'day' | 'week'; periods?: number }) =>
    get<ReportTrend>('/reports/trends', query as never),
  versionCompare: (query: {
    projectId: number
    baseVersionId: number
    targetVersionId: number
  }) => get<VersionCompare>('/reports/version-compare', query as never),
  insertTrend: (id: number, body: { granularity: 'day' | 'week'; periods?: number }) =>
    post<{ reportId: number; items: ReportItem[] }>(`/reports/${id}/trend-item`, body),
  generate: (body: Record<string, unknown>) => post<Report>('/reports/generate', body),
  templates: () =>
    get<Array<{ id: number; name: string; sections: string[]; isDefault: boolean }>>(
      '/reports/templates',
    ),
  adopt: (body: Record<string, unknown>) => post<Report>('/reports/adopt', body),
  /** GAP-42：当前项目可插入的片段（本项目 + 全局）。 */
  fragments: (projectId: number, scope: 'available' | 'mine' | 'global' = 'available', keyword = '') =>
    get<ReportFragment[]>('/reports/fragments', { projectId, scope, keyword }),
  createFragment: (body: Record<string, unknown>) =>
    post<ReportFragment>('/reports/fragments', body),
  updateFragment: (id: number, body: Record<string, unknown>) =>
    put<ReportFragment>(`/reports/fragments/${id}`, body),
  removeFragment: (id: number) => del(`/reports/fragments/${id}`),
  promoteFragment: (id: number) => post<ReportFragment>(`/reports/fragments/${id}/promote`),
  reportFragments: (id: number) => get<ReportFragment[]>(`/reports/${id}/fragments`),
  insertFragment: (id: number, fragmentId: number, operator = '') =>
    post<{ reportId: number; fragments: ReportFragment[] }>(`/reports/${id}/fragments`, {
      fragmentId,
      operator,
    }),
  removeReportFragment: (id: number, fragmentId: number) =>
    del<{ reportId: number; fragments: ReportFragment[] }>(`/reports/${id}/fragments/${fragmentId}`),
  exportUrl: (id: number, format: 'md' | 'html' | 'pdf' | 'print') =>
    exportUrl(`reports/${id}/export`, { format }),
  /** PDF 走 fetch 而非直接打开：只有这样才能读到中文字体降级的响应头。 */
  exportBlob: (id: number, format: 'md' | 'html' | 'pdf' | 'print') =>
    getBlob(`/reports/${id}/export`, { format }) as Promise<BlobResult>,
}

/** AI 实验室。 */
export const labApi = {
  capabilities: () => get<CapabilitySpec[]>('/lab/capabilities'),
  mainCapabilities: () => get<CapabilitySpec[]>('/lab/main-capabilities'),
  /** GAP-30 成本视图：今日/本月花费 + 按能力/项目/档案拆分 + 软预算状态。 */
  costSummary: (query?: { projectId?: number; capability?: string; days?: number }) =>
    get<AiCostSummary>('/lab/cost/summary', query),
  /** GAP-30 预算软阈值当前状态（只提示，不拦截调用）。 */
  costBudget: () => get<AiBudgetStatus>('/lab/cost/budget'),
  costBudgetUpdate: (body: Record<string, unknown>) =>
    put<AiBudgetStatus>('/lab/cost/budget', body),
  /** GAP-30 各模型档案的 token 单价与累计花费。 */
  costPrices: () => get<AiPriceTable>('/lab/cost/prices'),
  costPriceUpdate: (profileId: number, body: Record<string, unknown>) =>
    put<AiProfilePrice>(`/lab/cost/prices/${profileId}`, body),
  prompts: () => get<PromptTemplate[]>('/lab/prompts'),
  run: (capability: string, body: Record<string, unknown>) =>
    postLong(`/lab/${capability}/run`, body),
  /** 把产出物一键添加到需求 / 缺陷 / 回归清单。 */
  adoptOutput: (body: {
    capability: string
    output: string
    target: 'requirement' | 'bug' | 'regression' | 'sql'
    projectId: number
    title?: string
    moduleId?: number
    versionId?: number
    /** AI 执行记录号：与 target 构成后端幂等键，重复采纳直接回传首次结果 */
    recordId?: number
  }) => post<{ target: string; id: number; title: string }>('/lab/output/adopt', body),
  /** 把能力产出导出成 Excel（用例类能力）；失败时抛业务错误。 */
  exportOutput: (body: {
    capability: string
    output: string
    templateId?: number
    format?: 'xlsx' | 'docx'
  }) => postBlob('/lab/output/export', body) as Promise<BlobResult>,
  /** 把测试点大纲导出成 .xmind 文件；前端整理好 {title, children[]} 树回传。 */
  exportXmind: (body: { title: string; nodes: Array<Record<string, unknown>> }) =>
    postBlob('/lab/output/export-xmind', body) as Promise<BlobResult>,
  route: (body: { text: string; attachmentIds?: string[]; projectId?: number; topK?: number }) =>
    post<RouteResponse>('/lab/route', body),
  parseXmind: (form: FormData) =>
    request<XmindParseResult>('/lab/xmind/parse', { method: 'POST', body: form }),
  parseOutline: (outlineText: string) =>
    post<XmindParseResult>('/lab/xmind/parse', { outlineText }),
  sessions: (query: Record<string, unknown> = {}) =>
    get<PagePayload<AiSession>>('/lab/sessions', query as never),
  session: (id: number) => get<AiSession>(`/lab/sessions/${id}`),
  tasks: (query: Record<string, unknown> = {}) =>
    get<PagePayload<AiTask>>('/lab/tasks', query as never),
  task: (id: number) => get<AiTask>(`/lab/tasks/${id}`),
  cancelTask: (id: number) => post(`/lab/tasks/${id}/cancel`),
  /** 执行前预检：缺项、完整度、主/辅助任务与执行顺序。 */
  preflight: (body: {
    text?: string
    capabilities?: string[]
    variables?: Record<string, unknown>
    moduleId?: number | null
    projectId?: number | null
    topK?: number
    /** 接力执行：第二步起由「上一步产出」填充白名单变量，不再报这些字段缺失 */
    chain?: boolean
  }) => post<PreflightResult>('/lab/preflight', body),
  /** 多入口顺序执行：父任务 + 子任务 + 步骤轨迹。 */
  compositeRun: (body: {
    steps: Array<{
      capability: string
      name?: string
      moduleId?: number | null
      variables: Record<string, unknown>
    }>
    title?: string
    sessionId?: number | null
    profileId?: number | null
    projectId?: number | null
    moduleId?: number | null
    continueOnError?: boolean
    /** 接力执行：第二步起用上一步产出填白名单变量（手填优先） */
    chain?: boolean
    /** 只重跑失败步：复用该父任务里已成功步骤的产出，只执行失败/跳过的步骤 */
    retryOf?: number
    /** 长任务范式：true 时入队并返回任务号，前端轮询任务详情拿进度与结果 */
    async?: boolean
    /** 路由出处：落进执行记录，产物页能回答「这一步是谁选的（模型/兜底/手选）」 */
    route?: Array<{
      capability: string
      score?: number
      reason?: string
      source?: 'ai' | 'fallback' | 'manual' | ''
    }>
  }) => postLong<PipelineResult | { queued: boolean; task: QueueTask }>('/lab/composite/run', body),
  /** 停止本机正在跑的顺序执行；当前步骤结束后生效。 */
  compositeCancel: (body: { sessionId?: number | null } = {}) =>
    post<{ cancelled: number }>('/lab/composite/cancel', body),
  /** 需求→用例流水线：评审 → 测试点 → 用例 → 覆盖门禁，跑完进人工审核。 */
  startPipeline: (body: {
    projectId: number
    requirementId: number
    gateMode?: 'warn' | 'block'
    caseTypes?: string[]
    count?: number
    profileId?: number | null
    sessionId?: number | null
    versionId?: number | null
    /** 去重口径：null/缺省跟随功能点配置，mark=仅标记，increment=摘除完全重复。 */
    dedupMode?: 'mark' | 'increment' | null
    /** 长任务范式：true 时入队并返回任务号，前端轮询任务详情 */
    async?: boolean
  }) => post<PipelineRun | { queued: boolean; task: QueueTask }>('/lab/pipeline/runs', body),
  /** 按项目列流水线运行。 */
  pipelineRuns: (
    projectId: number,
    query: {
      status?: string
      requirementId?: number
      clarificationSynced?: boolean
      pageNum?: number
      pageSize?: number
    } = {},
  ) => get<PipelineRunList>('/lab/pipeline/runs', { projectId, ...query } as never),
  /** 运行详情：步骤、门禁、评审、采纳结论与全部产物。 */
  pipelineRun: (id: number, projectId: number) =>
    get<PipelineRun>(`/lab/pipeline/runs/${id}`, { projectId } as never),
  /** 人工评审：approved 才能采纳。 */
  reviewPipelineRun: (
    id: number,
    projectId: number,
    body: { decision: 'approved' | 'rejected'; comment?: string },
  ) => post<PipelineRun>(`/lab/pipeline/runs/${id}/review`, { projectId, ...body }),
  /** 评审通过后采纳：测试点物化进模块树、草稿转正式用例；给 caseIndexes 只采纳勾选草稿。 */
  adoptPipelineRun: (
    id: number,
    projectId: number,
    body: { caseIndexes?: number[]; testpointKeys?: string[] } = {},
  ) => post<PipelineRun>(`/lab/pipeline/runs/${id}/adopt`, { projectId, ...body }),
  /** 取消运行中的流水线。 */
  cancelPipelineRun: (id: number, projectId: number) =>
    post<PipelineRun>(`/lab/pipeline/runs/${id}/cancel`, { projectId }),
  /** 逐条判定评审意见：认可 / 有异议 / 豁免（豁免必填理由）。 */
  savePipelineReviewItems: (
    id: number,
    projectId: number,
    items: Array<{ id: string; decision: string; note?: string }>,
  ) => post<PipelineRun>(`/lab/pipeline/runs/${id}/review-items`, { projectId, items }),
  /** 保存待确认问题与验收标准的处理（全量回传，支持人工补充条目）。 */
  savePipelineClarifications: (
    id: number,
    projectId: number,
    body: {
      questions?: Array<Record<string, unknown>>
      criteria?: Array<Record<string, unknown>>
    },
  ) => put<PipelineRun>(`/lab/pipeline/runs/${id}/clarifications`, { projectId, ...body }),
  /** 把已澄清的问题与已勾选的验收标准回写需求正文。 */
  syncPipelineClarifications: (id: number, projectId: number) =>
    post<PipelineRun>(`/lab/pipeline/runs/${id}/clarifications/sync`, { projectId }),
  /** 用例草稿行内编辑与人工补一条（全量回传，服务端按原始快照打来源标签）。 */
  savePipelineDrafts: (id: number, projectId: number, cases: PipelineCaseDraft[]) =>
    put<PipelineRun>(`/lab/pipeline/runs/${id}/drafts`, { projectId, cases }),
  /** 覆盖门禁阻断后放行：写理由、留审计，运行回到待审核。 */
  waivePipelineGate: (id: number, projectId: number, reason: string) =>
    post<PipelineRun>(`/lab/pipeline/runs/${id}/gate/waive`, { projectId, reason }),
  /** 带修订重跑：默认沿用上一轮评审结论与人工判定，只重跑测试点与用例生成。 */
  rerunPipelineRun: (
    id: number,
    projectId: number,
    body: {
      reuseRevisions?: boolean
      gateMode?: 'warn' | 'block'
      dedupMode?: 'mark' | 'increment' | null
      profileId?: number | null
      async?: boolean
    } = {},
  ) => post<PipelineRun | { queued: boolean; task: QueueTask }>(
    `/lab/pipeline/runs/${id}/rerun`, { projectId, ...body },
  ),
  /** 两轮运行差异：草稿增改删 + 测试点增删 + 人工介入程度。 */
  pipelineDiff: (id: number, projectId: number, compareTo: number) =>
    get<PipelineRunDiff>(`/lab/pipeline/runs/${id}/diff`, { projectId, compareTo } as never),
  prompt: (code: string) => get<PromptTemplate>(`/lab/prompts/${encodeURIComponent(code)}`),
  /** 保存自定义正文：存进库并覆盖磁盘默认模板。 */
  savePrompt: (code: string, text: string) =>
    put<PromptTemplate>(`/lab/prompts/${encodeURIComponent(code)}`, { body: text }),
  /** 一键重置：删掉自定义正文，回到 backend/prompts 的默认模板。 */
  resetPrompt: (code: string) => del<PromptTemplate>(`/lab/prompts/${encodeURIComponent(code)}`),
  /** 导入文档并抽取文本：Word / Excel / Markdown / PDF / HTML / JSON / TXT。 */
  uploadDocument: (form: FormData) =>
    request<DocumentAttachment>('/lab/attachments/document', {
      method: 'POST',
      body: form,
      timeoutMs: LONG_TIMEOUT_MS,
    }),
  /** 上传图片：先去水印再落库。 */
  uploadImage: (form: FormData) =>
    request<ImageAttachment>('/lab/attachments/image', {
      method: 'POST',
      body: form,
      timeoutMs: LONG_TIMEOUT_MS,
    }),
  /** 粘贴图片（data URL）：同样先走去水印。 */
  uploadImageDataUrl: (dataUrl: string) =>
    post<ImageAttachment>('/lab/attachments/image', { dataUrl }),
  /** 取图片的 data URL，供多模态模型读取。 */
  attachmentPayload: (id: string) =>
    get<{ attachmentId: string; mediaType: string; dataUrl: string }>(
      `/lab/attachments/${id}/payload`,
    ),
  /** 删除附件。 */
  deleteAttachment: (id: string) => del(`/lab/attachments/${id}`),
}

/** AI 工具：提示词优化、外发前的站内脱敏检查。 */
export const aiApi = {
  optimize: (capability: string, rawText: string) =>
    post<{
      optimized: string
      original: string
      diff: unknown[]
      model: string
      usage: Record<string, unknown>
      failed: boolean
      message: string
      mask: MaskInfo
    }>('/ai/prompts/optimize', { capability, rawText }),
  /** 外发前的站内检查：识别文本里的敏感信息，只回类型与数量。 */
  maskPreview: (text: string) => post<MaskPreviewInfo>('/ai/mask/preview', { text }),
}

/** AI 执行记录：证据、缺项、风险点与人工复核结论。 */
export const recordApi = {
  list: (query: Record<string, unknown> = {}) =>
    get<AiRecordPage>('/ai-records', query as never),
  get: (id: number) => get<AiRecord>(`/ai-records/${id}`),
  review: (id: number, status: 'approved' | 'rejected', note = '') =>
    post<{ id: number; reviewStatus: string; reviewNote: string; reviewedAt: string }>(
      `/ai-records/${id}/review`,
      { status, note },
    ),
}

/** 全局搜索：一次检索需求、用例、缺陷、知识。 */
export const searchApi = {
  query: (params: { q: string; types?: string; projectId?: number; limit?: number }) =>
    get<SearchResult>('/search', params as never),
}

/** 自动化脚本资产：web / app / api / performance 四类共用一套接口。 */
export const automationApi = {
  /** 四类目录的说明与统计（按项目收敛）。 */
  categories: (query: Record<string, unknown> = {}) =>
    get<AutomationCategoryInfo[]>('/automation/categories', query as never),
  /** 运行时体检：解释器与 JMeter 是否可用。 */
  runtime: () => get<AutomationRuntime>('/automation/runtime'),
  /** 本机解释器体检：每个 Python 装了哪些框架依赖。 */
  interpreters: (category?: string) =>
    get<AutomationInterpreters>('/automation/interpreters', category ? { category } : {}),
  /** 切换执行用的 Python 解释器。 */
  selectInterpreter: (path: string) =>
    post<AutomationRuntime>('/automation/interpreters/select', { path }),
  /** 批量投递执行。 */
  batchRun: (scriptIds: number[], body: Record<string, unknown> = {}) =>
    post<{ queued: boolean; tasks: QueueTask[]; total: number }>('/automation/scripts/batch-run', {
      scriptIds,
      ...body,
    }),
  /** 脚本列表。 */
  list: (query: Record<string, unknown> = {}) =>
    get<AutomationScriptPage>('/automation/scripts', query as never),
  /** 脚本详情（含最近 20 次执行历史）。 */
  detail: (id: number) => get<AutomationScript>(`/automation/scripts/${id}`),
  create: (body: Record<string, unknown>) => post<AutomationScript>('/automation/scripts', body),
  update: (id: number, body: Record<string, unknown>) =>
    put<AutomationScript>(`/automation/scripts/${id}`, body),
  remove: (id: number) => del(`/automation/scripts/${id}`),
  copy: (id: number) => post<AutomationScript>(`/automation/scripts/${id}/copy`, {}),
  /** P1 #7 版本/差异/评审 */
  versions: (id: number) => get<{ list: { id: number; versionNo: number; changeNote: string; reviewStatus: string; createdAt: string }[] }>(`/automation/scripts/${id}/versions`),
  diff: (id: number, base: string, target: string) => get<{ diff: string[] }>(`/automation/scripts/${id}/diff`, { base, target }),
  reviewVersion: (id: number, vid: number, status: string) => post<{ reviewStatus: string }>(`/automation/scripts/${id}/versions/${vid}/review`, { status }),
  /** P1 #8 元素库 */
  elements: (projectId: number) => get<{
    list: {
      id: number; page: string; name: string; selector: string; kind: string; description: string
      lastHealedAt?: string; healCount?: number
    }[]
  }>('/automation/ui-elements', { projectId }),
  createElement: (body: Record<string, unknown>) => post<Record<string, unknown>>('/automation/ui-elements', body),
  updateElement: (id: number, body: Record<string, unknown>) => put<Record<string, unknown>>(`/automation/ui-elements/${id}`, body),
  removeElement: (id: number) => del(`/automation/ui-elements/${id}`),
  /** 执行脚本；失败也返回记录（status=failed）。 */
  run: (id: number, body: Record<string, unknown> = {}) =>
    postLong<AutomationRun>(`/automation/scripts/${id}/run`, body, runTimeout(body)),
  /** 后台执行：入队后立即返回任务。 */
  runAsync: (id: number, body: Record<string, unknown> = {}) =>
    post<{ queued: boolean; task: QueueTask }>(`/automation/scripts/${id}/run`, {
      ...body,
      async: true,
    }),
  /** 把 AI 实验室的脚本产出一键存成资产。 */
  createFromOutput: (body: Record<string, unknown>) =>
    post<AutomationScript>('/automation/scripts/from-output', body),
  /** 执行历史。 */
  runs: (query: Record<string, unknown> = {}) =>
    get<AutomationRunPage>('/automation/runs', query as never),
  runDetail: (id: number) => get<AutomationRun>(`/automation/runs/${id}`),
  runReportUrl: (id: number) => scopedUrl(`/api/v1/automation/runs/${id}/report`),
  artifactUrl: (id: number, path: string) =>
    scopedUrl(`/api/v1/automation/runs/${id}/artifacts/download?path=${encodeURIComponent(path)}`),
}

/** SQL 分析资产：AI 产出的 SQL 分析结论统一归档在这里。 */
export const sqlAnalysisApi = {
  list: (query: Record<string, unknown> = {}) =>
    get<PagePayload<SqlAnalysis>>('/sql-analyses', query as never),
  get: (id: number) => get<SqlAnalysis>(`/sql-analyses/${id}`),
  create: (body: Record<string, unknown>) => post<SqlAnalysis>('/sql-analyses', body),
  update: (id: number, body: Record<string, unknown>) =>
    put<SqlAnalysis>(`/sql-analyses/${id}`, body),
  remove: (id: number) => del(`/sql-analyses/${id}`),
}

/** 数据库脚本：SQL 脚本库，供自动化脚本断言/前后置引用。 */
export const sqlScriptApi = {
  list: (query: Record<string, unknown> = {}) =>
    get<PagePayload<SqlScript>>('/sql-scripts', query as never),
  get: (id: number) => get<SqlScript>(`/sql-scripts/${id}`),
  create: (body: Record<string, unknown>) => post<SqlScript>('/sql-scripts', body),
  update: (id: number, body: Record<string, unknown>) =>
    put<SqlScript>(`/sql-scripts/${id}`, body),
  remove: (id: number) => del<{ deleted: boolean; refs: { kind: string; id: number; name: string }[] }>(`/sql-scripts/${id}`),
  copy: (id: number) => post<SqlScript>(`/sql-scripts/${id}/copy`, {}),
  refs: (id: number) =>
    get<{ refs: { kind: string; id: number; name: string }[] }>(`/sql-scripts/${id}/refs`),
  execute: (id: number, body: { allowWrite?: boolean; variables?: Record<string, string>; timeoutSeconds?: number }) =>
    post<SqlScriptResult>(`/sql-scripts/${id}/execute`, body),
}

/** 测试数据生成：文件分支全程本地，不经过大模型。 */
export const testDataApi = {
  catalog: () => get<TestDataCatalog>('/test-data/formats'),
  generate: (body: Record<string, unknown>) => post<TestDataBatch>('/test-data/files', body),
  batches: (query: Record<string, unknown> = {}) =>
    get<TestDataBatchPage>('/test-data/batches', query as never),
  batch: (id: number) => get<TestDataBatch>(`/test-data/batches/${id}`),
  removeBatch: (id: number) => del(`/test-data/batches/${id}`),
  fileUrl: (id: number) => scopedUrl(`/api/v1/test-data/files/${id}/download`),
  archiveUrl: (id: number) => scopedUrl(`/api/v1/test-data/batches/${id}/archive`),
  maskSchemes: (projectId: number) =>
    get<{ list: TestDataMaskScheme[] }>('/test-data/mask-schemes', { projectId }),
  createMaskScheme: (body: Record<string, unknown>) =>
    post<TestDataMaskScheme>('/test-data/mask-schemes', body),
  updateMaskScheme: (id: number, body: Record<string, unknown>) =>
    put<TestDataMaskScheme>(`/test-data/mask-schemes/${id}`, body),
  removeMaskScheme: (id: number, projectId: number) =>
    del(`/test-data/mask-schemes/${id}?projectId=${projectId}`),
  samples: (projectId: number) =>
    get<{ list: TestDataSample[] }>('/test-data/samples', { projectId }),
  importSample: (form: FormData) =>
    request<TestDataSample>('/test-data/samples', {
      method: 'POST',
      body: form,
      timeoutMs: LONG_TIMEOUT_MS,
    }),
  sampleDownloadUrl: (id: number, projectId: number, format: 'json' | 'csv') =>
    `/api/v1/test-data/samples/${id}/download?projectId=${projectId}&format=${format}`,
  removeSample: (id: number, projectId: number) =>
    del(`/test-data/samples/${id}?projectId=${projectId}`),
  cleanupPreview: (projectId: number) =>
    get<{ list: Array<{ id: number; name: string; expiresAt: string }> }>(
      '/test-data/samples/cleanup-preview',
      { projectId },
    ),
  cleanupSamples: (projectId: number) =>
    post<{ removed: Array<{ id: number; name: string }>; count: number }>(
      '/test-data/samples/cleanup',
      { projectId },
    ),
}

/** 项目级资产包：结构包导出 / 预览 / 导入（GAP-41）。 */
export const projectPackageApi = {
  exportPackage: (projectId: number) =>
    postBlob('/project-packages/export', { projectId }),
  preview: (form: FormData) =>
    request<ProjectPackagePreview>('/project-packages/preview', {
      method: 'POST',
      body: form,
      timeoutMs: LONG_TIMEOUT_MS,
    }),
  importPackage: (form: FormData) =>
    request<ProjectPackageImportResult>('/project-packages/import', {
      method: 'POST',
      body: form,
      timeoutMs: LONG_TIMEOUT_MS,
    }),
}

/** 外部平台只读导入：连接 / 映射 / 预览 / 导入 / 批次（GAP-40）。 */
export const externalImportApi = {
  catalog: () => get<ExternalImportCatalog>('/external-imports/platforms'),
  config: (projectId: number, platform = 'zentao') =>
    get<ExternalImportConfig | null>('/external-imports/config', { projectId, platform }),
  saveConfig: (body: Record<string, unknown>) =>
    post<ExternalImportConfig>('/external-imports/config', body),
  removeConfig: (projectId: number, platform = 'zentao') =>
    del(`/external-imports/config?projectId=${projectId}&platform=${platform}`),
  mappings: (projectId: number, platform = 'zentao') =>
    get<ExternalImportMapping[]>('/external-imports/mappings', { projectId, platform }),
  createMapping: (body: Record<string, unknown>) =>
    post<ExternalImportMapping>('/external-imports/mappings', body),
  updateMapping: (id: number, body: Record<string, unknown>) =>
    put<ExternalImportMapping>(`/external-imports/mappings/${id}`, body),
  removeMapping: (id: number, projectId: number) =>
    del(`/external-imports/mappings/${id}?projectId=${projectId}`),
  preview: (body: Record<string, unknown>) =>
    postLong<ExternalImportPreview>('/external-imports/preview', body),
  runImport: (body: Record<string, unknown>) =>
    postLong<ExternalImportResult>('/external-imports/import', body),
  batches: (projectId: number) =>
    get<ExternalImportBatch[]>('/external-imports/batches', { projectId }),
  batch: (id: number, projectId: number) =>
    get<ExternalImportBatch>(`/external-imports/batches/${id}`, { projectId }),
}

/** 四期专项 F：登录态档案（storageState 只存本机）。 */
export const authSessionApi = {
  list: (envId?: number) =>
    get<{ list: AuthSession[]; projectId: number; envId: number | null }>(
      '/auth-sessions', envId ? { envId } : {},
    ),
  save: (body: { envId?: number | null; role: string; storageState: unknown; note?: string }) =>
    post<AuthSession>('/auth-sessions', body as never),
  get: (id: number) => get<{ session: AuthSession; precheck: AuthSessionPrecheck | null }>(
    `/auth-sessions/${id}`,
  ),
  precheck: (id: number) => post<{ confirm: boolean; session: AuthSession; precheck: AuthSessionPrecheck }>(
    `/auth-sessions/${id}/precheck`, {},
  ),
  remove: (id: number) => del<{ removed: boolean }>(`/auth-sessions/${id}`),
}

/** 四期专项 A：AI 修复建议（断言失败 → 诊断 → 待审采纳）。 */
export const fixSuggestionApi = {
  list: (query: Record<string, unknown> = {}) =>
    get<FixSuggestionPage>('/fix-suggestions', query as never),
  get: (id: number) => get<FixSuggestion>(`/fix-suggestions/${id}`),
  /** 从执行记录生成建议；无模型时返回 generated=false + 机械 diff。 */
  generate: (body: { executionId: number; projectId?: number; profileId?: number }) =>
    post<FixSuggestionGenerateResult>('/fix-suggestions', body),
  adopt: (id: number, projectId: number) =>
    post<{ applied: boolean; suggestion: FixSuggestion; caseId: number; field: string }>(
      `/fix-suggestions/${id}/adopt`, { projectId },
    ),
  dismiss: (id: number, projectId: number) =>
    post<{ dismissed: boolean; suggestion: FixSuggestion }>(
      `/fix-suggestions/${id}/dismiss`, { projectId },
    ),
}

/** GAP-44 数据留存与归档：配置、清理、归档区检索与回看。 */
export const retentionApi = {
  settings: () => get<RetentionSettings>('/retention/settings'),
  saveSettings: (body: Record<string, unknown>) =>
    put<RetentionSettings>('/retention/settings', body),
  preview: () => get<RetentionSettings>('/retention/preview'),
  cleanup: (body: Record<string, unknown> = {}) =>
    post<RetentionCleanupResult>('/retention/cleanup', body),
  archives: (query: Record<string, unknown>) =>
    get<{ total: number; list: ArchiveBundle[]; dataTypes?: { value: string; label: string }[] }>(
      '/retention/archives', query as never,
    ),
  bundle: (id: number) => get<ArchiveBundleDetail>(`/retention/archives/${id}`),
  original: (id: number, refId: number) =>
    get<{ original: Record<string, unknown> }>(`/retention/archives/${id}/items/${refId}`),
  restoreBundle: (id: number) =>
    post<{ restored: number; skipped: number; reason: string }>(
      `/retention/archives/${id}/restore`,
      {},
    ),
  removeBundle: (id: number) => del(`/retention/archives/${id}`),
}

/** GAP-45 Web 探索性测试。 */
export const exploratoryApi = {
  meta: () => get<ExploratoryMeta>('/exploratory/meta'),
  settings: () => get<ExploratorySettings>('/exploratory/settings'),
  saveSettings: (body: Record<string, unknown>) =>
    put<ExploratorySettings>('/exploratory/settings', body),
  sessions: (query: Record<string, unknown>) =>
    get<PagePayload<ExplorationSession>>('/exploratory/sessions', query as never),
  session: (id: number) => get<ExplorationSessionDetail>(`/exploratory/sessions/${id}`),
  createSession: (body: Record<string, unknown>) =>
    post<ExplorationSession>('/exploratory/sessions', body),
  removeSession: (id: number) => del(`/exploratory/sessions/${id}`),
  runSession: (id: number) => post<ExplorationSession>(`/exploratory/sessions/${id}/run`),
  toScript: (id: number) => post<{ scriptId: number; scriptNo: string; name: string }>(`/exploratory/sessions/${id}/to-script`, {}),
  stepEvidence: (stepId: number) =>
    get<ExecutionEvidence>(`/exploratory/steps/${stepId}/evidence`),
  stepToBug: (sessionId: number, stepId: number) =>
    post<{
      bugId: number; bugNo: string; bugTitle: string; bugStatus: string
      stepId: number; sessionId: number; evidenceId: number | null
      draftId: number | null; alreadyLinked: boolean
    }>(`/exploratory/sessions/${sessionId}/steps/${stepId}/to-bug`, {}),
}

/** 在线检查更新：git 增量拉取，工作区脏时拒绝，重启生效。 */
export interface UpdateCheckResult {
  local: string
  latest: string
  hasUpdate: boolean
  branch: string
  dirty: string[]
  behind: number
  error?: string
  checkedAt: string
}

export interface UpdateApplyResult {
  applied: boolean
  needsRestart: boolean
  version?: string
  changed?: number
  from?: string
  to?: string
  dirty?: string[]
  error?: string
}

export interface UpdateStatusResult {
  phase: 'idle' | 'rebuilding' | 'ready' | 'error'
  message: string
  version: string
  updatedAt: string
}

export const updateApi = {
  check: () => get<UpdateCheckResult>('/system/update-check'),
  status: () => get<UpdateStatusResult>('/system/update-status'),
  apply: () => post<UpdateApplyResult>('/system/update-apply', {}),
}

/** 设置：AI 档案、系统配置、枚举。 */export const settingsApi = {
  profiles: () => get<AiProfile[]>('/settings/ai/profiles'),
  profile: (id: number) => get<AiProfile>(`/settings/ai/profiles/${id}`),
  createProfile: (body: Record<string, unknown>) => post<AiProfile>('/settings/ai/profiles', body),
  updateProfile: (id: number, body: Record<string, unknown>) =>
    put<AiProfile>(`/settings/ai/profiles/${id}`, body),
  removeProfile: (id: number) => del(`/settings/ai/profiles/${id}`),
  setApiKey: (id: number, apiKey: string) =>
    post<{ id: number; apiKeyMasked: string; hasApiKey: boolean }>(
      `/settings/ai/profiles/${id}/api-key`,
      { apiKey },
    ),
  providers: () => get('/settings/ai/providers'),
  status: () => get<AiStatus>('/settings/ai/status'),
  selfCheck: (body: Record<string, unknown>) =>
    postLong<SelfCheckResult>('/settings/ai/selfcheck', body),
  models: (body: Record<string, unknown>) =>
    postLong<AiModelInfo[]>('/settings/ai/models', body),
  config: () => get<SystemConfigItem[]>('/settings/config'),
  updateConfig: (items: Array<{ key: string; value: string; valueType?: string }>) =>
    put('/settings/config', { items }),
  /** 恢复默认：删除该范围的配置键，回落到后端内置默认值；返回被删掉的键名。 */
  resetSettings: (scope: string) =>
    post<{ scope: string; removed: string[] }>(`/settings/reset/${scope}`),
  /** 模型档案单价恢复默认：全部档案单价清零、币种回落 CNY。 */
  resetProfilePrices: () =>
    post<{ scope: string; updated: number }>('/settings/ai/profiles/reset-prices'),
  /** 外发脱敏规则：当前生效集 + 内置默认；default 取内置默认，供「恢复默认」预览。 */
  maskRules: (params: { default?: boolean } = {}) =>
    get<MaskRulesResult>('/settings/mask-rules', params.default ? { default: 1 } : {}),
  /** 保存脱敏规则定制；reset 为 true 时清掉定制回到内置默认。 */
  saveMaskRules: (body: { rules?: MaskRuleItem[]; reset?: boolean }) =>
    put<MaskRulesResult>('/settings/mask-rules', body),
  /** 首页卡片布局：固定区 + 可定制区，含每张卡的显隐与顺序；default 取服务端默认排布。 */
  homeCards: (params: { default?: boolean } = {}) =>
    get<{ list: HomeCardItem[] }>('/settings/home-cards', params.default ? { default: 1 } : {}),
  saveHomeCards: (cards: Array<{ key: string; visible: boolean }>) =>
    put<{ list: HomeCardItem[] }>('/settings/home-cards', { cards }),
  auditLogs: (query: Record<string, unknown> = {}) =>
    get<PagePayload<AuditLog>>('/settings/audit-logs', query as never),
  auditResources: (resourceType: string, resourceId: number) =>
    get('/settings/audit-logs/resources', { resourceType, resourceId }),
  backups: () => get<BackupListResult>('/settings/backups'),
  /** 保存自动备份计划：开关、频率、时间、星期、保留份数与磁盘保护。 */
  saveAutoBackup: (body: AutoBackupForm) =>
    put<AutoBackupPlan>('/settings/backups/auto', body),
  /** 立即按自动备份策略执行一次（走任务队列，结果在任务中心可查）。 */
  runAutoBackupNow: () => post<QueueTask>('/settings/backups/auto/run', {}),
  createBackup: () => postLong<DbBackup>('/settings/backups'),
  /** 整包备份：库快照之外，附件、脚本、生成物、密钥、知识库正文一起打包。 */
  createBundleBackup: () => postLong<DbBackup>('/settings/backups/bundle'),
  /** 上传外部备份文件，校验通过后进入备份列表，可再选择恢复。 */
  uploadBackup: (form: FormData) =>
    request<DbBackup>('/settings/backups/upload', {
      method: 'POST',
      body: form,
      timeoutMs: LONG_TIMEOUT_MS,
    }),
  restoreBackup: (name: string, confirm: string, confirmFiles?: string) =>
    postLong<RestoreResult>(`/settings/backups/${encodeURIComponent(name)}/restore`, {
      confirm,
      confirmFiles,
    }),
  deleteBackup: (name: string) => del(`/settings/backups/${encodeURIComponent(name)}`),
  backupDownloadUrl: (name: string) => `/api/v1/settings/backups/${encodeURIComponent(name)}/download`,
  /** CI 触发令牌状态；生成时响应里带一次明文 token。 */
  ci: () => get<CiSettings>('/settings/ci'),
  issueCiToken: (body: Record<string, unknown>) => post<CiSettings>('/settings/ci/token', body),
  revokeCiToken: () => del<{ revoked: number; enabled: boolean }>('/settings/ci/token'),
  notificationChannels: () => get<NotificationChannelList>('/settings/notifications'),
  createNotification: (body: Record<string, unknown>) =>
    post<NotificationChannel>('/settings/notifications', body),
  updateNotification: (id: number, body: Record<string, unknown>) =>
    put<NotificationChannel>(`/settings/notifications/${id}`, body),
  removeNotification: (id: number) => del(`/settings/notifications/${id}`),
  testNotification: (id: number) =>
    post<{ success: boolean; httpStatus: number; message: string }>(
      `/settings/notifications/${id}/test`,
    ),
  notificationLogs: (query: Record<string, unknown> = {}) =>
    get<NotificationLogPage>('/settings/notification-logs', query as never),
  /** V2.7.0 模板预览：按渠道类型渲染示例数据，不真正发送。 */
  notificationPreview: (body: {
    channelType: string
    template?: { title?: string; text?: string }
    projectId?: number | null
  }) => post<NotificationPreview>('/settings/notifications/preview', body),
  /** App 场景执行配置（adb 命令 / 默认设备 / 超时）。 */
  appDriver: () => get<AppDriverSettings>('/settings/app-driver'),
  saveAppDriver: (body: {
    adbCommand: string
    deviceSerial: string
    commandTimeout: number
  }) => put<AppDriverSettings>('/settings/app-driver', body),
  probeAppDriver: (body: Record<string, unknown> = {}) =>
    post<AppDriverProbeResult>('/settings/app-driver/probe', body),
  /** MCP 服务端设置：开关、写权限、令牌与工具清单。 */
  mcpSettings: () => get<McpSettings>('/settings/mcp'),
  saveMcpSettings: (body: {
    enabled?: boolean
    allowWrite?: boolean
    allowExecute?: boolean
    allowProductionExecute?: boolean
    rateLimitPerMin?: number
  }) => put<McpSettings>('/settings/mcp', body),
  /** 生成或轮换 MCP 令牌：响应里只带一次明文 token；projectIds 为空 = 全部项目。 */
  rotateMcpToken: (projectIds: number[] = []) =>
    post<{ token: string; tokenPreview: string; id: number; rotated: boolean; projectScope: number[] }>(
      '/settings/mcp/token',
      { projectIds },
    ),
  /** 停用/启用/删除历史令牌，响应都是最新的 MCP 设置。 */
  disableMcpToken: (id: number) => post<McpSettings>(`/settings/mcp/tokens/${id}/disable`),
  enableMcpToken: (id: number) => post<McpSettings>(`/settings/mcp/tokens/${id}/enable`),
  deleteMcpToken: (id: number) => del<McpSettings>(`/settings/mcp/tokens/${id}`),
  mcpLogs: () => get<{ list: McpCallLog[] }>('/settings/mcp/logs'),
  enums: () => get('/meta/enums'),
  capabilities: () => get('/meta/capabilities'),
}

/** 质量洞察（V2.7.0）：跨轮次失败聚类、用例依赖与变更影响面。 */
export const insightApi = {
  failureClusters: (query: { projectId?: number | null; rounds?: number } = {}) =>
    get<FailureClusterResult>('/insights/failure-clusters', query as never),
  dependencies: (query: { projectId?: number | null } = {}) =>
    get<{ total: number; items: CaseDependency[] }>('/insights/dependencies', query as never),
  addDependency: (body: {
    projectId?: number | null
    caseId: number
    dependsOnCaseId: number
    note?: string
  }) => post<{ id: number; caseId: number; dependsOnCaseId: number }>('/insights/dependencies', body),
  removeDependency: (id: number) => del(`/insights/dependencies/${id}`),
  impact: (body: {
    projectId?: number | null
    caseIds: number[]
    requirementIds: number[]
  }) => post<ImpactResult>('/insights/impact', body),
}

/** 导航角标：普通未读数进入页面清零，知识库与任务中心为实时状态。 */
export const badgeApi = {
  list: () => get<{
    items: Record<string, number>
    overdue?: Record<string, boolean>
  }>('/badges'),
  clear: (section: string) =>
    post<{ section: string; cleared: number }>(`/badges/${section}/clear`),
  increase: (section: string, count = 1) =>
    post(`/badges/${section}/increase`, { count }),
}

/** 测试环境配置：多套命名环境，供首页环境健康监测使用。口令只回掩码，绝不进大模型。 */
export const testEnvApi = {
  list: () => get<TestEnvListResult>('/test-envs'),
  /** 服务端持续采样的健康历史与最新状态；进页面直接出曲线。 */
  healthHistory: () => get<EnvHealthHistoryResult>('/test-envs/health-history'),
  get: (id: number) => get<TestEnv>(`/test-envs/${id}`),
  create: (body: Record<string, unknown>) => post<TestEnv>('/test-envs', body),
  update: (id: number, body: Record<string, unknown>) => put<TestEnv>(`/test-envs/${id}`, body),
  remove: (id: number) => del<{ id: number; deleted: boolean }>(`/test-envs/${id}`),
  setPassword: (id: number, password: string) =>
    post<{ id: number; passwordMasked: string; hasPassword: boolean }>(
      `/test-envs/${id}/password`,
      { password },
    ),
  /** 对已保存环境做健康探测；quiet 用于首页轮询，不写操作日志。 */
  probe: (id: number, options?: { quiet?: boolean }) =>
    post<TestEnvProbe>(`/test-envs/${id}/probe`, options ?? {}),
  /** 对未保存的草稿配置试连。 */
  probeDraft: (body: Record<string, unknown>) => post<TestEnvProbe>('/test-envs/probe-draft', body),
}

/** 后台任务队列：排队、执行、失败原因、取消与重试。 */
export const taskApi = {
  list: (query: Record<string, unknown> = {}) =>
    get<QueueTaskPage>('/tasks', query as never),
  get: (id: number) => get<QueueTask>(`/tasks/${id}`),
  cancel: (id: number) => post<QueueTask>(`/tasks/${id}/cancel`),
  retry: (id: number) => post<QueueTask>(`/tasks/${id}/retry`),
  remove: (id: number) => del<{ id: number; deleted: boolean }>(`/tasks/${id}`),
}

/** 测试文档模板：按类别（测试用例 / 测试报告 / 测试点脑图）维护产出物模板。 */
export const templateApi = {
  list: (query: Record<string, unknown> = {}) =>
    get<DocTemplatePage>('/doc-templates', query as never),
  /** 能力页下拉：只返回同类模板。 */
  options: (kind: string) => get<{ list: DocTemplate[] }>('/doc-templates/options', { kind }),
  get: (id: number) => get<DocTemplate>(`/doc-templates/${id}`),
  create: (body: Record<string, unknown>) => post<DocTemplate>('/doc-templates', body),
  update: (id: number, body: Record<string, unknown>) =>
    put<DocTemplate>(`/doc-templates/${id}`, body),
  remove: (id: number) => del(`/doc-templates/${id}`),
  /** 上传模板文件：解析正文、列名与字体字号，同时把原文件留一份在本机。 */
  upload: (form: FormData) =>
    request<DocTemplateUpload>('/doc-templates/upload', { method: 'POST', body: form }),
  /** 清理取消保存后遗留在本机的上传原件（后端跳过仍被模板引用的文件）。 */
  cleanupUploads: (storedNames: string[]) =>
    post<{ removed: string[] }>('/doc-templates/uploads/cleanup', { storedNames }),
  /** 模板原文件下载直链：配合 window.open 用，Cookie 鉴权。 */
  fileDownloadUrl: (id: number) => `/api/v1/doc-templates/${id}/file`,
}

/** 首启引导状态与示例项目注入（GAP-18）。 */
export const onboardingApi = {
  state: () => get<OnboardingState>('/onboarding'),
  /** action：complete 完成 / skip 跳过 / reopen 重开 */
  update: (action: 'complete' | 'skip' | 'reopen') =>
    post<OnboardingState>('/onboarding', { action }),
  /** 追加式注入示例项目 DEMO-EC：只重建示例自身，不动其他项目。 */
  injectDemo: () => post<DemoInjectResult>('/onboarding/demo'),
}
