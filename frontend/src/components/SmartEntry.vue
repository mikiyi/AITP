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
      <div v-if="routeUsageText" class="muted smart-entry__route-usage">{{ routeUsageText }}</div>
      <el-collapse class="smart-entry__advanced">
        <el-collapse-item name="manual">
          <template #title>高级：只执行其中一个能力（会离开当前计划）</template>
          <p class="muted smart-entry__advanced-hint">
            点击任一能力会直接进入该能力页单独执行；只想在计划里去掉某一步，请用下方「执行顺序」的勾选。
          </p>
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
              <span class="smart-entry__card-score">
                {{ Math.round(item.score * 100) }} 分 · 去执行 →
              </span>
            </button>
            <span v-if="!result.capabilityRoutes.length" class="muted">未匹配到能力候选</span>
          </div>
        </el-collapse-item>
      </el-collapse>

      <div v-if="preflight?.zeroHit" class="smart-entry__plan smart-entry__plan--empty">
        <div>
          <div class="smart-entry__group-title">没匹配到合适的能力</div>
          <span class="muted">{{ zeroHitHint }}</span>
        </div>
        <div class="smart-entry__plan-actions">
          <el-button :icon="Search" @click="route">换个说法再试</el-button>
        </div>
      </div>

      <div v-if="preflight && !preflight.zeroHit" class="smart-entry__plan">
        <div>
          <div class="smart-entry__group-title">
            已识别任务计划
            <el-tag size="small" :type="sourceTag.type" effect="plain">{{ sourceTag.text }}</el-tag>
          </div>
          <strong>{{ primaryLabel }}</strong>
          <span class="muted"> · {{ planSummary }}</span>
          <div v-if="selectedModule" class="muted smart-entry__plan-owner">
            计划归属：{{ selectedModule.path }}
          </div>
          <div v-else class="muted smart-entry__plan-owner">计划归属：不绑定功能点</div>
          <div v-if="!appStore.currentProjectId" class="muted smart-entry__plan-owner">
            未选择项目，本次未做功能点匹配
          </div>
        </div>
        <div class="smart-entry__plan-actions">
          <el-tooltip
            :disabled="!blockedReason"
            :content="blockedReason"
            placement="top"
          >
            <span class="smart-entry__plan-cta">
              <el-button
                type="primary"
                :icon="Promotion"
                :disabled="!selectedReady"
                @click="runPlan"
              >
                按计划执行
              </el-button>
            </span>
          </el-tooltip>
          <span v-if="blockedReason" class="smart-entry__plan-blocked">{{ blockedReason }}</span>
        </div>
      </div>

      <div class="smart-entry__group">
        <div class="smart-entry__group-title">
          AITP 猜测的归属功能点
          <span class="muted smart-entry__group-hint">点击选中本次计划归属，不会跳转</span>
        </div>
        <div class="smart-entry__cards">
          <button
            v-for="item in result.moduleRoutes"
            :key="item.moduleId"
            class="smart-entry__card"
            :class="{ 'is-active': selectedModuleId === item.moduleId }"
            type="button"
            @click="selectModule(item.moduleId)"
          >
            <span class="smart-entry__card-title">
              {{ item.path }}
              <el-tag
                v-if="selectedModuleId === item.moduleId"
                size="small"
                type="success"
                effect="plain"
              >
                计划归属
              </el-tag>
            </span>
            <span class="smart-entry__card-reason">{{ item.reason }}</span>
            <span class="smart-entry__card-score">{{ Math.round(item.score * 100) }} 分</span>
          </button>
          <button
            class="smart-entry__card"
            :class="{ 'is-active': selectedModuleId === null }"
            type="button"
            @click="selectModule(null)"
          >
            <span class="smart-entry__card-title">
              不绑定功能点
              <el-tag v-if="selectedModuleId === null" size="small" type="success" effect="plain">
                计划归属
              </el-tag>
            </span>
            <span class="smart-entry__card-reason">只按能力执行，产物不带功能点归属</span>
          </button>
          <span v-if="!result.moduleRoutes.length" class="muted">{{ moduleEmptyHint }}</span>
        </div>
        <el-button
          v-if="selectedModule"
          link
          type="primary"
          class="smart-entry__module-link"
          @click="openModule(selectedModule)"
        >
          去该功能点配置能力 →
        </el-button>
      </div>

      <div class="smart-entry__group">
        <div class="smart-entry__group-title">
          执行前预检
          <el-tag size="small" :type="preflightTag.type" effect="plain">{{ preflightTag.text }}</el-tag>
        </div>
        <el-alert
          v-if="preflightError"
          type="error"
          :closable="false"
          show-icon
          class="smart-entry__preflight-error"
          title="执行前预检失败"
        >
          <p class="smart-entry__preflight-error-text">{{ preflightError }}</p>
          <el-button size="small" :loading="preflightLoading" @click="retryPreflight">重试预检</el-button>
        </el-alert>
        <div v-else-if="preflight && !preflight.zeroHit" class="preflight">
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
              <span>请勾选要执行的计划步骤</span>
            </div>
            <el-tag
              size="small"
              :type="preflight.modelReady ? 'success' : 'danger'"
              effect="plain"
              :title="preflight.modelLabel || ''"
            >
              {{ preflight.modelReady ? modelTagText : '无可用模型' }}
            </el-tag>
          </div>

          <el-table :data="preflight.tasks" size="small" border :row-class-name="rowClass">
            <el-table-column width="56" align="center">
              <template #heading>
                <span class="muted">步骤</span>
              </template>
              <template #default="scope">
                <span :class="{ muted: !orderOf(scope.row.capability) }">
                  {{ orderOf(scope.row.capability) || '—' }}
                </span>
              </template>
            </el-table-column>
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
            <el-table-column label="排序" width="78" align="center">
              <template #default="scope">
                <el-button
                  text
                  size="small"
                  :icon="Top"
                  :disabled="!canMove(scope.row.capability, -1)"
                  title="提前执行"
                  @click="moveTask(scope.row.capability, -1)"
                />
                <el-button
                  text
                  size="small"
                  :icon="Bottom"
                  :disabled="!canMove(scope.row.capability, 1)"
                  title="延后执行"
                  @click="moveTask(scope.row.capability, 1)"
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
        <span v-else-if="preflight?.zeroHit" class="muted">{{ zeroHitHint }}</span>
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
import { Bottom, Promotion, Search, Top, View, WarningFilled } from '@element-plus/icons-vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { labApi } from '@/api'
import type {
  ModuleRouteResult,
  PreflightResult,
  PreflightTask,
  RouteResponse,
  RouteResult,
} from '@/api/types'
import { useAppStore } from '@/stores/app'
import { percentText } from '@/utils/format'
import { textareaHint } from '@/utils/inputHints'
import { buildPreflightVariables, variableLabel } from '@/views/lab/capabilityForms'
import { useAiGuardStore } from '@/stores/aiGuard'
import AiAttachmentInput from '@/components/AiAttachmentInput.vue'
import MarkdownView from '@/components/MarkdownView.vue'
import { clearLabSnapshot, readLabSnapshot, writeLabSnapshot } from '@/utils/labSnapshot'
import { saveRequirementDraft } from '@/utils/requirementDraft'

