<template>
  <div class="smart-entry panel panel-pad">
    <div class="smart-entry__row">
      <div class="smart-entry__field">
        <el-input
          v-model="text"
          type="textarea"
          :rows="2"
          resize="vertical"
          :placeholder="textareaHint('描述你要做的事（例：支付回调重复推送导致金额翻倍），或上传需求文档/截图，自动匹配 AI 能力与功能点')"
          @keyup.ctrl.enter="route"
        />
        <AiAttachmentInput v-model:attachment-ids="attachmentIds" compact />
      </div>
      <div class="smart-entry__actions">
        <el-button
          :type="result ? 'default' : 'primary'"
          :icon="Search"
          :loading="loading"
          @click="route"
        >
          {{ result ? '重新分析' : '开始分析' }}
        </el-button>
        <span class="muted smart-entry__hint">Ctrl + Enter 快捷匹配</span>
      </div>
    </div>

    <div v-if="result" class="smart-entry__result">
      <div v-if="hasAttachmentInput" class="smart-entry__transcript">
        <el-tag size="small" type="success" effect="plain">附件已转文本参与匹配</el-tag>
        <span v-if="result.transcription" class="muted">
          图片转写 {{ result.transcription.length }} 字
        </span>
        <el-button v-if="result.transcription" link type="primary" :icon="View" @click="openTranscript">
          查看识别结果
        </el-button>
        <span v-if="result.truncated" class="muted">长文本已截取前 4000 字参与匹配</span>
        <ul v-if="result.input?.notes?.length" class="smart-entry__notes">
          <li v-for="(note, index) in result.input.notes" :key="index">{{ note }}</li>
        </ul>
      </div>
      <el-collapse class="smart-entry__advanced">
        <el-collapse-item name="manual">
          <template #title>高级：手动选择单个能力</template>
          <div class="smart-entry__cards">
            <button
              v-for="item in result.capabilityRoutes"
              :key="item.capability"
              class="smart-entry__card"
              type="button"
              @click="openCapability(item)"
            >
              <span class="smart-entry__card-title">{{ item.label }}</span>
              <span class="smart-entry__card-reason">{{ item.reason }}</span>
              <span class="smart-entry__card-score">{{ Math.round(item.score * 100) }} 分</span>
            </button>
            <span v-if="!result.capabilityRoutes.length" class="muted">未匹配到能力候选</span>
          </div>
        </el-collapse-item>
      </el-collapse>

      <div v-if="preflight" class="smart-entry__plan">
        <div>
          <div class="smart-entry__group-title">已识别任务计划</div>
          <strong>{{ primaryLabel }}</strong>
          <span class="muted"> · {{ planSummary }}</span>
        </div>
        <el-button
          type="primary"
          :icon="Promotion"
          :disabled="!selectedTasks.length || !selectedReady"
          @click="runPlan"
        >
          按计划执行
        </el-button>
      </div>

      <div class="smart-entry__group">
        <div class="smart-entry__group-title">AITP 猜测的归属功能点</div>
        <div class="smart-entry__cards">
          <button
            v-for="item in result.moduleRoutes"
            :key="item.moduleId"
            class="smart-entry__card"
            type="button"
            @click="openModule(item)"
          >
            <span class="smart-entry__card-title">{{ item.path }}</span>
            <span class="smart-entry__card-reason">{{ item.reason }}</span>
            <span class="smart-entry__card-score">{{ Math.round(item.score * 100) }} 分</span>
          </button>
          <span v-if="!result.moduleRoutes.length" class="muted">未匹配到功能点候选</span>
        </div>
      </div>

      <div class="smart-entry__group">
        <div class="smart-entry__group-title">
          执行前预检
          <el-tag size="small" :type="preflightTag.type" effect="plain">{{ preflightTag.text }}</el-tag>
        </div>
        <div v-if="preflight" class="preflight">
          <div class="preflight__bar">
            <span class="muted">整体完整度</span>
            <el-progress
              v-if="selectedTasks.length"
              :percentage="selectedOverall * 100"
              :format="percentText"
              :stroke-width="10"
              :status="selectedReady ? 'success' : 'exception'"
              style="flex: 1"
            />
            <div v-else class="preflight__empty">
              <el-icon><WarningFilled /></el-icon>
              <span>请勾选计划完成的任务项</span>
            </div>
            <el-tag size="small" :type="preflight.modelReady ? 'success' : 'danger'" effect="plain">
              {{ preflight.modelReady ? '模型可用' : '无可用模型' }}
            </el-tag>
          </div>

          <div class="preflight__order">
            <span class="muted">执行顺序</span>
            <template v-for="(code, index) in preflight.order" :key="code">
              <el-checkbox
                :model-value="isSelected(code)"
                :class="{ 'order-off': !isSelected(code) }"
                @change="(value: string | number | boolean) => toggleTask(code, Boolean(value))"
              >
                {{ index + 1 }}. {{ labelOf(code) }}
              </el-checkbox>
              <span v-if="index < preflight.order.length - 1" class="arrow">→</span>
            </template>
            <span v-if="!preflight.order.length" class="muted">无</span>
          </div>

          <el-table :data="preflight.tasks" size="small" border :row-class-name="rowClass">
            <el-table-column width="44" align="center">
              <template #heading>
                <span class="muted">选</span>
              </template>
              <template #default="scope">
                <el-checkbox
                  :model-value="isSelected(scope.row.capability)"
                  @change="(value: string | number | boolean) => toggleTask(scope.row.capability, Boolean(value))"
                />
              </template>
            </el-table-column>
            <el-table-column prop="label" label="任务" width="130" />
            <el-table-column label="角色" width="76" align="center">
              <template #default="scope">
                <el-tag size="small" :type="scope.row.role === 'primary' ? 'primary' : 'info'" effect="plain">
                  {{ scope.row.role === 'primary' ? '主任务' : '辅助' }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="完整度" width="130">
              <template #default="scope">
                <el-progress
                  :percentage="scope.row.completeness * 100"
                  :format="percentText"
                  :stroke-width="8"
                  :status="scope.row.ready ? 'success' : 'exception'"
                />
              </template>
            </el-table-column>
            <el-table-column label="缺项" min-width="180">
              <template #default="scope">
                <span v-if="scope.row.missing.length" class="missing">
                  {{ missingLabels(scope.row.capability, scope.row.missing) }}
                </span>
                <span v-else class="muted">必填齐全</span>
                <div v-if="scope.row.missingOptional.length" class="muted optional-line">
                  可选未填：{{ missingLabels(scope.row.capability, scope.row.missingOptional) }}
                </div>
              </template>
            </el-table-column>
          </el-table>

          <ul v-if="visibleBlockers.length" class="preflight__notes">
            <li v-for="(item, index) in visibleBlockers" :key="`b-${index}`" class="blocker">
              {{ localizedNote(item) }}
            </li>
          </ul>
          <ul v-if="visibleWarnings.length" class="preflight__notes">
            <li v-for="(item, index) in visibleWarnings" :key="`w-${index}`" class="warning">
              {{ localizedNote(item) }}
            </li>
          </ul>
        </div>
        <span v-else class="muted">暂未获取到缺项与执行顺序，可重新分析</span>
      </div>
    </div>

    <el-dialog
      v-model="transcriptDialogVisible"
      title="图片识别结果"
      width="760px"
      class="smart-entry__transcript-dialog"
    >
      <el-alert
        type="info"
        :closable="false"
        show-icon
        title="可查看并修正识别文本；保存后会同步到任务原文并重新预检。"
      />
      <div v-if="!transcriptEditing" class="smart-entry__transcript-preview">
        <MarkdownView :source="transcriptDraft" />
      </div>
      <el-input
        v-else
        v-model="transcriptDraft"
        type="textarea"
        :rows="16"
        resize="vertical"
        placeholder="修正图片识别出的 Markdown 文本"
      />
      <template #footer>
        <el-button v-if="!transcriptEditing" type="primary" @click="transcriptEditing = true">
          编辑识别文本
        </el-button>
        <el-button v-else @click="transcriptEditing = false">取消编辑</el-button>
        <el-button v-if="!transcriptEditing" @click="transcriptDialogVisible = false">关闭</el-button>
        <el-button v-else type="primary" :loading="transcriptSaving" @click="saveTranscript">
          保存并重新预检
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { Promotion, Search, View, WarningFilled } from '@element-plus/icons-vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { labApi } from '@/api'
import type { ModuleRouteResult, PreflightResult, RouteResponse, RouteResult } from '@/api/types'
import { useAppStore } from '@/stores/app'
import { percentText } from '@/utils/format'
import { textareaHint } from '@/utils/inputHints'
import { buildPreflightVariables, variableLabel } from '@/views/lab/capabilityForms'
import { useAiGuardStore } from '@/stores/aiGuard'
import AiAttachmentInput from '@/components/AiAttachmentInput.vue'
import MarkdownView from '@/components/MarkdownView.vue'
import { readLabSnapshot, writeLabSnapshot } from '@/utils/labSnapshot'

const router = useRouter()
const aiGuard = useAiGuardStore()
const appStore = useAppStore()

const props = withDefaults(
  defineProps<{ initialText?: string; autoRun?: boolean; persist?: boolean }>(),
  { initialText: '', autoRun: false, persist: false },
)

const text = ref(props.initialText)
const loading = ref(false)
const result = ref<RouteResponse | null>(null)
const preflight = ref<PreflightResult | null>(null)
const attachmentIds = ref<string[]>([])
const transcriptDialogVisible = ref(false)
const transcriptEditing = ref(false)
const transcriptSaving = ref(false)
const transcriptDraft = ref('')

/** 本轮匹配是否带过附件：用于展示「已转文本」与降级说明。 */
const hasAttachmentInput = computed(() => {
  const input = result.value?.input
  if (!input) return false
  return input.documents.length > 0 || input.images.length > 0
})

/** 进入能力页时优先带转写后的完整文本，纯文本输入则等价于原文本。 */
function navText(): string {
  return (result.value?.effectiveText || text.value).trim()
}

/**
 * 能力名以服务端预检结果为准（PreflightTask.label 来自后端能力目录），
 * 前端不再另写一份映射，避免与后端目录对不上、把中文名显示成英文编号。
 */
function labelOf(code: string): string {
  return preflight.value?.tasks.find((item) => item.capability === code)?.label ?? code
}

/** 缺项里的变量名转中文标签，避免表格直接露出英文 key。 */
function missingLabels(capability: string, names: string[]): string {
  return names.map((name) => variableLabel(capability, name)).join('、')
}

/** 阻断/提示文案由后端拼接，里面的英文变量名展示前统一换成中文标签。 */
function localizedNote(text: string): string {
  let out = text
  ;(preflight.value?.tasks ?? []).forEach((task) => {
    ;[...task.required, ...task.optional].forEach((name) => {
      out = out.split(name).join(variableLabel(task.capability, name))
    })
  })
  return out
}

async function route(): Promise<void> {
  const value = text.value.trim()
  const ids = [...attachmentIds.value]
  if (!value && !ids.length) {
    ElMessage.warning('请先描述你的需求，或上传文档/截图')
    return
  }
  // 智能路由会调用模型，先确认数据已脱敏
  if (!(await aiGuard.ensureExternalConfirmed())) {
    return
  }
  await appStore.ensureProjects()
  loading.value = true
  preflight.value = null
  selected.value = []
  try {
    result.value = await labApi.route({
      text: value,
      attachmentIds: ids,
      projectId: appStore.currentProjectId ?? undefined,
      topK: 3,
    })
    await loadPreflight(navText())
    saveSnapshot()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '匹配失败')
  } finally {
    loading.value = false
  }
}

