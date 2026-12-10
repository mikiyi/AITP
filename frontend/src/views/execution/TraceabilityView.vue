<template>
  <div class="page">
    <div class="page-header">
      <h2 class="page-title">追溯与发布准入</h2>
      <div class="toolbar" style="margin: 0">
        <ProjectSwitcher />
        <el-button :icon="Refresh" @click="loadAll">刷新</el-button>
      </div>
    </div>

    <el-tabs v-model="tab">
      <el-tab-pane label="需求追溯矩阵" name="matrix">
        <div class="panel panel-pad">
          <div class="toolbar">
            <el-select v-model="versionId" placeholder="全部版本" clearable style="width: 160px" @change="loadMatrix">
              <el-option
                v-for="item in versions"
                :key="item.id"
                :label="`${item.versionCode} ${item.name || ''}`.trim()"
                :value="item.id"
              />
            </el-select>
            <el-select v-model="matrixRunId" placeholder="按当前用例状态统计" clearable style="width: 260px" @change="loadMatrix">
              <el-option v-for="item in runs" :key="item.id" :label="item.name" :value="item.id" />
            </el-select>
            <div class="spacer" />
            <el-button :icon="Download" :disabled="!rows.length" @click="exportMatrix">导出矩阵</el-button>
          </div>

          <div class="metric-grid">
            <div class="metric-cell">
              <span>需求总数</span>
              <strong>{{ summary.requirementTotal }}</strong>
            </div>
            <div class="metric-cell">
              <span>需求覆盖率</span>
              <strong>{{ summary.coverageRate }}%</strong>
              <small>{{ summary.coveredRequirements }} 条已覆盖 / {{ summary.uncoveredRequirements }} 条未覆盖</small>
            </div>
            <div class="metric-cell">
              <span>用例执行率</span>
              <strong>{{ executionRate }}%</strong>
              <small>已执行 {{ summary.executedCount }} / {{ summary.caseCount }}</small>
            </div>
            <div class="metric-cell">
              <span>执行通过率</span>
              <strong>{{ summary.passRate }}%</strong>
              <small>通过 {{ summary.passed }} / 失败 {{ summary.failed }}</small>
            </div>
            <div class="metric-cell">
              <span>未闭环缺陷</span>
              <strong :class="{ danger: summary.openBugs > 0 }">{{ summary.openBugs }}</strong>
            </div>
          </div>

          <el-table v-loading="loading" :data="rows" border stripe>
            <el-table-column prop="reqNo" label="需求编号" width="100" />
            <el-table-column prop="title" label="需求标题" min-width="180" show-overflow-tooltip />
            <el-table-column label="覆盖状态" width="96">
              <template #default="scope">
                <el-tag size="small" :type="coverageType(scope.row.coverageStatus)" effect="plain">
                  {{ scope.row.coverageLabel }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="priority" label="优先级" width="72" align="center" />
            <el-table-column label="用例" width="62" align="center">
              <template #default="scope">{{ scope.row.caseCount }}</template>
            </el-table-column>
            <el-table-column label="已执行" width="72" align="center">
              <template #default="scope">{{ scope.row.executedCount }}</template>
            </el-table-column>
            <el-table-column label="通过 / 失败" width="104" align="center">
              <template #default="scope">
                <span class="ok">{{ scope.row.passed }}</span>
                <span class="muted"> / </span>
                <span class="bad">{{ scope.row.failed }}</span>
              </template>
            </el-table-column>
            <el-table-column label="通过率" width="82" align="center">
              <template #default="scope">{{ rowRate(scope.row) }}</template>
            </el-table-column>
            <el-table-column label="未闭环缺陷" width="100" align="center">
              <template #default="scope">
                <el-button v-if="scope.row.openBugs" link type="danger" @click="goBugs">
                  {{ scope.row.openBugs }}
                </el-button>
                <span v-else class="muted">0</span>
              </template>
            </el-table-column>
            <el-table-column label="最近执行" width="170">
              <template #default="scope">{{ dateTimeText(scope.row.lastExecutedAt) }}</template>
            </el-table-column>
            <template #empty>
              <span class="muted">没有需求，先去需求页建一条再回来查看覆盖情况</span>
            </template>
          </el-table>
        </div>
      </el-tab-pane>

      <el-tab-pane label="功能点覆盖" name="modules">
        <div class="panel panel-pad">
          <div class="toolbar">
            <el-select
              v-model="moduleRunId"
              placeholder="按当前用例状态统计"
              clearable
              style="width: 260px"
              @change="loadModules"
            >
              <el-option v-for="item in runs" :key="item.id" :label="item.name" :value="item.id" />
            </el-select>
            <div class="spacer" />
            <el-button :icon="Refresh" :loading="moduleLoading" @click="loadModules">刷新</el-button>
          </div>

          <div class="metric-grid">
            <div class="metric-cell">
              <span>功能点</span>
              <strong>{{ moduleRows.length }}</strong>
            </div>
            <div class="metric-cell">
              <span>需求（含子节点）</span>
              <strong>{{ moduleSummary.requirementTotal }}</strong>
            </div>
            <div class="metric-cell">
              <span>用例（含子节点）</span>
              <strong>{{ moduleSummary.caseTotal }}</strong>
            </div>
            <div class="metric-cell">
              <span>未挂功能点</span>
              <strong>{{ moduleSummary.unboundRequirements }} 需求 / {{ moduleSummary.unboundCases }} 用例</strong>
            </div>
          </div>

          <el-table v-loading="moduleLoading" :data="moduleRows" border stripe>
            <el-table-column prop="modulePath" label="功能点" min-width="200" show-overflow-tooltip />
            <el-table-column label="需求（含子）" width="110" align="center">
              <template #default="scope">{{ scope.row.subtreeRequirementCount }}</template>
            </el-table-column>
            <el-table-column label="用例（含子）" width="110" align="center">
              <template #default="scope">{{ scope.row.subtreeCaseCount }}</template>
            </el-table-column>
            <el-table-column label="已执行率" width="96" align="center">
              <template #default="scope">{{ scope.row.executedRate }}%</template>
            </el-table-column>
            <el-table-column label="通过 / 失败" width="104" align="center">
              <template #default="scope">
                <span class="ok">{{ scope.row.passed }}</span>
                <span class="muted"> / </span>
                <span class="bad">{{ scope.row.failed }}</span>
              </template>
            </el-table-column>
            <el-table-column label="覆盖结论" width="110">
              <template #default="scope">
                <el-tag size="small" :type="moduleCoverageType(scope.row.coverageLabel)" effect="plain">
                  {{ scope.row.coverageLabel }}
                </el-tag>
              </template>
            </el-table-column>
            <template #empty>
              <span class="muted">还没有功能点，先去用例页建功能点再回来查看覆盖情况</span>
            </template>
          </el-table>
        </div>
      </el-tab-pane>

      <el-tab-pane label="发布准入" name="gate">
        <div class="panel panel-pad gate-panel">
          <div class="toolbar">
            <span class="gate-label">选择已完成轮次</span>
            <el-select v-model="gateRunId" placeholder="选择轮次" style="width: 280px" @change="previewGate">
              <el-option
                v-for="item in completedRuns"
                :key="item.id"
                :label="`${item.name}（通过 ${item.passed}/${item.total}）`"
                :value="item.id"
              />
            </el-select>
            <el-button :icon="Search" :disabled="!gateRunId" :loading="previewing" @click="previewGate">
              预览结论
            </el-button>
            <el-button :loading="resettingThresholds" @click="restoreThresholds">恢复默认</el-button>
            <el-button
              type="primary"
              :icon="CircleCheck"
              :disabled="!gateResult || gateStale"
              :loading="savingGate"
              @click="saveGate"
            >
              留存准入记录
            </el-button>
          </div>

          <div class="threshold-grid">
            <div class="threshold-item">
              <span>整体通过率 ≥</span>
              <el-input-number v-model="thresholds.overallPassRate" :min="0" :max="100" :step="5" size="small" controls-position="right" />
            </div>
            <div class="threshold-item">
              <span>P0 通过率 ≥</span>
              <el-input-number v-model="thresholds.p0PassRate" :min="0" :max="100" :step="5" size="small" controls-position="right" />
            </div>
            <div class="threshold-item">
              <span>P1 通过率 ≥</span>
              <el-input-number v-model="thresholds.p1PassRate" :min="0" :max="100" :step="5" size="small" controls-position="right" />
            </div>
            <div class="threshold-item">
              <span>未闭环 P0 缺陷 ≤</span>
              <el-input-number v-model="thresholds.maxOpenP0" :min="0" :max="99" size="small" controls-position="right" />
            </div>
            <div class="threshold-item">
              <span>未闭环 P1 缺陷 ≤</span>
              <el-input-number v-model="thresholds.maxOpenP1" :min="0" :max="99" size="small" controls-position="right" />
            </div>
            <div class="threshold-item">
              <span>需求覆盖率 ≥</span>
              <el-input-number v-model="thresholds.minCoverageRate" :min="0" :max="100" :step="5" size="small" controls-position="right" />
            </div>
          </div>

          <el-alert
            v-if="gateInvalidated && gateRunId"
            title="轮次或阈值已变化，旧预览结论已失效，请重新预览后再留存。"
            type="warning"
            :closable="false"
            show-icon
            class="gate-alert"
          />

          <div v-if="readiness" class="readiness-card">
            <div class="readiness-head">
              <span class="readiness-label" :class="`readiness-label--${readiness.verdict}`">
                {{ readiness.label }}
              </span>
              <span class="readiness-summary">{{ readiness.summary }}</span>
            </div>

            <div class="readiness-metrics">
              <div class="readiness-metric">
                <span>失败分布</span>
                <div class="readiness-tags">
                  <el-tag
                    v-for="item in failedByPriority"
                    :key="item.priority"
                    size="small"
                    :type="item.count > 0 ? 'danger' : 'info'"
                    effect="plain"
                  >{{ item.priority }} {{ item.count }}</el-tag>
                </div>
              </div>
              <div class="readiness-metric">
                <span>不稳定用例</span>
                <div class="readiness-tags">
                  <el-tooltip
                    v-if="readiness.flaky.length"
                    :content="readiness.flaky.map((item) => `${item.caseNo} ${item.title}`).join('；')"
                    placement="top"
                  >
                    <el-tag class="flaky-tag" size="small" type="warning" effect="plain">
                      {{ readiness.flaky.length }} 条
                    </el-tag>
                  </el-tooltip>
                  <span v-else class="muted">0 条</span>
                </div>
              </div>
              <div class="readiness-metric readiness-metric--wide">
                <span>失败归因（共 {{ readiness.attribution.total }} 条）</span>
                <div class="readiness-tags">
                  <el-tag
                    v-for="item in readinessAttribution"
                    :key="item.kind"
                    size="small"
                    :type="attributionTagType(item.kind)"
                    effect="plain"
                  >{{ item.label }} {{ item.count }}</el-tag>
                  <span v-if="!readinessAttribution.length" class="muted">没有失败归因</span>
                </div>
              </div>
            </div>

            <div v-if="readiness.risks.length" class="readiness-block">
              <div class="readiness-block__title">风险项</div>
              <div v-for="risk in readiness.risks" :key="risk.kind" class="readiness-risk">
                <el-tag size="small" type="warning" effect="plain">{{ risk.label }} × {{ risk.count }}</el-tag>
                <span class="muted">{{ risk.detail }}</span>
              </div>
            </div>

            <div v-if="readiness.recommendations.length" class="readiness-block">
              <div class="readiness-block__title">建议</div>
              <ul class="readiness-list">
                <li v-for="item in readiness.recommendations" :key="item">{{ item }}</li>
              </ul>
            </div>
          </div>

          <el-alert
            v-if="gateResult"
            :title="gateResult.status === 'passed' ? '满足发布准入' : '不满足发布准入'"
            :type="gateResult.status === 'passed' ? 'success' : 'error'"
            :closable="false"
            show-icon
            class="gate-alert"
          >
            <template #default>
              {{ gateConclusion }}
            </template>
          </el-alert>

          <el-table v-if="gateResult" :data="gateResult.checks" border size="small" class="gate-table">
            <el-table-column prop="label" label="检查项" min-width="160" />
            <el-table-column label="实际值" width="120">
              <template #default="scope">{{ scope.row.actual }}{{ scope.row.unit }}</template>
            </el-table-column>
            <el-table-column label="阈值" width="120">
              <template #default="scope">{{ scope.row.threshold }}{{ scope.row.unit }}</template>
            </el-table-column>
            <el-table-column label="结论" width="100">
              <template #default="scope">
                <el-tag size="small" :type="scope.row.passed ? 'success' : 'danger'" effect="plain">
                  {{ scope.row.passed ? '通过' : '阻断' }}
                </el-tag>
              </template>
            </el-table-column>
          </el-table>

          <el-divider content-position="left">历史准入记录</el-divider>
          <el-table :data="gates" border size="small">
            <el-table-column prop="name" label="名称" min-width="180" show-overflow-tooltip />
            <el-table-column label="版本" width="96">
              <template #default="scope">{{ scope.row.versionCode || '-' }}</template>
            </el-table-column>
            <el-table-column label="结论" width="84">
              <template #default="scope">
                <el-tag size="small" :type="scope.row.status === 'passed' ? 'success' : 'danger'" effect="plain">
                  {{ scope.row.status === 'passed' ? '通过' : '阻断' }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="conclusion" label="说明" min-width="200" show-overflow-tooltip />
            <el-table-column label="时间" width="152">
              <template #default="scope">{{ dateTimeText(scope.row.createdAt) }}</template>
            </el-table-column>
            <el-table-column label="操作" width="70">
              <template #default="scope">
                <el-button link type="danger" @click="removeGate(scope.row)">删除</el-button>
              </template>
            </el-table-column>
            <template #empty>
              <span class="muted">还没有留存过发布准入记录</span>
            </template>
          </el-table>
        </div>
      </el-tab-pane>
    </el-tabs>
  </div>
</template>

<script setup lang="ts">
import { computed, onActivated, onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { CircleCheck, Download, Refresh, Search } from '@element-plus/icons-vue'
import { projectVersionApi, releaseGateApi, testRunApi, traceabilityApi } from '@/api'
import type {
  ProjectVersion,
  ReleaseGate,
  ReleaseGateResult,
  TestRun,
  TraceabilityResult,
  TraceabilityRow,
} from '@/api/types'
import { useAppStore } from '@/stores/app'
import ProjectSwitcher from '@/components/ProjectSwitcher.vue'
import { dateTimeText } from '@/utils/format'
import { fetchAllPages } from '@/utils/fetchAll'

const appStore = useAppStore()
const router = useRouter()

const tab = ref<'matrix' | 'modules' | 'gate'>('matrix')
const versions = ref<ProjectVersion[]>([])
const runs = ref<TestRun[]>([])
const versionId = ref<number | null>(null)
const matrixRunId = ref<number | null>(null)
const matrix = ref<TraceabilityResult | null>(null)
const loading = ref(false)

type ModuleCoverageRow = {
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
}
const moduleRunId = ref<number | null>(null)
const moduleLoading = ref(false)
const moduleRows = ref<ModuleCoverageRow[]>([])
const moduleSummary = ref({
  requirementTotal: 0,
  caseTotal: 0,
  unboundRequirements: 0,
  unboundCases: 0,
})

const gateRunId = ref<number | null>(null)
const gateResult = ref<ReleaseGateResult | null>(null)
const gateContext = ref('')
const gateInvalidated = ref(false)
let gatePreviewSequence = 0
const previewing = ref(false)
const savingGate = ref(false)
const gates = ref<ReleaseGate[]>([])

const thresholds = reactive({
  overallPassRate: 80,
  p0PassRate: 100,
  p1PassRate: 90,
  maxOpenP0: 0,
  maxOpenP1: 3,
  minCoverageRate: 80,
})

const resettingThresholds = ref(false)

/** 六项准入阈值恢复默认：默认值以后端接口为准，前端不另存一份常量。 */
async function restoreThresholds(): Promise<void> {
  resettingThresholds.value = true
  try {
    const defaults = await releaseGateApi.thresholdDefaults()
    Object.assign(thresholds, defaults)
    ElMessage.success('已恢复默认准入阈值，点「预览结论」后生效')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '读取默认准入阈值失败')
  } finally {
    resettingThresholds.value = false
  }
}

const currentGateContext = computed(() => JSON.stringify({
  projectId: appStore.currentProjectId,
  runId: gateRunId.value,
  versionId: versionId.value,
  thresholds: { ...thresholds },
}))
const gateStale = computed(() => !gateResult.value || gateContext.value !== currentGateContext.value)

const rows = computed(() => matrix.value?.list ?? [])
const summary = computed(() => matrix.value?.summary ?? {
  requirementTotal: 0,
  coveredRequirements: 0,
  uncoveredRequirements: 0,
  caseCount: 0,
  executedCount: 0,
  passed: 0,
  failed: 0,
  openBugs: 0,
  coverageRate: 0,
  passRate: 0,
})
const executionRate = computed(() => {
  const total = summary.value.caseCount
  if (!total) return 0
  return Math.round((summary.value.executedCount / total) * 100)
})
const completedRuns = computed(() => runs.value.filter((item) => item.status === 'completed'))
const gateConclusion = computed(() => {
  if (!gateResult.value) return ''
  if (!gateResult.value.blocking.length) return '所有检查项均达标，可以进入发布评审。'
  return '以下检查项未达标：' + gateResult.value.blocking
    .map((key) => gateResult.value?.checks.find((item) => item.key === key)?.label)
    .filter(Boolean)
    .join('、')
})

/** V2.6.0：发布就绪建议，旧接口没有该字段时整块不渲染。 */
const readiness = computed(() => gateResult.value?.readiness ?? null)

const ATTRIBUTION_LABELS: Record<string, string> = {
  bug: '疑似缺陷',
  assertion: '断言过期',
  environment: '环境问题',
  data: '数据问题',
  unknown: '未归因',
}

const failedByPriority = computed(() => {
  const counts = readiness.value?.failedByPriority ?? {}
  return ['P0', 'P1', 'P2', 'P3'].map((priority) => ({ priority, count: counts[priority] ?? 0 }))
})

const readinessAttribution = computed(() => {
  const attribution = readiness.value?.attribution
  if (!attribution) return []
  return Object.entries(attribution.counts)
    .filter(([, count]) => count > 0)
    .map(([kind, count]) => ({
      kind,
      count,
      label: attribution.labels?.[kind] ?? ATTRIBUTION_LABELS[kind] ?? kind,
    }))
})

function attributionTagType(kind: string): 'danger' | 'warning' | 'primary' | 'info' {
  if (kind === 'bug') return 'danger'
  if (kind === 'assertion') return 'warning'
  if (kind === 'environment') return 'primary'
  return 'info'
}

function rowRate(row: TraceabilityRow): string {
  if (!row.executedCount) return '-'
  return `${Math.round(row.passRate * 100)}%`
}

function coverageType(value: string): 'success' | 'danger' | 'warning' | 'info' {
  if (value === 'passed') return 'success'
  if (value === 'failed') return 'danger'
  if (value === 'in_progress' || value === 'not_executed') return 'warning'
  return 'info'
}

/** 功能点覆盖结论 → 标签色：已覆盖绿，执行未覆盖/有需求无用例黄，未覆盖灰。 */
function moduleCoverageType(value: string): 'success' | 'warning' | 'info' | 'danger' {
  if (value === '已覆盖') return 'success'
  if (value === '执行未覆盖' || value === '有需求无用例') return 'warning'
  if (value === '未覆盖') return 'info'
  return 'danger'
}

function goBugs(): void {
  void router.push({ name: 'bugs' })
}

async function loadOptions(): Promise<void> {
  const projectId = appStore.currentProjectId
  if (!projectId) {
    versions.value = []
    runs.value = []
    return
  }
  try {
    const [versionResult, runRows] = await Promise.all([
      projectVersionApi.list(projectId),
      fetchAllPages((pageNum, pageSize) =>
        testRunApi.list({ projectId, pageNum, pageSize })),
    ])
    versions.value = versionResult.list ?? []
    runs.value = runRows
  } catch {
    versions.value = []
    runs.value = []
  }
}

async function loadMatrix(): Promise<void> {
  const projectId = appStore.currentProjectId
  if (!projectId) return
  loading.value = true
  try {
    matrix.value = await traceabilityApi.get({
      projectId,
      versionId: versionId.value ?? undefined,
      runId: matrixRunId.value ?? undefined,
    })
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '加载追溯矩阵失败')
  } finally {
    loading.value = false
  }
}

async function loadGates(): Promise<void> {
  if (!appStore.currentProjectId) return
  try {
    const page = await releaseGateApi.list({
      projectId: appStore.currentProjectId,
      pageNum: 1,
      pageSize: 50,
    })
    gates.value = page.list ?? []
  } catch {
    gates.value = []
  }
}

async function loadModules(): Promise<void> {
  const projectId = appStore.currentProjectId
  if (!projectId) return
  moduleLoading.value = true
  try {
    const result = await traceabilityApi.modules({
      projectId,
      runId: moduleRunId.value ?? undefined,
    })
    moduleRows.value = result.list ?? []
    moduleSummary.value = result.summary ?? {
      requirementTotal: 0,
      caseTotal: 0,
      unboundRequirements: 0,
      unboundCases: 0,
    }
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '加载功能点覆盖失败')
  } finally {
    moduleLoading.value = false
  }
}

