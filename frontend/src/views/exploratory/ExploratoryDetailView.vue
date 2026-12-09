<template>
  <div class="page">
    <DetailNotFound
      v-if="notFound"
      title="探索会话不存在或不属于当前项目"
      message="会话可能已删除，或属于另一个项目。确认当前项目，或切换项目后重试。"
      @back="router.push('/exploratory')"
      @retry="load"
    />

    <div v-if="!notFound" class="page-header">
      <h2 class="page-title">探索会话 {{ detail?.session?.sessionNo }}</h2>
      <el-button :icon="Back" @click="router.push('/exploratory')">返回列表</el-button>
    </div>

    <div v-if="detail" class="panel panel-pad">
      <el-descriptions :column="3" border size="small">
        <el-descriptions-item label="名称">{{ detail.session.name || '-' }}</el-descriptions-item>
        <el-descriptions-item label="目标地址" :span="2">
          <el-link :href="detail.session.targetUrl" target="_blank" type="primary">
            {{ detail.session.targetUrl }}
          </el-link>
        </el-descriptions-item>
        <el-descriptions-item label="驱动">
          {{ driverLabel(detail.session.driver) }}
          <el-tag v-if="detail.session.degraded" size="small" type="warning" effect="plain">已降级</el-tag>
        </el-descriptions-item>
        <el-descriptions-item label="状态">
          <el-tag size="small" :type="statusTagType(detail.session.status)" effect="plain">
            {{ statusLabel(detail.session.status) }}
          </el-tag>
        </el-descriptions-item>
        <el-descriptions-item label="步数进度">
          {{ detail.session.stepDone }} / {{ detail.session.stepTotal }}
        </el-descriptions-item>
        <el-descriptions-item label="异常数">
          <el-tag v-if="detail.session.anomalyCount" size="small" type="danger" effect="plain">
            {{ detail.session.anomalyCount }}
          </el-tag>
          <span v-else>0</span>
        </el-descriptions-item>
        <el-descriptions-item label="产物数">{{ detail.session.draftCount }}</el-descriptions-item>
        <el-descriptions-item label="目标时长">{{ detail.session.maxSeconds }}s</el-descriptions-item>
        <el-descriptions-item label="开始 / 结束">
          {{ dateTimeText(detail.session.startedAt) || '-' }} ~ {{ dateTimeText(detail.session.finishedAt) || '-' }}
        </el-descriptions-item>
      </el-descriptions>

      <el-alert v-if="detail.session.errorMessage" type="error" :closable="false" show-icon
                :title="detail.session.errorMessage" style="margin-top: 12px" />
      <el-alert v-if="summaryNotes.length" type="warning" :closable="false" show-icon
                :title="summaryNotes.join('；')" style="margin-top: 12px" />

      <div class="toolbar" style="margin-top: 16px">
        <h3 style="margin: 0">探索步骤</h3>
        <el-button size="small" :loading="polling" @click="load">刷新</el-button>
        <el-button v-if="detail.session.taskId" size="small" @click="openTask">
          任务 #{{ detail.session.taskId }}
        </el-button>
      </div>

      <el-table :data="detail.steps" border stripe size="small" style="margin-top: 8px">
        <el-table-column label="步" width="60">
          <template #default="scope">{{ scope.row.stepNo }}</template>
        </el-table-column>
        <el-table-column prop="action" label="动作" width="100" />
        <el-table-column prop="selector" label="选择器" min-width="140" show-overflow-tooltip>
          <template #default="scope">
            <span v-if="scope.row.selector">{{ scope.row.selector }}</span>
            <span v-else class="muted">-</span>
          </template>
        </el-table-column>
        <el-table-column prop="inputMasked" label="输入" min-width="120" show-overflow-tooltip>
          <template #default="scope">
            <el-tag v-if="scope.row.inputMasked === '[输入已脱敏]'" size="small" type="success" effect="plain">
              输入已脱敏
            </el-tag>
            <span v-else-if="scope.row.inputMasked">{{ scope.row.inputMasked }}</span>
            <span v-else class="muted">-</span>
          </template>
        </el-table-column>
        <el-table-column prop="observation" label="观测" min-width="200" show-overflow-tooltip />
        <el-table-column label="异常" width="110">
          <template #default="scope">
            <el-tag v-if="scope.row.isAnomaly" size="small" type="danger" effect="plain">
              {{ anomalyLabel(scope.row.anomalyType) }}
            </el-tag>
            <span v-else class="muted">-</span>
          </template>
        </el-table-column>
        <el-table-column label="traceId" width="130" show-overflow-tooltip>
          <template #default="scope">
            <span v-if="scope.row.traceId" class="mono">{{ scope.row.traceId }}</span>
            <span v-else class="muted">-</span>
          </template>
        </el-table-column>
        <el-table-column label="证据 / 缺陷" width="240" fixed="right">
          <template #default="scope">
            <el-button v-if="scope.row.evidenceId" link type="primary"
                       @click="showEvidence(scope.row)">查看证据</el-button>
            <el-button v-if="scope.row.bugId" link type="danger" @click="openBug(scope.row)">
              {{ scope.row.bugNo || `缺陷 #${scope.row.bugId}` }}
            </el-button>
            <el-button v-else-if="scope.row.isAnomaly" link type="danger"
                       :loading="registeringBugId === scope.row.id"
                       @click="registerBug(scope.row)">登记缺陷</el-button>
            <el-tag v-if="scope.row.draftId && !scope.row.bugId" size="small" type="success" effect="plain">
              待审
            </el-tag>
          </template>
        </el-table-column>
        <template #empty>
          <span class="muted">尚未执行：回列表点「运行」开始探索</span>
        </template>
      </el-table>
    </div>

    <div v-if="detail" class="panel panel-pad">
      <AttachmentManager
        owner-type="exploratory_session"
        :owner-id="detail.session.id"
        title="会话附件"
        hint="探索过程产生的日志、录屏、问题截图等可挂在这里，与每一步的执行证据互补。"
      />
    </div>

    <el-drawer v-model="evidenceVisible" title="异常证据包" size="52%">
      <div v-if="evidence">
        <el-descriptions :column="2" border size="small">
          <el-descriptions-item label="来源">{{ evidence.sourceTypeLabel }}</el-descriptions-item>
          <el-descriptions-item label="结论">
            <el-tag size="small" type="danger" effect="plain">{{ evidence.resultLabel || evidence.result }}</el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="traceId" :span="2">
            <span class="mono">{{ evidence.traceId || '-' }}</span>
          </el-descriptions-item>
        </el-descriptions>

        <h4 style="margin-top: 16px">证据附件（{{ evidence.attachments?.length || 0 }} 项）</h4>
        <div v-if="evidence.attachments?.length" class="shot-list">
          <div v-for="(att, index) in evidence.attachments" :key="index" class="shot-item">
            <template v-if="isImageAttachment(att)">
              <el-image
                class="shot-image"
                :src="imageUrl(att)"
                :preview-src-list="imagePreviewUrls"
                :initial-index="imageAttachments.findIndex((item) => item === att)"
                fit="contain"
                preview-teleported
                hide-index
              >
                <template #error>
                  <div class="shot-error">图片加载失败</div>
                </template>
              </el-image>
              <div class="shot-caption">
                <span>{{ att.fileName || `截图 ${index + 1}` }}</span>
                <a :href="imageUrl(att)" :download="att.fileName || 'evidence.png'">下载</a>
              </div>
            </template>
            <el-tag v-else size="small" effect="plain">{{ att.fileName || `附件 ${index + 1}` }}</el-tag>
          </div>
        </div>

        <template v-if="mediaAttachments.length">
          <h4 style="margin-top: 16px">执行媒体</h4>
          <div v-for="att in mediaAttachments" :key="att.relativePath" class="media-item">
            <template v-if="att.kind === 'video'">
              <video class="media-video" controls preload="metadata" :src="mediaUrl(att)" />
              <span class="muted">{{ att.fileName }}</span>
            </template>
            <template v-else>
              <a :href="mediaUrl(att)" class="media-link">下载 Trace：{{ att.fileName }}</a>
              <span class="muted">用 Playwright 官方查看器本地打开</span>
            </template>
          </div>
        </template>

        <h4 style="margin-top: 16px">网络快照</h4>
        <pre class="evidence-block">{{ evidence.requestSummary || '（无网络请求）' }}</pre>

        <h4 style="margin-top: 16px">控制台</h4>
        <pre class="evidence-block">{{ evidence.responseSummary || '（无控制台输出）' }}</pre>

        <h4 style="margin-top: 16px">双锚点日志切片</h4>
        <pre class="evidence-block">{{ evidence.logSummary || '（无日志切片）' }}</pre>
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, onActivated, onBeforeUnmount, onDeactivated, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Back } from '@element-plus/icons-vue'
import { exploratoryApi } from '@/api'
import AttachmentManager from '@/components/AttachmentManager.vue'
import DetailNotFound from '@/components/DetailNotFound.vue'
import { ApiError, ErrorCode } from '@/api/request'
import { dateTimeText } from '@/utils/format'
import { useAppStore } from '@/stores/app'
import type { ExplorationSessionDetail, ExplorationStep, ExploratoryOption, ExecutionEvidence } from '@/api/types'