/** 结果快照：切页回来（或被 keep-alive 淘汰后重挂）不丢上次分析。 */
function saveSnapshot(): void {
  if (!props.persist || !result.value) return
  writeLabSnapshot({
    text: text.value,
    attachmentIds: [...attachmentIds.value],
    result: result.value,
    preflight: preflight.value,
    selected: [...selected.value],
    savedAt: Date.now(),
  })
}

function restoreSnapshot(): boolean {
  if (!props.persist) return false
  const snapshot = readLabSnapshot()
  if (!snapshot?.result) return false
  text.value = snapshot.text
  attachmentIds.value = snapshot.attachmentIds
  result.value = snapshot.result
  preflight.value = snapshot.preflight
  selected.value = snapshot.selected.length
    ? snapshot.selected
    : (snapshot.preflight?.tasks ?? []).map((task) => task.capability)
  return true
}

/** 预检复用首次路由候选，并把任务原文与当前项目装配进变量。 */
async function loadPreflight(value: string): Promise<boolean> {
  const previous = new Set(selected.value)
  const capabilities = result.value?.capabilityRoutes.map((item) => item.capability) ?? []
  const moduleId = result.value?.capabilityRoutes[0]?.targetModuleId
  try {
    preflight.value = await labApi.preflight({
      text: value,
      capabilities: capabilities.length ? capabilities : undefined,
      variables: buildPreflightVariables(capabilities, value, appStore.currentProject?.name),
      moduleId: moduleId ?? null,
      projectId: appStore.currentProjectId ?? undefined,
      topK: 3,
    })
    const tasks = preflight.value.tasks
    selected.value = previous.size
      ? tasks.filter((task) => previous.has(task.capability)).map((task) => task.capability)
      : tasks.map((task) => task.capability)
    return true
  } catch {
    preflight.value = null
    selected.value = []
    return false
  }
}