async function loadAll(): Promise<void> {
  await loadOptions()
  await Promise.all([loadMatrix(), loadModules(), loadGates()])
}

async function previewGate(): Promise<void> {
  const projectId = appStore.currentProjectId
  if (!projectId || !gateRunId.value) {
    ElMessage.warning('请先选择轮次')
    return
  }
  const context = currentGateContext.value
  const sequence = ++gatePreviewSequence
  previewing.value = true
  try {
    const result = await releaseGateApi.preview({
      projectId,
      runId: gateRunId.value,
      versionId: versionId.value ?? undefined,
      thresholds: { ...thresholds },
    })
    if (sequence !== gatePreviewSequence || context !== currentGateContext.value) return
    gateResult.value = result
    gateContext.value = context
    gateInvalidated.value = false
  } catch (err) {
    if (sequence !== gatePreviewSequence || context !== currentGateContext.value) return
    gateResult.value = null
    gateContext.value = ''
    ElMessage.error(err instanceof Error ? err.message : '计算准入结论失败')
  } finally {
    if (sequence === gatePreviewSequence) previewing.value = false
  }
}

async function saveGate(): Promise<void> {
  const projectId = appStore.currentProjectId
  if (!projectId || !gateRunId.value || !gateResult.value || gateStale.value) return
  const context = currentGateContext.value
  const run = runs.value.find((item) => item.id === gateRunId.value)
  savingGate.value = true
  try {
    const saved = await releaseGateApi.create({
      projectId,
      runId: gateRunId.value,
      versionId: versionId.value ?? undefined,
      name: `发布准入 · ${run?.name ?? ''}`,
      thresholds: { ...thresholds },
      createdBy: 'local',
    })
    if (context === currentGateContext.value) {
      gateResult.value = saved.result
      gateContext.value = context
      gateInvalidated.value = false
    }
    ElMessage.success('已留存发布准入记录')
    await loadGates()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '保存失败')
  } finally {
    savingGate.value = false
  }
}