const router = useRouter()
const detail = ref<ExplorationSessionDetail | null>(null)
const meta = ref<{ drivers: ExploratoryOption[]; statuses: ExploratoryOption[]; anomalyTypes: ExploratoryOption[] } | null>(null)
const polling = ref(false)
let timer: ReturnType<typeof setTimeout> | null = null
/** 请求序号：只接受最新一次拉取的结果，避免旧响应覆盖新状态。 */
let loadSeq = 0

const evidenceVisible = ref(false)
const evidence = ref<ExecutionEvidence | null>(null)
const appStore = useAppStore()

interface MediaAttachment {
  attachmentId?: number
  fileName: string
  kind: string
  mediaType?: string
  suffix?: string
  previewUrl?: string
  relativePath?: string
}

/** 证据里的视频 / Trace 继续走受项目归属校验的媒体接口。 */
const mediaAttachments = computed<MediaAttachment[]>(() =>
  ((evidence.value?.attachments ?? []) as unknown as MediaAttachment[])
    .filter((item) => item.kind === 'video' || item.kind === 'trace'),
)
const imageAttachments = computed<MediaAttachment[]>(() =>
  ((evidence.value?.attachments ?? []) as unknown as MediaAttachment[]).filter(isImageAttachment),
)
const imagePreviewUrls = computed(() => imageAttachments.value.map(imageUrl))