function openTranscript(): void {
  const value = result.value?.transcription?.trim()
  if (!value) return
  transcriptDraft.value = value
  transcriptEditing.value = false
  transcriptDialogVisible.value = true
}

function replaceTranscriptText(effectiveText: string, next: string): { text: string; truncated: boolean } {
  const marker = '\n\n【图片转写】\n'
  const markerIndex = effectiveText.lastIndexOf(marker)
  let base = effectiveText
  let header = ''
  if (markerIndex >= 0) {
    base = effectiveText.slice(0, markerIndex)
    const block = effectiveText.slice(markerIndex + marker.length)
    const headerEnd = block.indexOf('\n')
    header = headerEnd >= 0 ? `${block.slice(0, headerEnd)}\n` : ''
  } else {
    const current = result.value?.transcription?.trim()
    if (current) {
      const currentIndex = effectiveText.lastIndexOf(current)
      if (currentIndex >= 0) base = effectiveText.slice(0, currentIndex).trimEnd()
    }
  }
  const block = next.trim() ? `${marker}${header}${next.trim()}` : ''
  const combined = `${base}${block}`.trim()
  return { text: combined.slice(0, 4000), truncated: combined.length > 4000 }
}

async function saveTranscript(): Promise<void> {
  const next = transcriptDraft.value.trim()
  if (!next) {
    ElMessage.warning('识别文本不能为空')
    return
  }
  if (!result.value) return
  transcriptSaving.value = true
  try {
    const replaced = replaceTranscriptText(result.value.effectiveText || text.value, next)
    result.value = {
      ...result.value,
      transcription: next,
      effectiveText: replaced.text,
      truncated: replaced.truncated,
    }
    transcriptDialogVisible.value = false
    transcriptEditing.value = false
    const refreshed = await loadPreflight(navText())
    saveSnapshot()
    ElMessage.success(refreshed ? '识别文本已保存并重新预检' : '识别文本已保存，但预检刷新失败')
  } finally {
    transcriptSaving.value = false
  }
}