async function removeGate(row: ReleaseGate): Promise<void> {
  try {
    await ElMessageBox.confirm(`确定删除准入记录「${row.name}」？`, '删除确认', { type: 'warning' })
  } catch {
    return
  }
  try {
    await releaseGateApi.remove(row.id)
    ElMessage.success('已删除')
    await loadGates()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '删除失败')
  }
}

function exportMatrix(): void {
  const projectId = appStore.currentProjectId
  if (!projectId) return
  window.open(
    traceabilityApi.exportUrl({
      projectId,
      versionId: versionId.value ?? undefined,
      runId: matrixRunId.value ?? undefined,
      format: 'csv',
    }),
    '_blank',
  )
}

watch(currentGateContext, () => {
  gatePreviewSequence += 1
  previewing.value = false
  gateResult.value = null
  gateContext.value = ''
  gateInvalidated.value = Boolean(gateRunId.value)
})

watch(
  () => appStore.currentProjectId,
  () => {
    versionId.value = null
    matrixRunId.value = null
    moduleRunId.value = null
    gateRunId.value = null
    gateResult.value = null
    void loadAll()
  },
)

let activated = false

onMounted(async () => {
  await appStore.loadProjects()
  await loadAll()
})

onActivated(() => {
  if (!activated) {
    activated = true
    return
  }
  void loadAll()
})
</script>

