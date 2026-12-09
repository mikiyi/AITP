<template>
  <div class="page">
    <DetailNotFound
      v-if="loadFailed"
      title="执行矩阵不存在或不属于当前项目"
      @back="router.push({ name: 'execution-matrices' })"
      @retry="refreshAll"
    />
    <template v-else>
    <div class="page-header">
      <h2 class="page-title">
        <el-button link :icon="Back" title="返回列表" @click="router.push({ name: 'execution-matrices' })">返回列表</el-button>
        {{ detail?.matrix.name || '执行矩阵' }}
        <el-tag v-if="detail" size="small" effect="plain">{{ detail.matrix.matrixNo }}</el-tag>
      </h2>
      <div class="toolbar" style="margin: 0">
        <el-button :icon="Refresh" @click="refreshAll">刷新</el-button>
        <el-button :icon="Document" :disabled="!detail" :loading="reporting" @click="generateReport">
          生成报告
        </el-button>
        <el-button
          type="primary"
          :disabled="!detail || ['queued', 'running'].includes(detail.matrix.status)"
          @click="dispatch"
        >一次调度</el-button>
        <el-button
          v-if="detail && ['queued', 'running'].includes(detail.matrix.status) && detail.matrix.taskId"
          type="danger"
          plain
          :loading="cancelling"
          @click="cancelRun"
        >取消执行（任务 #{{ detail.matrix.taskId }}）</el-button>
        <el-tooltip :content="compareTip" :disabled="!compareTip" placement="top">
          <span class="tip-wrap">
            <el-button
              type="danger"
              plain
              :disabled="!compare || compare.stats.commonFailure === 0"
              :loading="creatingBugs"
              @click="createBugs"
            >普遍失败转缺陷（{{ compare?.stats.commonFailure ?? 0 }}）</el-button>
          </span>
        </el-tooltip>
      </div>
    </div>

    <div v-loading="loading" class="panel panel-pad">
      <el-descriptions v-if="detail" :column="4" border size="small">
        <el-descriptions-item label="类型">{{ detail.matrix.modeLabel }}</el-descriptions-item>
        <el-descriptions-item label="执行对象">
          {{ detail.matrix.mode === 'interface' ? detail.matrix.runName : `${detail.matrix.scriptIds.length} 个脚本` }}
        </el-descriptions-item>
        <el-descriptions-item label="状态">
          <el-tag size="small" :type="statusTagType(matrixQuality(detail.matrix))" effect="plain">
            {{ matrixQualityLabel(detail.matrix) }}
          </el-tag>
        </el-descriptions-item>
        <el-descriptions-item label="格子进度">
          {{ detail.matrix.cellDone }} / {{ detail.matrix.cellTotal }}
          <span v-if="detail.matrix.errorMessage" class="matrix-error">（{{ detail.matrix.errorMessage }}）</span>
        </el-descriptions-item>
        <el-descriptions-item v-if="detail.matrix.prodConfirmedAt" label="生产确认" :span="2">
          {{ detail.matrix.prodConfirmedBy || 'local' }} · {{ dateTimeText(detail.matrix.prodConfirmedAt) }}
        </el-descriptions-item>
        <el-descriptions-item label="更新时间" :span="2">{{ dateTimeText(detail.matrix.updatedAt) }}</el-descriptions-item>
      </el-descriptions>

      <h3 class="section-title">格子执行情况</h3>
      <el-table v-if="detail" :data="detail.cells" border stripe size="small">
        <el-table-column prop="envName" label="环境" min-width="120">
          <template #default="scope">
            {{ scope.row.envName }}
            <el-tag v-if="scope.row.envKind === 'prod'" type="danger" size="small" effect="plain">生产</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="targetLabel" :label="detail.matrix.mode === 'interface' ? '端（应用服务器）' : '浏览器'" min-width="180" show-overflow-tooltip />
        <el-table-column label="状态" width="90">
          <template #default="scope">
            <el-tag size="small" :type="cellTagType(scope.row)" effect="plain">
              {{ cellQualityLabel(scope.row) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="结论" width="140">
          <template #default="scope">
            <span v-if="scope.row.status === 'done'">
              共 {{ scope.row.total }} · 过 {{ scope.row.passed }} · 败 {{ scope.row.failed }}
            </span>
            <span v-else class="muted">-</span>
          </template>
        </el-table-column>
        <el-table-column prop="errorMessage" label="失败原因" min-width="160" show-overflow-tooltip>
          <template #default="scope"><span class="muted">{{ scope.row.errorMessage || '-' }}</span></template>
        </el-table-column>
      </el-table>
    </div>

    <div v-loading="compareLoading" class="panel panel-pad">
      <h3 class="section-title">跨格对比与差异归因</h3>
      <div v-if="compare" class="compare-stats">
        <el-tag type="success" effect="plain">普遍通过 {{ compare.stats.commonPass }}</el-tag>
        <el-tag type="danger">普遍失败 {{ compare.stats.commonFailure }}</el-tag>
        <el-tag type="warning" effect="plain">环境特有 {{ compare.stats.environmentSpecific }}</el-tag>
        <el-tag type="warning">端特有 {{ compare.stats.targetSpecific }}</el-tag>
        <el-tag type="info" effect="plain">混合差异 {{ compare.stats.mixed }}</el-tag>
      </div>
      <el-table v-if="compare" :data="compare.rows" border stripe>
        <el-table-column type="expand">
          <template #default="scope">
            <div class="drilldown">
              <div v-for="cell in compare.cells" :key="cell.id" class="drill-cell">
                <div class="drill-head">
                  <el-tag size="small" :type="verdictType(scope.row.cells[String(cell.id)]?.result)" effect="plain">
                    {{ cell.envName }} / {{ cell.targetLabel }}
                  </el-tag>
                  <span class="muted">{{ scope.row.cells[String(cell.id)]?.message || '-' }}</span>
                </div>
                <div v-if="scope.row.cells[String(cell.id)]?.assertions?.length" class="assertions">
                  <div v-for="(assertion, index) in scope.row.cells[String(cell.id)].assertions" :key="index"
                       class="assertion" :class="{ failed: !assertion.passed }">
                    <span>{{ assertion.passed ? '✓' : '✗' }} {{ assertion.name }}</span>
                    <span class="muted">期望 {{ assertion.expected || '-' }} / 实际 {{ assertion.actual || '-' }}</span>
                  </div>
                </div>
              </div>
              <div v-if="scope.row.assertionDiffs.length" class="diffs">
                <div class="diff-title">断言差异（各格实际值不一致）</div>
                <div v-for="diff in scope.row.assertionDiffs" :key="diff.name" class="diff-item">
                  <span class="diff-name">{{ diff.name }}</span>
                  <span v-for="cell in compare.cells" :key="cell.id" class="diff-cell">
                    {{ cell.envName }}/{{ cell.targetLabel }}：
                    <template v-if="diff.cells[String(cell.id)]">
                      {{ diff.cells[String(cell.id)].passed ? '通过' : '失败' }}（实际 {{ diff.cells[String(cell.id)].actual || '-' }}）
                    </template>
                    <template v-else>-</template>
                  </span>
                </div>
              </div>
            </div>
          </template>
        </el-table-column>
        <el-table-column prop="caseNo" label="用例编号" width="130" />
        <el-table-column prop="title" label="标题" min-width="160" show-overflow-tooltip />
        <el-table-column label="归因" width="110">
          <template #default="scope">
            <el-tag size="small" :type="classTagType(scope.row.classification)">{{ scope.row.classificationLabel }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="各格结论" min-width="220">
          <template #default="scope">
            <span v-for="cell in compare.cells" :key="cell.id" class="verdict-chip">
              <el-tag size="small" :type="verdictType(scope.row.cells[String(cell.id)]?.result)" effect="plain">
                {{ cell.envName }}/{{ cell.targetLabel }}
                {{ verdictText(scope.row.cells[String(cell.id)]?.result) }}
              </el-tag>
            </span>
          </template>
        </el-table-column>
        <el-table-column label="缺陷" width="90">
          <template #default="scope">
            <el-link v-if="scope.row.bugId" type="primary" @click="router.push({ name: 'bugs', query: { keyword: scope.row.caseNo } })">
              #{{ scope.row.bugId }}
            </el-link>
            <span v-else class="muted">-</span>
          </template>
        </el-table-column>
        <template #empty>
          <span class="muted">还没有执行结论，先点「一次调度」逐格真实执行</span>
        </template>
      </el-table>
    </div>

    <ProdConfirmDialog ref="prodDialog" />
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, onActivated, onBeforeUnmount, onDeactivated, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Back, Document, Refresh } from '@element-plus/icons-vue'
import { executionMatrixApi, reportApi, taskApi } from '@/api'
import { ApiError, ErrorCode } from '@/api/request'
import DetailNotFound from '@/components/DetailNotFound.vue'
import ProdConfirmDialog from '@/components/ProdConfirmDialog.vue'
import { dateTimeText } from '@/utils/format'
import type { ExecutionMatrix, MatrixCell, MatrixCompare, MatrixDetail } from '@/api/types'

const route = useRoute()
const router = useRouter()
const matrixId = computed(() => Number(route.params.id))

const loading = ref(false)
const compareLoading = ref(false)
const detail = ref<MatrixDetail | null>(null)
const compare = ref<MatrixCompare | null>(null)
const loadFailed = ref(false)
const creatingBugs = ref(false)
const reporting = ref(false)
const cancelling = ref(false)
let poller: ReturnType<typeof setInterval> | null = null

/** 对比按钮的禁用原因：disabled 按钮不触发 hover，用外层 span + tooltip 说明。 */
const compareTip = computed(() => {
  if (compareLoading.value) return '对比数据加载中，请稍候'
  if (!compare.value) return '暂无对比数据'
  if (compare.value.stats.commonFailure === 0) return '没有在所有格子都失败的用例，无需转缺陷'
  return ''
})

type MatrixWithQuality = ExecutionMatrix & { quality?: string; qualityLabel?: string }
type CellWithQuality = MatrixCell & { quality?: string; qualityLabel?: string }

function matrixQuality(matrix: ExecutionMatrix): string {
  const quality = (matrix as MatrixWithQuality).quality
  if (quality) return quality
  if (matrix.status === 'done') return matrix.errorMessage ? 'failed' : 'passed'
  return matrix.status
}

function matrixQualityLabel(matrix: ExecutionMatrix): string {
  const quality = matrix as MatrixWithQuality
  if (quality.quality === 'failed') return '执行结束·有失败'
  if (quality.quality === 'passed') return '执行结束·通过'
  if (quality.quality === 'unknown') return '执行结束·无结论'
  return quality.qualityLabel || quality.statusLabel
}

function cellQuality(cell: MatrixCell): string {
  const quality = cell as CellWithQuality
  if (quality.quality) return quality.quality
  if (cell.status === 'failed' || cell.failed > 0) return 'failed'
  if (cell.status === 'done') return cell.total > 0 && cell.passed === cell.total ? 'passed' : 'unknown'
  return cell.status
}

function cellQualityLabel(cell: MatrixCell): string {
  const quality = cell as CellWithQuality
  if (quality.quality === 'failed') return '执行结束·有失败'
  if (quality.quality === 'passed') return '执行结束·通过'
  if (quality.quality === 'unknown') return '执行结束·无结论'
  return quality.qualityLabel || quality.statusLabel
}

function statusTagType(quality: string): 'info' | 'warning' | 'success' | 'danger' | 'primary' {
  if (quality === 'passed') return 'success'
  if (quality === 'failed') return 'danger'
  if (quality === 'running' || quality === 'queued') return 'warning'
  if (quality === 'cancelled') return 'info'
  return 'primary'
}

function cellTagType(cell: MatrixCell): 'info' | 'warning' | 'success' | 'danger' {
  const quality = cellQuality(cell)
  if (quality === 'passed') return 'success'
  if (quality === 'failed') return 'danger'
  if (quality === 'running') return 'warning'
  return 'info'
}

function classTagType(classification: string): 'success' | 'danger' | 'warning' | 'info' {
  if (classification === 'common_pass') return 'success'
  if (classification === 'common_failure') return 'danger'
  if (classification === 'environment_specific' || classification === 'target_specific') return 'warning'
  return 'info'
}

function verdictType(result: string | undefined): 'success' | 'danger' | 'info' {
  if (result === 'passed') return 'success'
  if (result === 'failed' || result === 'blocked') return 'danger'
  return 'info'
}

function verdictText(result: string | undefined): string {
  if (result === 'passed') return '通过'
  if (result === 'failed') return '失败'
  if (result === 'blocked') return '阻塞'
  if (result === 'skipped') return '跳过'
  return '未执行'
}

async function loadDetail(): Promise<boolean> {
  loading.value = true
  try {
    detail.value = await executionMatrixApi.get(matrixId.value)
    loadFailed.value = false
    return true
  } catch (err) {
    if (err instanceof ApiError && err.code === ErrorCode.RESOURCE_NOT_FOUND) {
      // 404/跨项目：整页空态比 toast 更有引导性，同时停掉轮询避免反复请求
      detail.value = null
      compare.value = null
      loadFailed.value = true
      stopPoller()
    } else {
      ElMessage.error(err instanceof Error ? err.message : '加载矩阵失败')
    }
    return false
  } finally {
    loading.value = false
  }
}

async function loadCompare(): Promise<void> {
  compareLoading.value = true
  try {
    compare.value = await executionMatrixApi.compare(matrixId.value)
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '加载对比失败')
  } finally {
    compareLoading.value = false
  }
}

async function refreshAll(): Promise<void> {
  const ok = await loadDetail()
  // 详情已经 404 就不要再打对比接口，否则会再弹一次错误
  if (!ok || loadFailed.value) {
    return
  }
  await loadCompare()
  const status = detail.value?.matrix.status
  if (status === 'queued' || status === 'running') {
    ensurePoller()
  } else {
    stopPoller()
  }
}

function ensurePoller(): void {
  if (poller) return
  poller = setInterval(() => {
    void loadDetail().then(() => {
      const status = detail.value?.matrix.status
      if (status !== 'queued' && status !== 'running') {
        stopPoller()
        void loadCompare()
      }
    })
  }, 2000)
}

function stopPoller(): void {
  if (poller) {
    clearInterval(poller)
    poller = null
  }
}

const prodDialog = ref<InstanceType<typeof ProdConfirmDialog> | null>(null)

async function dispatch(): Promise<void> {
  try {
    const payload = await executionMatrixApi.run(matrixId.value, { confirmProd: false })
    ElMessage.success(`已投递任务队列（任务 #${payload.task.id}）`)
    ensurePoller()
    void loadDetail()
  } catch (err) {
    const message = err instanceof Error ? err.message : '调度失败'
    if (message.includes('生产环境')) {
      const ok = (await prodDialog.value?.open(message)) ?? false
      if (ok) {
        await dispatchConfirmed()
      }
      return
    }
    ElMessage.error(message)
  }
}

async function dispatchConfirmed(): Promise<void> {
  try {
    const payload = await executionMatrixApi.run(matrixId.value, { confirmProd: true })
    ElMessage.success(`已确认生产环境执行并投递任务队列（任务 #${payload.task.id}）`)
    ensurePoller()
    void loadDetail()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '调度失败')
  }
}