const router = useRouter()
const aiGuard = useAiGuardStore()
const appStore = useAppStore()

const props = withDefaults(
  defineProps<{ initialText?: string; autoRun?: boolean; persist?: boolean }>(),
  { initialText: '', autoRun: false, persist: false },
)

const text = ref(props.initialText)
const loading = ref(false)
/** 预检单独一个状态：失败要就地说明原因并可重试，不能表现成「没勾选步骤」 */
const preflightLoading = ref(false)
const preflightError = ref('')
const result = ref<RouteResponse | null>(null)
const preflight = ref<PreflightResult | null>(null)
const attachmentIds = ref<string[]>([])
/** 本次计划归属的功能点：默认取路由首位，用户可在卡片里改；null 表示不绑定。 */
const selectedModuleId = ref<number | null>(null)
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

/** 当前计划归属的功能点候选（null 表示不绑定）。 */
const selectedModule = computed(
  () => (result.value?.moduleRoutes ?? []).find((item) => item.moduleId === selectedModuleId.value) ?? null,
)

/** 点卡片只切换归属，不跳转：跳转会让人以为「选好了」，实际计划归属没变。 */
function selectModule(moduleId: number | null): void {
  selectedModuleId.value = moduleId
  if (preflight.value) void loadPreflight(navText())
  saveSnapshot()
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
    // 新一轮匹配换了功能点候选：归属回到首位候选，避免沿用上一轮的 id
    selectedModuleId.value = result.value?.moduleRoutes?.[0]?.moduleId ?? null
    // 只带附件却没转出任何文本：预检只会报「缺需求原文」，这里先点明原因
    if (ids.length && !navText()) {
      ElMessage.warning('附件没有转出可用文本：请补充需求描述，或在「识别文本」里手写后再分析')
    }
    // 刚在上一步确认过外发，这里不再重复弹窗
    await loadPreflight(navText(), { skipGuard: true })
    saveSnapshot()
  } catch (err) {
    // 路由失败不能留着上一轮的计划：预检已清空，旧计划卡会变成「看得见却执行不了」
    resetAnalysis()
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
  selectedModuleId.value = snapshot.result.moduleRoutes?.[0]?.moduleId ?? null
  selected.value = snapshot.selected.length
    ? snapshot.selected
    : (snapshot.preflight?.tasks ?? []).map((task) => task.capability)
  return true
}