function isImageAttachment(att: { kind?: string; mediaType?: string; suffix?: string; fileName?: string }): boolean {
  const suffix = String(att.suffix || att.fileName?.split('.').pop() || '').toLowerCase()
  return att.kind === 'image' || att.kind === 'screenshot'
    || String(att.mediaType || '').startsWith('image/')
    || ['png', 'jpg', 'jpeg', 'webp', 'gif', 'bmp'].includes(suffix)
}

function imageUrl(att: MediaAttachment): string {
  return att.relativePath ? mediaUrl({ relativePath: att.relativePath }) : String(att.previewUrl || '')
}

function mediaUrl(att: { relativePath?: string }): string {
  const projectId = String(appStore.currentProjectId ?? evidence.value?.projectId ?? '')
  return `/api/v1/exploratory/media?path=${encodeURIComponent(att.relativePath || '')}&projectId=${projectId}`
}
const registeringBugId = ref<number | null>(null)
const notFound = ref(false)

const summaryNotes = computed<string[]>(() => {
  const summary = detail.value?.session?.summary
  const notes = summary?.notes
  return Array.isArray(notes) ? notes.map(String) : []
})

function driverLabel(driver: string): string {
  return meta.value?.drivers.find((item) => item.value === driver)?.label || driver
}
function statusLabel(status: string): string {
  return meta.value?.statuses.find((item) => item.value === status)?.label || status
}
function anomalyLabel(code: string): string {
  return meta.value?.anomalyTypes.find((item) => item.value === code)?.label || code
}
function statusTagType(status: string): 'info' | 'warning' | 'success' | 'danger' | 'primary' {
  if (status === 'done') return 'success'
  if (status === 'failed') return 'danger'
  if (status === 'running' || status === 'queued') return 'warning'
  if (status === 'cancelled') return 'info'
  return 'primary'
}

