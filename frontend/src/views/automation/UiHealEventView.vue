<template>
  <div class="page">
    <div class="page-header">
      <h2 class="page-title">UI 自愈</h2>
      <div class="toolbar" style="margin: 0">
        <ProjectSwitcher />
        <el-button :icon="Refresh" :loading="loading" @click="load">刷新</el-button>
      </div>
    </div>

    <div class="panel panel-pad">
      <div v-if="stats.total" class="heal-metrics">
        <div class="heal-metrics__cards">
          <div class="metric-card"><span class="metric-card__label">事件总数</span><strong>{{ stats.total }}</strong></div>
          <div class="metric-card"><span class="metric-card__label">已自愈</span><strong>{{ stats.healed ?? 0 }}</strong></div>
          <div class="metric-card"><span class="metric-card__label">自愈失败</span><strong>{{ stats.failed ?? 0 }}</strong></div>
          <div class="metric-card"><span class="metric-card__label">待确认</span><strong>{{ actionable }}</strong></div>
          <div class="metric-card"><span class="metric-card__label">自愈率</span><strong>{{ rateText }}</strong></div>
          <div class="metric-card"><span class="metric-card__label">缓存定位器</span><strong>{{ stats.cacheSize ?? 0 }}</strong></div>
        </div>
        <div v-if="trendPoints.length" class="heal-metrics__trend">
          <span class="metric-card__label">近 {{ trendPoints.length }} 天</span>
          <div class="trend-bars">
            <i
              v-for="point in trendPoints"
              :key="point.date"
              :class="{ 'has-fail': point.failed > 0 }"
              :style="{ height: point.height + '%' }"
              :title="`${point.date}：${point.total} 次，自愈 ${point.healed}，失败 ${point.failed}`"
            />
          </div>
        </div>
        <div v-if="stats.byKind?.length" class="heal-metrics__dist">
          <span class="metric-card__label">失败类型</span>
          <span v-for="item in stats.byKind" :key="item.kind" class="dist-item">
            {{ item.label }} {{ item.total }}
          </span>
        </div>
        <div v-if="stats.topPages?.length" class="heal-metrics__dist">
          <span class="metric-card__label">高频页面</span>
          <span v-for="item in stats.topPages" :key="item.pageKey" class="dist-item">
            {{ item.pageKey }} {{ item.total }}
          </span>
        </div>
      </div>

      <div class="heal-mode">
        <span class="heal-mode__label">自愈模式</span>
        <el-radio-group v-model="mode" size="small" :disabled="modeSaving || !mode" @change="saveMode">
          <el-radio-button v-for="item in modeOptions" :key="item.value" :value="item.value">
            {{ item.label }}
          </el-radio-button>
        </el-radio-group>
        <span class="hint">
          {{ modeHint }}元素库（Page Object）的持久化写回永远是人工动作，程序不会自动改。
        </span>
      </div>

      <el-alert v-if="actionError" type="error" show-icon :closable="false" :title="actionError" />

      <div class="filter-row">
        <el-radio-group v-model="status" size="small" @change="load">
          <el-radio-button value="">全部（{{ stats.total ?? 0 }}）</el-radio-button>
          <el-radio-button v-for="item in statusOptions" :key="item.value" :value="item.value">
            {{ item.label }}（{{ counts[item.value] ?? 0 }}）
          </el-radio-button>
        </el-radio-group>
        <el-radio-group v-model="source" size="small" @change="load">
          <el-radio-button value="">全部来源</el-radio-button>
          <el-radio-button v-for="item in sourceOptions" :key="item.value" :value="item.value">
            {{ item.label }}
          </el-radio-button>
        </el-radio-group>
        <el-button
          size="small"
          type="success"
          :disabled="!selected.length || acting"
          :loading="acting"
          @click="batchConfirm"
        >批量确认写回（{{ selected.length }}）</el-button>
        <el-button
          size="small"
          type="danger"
          :disabled="!selected.length || acting"
          :loading="acting"
          @click="batchReject"
        >批量驳回</el-button>
        <span v-if="stats.total" class="hint">
          已自愈 {{ stats.healed }} 条 · 失败 {{ stats.failed }} 条 · 待确认 {{ actionable }} 条
          · 自愈率 {{ rateText }}
        </span>
      </div>

      <el-alert
        v-if="rowTotal > rows.length"
        type="info"
        :closable="false"
        show-icon
        :title="`仅展示最近 100 条事件（共 ${rowTotal} 条），可用状态/来源筛选缩小范围`"
        style="margin-bottom: 8px"
      />

      <el-table
        ref="tableRef"
        v-loading="loading"
        :data="rows"
        row-key="id"
        empty-text="暂无自愈事件：场景 Web 步骤或 Web/App 脚本定位失败时才会产生"
        @row-click="openDetail"
        @selection-change="onSelectionChange"
      >
        <el-table-column type="selection" width="42" :selectable="openFor" />
        <el-table-column label="时间" width="170">
          <template #default="{ row }">{{ dateTimeText(row.createdAt) }}</template>
        </el-table-column>
        <el-table-column label="来源" width="110">
          <template #default="{ row }">
            <el-tag size="small" :type="row.sourceType === 'script' ? 'info' : 'success'" effect="plain">
              {{ row.sourceTypeLabel || '场景步骤' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="stepName" label="步骤" min-width="150" show-overflow-tooltip />
        <el-table-column label="动作" width="80">
          <template #default="{ row }">{{ actionText(row.action) }}</template>
        </el-table-column>
        <el-table-column label="失败类型" width="120">
          <template #default="{ row }">
            <el-tag size="small" effect="plain">{{ row.failureKindLabel || row.failureKind || '—' }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="oldLocator" label="原定位器" min-width="170" show-overflow-tooltip />
        <el-table-column prop="newLocator" label="新定位器" min-width="170" show-overflow-tooltip>
          <template #default="{ row }">
            <span v-if="row.newLocator">{{ row.newLocator }}</span>
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>
        <el-table-column label="可信度" width="90">
          <template #default="{ row }">
            <el-tag size="small" :type="confidenceTag(row.confidence)" effect="plain">
              {{ (Number(row.confidence || 0) * 100).toFixed(0) }}%
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="120">
          <template #default="{ row }">
            <el-tag size="small" :type="statusTag(row.status)" effect="plain">{{ row.statusLabel }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="190" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click.stop="openDetail(row)">详情</el-button>
            <template v-if="openFor(row)">
              <el-button link type="success" @click.stop="confirmWriteback(row)">确认写回</el-button>
              <el-button link type="danger" @click.stop="reject(row)">驳回</el-button>
            </template>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <el-drawer v-model="detailVisible" title="自愈事件详情" size="620px" @close="closeDetail">
      <el-alert v-if="detail" type="info" show-icon :closable="false" class="detail-note">
        <template v-if="detail.sourceType === 'script'">
          脚本执行没有活体会话，自愈只给建议、不自动重试；「确认写回」会更新元素库，脚本下次执行生效。
        </template>
        <template v-else>
          自愈只重试了这一步，元素库尚未改动；「确认写回」才会更新元素 {{ detail.oldLocator }}。
        </template>
      </el-alert>
      <div v-if="detail" class="detail">
        <el-descriptions :column="2" border size="small">
          <el-descriptions-item label="状态">{{ detail.statusLabel }}</el-descriptions-item>
          <el-descriptions-item label="当时模式">{{ detail.modeLabel || detail.mode }}</el-descriptions-item>
          <el-descriptions-item label="来源">{{ detail.sourceTypeLabel || '场景步骤' }}</el-descriptions-item>
          <el-descriptions-item label="来源引用">{{ detail.sourceRef || '—' }}</el-descriptions-item>
          <el-descriptions-item label="步骤">{{ detail.stepName || '—' }}</el-descriptions-item>
          <el-descriptions-item label="动作">{{ actionText(detail.action) || '—' }}</el-descriptions-item>
          <el-descriptions-item label="失败类型">{{ detail.failureKindLabel || '—' }}</el-descriptions-item>
          <el-descriptions-item label="可信度">
            {{ (Number(detail.confidence || 0) * 100).toFixed(0) }}%
          </el-descriptions-item>
          <el-descriptions-item label="页面" :span="2">{{ detail.pageUrl || detail.pageKey || '—' }}</el-descriptions-item>
          <el-descriptions-item label="原定位器" :span="2">{{ detail.oldLocator || '—' }}</el-descriptions-item>
          <el-descriptions-item label="新定位器" :span="2">{{ detail.newLocator || '—' }}</el-descriptions-item>
          <el-descriptions-item label="场景 / 执行" :span="2">
            {{ detail.scenarioId || '—' }} / {{ detail.scenarioRunId || '—' }}
          </el-descriptions-item>
          <el-descriptions-item v-if="detail.reviewer" label="处理人" :span="2">
            {{ detail.reviewer }} · {{ detail.reviewedAt }}
          </el-descriptions-item>
          <el-descriptions-item v-if="detail.reviewNote" label="处理意见" :span="2">
            {{ detail.reviewNote }}
          </el-descriptions-item>
        </el-descriptions>

        <h4 class="section-title">失败信息</h4>
        <pre class="diff-block">{{ detail.errorMessage || '—' }}</pre>

        <h4 class="section-title">候选定位器</h4>
        <el-table :data="detail.candidates || []" size="small" border empty-text="无候选">
          <el-table-column prop="selector" label="定位器" min-width="200" show-overflow-tooltip />
          <el-table-column label="来源" width="130">
            <template #default="{ row }">{{ candidateSourceText(row.source) }}</template>
          </el-table-column>
          <el-table-column label="分数" width="80">
            <template #default="scope">{{ Number(scope.row.score || 0).toFixed(2) }}</template>
          </el-table-column>
        </el-table>

        <h4 class="section-title">验证与重试</h4>
        <el-table :data="attempts" size="small" border empty-text="未执行验证">
          <el-table-column prop="locator" label="定位器" min-width="170" show-overflow-tooltip />
          <el-table-column label="验证" width="90">
            <template #default="scope">
              <el-tag size="small" :type="scope.row.verify?.ok ? 'success' : 'danger'" effect="plain">
                {{ scope.row.verify?.ok ? '通过' : '不通过' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="重试" min-width="160">
            <template #default="scope">
              <span v-if="scope.row.retry?.ok" class="muted">已重试成功</span>
              <span v-else-if="scope.row.retry" class="muted">{{ scope.row.retry.error }}</span>
              <span v-else-if="scope.row.reject" class="muted">{{ scope.row.reject }}</span>
              <span v-else class="muted">未重试</span>
            </template>
          </el-table-column>
        </el-table>

        <div v-if="openFor(detail)" class="drawer-actions">
          <el-button @click="reject(detail)">驳回</el-button>
          <el-button type="primary" :loading="acting" @click="confirmWriteback(detail)">
            确认写回元素库
          </el-button>
        </div>
      </div>
    </el-drawer>

    <el-dialog v-model="writebackVisible" title="选择要写回的元素" width="520px">
      <p class="muted writeback-hint">
        原定位器「{{ writebackRow?.oldLocator }}」在元素库匹配到多条记录，请选择本次要更新的元素；
        其余元素保持不变。
      </p>
      <el-select v-model="writebackElementId" style="width: 100%">
        <el-option
          v-for="item in writebackCandidates"
          :key="item.id"
          :label="`${item.name || '未命名元素'} · ${item.page || '未分页'} · #${item.id}`"
          :value="item.id"
        />
      </el-select>
      <template #footer>
        <el-button @click="writebackVisible = false">取消</el-button>
        <el-button
          type="primary"
          :loading="acting"
          :disabled="!writebackElementId"
          @click="confirmSelectedWriteback"
        >
          确认写回
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onActivated, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Refresh } from '@element-plus/icons-vue'
import ProjectSwitcher from '@/components/ProjectSwitcher.vue'
import { useAppStore } from '@/stores/app'
import { dateTimeText } from '@/utils/format'
import {
  batchConfirmUiHeal,
  batchRejectUiHeal,
  confirmUiHealEvent,
  getUiHealEvent,
  getUiHealMode,
  getUiHealStats,
  listUiHealEvents,
  rejectUiHealEvent,
  setUiHealMode,
  type UiHealElementCandidate,
  type UiHealEvent,
  type UiHealMode,
  type UiHealStats,
} from '@/api/uiHeal'

const appStore = useAppStore()

const loading = ref(false)
const acting = ref(false)
const modeSaving = ref(false)
const rows = ref<UiHealEvent[]>([])
const rowTotal = ref(0)
const counts = ref<Record<string, number>>({})
const statusOptions = ref<Array<{ value: string; label: string }>>([])
const sourceOptions = ref<Array<{ value: string; label: string }>>([])
const modeOptions = ref<Array<{ value: UiHealMode; label: string }>>([])
const status = ref('')
const source = ref('')
const mode = ref<UiHealMode | ''>('')
const selected = ref<UiHealEvent[]>([])
const tableRef = ref<{ clearSelection: () => void } | null>(null)
const detail = ref<UiHealEvent | null>(null)
const detailVisible = ref(false)
const actionError = ref('')
const stats = ref<Partial<UiHealStats>>({})
/** 原定位器匹配到多个元素时，弹窗让用户选择写回哪一个。 */
const writebackVisible = ref(false)
const writebackRow = ref<UiHealEvent | null>(null)
const writebackCandidates = ref<UiHealElementCandidate[]>([])
const writebackElementId = ref<number | null>(null)

const modeHint = computed(() => {
  if (mode.value === 'off') return '已关闭：定位失败直接报失败，不找候选、不重试。'
  if (mode.value === 'suggest') return '仅给建议：找出候选并留痕，但不自动重试，等你确认。'
  return '自动重试：候选经只读验证通过后立即重试本步，结果保留「已自愈」标记。'
})

/** 待人工处理 = 建议待确认 + 已自愈待写回，与导航角标同一口径。 */
const actionable = computed(() => (counts.value.suggested ?? 0) + (counts.value.healed ?? 0))
const rateText = computed(() => `${((stats.value.healRate ?? 0) * 100).toFixed(0)}%`)

const trendPoints = computed(() => {
  const points = stats.value.trend ?? []
  const max = Math.max(...points.map((p) => p.total), 1)
  return points.map((p) => ({
    ...p,
    height: p.total ? Math.max(8, Math.round((p.total / max) * 100)) : 4,
  }))
})

const attempts = computed(() => detail.value?.evidence?.attempts ?? [])

/** 自愈动作：navigate / click / type 是内部枚举，页面只展示中文。 */
const ACTION_LABELS: Record<string, string> = { navigate: '导航', click: '点击', type: '输入' }

function actionText(value: string): string {
  return ACTION_LABELS[value] ?? value
}

/** 候选定位器来源：元素库 / 页面扫描 / 缓存。 */
const CANDIDATE_SOURCE_LABELS: Record<string, string> = {
  element_library: '元素库',
  browser_find: '页面扫描',
  cache: '缓存',
}

function candidateSourceText(value: string): string {
  return CANDIDATE_SOURCE_LABELS[value] ?? value
}

function openFor(row: UiHealEvent): boolean {
  return row.status === 'suggested' || row.status === 'healed'
}

function statusTag(value: string): 'success' | 'info' | 'warning' | 'danger' {
  if (value === 'healed' || value === 'accepted') return 'success'
  if (value === 'failed') return 'danger'
  if (value === 'rejected') return 'info'
  return 'warning'
}

function confidenceTag(value: number): 'success' | 'warning' | 'info' {
  const score = Number(value || 0)
  if (score >= 0.7) return 'success'
  if (score >= 0.4) return 'warning'
  return 'info'
}

async function loadMode(): Promise<void> {
  try {
    const payload = await getUiHealMode()
    mode.value = payload.mode
    modeOptions.value = payload.modes
  } catch (err) {
    actionError.value = err instanceof Error ? err.message : '读取自愈模式失败'
  }
}

async function saveMode(value: string | number | boolean | undefined): Promise<void> {
  const next = String(value ?? '') as UiHealMode
  modeSaving.value = true
  actionError.value = ''
  try {
    await setUiHealMode(next)
    ElMessage.success('自愈模式已保存')
  } catch (err) {
    actionError.value = err instanceof Error ? err.message : '保存自愈模式失败'
    await loadMode()
  } finally {
    modeSaving.value = false
  }
}

async function load(): Promise<void> {
  if (!appStore.currentProjectId) {
    rows.value = []
    stats.value = {}
    return
  }
  loading.value = true
  actionError.value = ''
  try {
    const payload = await listUiHealEvents({
      pageSize: 100,
      ...(status.value ? { status: status.value } : {}),
      ...(source.value ? { source: source.value } : {}),
    })
    rows.value = payload.list
    rowTotal.value = Number(payload.total ?? payload.list.length)
    counts.value = payload.counts
    statusOptions.value = payload.statusOptions
    sourceOptions.value = payload.sourceOptions ?? []
    modeOptions.value = (payload.modes ?? []) as Array<{ value: UiHealMode; label: string }>
    mode.value = payload.mode
    stats.value = await getUiHealStats()
  } catch (err) {
    rows.value = []
    actionError.value = err instanceof Error ? err.message : '加载自愈事件失败'
  } finally {
    loading.value = false
    selected.value = []
    tableRef.value?.clearSelection()
  }
}

function openDetail(row: UiHealEvent): void {
  detail.value = row
  detailVisible.value = true
}

function closeDetail(): void {
  detail.value = null
}

async function doWriteback(row: UiHealEvent, elementId: number): Promise<boolean> {
  const projectId = appStore.currentProjectId
  if (!projectId) return false
  acting.value = true
  actionError.value = ''
  try {
    const result = await confirmUiHealEvent(row.id, { projectId, elementId })
    ElMessage.success('已写回元素库，该元素自愈计数 +1')
    detail.value = result.event
    await load()
    return true
  } catch (err) {
    actionError.value = err instanceof Error ? err.message : '写回元素库失败'
    return false
  } finally {
    acting.value = false
  }
}

async function confirmWriteback(row: UiHealEvent): Promise<void> {
  const projectId = appStore.currentProjectId
  if (!projectId) return
  let candidates: UiHealElementCandidate[] = []
  try {
    const full = await getUiHealEvent(row.id)
    candidates = full.elementCandidates ?? []
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '读取元素库候选失败')
    return
  }
  if (!candidates.length) {
    ElMessage.warning('元素库里没有这条定位器，请先在元素库登记后再确认写回')
    return
  }
  if (candidates.length > 1) {
    // 同一选择器对应多个元素：让用户明确选一个，避免后端“唯一匹配”校验直接失败
    writebackRow.value = row
    writebackCandidates.value = candidates
    writebackElementId.value = candidates[0].id
    writebackVisible.value = true
    return
  }
  try {
    await ElMessageBox.confirm(
      `将把元素库里的「${row.oldLocator}」更新为「${row.newLocator}」，后续用例与脚本都会用新定位器。是否继续？`,
      '确认写回元素库',
      { type: 'warning' },
    )
  } catch {
    return
  }
  await doWriteback(row, candidates[0].id)
}

async function confirmSelectedWriteback(): Promise<void> {
  if (!writebackRow.value || !writebackElementId.value) return
  const ok = await doWriteback(writebackRow.value, writebackElementId.value)
  if (ok) {
    writebackVisible.value = false
    writebackRow.value = null
    writebackCandidates.value = []
    writebackElementId.value = null
  }
}

async function reject(row: UiHealEvent): Promise<void> {
  const projectId = appStore.currentProjectId
  if (!projectId) return
  let note = ''
  try {
    const answer = await ElMessageBox.prompt(
      '驳回后元素库保持不变。理由会记进处理意见，便于回溯。',
      '驳回自愈建议',
      {
        type: 'warning',
        inputPlaceholder: '驳回理由（可选，100 字以内）',
        inputValue: '',
        inputValidator: (value) => (value || '').length <= 100 || '不超过 100 字',
        confirmButtonText: '驳回',
        cancelButtonText: '取消',
      },
    )
    note = String(answer.value || '').trim()
  } catch {
    return
  }
  actionError.value = ''
  try {
    const result = await rejectUiHealEvent(row.id, { projectId, note })
    ElMessage.success('已驳回')
    detail.value = result.event
    await load()
  } catch (err) {
    actionError.value = err instanceof Error ? err.message : '驳回自愈建议失败'
  }
}

function onSelectionChange(picked: UiHealEvent[]): void {
  selected.value = picked
}

async function batchConfirm(): Promise<void> {
  const projectId = appStore.currentProjectId
  const ids = selected.value.map((row) => row.id)
  if (!projectId || !ids.length) return
  try {
    await ElMessageBox.confirm(
      `将把选中的 ${ids.length} 条新定位器写回元素库；没有唯一匹配元素的事件会被跳过。是否继续？`,
      '批量确认写回',
      { type: 'warning' },
    )
  } catch {
    return
  }
  acting.value = true
  actionError.value = ''
  try {
    const result = await batchConfirmUiHeal(ids, { projectId })
    if (result.skipped) {
      ElMessage.warning(`写回 ${result.done} 条，跳过 ${result.skipped} 条：${failedSummary(result.results)}`)
    } else {
      ElMessage.success(`已写回 ${result.done} 条元素库记录`)
    }
    await load()
  } catch (err) {
    actionError.value = err instanceof Error ? err.message : '批量写回失败'
  } finally {
    acting.value = false
  }
}

async function batchReject(): Promise<void> {
  const projectId = appStore.currentProjectId
  const ids = selected.value.map((row) => row.id)
  if (!projectId || !ids.length) return
  let note = ''
  try {
    const answer = await ElMessageBox.prompt(
      `将驳回选中的 ${ids.length} 条自愈建议，元素库保持不变。`,
      '批量驳回',
      {
        type: 'warning',
        inputPlaceholder: '驳回理由（可选，100 字以内）',
        inputValue: '',
        inputValidator: (value) => (value || '').length <= 100 || '不超过 100 字',
        confirmButtonText: '驳回',
        cancelButtonText: '取消',
      },
    )
    note = String(answer.value || '').trim()
  } catch {
    return
  }
  acting.value = true
  actionError.value = ''
  try {
    const result = await batchRejectUiHeal(ids, { projectId, note })
    if (result.skipped) {
      ElMessage.warning(`驳回 ${result.done} 条，跳过 ${result.skipped} 条：${failedSummary(result.results)}`)
    } else {
      ElMessage.success(`已驳回 ${result.done} 条`)
    }
    await load()
  } catch (err) {
    actionError.value = err instanceof Error ? err.message : '批量驳回失败'
  } finally {
    acting.value = false
  }
}

function failedSummary(results: { ok: boolean; message: string }[]): string {
  return results.filter((item) => !item.ok).map((item) => item.message).slice(0, 3).join('；')
}

onMounted(() => {
  void loadMode()
  void load()
})
onActivated(() => {
  void loadMode()
  void load()
})
// 项目是本页的口径来源：切换后必须重载，否则表格还是上一个项目的事件
watch(() => appStore.currentProjectId, () => {
  detailVisible.value = false
  void load()
})
</script>

<style scoped>
.heal-metrics {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 18px;
  padding-bottom: 12px;
  margin-bottom: 12px;
  border-bottom: 1px solid var(--aitp-border);
}

.heal-metrics__cards {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
}

.metric-card {
  min-width: 84px;
  padding: 8px 12px;
  border-radius: 8px;
  background: var(--aitp-subtle);
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.metric-card__label {
  font-size: 12px;
  color: var(--aitp-text-weak);
  white-space: nowrap;
}

.metric-card strong {
  font-size: 18px;
  line-height: 1.2;
}

.heal-metrics__trend {
  display: flex;
  align-items: flex-end;
  gap: 8px;
}

.trend-bars {
  display: flex;
  align-items: flex-end;
  gap: 3px;
  height: 42px;
}

.trend-bars i {
  width: 7px;
  border-radius: 2px 2px 0 0;
  background: var(--el-color-success);
  display: inline-block;
}

.trend-bars i.has-fail {
  background: var(--el-color-warning);
}

.heal-metrics__dist {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  font-size: 12px;
}

.dist-item {
  padding: 2px 8px;
  border-radius: 10px;
  background: var(--aitp-subtle);
  color: var(--aitp-text-weak);
  white-space: nowrap;
}

.heal-mode {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
  margin-bottom: 12px;
}

.heal-mode__label {
  font-weight: 600;
}

.filter-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
  margin-bottom: 12px;
}

.detail-note {
  margin-bottom: 12px;
}

.writeback-hint {
  margin: 0 0 12px;
  line-height: 1.6;
}

.section-title {
  margin: 16px 0 8px;
}

.drawer-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 16px;
}

.muted {
  color: var(--el-text-color-secondary);
}
</style>