/** 预检复用首次路由候选，并把任务原文、当前项目与用户选定的功能点归属装配进变量。 */
async function loadPreflight(
  value: string,
  options: { skipGuard?: boolean } = {},
): Promise<boolean> {
  const previous = new Set(selected.value)
  const capabilities = result.value?.capabilityRoutes.map((item) => item.capability) ?? []
  // 没带候选能力时后端会自己调模型路由：这同样是一次外发，必须先确认；
  // 紧跟在 route() 之后的那次已经在 route() 里确认过，跳过避免连弹两次。
  if (!capabilities.length && !options.skipGuard && !(await aiGuard.ensureExternalConfirmed())) {
    preflight.value = null
    selected.value = []
    return false
  }
  // 归属以用户点选为准：路由首位只是默认值，改归属后必须按新功能点重算阻断项
  const moduleId = selectedModuleId.value
  preflightError.value = ''
  preflightLoading.value = true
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
  } catch (err) {
    preflight.value = null
    selected.value = []
    // 失败原因必须露出来：静默清空会让人以为「没匹配到」，只能反复点重新分析
    preflightError.value = err instanceof Error ? err.message : '预检失败，请重试'
    return false
  } finally {
    preflightLoading.value = false
  }
}

/** 预检失败后的重试：沿用当前原文与归属，不重新跑路由。 */
function retryPreflight(): void {
  void loadPreflight(navText())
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

/**
 * 跳转参数：原文不放进 URL（会进历史、日志与分享链接），换成短 token。
 * 路由出处（能力/分数/理由/来源）随草稿一起带过去，流水线执行时落进执行记录，
 * 产物页才能回答「这一步是谁选的」。
 */
function draftQuery(extra: Record<string, string> = {}): Record<string, string> {
  const query: Record<string, string> = { ...extra }
  const source: 'ai' | 'fallback' = result.value?.capabilitySource === 'ai' ? 'ai' : 'fallback'
  const routes = (result.value?.capabilityRoutes ?? []).map((item) => ({
    capability: item.capability,
    score: item.score,
    reason: item.reason,
    source,
  }))
  const token = saveRequirementDraft(navText(), routes.length ? { routes } : undefined)
  if (token) query.textToken = token
  return query
}

function openCapability(item: RouteResult): void {
  const query = draftQuery()
  if (item.targetModuleId) {
    query.moduleId = String(item.targetModuleId)
  }
  void router.push({ path: `/lab/${item.capability}`, query })
}

function openModule(item: ModuleRouteResult): void {
  const capability = result.value?.capabilityRoutes[0]
  const query = draftQuery({ moduleId: String(item.moduleId) })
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
/** 勾选顺序就是执行顺序：选中项按勾选/调序结果参与进度、执行与文案 */
const selectedTasks = computed(() =>
  selected.value
    .map((code) => (preflight.value?.tasks ?? []).find((task) => task.capability === code))
    .filter((task): task is PreflightTask => Boolean(task)),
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
  if (preflight.value?.zeroHit) return { type: 'info', text: '未匹配到能力' }
  if (!selectedTasks.value.length) return { type: 'info', text: '未选择' }
  return selectedReady.value ? { type: 'success', text: '可执行' } : { type: 'warning', text: '有阻断项' }
})

/** 模型标签带上具体档案：只说「模型可用」看不出这次是谁在跑。 */
const modelTagText = computed(() => {
  const label = preflight.value?.modelLabel || ''
  return label ? `模型可用 · ${label}` : '模型可用'
})

/** 零命中时的指引：后端给文案，前端兜底一份，避免旧接口缺字段时空白。 */
const zeroHitHint = computed(() =>
  preflight.value?.zeroHitHint || '没匹配到合适的能力：换个说法再试，或在下方手动选择一个能力执行',
)

/** 本轮匹配的 token 消耗：只在真调过模型时展示，兜底匹配不虚构成本。 */
const routeUsageText = computed(() => {
  const usage = result.value?.usage
  if (!usage?.calls) return ''
  const tokens = Number(usage.totalTokens ?? 0)
  return `匹配消耗 ${tokens} tokens${usage.model ? ` · ${usage.model}` : ''}`
})

/**
 * 路由来源：模型判断和关键词兜底的可信度不一样，必须让用户看见。
 * 手动指定能力时后端回 source=manual，同样如实展示。
 */
const sourceTag = computed<{ type: 'info' | 'success' | 'warning'; text: string }>(() => {
  const source = preflight.value?.source || result.value?.source || ''
  if (source === 'ai') return { type: 'success', text: '模型判断' }
  if (source === 'fallback') return { type: 'warning', text: '关键词兜底' }
  return { type: 'info', text: '手动指定' }
})

/** 没选项目时不是「没匹配到」，而是「没做匹配」，两种情况不能共用一句话。 */
const moduleEmptyHint = computed(() =>
  appStore.currentProjectId ? '未匹配到功能点候选' : '未选择项目，未做功能点匹配',
)
const visibleBlockers = computed(() => filterNotes(preflight.value?.blockers ?? []))
const visibleWarnings = computed(() => filterNotes(preflight.value?.warnings ?? []))

/**
 * 按钮为什么不能点：disabled 的按钮不触发 click，提示必须提前算好挂在旁边，
 * 否则用户只看到灰按钮，得滚到预检表底部才知道原因。
 */
const blockedReason = computed(() => {
  if (preflightError.value) return '预检失败，请先点「重试预检」'
  if (preflight.value?.zeroHit) return zeroHitHint.value
  if (!selectedTasks.value.length) return '请先勾选至少一个计划步骤'
  if (selectedReady.value) return ''
  if (visibleBlockers.value.length) {
    const notes = visibleBlockers.value.map((item) => localizedNote(item))
    const shown = notes.slice(0, 3).join('；')
    const more = notes.length - 3
    return more > 0 ? `${shown}；另有 ${more} 条阻断项` : shown
  }
  const reasons = selectedTasks.value
    .filter((task) => !task.ready)
    .map((task) => task.label || task.capability)
  return reasons.length ? `以下步骤尚未就绪：${reasons.join('、')}` : '所选步骤尚未就绪，请先补全必填输入'
})

function isSelected(code: string): boolean {
  return selected.value.includes(code)
}

/** 表格行顺序保持稳定（勾选时不跳行），序号列显示它在计划里的第几步。 */
function orderOf(code: string): number | '' {
  const index = selected.value.indexOf(code)
  return index < 0 ? '' : index + 1
}

function canMove(code: string, delta: number): boolean {
  const index = selected.value.indexOf(code)
  if (index < 0) return false
  const next = index + delta
  return next >= 0 && next < selected.value.length
}

/** 调序只改计划里的先后（流水线按这个顺序执行），不影响是否需要补必填。 */
function moveTask(code: string, delta: number): void {
  const index = selected.value.indexOf(code)
  if (index < 0) return
  const next = index + delta
  if (next < 0 || next >= selected.value.length) return
  const list = [...selected.value]
  const [moved] = list.splice(index, 1)
  list.splice(next, 0, moved)
  selected.value = list
  saveSnapshot()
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
    ElMessage.warning(blockedReason.value || '所选步骤尚未就绪，请先补全必填输入')
    return
  }
  const query = draftQuery({ auto: '1' })
  const picked = selectedTasks.value.map((task) => task.capability)
  if (picked.length) query.capabilities = picked.join(',')
  if (selectedModuleId.value) query.moduleId = String(selectedModuleId.value)
  void router.push({ path: '/lab/pipeline', query })
}