function openCapability(item: RouteResult): void {
  const query: Record<string, string> = { text: navText() }
  if (item.targetModuleId) {
    query.moduleId = String(item.targetModuleId)
  }
  void router.push({ path: `/lab/${item.capability}`, query })
}

function openModule(item: ModuleRouteResult): void {
  const capability = result.value?.capabilityRoutes[0]
  const query: Record<string, string> = { text: navText(), moduleId: String(item.moduleId) }
  void router.push({
    path: capability ? `/lab/${capability.capability}` : '/lab',
    query,
  })
}

watch(() => props.initialText, (value) => {
  if (value) text.value = value
})

const primaryLabel = computed(() => labelOf(preflight.value?.primary ?? ''))

/** 勾选的任务（capability 集合）：进度、顺序、计划卡、按钮、阻断项都由它派生。 */
const selected = ref<string[]>([])
const selectedTasks = computed(() =>
  (preflight.value?.tasks ?? []).filter((task) => selected.value.includes(task.capability)),
)
const selectedOverall = computed(() => {
  const list = selectedTasks.value
  if (!list.length) return 0
  return list.reduce((sum, task) => sum + task.completeness, 0) / list.length
})
const selectedReady = computed(() => selectedTasks.value.length > 0 && selectedTasks.value.every((task) => task.ready))
const planSummary = computed(() => {
  const total = preflight.value?.tasks.length ?? 0
  const count = selectedTasks.value.length
  if (!count) return '未选择步骤'
  return count === total ? `${total} 个步骤` : `已选 ${count} / ${total} 个步骤`
})
const preflightTag = computed<{ type: 'info' | 'success' | 'warning'; text: string }>(() => {
  if (!selectedTasks.value.length) return { type: 'info', text: '未选择' }
  return selectedReady.value ? { type: 'success', text: '可执行' } : { type: 'warning', text: '有阻断项' }
})
const visibleBlockers = computed(() => filterNotes(preflight.value?.blockers ?? []))
const visibleWarnings = computed(() => filterNotes(preflight.value?.warnings ?? []))

function isSelected(code: string): boolean {
  return selected.value.includes(code)
}

function toggleTask(code: string, checked: boolean): void {
  if (checked) {
    if (!selected.value.includes(code)) selected.value = [...selected.value, code]
  } else {
    selected.value = selected.value.filter((item) => item !== code)
  }
  saveSnapshot()
}

/** 阻断/提示按「已勾选的任务」过滤：后端文案以任务中文名开头，匹配不到的原样保留。 */
function filterNotes(notes: string[]): string[] {
  const tasks = preflight.value?.tasks ?? []
  return notes.filter((note) => {
    const owner = tasks.find((task) => note.startsWith(task.label))
    return !owner || selected.value.includes(owner.capability)
  })
}