<style scoped>
.metric-grid {
  display: grid;
  /* 窄屏自动换行，避免“已覆盖 / 未覆盖”这类说明文字被挤成单字换行 */
  grid-template-columns: repeat(auto-fit, minmax(168px, 1fr));
  gap: 10px;
  margin-bottom: 12px;
}

.metric-cell {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 10px 12px;
  border-radius: 8px;
  background: var(--el-fill-color-lighter);
}

.metric-cell span {
  font-size: 12px;
  color: var(--aitp-text-weak);
}

.metric-cell strong {
  font-size: 20px;
}

.metric-cell strong.danger {
  color: var(--el-color-danger);
}

.metric-cell small {
  font-size: 12px;
  color: var(--aitp-text-weak);
}

.ok {
  color: var(--el-color-success);
}

.bad {
  color: var(--el-color-danger);
}

.gate-label {
  font-size: 12px;
  color: var(--aitp-text-weak);
}

.threshold-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px 20px;
  margin: 12px 0;
  padding: 12px;
  border-radius: 8px;
  background: var(--el-fill-color-lighter);
}

.threshold-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  font-size: 13px;
  white-space: nowrap;
}

.threshold-item :deep(.el-input-number) {
  width: 104px;
  flex: none;
}

.gate-alert {
  margin-bottom: 12px;
}