/** 清空本轮匹配：切项目或换归属后旧结果不再成立，不能继续拿去执行。 */
function resetAnalysis(): void {
  result.value = null
  preflight.value = null
  selected.value = []
  selectedModuleId.value = null
  clearLabSnapshot()
}

// 切项目后旧计划的功能点归属属于上一个项目：继续执行会落错项目，
// 所以直接清空并要求重新分析，而不是带着旧归属跳转。
watch(
  () => appStore.currentProjectId,
  (next, prev) => {
    if (next === prev) return
    if (!result.value && !preflight.value) return
    resetAnalysis()
    ElMessage.info('已切换项目，计划与归属已清空，请重新分析')
  },
)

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

/* 零命中不是「计划就绪」，用中性边框，避免看起来像一份可执行计划 */
.smart-entry__plan--empty {
  border-color: var(--el-border-color);
  background: var(--el-fill-color-lighter);
}

.smart-entry__preflight-error {
  margin-bottom: 8px;
}

.smart-entry__preflight-error-text {
  margin: 4px 0 8px;
  word-break: break-all;
}

.smart-entry__route-usage {
  margin: 6px 0 0;
  font-size: 12px;
}

.smart-entry__plan .smart-entry__group-title {
  margin-bottom: 4px;
}

.smart-entry__plan-owner {
  margin-top: 2px;
  font-size: 12px;
}

.smart-entry__plan-actions {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 6px;
  max-width: 60%;
}

/* 包一层 span 让 disabled 按钮也能触发 hover，提示才显示得出来 */
.smart-entry__plan-cta {
  display: inline-flex;
}

.smart-entry__plan-blocked {
  font-size: 12px;
  line-height: 1.4;
  color: var(--el-color-warning);
  text-align: right;
}

.smart-entry__advanced-hint {
  margin: 0 0 8px;
  font-size: 12px;
  line-height: 1.5;
}

.smart-entry__group-hint {
  font-size: 12px;
  font-weight: 400;
}

.smart-entry__module-link {
  margin-top: 6px;
}

.smart-entry__card.is-active {
  border-color: var(--el-color-primary);
  box-shadow: inset 0 0 0 1px var(--el-color-primary);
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

.preflight__empty {
  flex: 1;
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--el-color-warning);
  font-weight: 600;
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