async function load(): Promise<void> {
  const id = Number(router.currentRoute.value.params.id)
  if (!id) return
  // 每次加载先清掉上一轮轮询，避免刷新/切回时叠加多个定时器
  stopPoll()
  const seq = ++loadSeq
  notFound.value = false
  try {
    const detailData = await exploratoryApi.session(id)
    if (seq !== loadSeq) return
    detail.value = detailData
    schedulePoll()
  } catch (err) {
    if (seq !== loadSeq) return
    if (err instanceof ApiError && err.code === ErrorCode.RESOURCE_NOT_FOUND) {
      detail.value = null
      notFound.value = true
      return
    }
    ElMessage.error(err instanceof Error ? err.message : '加载探索会话失败')
  }
}

function schedulePoll(): void {
  stopPoll()
  const status = detail.value?.session?.status
  if (status === 'queued' || status === 'running') {
    polling.value = true
    timer = setTimeout(() => void load(), 2000)
  } else {
    polling.value = false
  }
}

async function loadMeta(): Promise<void> {
  try {
    meta.value = await exploratoryApi.meta()
  } catch { /* 枚举失败不阻塞 */ }
}

async function showEvidence(row: { id: number }): Promise<void> {
  try {
    evidence.value = await exploratoryApi.stepEvidence(row.id as number)
    evidenceVisible.value = true
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '加载证据失败')
  }
}

async function registerBug(row: ExplorationStep): Promise<void> {
  const sessionId = detail.value?.session.id
  if (!sessionId) return
  // 登记缺陷会同时通过该步骤待审的缺陷草稿，属于会改数据的动作，先二次确认
  try {
    await ElMessageBox.confirm(
      '登记后会同时通过该步骤待审的缺陷草稿并生成正式缺陷，是否继续？',
      '登记缺陷',
      { type: 'warning', confirmButtonText: '登记缺陷', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  registeringBugId.value = row.id
  try {
    const result = await exploratoryApi.stepToBug(sessionId, row.id)
    row.bugId = result.bugId
    row.bugNo = result.bugNo
    ElMessage.success(result.alreadyLinked
      ? `该异常已登记缺陷 ${result.bugNo}`
      : `已登记缺陷 ${result.bugNo}，证据已随缺陷挂载`)
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '登记缺陷失败')
  } finally {
    registeringBugId.value = null
  }
}

function openBug(row: ExplorationStep): void {
  if (row.bugId) router.push({ name: 'bug-detail', params: { id: row.bugId } })
}

function openTask(): void {
  const taskId = detail.value?.session?.taskId
  if (taskId) router.push(`/tasks`)
}

function stopPoll(): void {
  if (timer) {
    clearTimeout(timer)
    timer = null
  }
}

onMounted(() => {
  void loadMeta()
})
// keep-alive：进入/切回都按当前 id 重新拉；切走停轮询；同组件换 id 也要重载
onActivated(() => {
  stopPoll()
  void load()
})
onDeactivated(stopPoll)
onBeforeUnmount(stopPoll)
watch(() => router.currentRoute.value.params.id, () => {
  stopPoll()
  void load()
})
</script>

<style scoped>
.muted {
  color: var(--el-text-color-secondary);
  font-size: 13px;
}
.mono {
  font-family: ui-monospace, monospace;
  font-size: 12px;
}
.shot-list {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
}
.shot-item {
  width: 220px;
}
.shot-image {
  display: block;
  width: 220px;
  height: 140px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 6px;
  background: var(--el-fill-color-light);
}
.shot-error {
  display: grid;
  place-items: center;
  width: 100%;
  height: 100%;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
.shot-caption {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  margin-top: 4px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
.shot-caption a {
  color: var(--el-color-primary);
  flex-shrink: 0;
}
.media-item {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-bottom: 12px;
}
.media-video {
  width: 100%;
  max-width: 520px;
  border-radius: 6px;
  background: #000;
}
.media-link {
  color: var(--el-color-primary);
  font-size: 13px;
}
.evidence-block {
  white-space: pre-wrap;
  word-break: break-all;
  background: var(--el-fill-color-light);
  padding: 8px 12px;
  border-radius: 4px;
  font-size: 12px;
  max-height: 220px;
  overflow: auto;
}
</style>