.readiness-card {
  margin-bottom: 12px;
  padding: 14px 16px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 10px;
  background: var(--el-fill-color-lighter);
}

.readiness-head {
  display: flex;
  align-items: baseline;
  gap: 12px;
  flex-wrap: wrap;
}

.readiness-label {
  font-size: 24px;
  font-weight: 700;
}

.readiness-label--ready {
  color: var(--el-color-success);
}

.readiness-label--risk {
  color: var(--el-color-warning);
}

.readiness-label--blocked {
  color: var(--el-color-danger);
}

.readiness-summary {
  font-size: 13px;
  color: var(--el-text-color-regular);
}

.readiness-metrics {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: 10px;
  margin-top: 12px;
}

.readiness-metric {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 8px 10px;
  border-radius: 8px;
  background: var(--el-bg-color);
}

.readiness-metric > span {
  font-size: 12px;
  color: var(--aitp-text-weak);
}

.readiness-metric--wide {
  grid-column: span 2;
}

.readiness-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.readiness-block {
  margin-top: 12px;
}

.readiness-block__title {
  margin-bottom: 6px;
  font-size: 13px;
  font-weight: 600;
}

.readiness-risk {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 4px;
  font-size: 12px;
}

.readiness-list {
  margin: 0;
  padding-left: 18px;
  font-size: 12px;
  line-height: 1.7;
}

.gate-table {
  margin-bottom: 8px;
}
</style>