/** 取消矩阵任务：与脚本/场景/流水线统一走任务队列的取消入口。 */
async function cancelRun(): Promise<void> {
  const taskId = detail.value?.matrix.taskId
  if (!taskId) return
  cancelling.value = true
  try {
    await taskApi.cancel(Number(taskId))
    ElMessage.success('已请求取消，等待任务收尾')
    ensurePoller()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '取消失败')
  } finally {
    cancelling.value = false
  }
}

async function createBugs(): Promise<void> {
  try {
    await ElMessageBox.confirm(
      '把所有「普遍失败」的用例各转一条缺陷，描述带各格结论与执行证据，是否继续？',
      '转缺陷确认',
      { type: 'warning' },
    )
  } catch {
    return
  }
  creatingBugs.value = true
  try {
    const result = await executionMatrixApi.createBugs(matrixId.value)
    if (result.total > 0) {
      ElMessage.success(`已创建 ${result.total} 条缺陷，各格证据已挂到缺陷上`)
    } else {
      ElMessage.info('没有新的普遍失败用例可转（可能已转过）')
    }
    void loadCompare()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '转缺陷失败')
  } finally {
    creatingBugs.value = false
  }
}

async function generateReport(): Promise<void> {
  if (!detail.value) return
  reporting.value = true
  try {
    const report = await reportApi.generate({
      projectId: detail.value.matrix.projectId,
      reportType: 'iteration',
      sourceType: 'matrix',
      sourceId: detail.value.matrix.id,
    })
    ElMessage.success(`已生成矩阵报告 ${report.reportNo}`)
    void router.push(`/reports/${report.id}`)
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '生成报告失败')
  } finally {
    reporting.value = false
  }
}