function rowClass({ row }: { row: { capability: string } }): string {
  return isSelected(row.capability) ? '' : 'row-off'
}

function runPlan(): void {
  // 有阻断项时不放行：否则会先跳到流水线再在服务端失败，用户得多绕一圈
  if (!selectedReady.value) {
    const reasons = selectedTasks.value
      .filter((task) => !task.ready)
      .map((task) => task.label || task.capability)
    const blockers = visibleBlockers.value
    const detail = blockers.length ? blockers.join('；') : reasons.join('、')
    ElMessage.warning(detail ? `以下步骤尚未就绪：${detail}` : '所选步骤尚未就绪，请先补全必填输入')
    return
  }
  const query: Record<string, string> = { text: navText(), auto: '1' }
  const picked = selectedTasks.value.map((task) => task.capability)
  if (picked.length) query.capabilities = picked.join(',')
  if (result.value?.capabilityRoutes[0]?.targetModuleId) {
    query.moduleId = String(result.value.capabilityRoutes[0].targetModuleId)
  }
  void router.push({ path: '/lab/pipeline', query })
}

onMounted(() => {
  if (props.autoRun && text.value.trim()) {
    void route()
    return
  }
  restoreSnapshot()
})

defineExpose({ route, text })
</script>

<style scoped>
.smart-entry__row {
  display: flex;
  gap: 12px;
  align-items: flex-start;
}

.smart-entry__field {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.smart-entry__transcript {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  padding: 8px 10px;
  border: 1px dashed var(--aitp-border);
  border-radius: 8px;
  font-size: 12px;
}

.smart-entry__notes {
  margin: 0;
  padding-left: 18px;
  color: var(--aitp-text-weak);
  flex-basis: 100%;
}

.smart-entry__actions {
  display: flex;
  flex-direction: column;
  gap: 6px;
  align-items: center;
}

.smart-entry__hint {
  font-size: 12px;
  white-space: nowrap;
}

.smart-entry__result {
  margin-top: 14px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.smart-entry__plan {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 14px;
  border: 1px solid var(--el-color-primary);
  border-radius: 8px;
  background: var(--aitp-hover);
}

.smart-entry__plan .smart-entry__group-title {
  margin-bottom: 4px;
}

.smart-entry__advanced {
  margin-top: 4px;
}

.smart-entry__group-title {
  font-size: 13px;
  color: var(--aitp-text-weak);
  margin-bottom: 6px;
  display: flex;
  align-items: center;
  gap: 6px;
}

.smart-entry__cards {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.smart-entry__card {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
  padding: 8px 12px;
  border: 1px solid var(--aitp-border);
  border-radius: 8px;
  background: var(--aitp-hover);
  cursor: pointer;
  text-align: left;
  font: inherit;
  color: inherit;
}

.smart-entry__card:hover {
  border-color: var(--aitp-primary);
}

.smart-entry__card-title {
  font-weight: 600;
}

.smart-entry__card-reason {
  font-size: 12px;
  color: var(--aitp-text-weak);
}

.smart-entry__card-score {
  font-size: 12px;
  color: var(--aitp-primary);
}

.preflight {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 10px 12px;
  border: 1px solid var(--aitp-border);
  border-radius: 8px;
  background: var(--aitp-hover);
}

.preflight__bar {
  display: flex;
  align-items: center;
  gap: 12px;
}

.preflight__order {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  font-size: 13px;
}

.arrow {
  color: var(--aitp-text-weak);
}

.preflight__empty {
  flex: 1;
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--el-color-warning);
  font-weight: 600;
}

.order-off {
  opacity: 0.45;
}

:deep(.row-off) {
  opacity: 0.55;
}

.missing {
  color: var(--el-color-danger);
  font-size: 12px;
}

.optional-line {
  font-size: 12px;
  margin-top: 2px;
}

.preflight__notes {
  margin: 0;
  padding-left: 18px;
  font-size: 12px;
  line-height: 1.8;
}

.blocker {
  color: var(--el-color-danger);
}

.warning {
  color: var(--el-color-warning);
}

.smart-entry__transcript-preview {
  max-height: 50vh;
  margin-top: 12px;
  overflow: auto;
  padding: 12px 14px;
  border: 1px solid var(--aitp-border);
  border-radius: 8px;
  background: var(--aitp-hover);
}

.smart-entry__transcript-dialog .el-alert {
  margin-bottom: 12px;
}
</style>