// keep-alive：切走停轮询，回来按当前 id 重新拉；params 变化（同组件换 id）也要重载
onActivated(() => {
  void refreshAll()
})
onDeactivated(stopPoller)
onBeforeUnmount(stopPoller)
watch(matrixId, () => {
  stopPoller()
  void refreshAll()
})
</script>

<style scoped>
.section-title {
  margin: 18px 0 10px;
  font-size: 14px;
}

.tip-wrap {
  display: inline-block;
}

.matrix-error {
  color: var(--el-color-danger);
  font-size: 12px;
}

.compare-stats {
  display: flex;
  gap: 10px;
  margin-bottom: 12px;
}

.verdict-chip {
  margin-right: 6px;
  display: inline-block;
  margin-bottom: 4px;
}

.drilldown {
  padding: 8px 12px;
}

.drill-cell {
  margin-bottom: 10px;
}

.drill-head {
  display: flex;
  gap: 8px;
  align-items: center;
}

.assertions {
  margin: 6px 0 0 24px;
  font-size: 12px;
}

.assertion {
  display: flex;
  justify-content: space-between;
  max-width: 720px;
  color: var(--el-color-success);
}

.assertion.failed {
  color: var(--el-color-danger);
}

.diffs {
  margin-top: 8px;
  border-top: 1px dashed var(--el-border-color);
  padding-top: 8px;
}

.diff-title {
  font-weight: 600;
  margin-bottom: 6px;
}

.diff-item {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  font-size: 12px;
  margin-bottom: 4px;
}

.diff-name {
  font-weight: 600;
}
</style>
