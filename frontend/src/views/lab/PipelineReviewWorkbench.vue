<template>
  <el-dialog
    v-model="visible"
    fullscreen
    :show-close="false"
    :before-close="handleClose"
    destroy-on-close
    class="rw"
  >
    <template #header>
      <div class="rw-head">
        <div class="rw-head__main">
          <span class="rw-title">全屏审阅 · {{ run?.requirementTitle || run?.title || '' }}</span>
          <el-tag size="small" :type="statusMeta().type">{{ statusMeta().text }}</el-tag>
          <el-tag v-if="round > 1" size="small" type="info" effect="plain">第 {{ round }} 轮</el-tag>
          <el-tag v-if="run?.reviewStatus === 'pending'" size="small" :type="reviewMeta().type" effect="plain">
            {{ reviewMeta().text }}
          </el-tag>
        </div>
        <div class="rw-head__right">
          <span class="rw-chip rw-chip--ok">认可 {{ summary.ok ?? 0 }}</span>
          <span class="rw-chip rw-chip--warn">有异议 {{ summary.disputed ?? 0 }}</span>
          <span class="rw-chip rw-chip--waived">豁免 {{ summary.waived ?? 0 }}</span>
          <span class="rw-chip">待判定 {{ summary.pending ?? 0 }}</span>
          <el-tag v-if="summary.dirty" size="small" type="warning" effect="plain">未保存</el-tag>
          <el-tooltip placement="bottom" raw-content>
            <template #content>
              <div>统计口径：仅评审意见，不含待确认问题与验收标准。</div>
              <div>按当前判定逐条计数；人工改动未保存也实时计入，保存后与后端一致。</div>
              <div>共 {{ summary.total }} 条：已判定 {{ summary.decided }}，待判定 {{ summary.pending }}。</div>
              <div v-if="summary.fromParent">
                其中沿用上一轮 {{ summary.fromParent }} 条，{{ summary.carried }} 条仍保留上轮判定。
              </div>
            </template>
            <el-icon class="rw-help"><InfoFilled /></el-icon>
          </el-tooltip>
        </div>
      </div>
    </template>

    <div v-loading="loading" class="rw-body">
      <el-alert
        v-if="gateBlocked"
        type="error"
        show-icon
        :closable="false"
        class="rw-block"
        title="覆盖门禁未通过，运行被阻断"
        :description="gateCritical"
      >
        <div class="rw-gate">
          <el-input v-model="waiveReason" placeholder="豁免理由（必填，会写入审计）" maxlength="500" />
          <el-button type="warning" :loading="saving" @click="waive">豁免并转入审核</el-button>
        </div>
      </el-alert>
      <el-alert
        v-else-if="run && !editable"
        type="info"
        show-icon
        :closable="false"
        class="rw-block"
        title="该运行不在可编辑状态，面板只读"
        :description="readonlyHint"
      />

      <el-tabs v-model="activeTab" class="rw-tabs">
        <el-tab-pane label="评审意见" name="items">
          <div v-for="group in itemGroups" :key="group.dimension" class="rw-group">
            <div class="rw-group__title">
              <span>{{ group.dimension }}</span>
              <span class="rw-group__count">{{ group.items.length }} 条</span>
            </div>
            <article
              v-for="item in group.items"
              :key="item.id"
              class="rw-item"
              :class="`is-${item.decision}`"
            >
              <div class="rw-item__bar">
                <span class="rw-item__id">{{ item.id }}</span>
                <div class="rw-item__actions">
                  <ReviewItemBar v-model:decision="item.decision" :disabled="!editable" />
                  <el-button
                    v-if="item.decision !== 'pending'"
                    text
                    size="small"
                    :disabled="!editable"
                    @click="resetItemDecision(item)"
                  >重置</el-button>
                </div>
              </div>
              <div class="rw-item__text" v-html="renderInline(item.text)" />
              <el-input
                v-if="item.decision === 'disputed' || item.decision === 'waived'"
                v-model="item.note"
                class="rw-item__note"
                size="small"
                maxlength="500"
                :placeholder="item.decision === 'waived' ? '豁免理由（必填）' : '异议说明'"
              />
            </article>
          </div>
          <div v-if="!plainItems.length" class="rw-empty">
            这次评审没有拆出逐条意见，可直接处理下面的澄清与验收标准，或点击「通过并采纳」。
          </div>
        </el-tab-pane>

        <el-tab-pane :label="`待确认问题 ${pendingQuestions}`" name="questions">
          <div class="rw-toolbar">
            <el-button size="small" :icon="Plus" :disabled="!editable" @click="addQuestion">手补一条</el-button>
            <span class="muted">标记「已澄清」必须填答复；「同步到需求」会把这批澄清写入需求正文并留运行号。</span>
          </div>
          <div v-for="(row, index) in questions" :key="row.id || `q-${index}`" class="rw-row">
            <span class="rw-item__id">{{ row.id || '新增' }}</span>
            <div class="rw-row__main">
              <el-input v-model="row.question" size="small" maxlength="600" placeholder="待确认问题" />
              <el-input
                v-model="row.answer"
                size="small"
                type="textarea"
                :autosize="{ minRows: 1, maxRows: 3 }"
                maxlength="1000"
                placeholder="人工补充的澄清答复"
              />
            </div>
            <div class="rw-row__side">
              <el-tag v-if="row.synced" size="small" type="success" effect="plain">已同步</el-tag>
              <el-select v-model="row.status" size="small" style="width: 104px">
                <el-option label="待确认" value="pending" />
                <el-option label="已澄清" value="clarified" />
                <el-option label="已忽略" value="ignored" />
                <el-option label="需追问" value="followup" />
              </el-select>
              <el-button text type="danger" :icon="Delete" :disabled="!editable" @click="questions.splice(index, 1)" />
            </div>
          </div>
          <div v-if="!questions.length" class="rw-empty">没有待确认问题，可点「手补一条」补充人工澄清项。</div>
        </el-tab-pane>

        <el-tab-pane :label="`验收标准 ${criteria.length}`" name="criteria">
          <div class="rw-toolbar">
            <el-button size="small" :icon="Plus" :disabled="!editable" @click="addCriterion">新增一条</el-button>
            <span class="muted">勾选的验收标准会随澄清一起回写需求正文；已在需求里出现过的默认不勾选。</span>
          </div>
          <div v-for="(row, index) in criteria" :key="row.id || `c-${index}`" class="rw-row">
            <el-checkbox v-model="row.checked" :disabled="!editable" />
            <div class="rw-row__main">
              <el-input v-model="row.text" size="small" maxlength="600" placeholder="验收标准" />
              <div class="rw-row__tags">
                <el-tag v-if="row.source === 'manual'" size="small" type="success" effect="plain">人工补充</el-tag>
                <el-tag v-if="row.alreadyCovered" size="small" type="info" effect="plain">需求里已有</el-tag>
                <el-tag v-if="row.synced" size="small" type="success" effect="plain">已同步</el-tag>
              </div>
            </div>
            <el-button text type="danger" :icon="Delete" :disabled="!editable" @click="criteria.splice(index, 1)" />
          </div>
          <div v-if="!criteria.length" class="rw-empty">没有建议验收标准，可点「新增一条」人工补充。</div>
        </el-tab-pane>

        <el-tab-pane label="用例草稿" name="drafts">
          <div class="rw-toolbar">
            <el-button size="small" :icon="Plus" :disabled="!editable" @click="addDraft">手补一条用例</el-button>
            <span v-if="revision" class="muted">
              共 {{ revision.total }} 条：AI 原样 {{ revision.ai }} · 改过 {{ revision.aiEdited }} · 人工 {{ revision.manual }}
              （修订率 {{ Math.round(revision.revisionRate * 100) }}%）
            </span>
          </div>
          <el-table :data="drafts" size="small" border class="rw-table">
            <el-table-column label="#" width="46">
              <template #default="{ $index }">{{ $index + 1 }}</template>
            </el-table-column>
            <el-table-column label="来源" width="82">
              <template #default="{ row }">
                <el-tag size="small" :type="originMeta(row.origin).type" effect="plain">{{ originMeta(row.origin).text }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="标题" min-width="170">
              <template #default="{ row }"><el-input v-model="row.title" size="small" maxlength="200" :disabled="!editable" /></template>
            </el-table-column>
            <el-table-column label="类型" width="112">
              <template #default="{ row }">
                <el-select v-model="row.caseType" size="small" :disabled="!editable">
                  <el-option v-for="opt in CASE_TYPE_OPTIONS" :key="opt.value" :label="opt.label" :value="opt.value" />
                </el-select>
              </template>
            </el-table-column>
            <el-table-column label="优先级" width="86">
              <template #default="{ row }">
                <el-select v-model="row.priority" size="small" :disabled="!editable">
                  <el-option v-for="opt in CASE_PRIORITY_OPTIONS" :key="opt.value" :label="opt.label" :value="opt.value" />
                </el-select>
              </template>
            </el-table-column>
            <el-table-column label="前置条件" min-width="140">
              <template #default="{ row }">
                <el-input v-model="row.preconditions" size="small" type="textarea" :autosize="{ minRows: 1, maxRows: 2 }" :disabled="!editable" />
              </template>
            </el-table-column>
            <el-table-column label="步骤（每行：动作 | 预期）" min-width="220">
              <template #default="{ row }">
                <el-input v-model="row.stepText" size="small" type="textarea" :autosize="{ minRows: 2, maxRows: 6 }" :disabled="!editable" />
              </template>
            </el-table-column>
            <el-table-column label="预期结果" min-width="140">
              <template #default="{ row }">
                <el-input v-model="row.expectedResult" size="small" type="textarea" :autosize="{ minRows: 1, maxRows: 2 }" :disabled="!editable" />
              </template>
            </el-table-column>
            <el-table-column label="操作" width="70" fixed="right">
              <template #default="{ $index }">
                <el-button text type="danger" :icon="Delete" :disabled="!editable" @click="drafts.splice($index, 1)" />
              </template>
            </el-table-column>
          </el-table>
          <div v-if="!drafts.length" class="rw-empty">没有用例草稿，可点「手补一条用例」。</div>
        </el-tab-pane>

        <el-tab-pane v-if="run?.parentRunId" label="轮次差异" name="diff">
          <div v-loading="diffLoading">
            <template v-if="diff">
              <div class="rw-diff">
                <div class="rw-group">
                  <div class="rw-group__title">用例（{{ diff.cases.beforeTotal }} → {{ diff.cases.afterTotal }}）</div>
                  <p class="muted">新增 {{ diff.cases.added.length }} · 删除 {{ diff.cases.removed.length }} · 修改 {{ diff.cases.changed.length }} · 未变 {{ diff.cases.unchanged }}</p>
                  <ul class="rw-diff__list">
                    <li v-for="(item, index) in diff.cases.added" :key="`add-${index}`" class="is-add">＋ {{ item.title }}</li>
                    <li v-for="(item, index) in diff.cases.removed" :key="`del-${index}`" class="is-del">－ {{ item.title }}</li>
                    <li v-for="(item, index) in diff.cases.changed" :key="`chg-${index}`" class="is-chg">～ {{ item.title }}（{{ item.fields.join('、') }}）</li>
                  </ul>
                </div>
                <div class="rw-group">
                  <div class="rw-group__title">测试点（{{ diff.testpoints.beforeTotal }} → {{ diff.testpoints.afterTotal }}）</div>
                  <ul class="rw-diff__list">
                    <li v-for="path in diff.testpoints.added" :key="`tp-a-${path}`" class="is-add">＋ {{ path }}</li>
                    <li v-for="path in diff.testpoints.removed" :key="`tp-d-${path}`" class="is-del">－ {{ path }}</li>
                  </ul>
                  <p v-if="!diff.testpoints.added.length && !diff.testpoints.removed.length" class="muted">测试点没有增减。</p>
                </div>
              </div>
            </template>
            <div v-else-if="!diffLoading" class="rw-empty">暂无差异数据。</div>
          </div>
        </el-tab-pane>
      </el-tabs>
    </div>

    <template #footer>
      <div class="rw-footer">
        <div class="rw-footer__left">
          <el-button :icon="RefreshRight" :loading="saving" @click="rerun">带修订重跑</el-button>
          <span v-if="run?.parentRunId" class="muted">上一轮 #{{ run.parentRunId }}</span>
          <template v-if="activeTab === 'items' && plainItems.length">
            <el-button type="primary" :loading="saving" :disabled="!editable" @click="persistItems()">
              保存逐条判定
            </el-button>
          </template>
          <template v-else-if="activeTab === 'questions'">
            <el-button :loading="saving" :disabled="!editable" @click="persistClarifications()">
              保存待确认问题
            </el-button>
            <el-button type="primary" :loading="saving" :disabled="!editable" @click="syncToRequirement">
              保存并同步到需求
            </el-button>
          </template>
          <template v-else-if="activeTab === 'criteria'">
            <el-button :loading="saving" :disabled="!editable" @click="persistClarifications()">
              保存验收标准
            </el-button>
            <el-button type="primary" :loading="saving" :disabled="!editable" @click="syncToRequirement">
              保存并同步到需求
            </el-button>
          </template>
          <template v-else-if="activeTab === 'drafts' && drafts.length">
            <el-button type="primary" :loading="saving" :disabled="!editable" @click="persistDrafts()">
              保存草稿
            </el-button>
          </template>
        </div>
        <div class="rw-footer__right">
          <el-button @click="close">关闭</el-button>
          <el-button
            v-if="editable && run?.reviewStatus === 'pending'"
            type="danger"
            plain
            :loading="saving"
            @click="reject"
          >驳回</el-button>
          <el-button
            v-if="editable && run?.reviewStatus === 'pending'"
            type="success"
            :loading="saving"
            @click="approveAndAdopt"
          >通过并采纳</el-button>
          <el-button
            v-if="editable && run?.reviewStatus === 'approved'"
            type="primary"
            :loading="saving"
            @click="openAdopt"
          >采纳为正式资产</el-button>
        </div>
      </div>
    </template>
  </el-dialog>

  <el-dialog v-model="adoptVisible" title="确认采纳" width="720px" destroy-on-close>
    <div class="rw-adopt">
      <div class="rw-group">
        <div class="rw-group__title">用例（勾选 {{ adoptCases.length }}/{{ drafts.length }} 条）</div>
        <el-checkbox-group v-model="adoptCases" class="rw-adopt__list">
          <el-checkbox v-for="(row, index) in drafts" :key="index" :value="index">
            {{ row.title || `第 ${index + 1} 条（未命名）` }}
            <el-tag size="small" :type="originMeta(row.origin).type" effect="plain">{{ originMeta(row.origin).text }}</el-tag>
          </el-checkbox>
        </el-checkbox-group>
      </div>
      <div class="rw-group">
        <div class="rw-group__title">测试点（勾选 {{ adoptPoints.length }}/{{ leafPaths.length }} 个叶子）</div>
        <el-checkbox-group v-model="adoptPoints" class="rw-adopt__list">
          <el-checkbox v-for="path in leafPaths" :key="path" :value="path">{{ path }}</el-checkbox>
        </el-checkbox-group>
        <p v-if="!leafPaths.length" class="muted">本次运行没有测试点树，只采纳用例。</p>
      </div>
    </div>
    <template #footer>
      <el-button @click="adoptVisible = false">取消</el-button>
      <el-button type="primary" :loading="adoptSaving" @click="confirmAdopt">确认采纳</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Delete, InfoFilled, Plus, RefreshRight } from '@element-plus/icons-vue'
import MarkdownIt from 'markdown-it'
import DOMPurify from 'dompurify'
import { labApi, taskApi } from '@/api'
import { useBadgeStore } from '@/stores/badges'
import { CASE_PRIORITY_OPTIONS, CASE_TYPE_OPTIONS } from '@/constants/enums'
import { useAppStore } from '@/stores/app'
import ReviewItemBar from '@/components/ReviewItemBar.vue'
import type {
  PipelineCaseDraft,
  PipelineCriterion,
  PipelineOpenQuestion,
  PipelineReviewItem,
  PipelineRun,
  PipelineRunDiff,
  TestpointNode,
} from '@/api/types'

interface DraftRow extends PipelineCaseDraft {
  stepText: string
}

/** 本地副本多记一个保存时的判定，用来区分「上轮沿用」与「本轮人工改过」。 */
interface ReviewItemRow extends PipelineReviewItem {
  _savedDecision?: PipelineReviewItem['decision']
}

const DECISIONS = ['pending', 'ok', 'disputed', 'waived'] as const

type TagType = 'primary' | 'success' | 'warning' | 'danger' | 'info'

const props = defineProps<{
  modelValue: boolean
  runId: number | null
  run: PipelineRun | null
}>()
const emit = defineEmits<{
  (event: 'update:modelValue', value: boolean): void
  (event: 'updated', run: PipelineRun): void
  (event: 'rerun', run: PipelineRun): void
}>()

const appStore = useAppStore()
const badgeStore = useBadgeStore()
const loading = ref(false)
const saving = ref(false)
const activeTab = ref<'items' | 'questions' | 'criteria' | 'drafts' | 'diff'>('items')
const current = ref<PipelineRun | null>(null)
const items = ref<ReviewItemRow[]>([])
const questions = ref<PipelineOpenQuestion[]>([])
const criteria = ref<PipelineCriterion[]>([])
const drafts = ref<DraftRow[]>([])
const waiveReason = ref('')
// 打开弹窗时的内容快照，用来判断逐条判定/澄清/草稿是否有未保存修改
const baseline = ref('')
const diff = ref<PipelineRunDiff | null>(null)
const diffLoading = ref(false)
const adoptVisible = ref(false)
const adoptCases = ref<number[]>([])
const adoptPoints = ref<string[]>([])
const adoptSaving = ref(false)

const visible = computed({
  get: () => props.modelValue,
  set: (value: boolean) => emit('update:modelValue', value),
})
const run = computed(() => current.value ?? props.run)
const activeProjectId = computed(() => Number(
  current.value?.projectId ?? props.run?.projectId ?? appStore.currentProjectId ?? 0,
))

/** 所有运行写接口都必须显式携带项目，缺少上下文时不发请求。 */
function requireProjectId(): number {
  if (!activeProjectId.value) throw new Error('缺少项目上下文，无法操作流水线运行')
  return activeProjectId.value
}

// 评审通过但尚未采纳时仍可继续修订条目/草稿；驳回/已采纳/失败/取消才只读
const editable = computed(() => ['awaiting_review', 'approved'].includes(run.value?.status ?? ''))
const readonlyHint = computed(() => {
  switch (run.value?.status) {
    case 'rejected':
      return '已驳回的运行不能再修改审阅结论，可用「带修订重跑」发起新一轮。'
    case 'adopted':
      return '已采纳的运行不再修改审阅结论；需要再调整请用「带修订重跑」发起新一轮。'
    default:
      return '已取消或失败的运行不能修改审阅结论；需要继续请从需求页重新发起。'
  }
})
const gateBlocked = computed(() => {
  const gate = run.value?.gate as { passed?: boolean } | undefined
  return run.value?.status === 'failed' && gate?.passed === false
})
const gateCritical = computed(() => {
  const gate = run.value?.gate as { critical?: string[] } | undefined
  return (gate?.critical ?? []).join('；') || '覆盖门禁未通过'
})
const round = computed(() => run.value?.revisionRound ?? 1)
const revision = computed(() => run.value?.draftRevision)
const plainItems = computed(() => items.value.filter((item) => (item.kind ?? 'item') === 'item'))
// 四类计数从当前条目实时算：人工改了判定立刻反映，不用等保存；
// 重跑沿用的条目单独说明，避免把上一轮的判定当成这一轮的结论。
const summary = computed(() => {
  const counts = { pending: 0, ok: 0, disputed: 0, waived: 0 }
  for (const item of plainItems.value) {
    if (item.decision === 'ok' || item.decision === 'disputed' || item.decision === 'waived') {
      counts[item.decision] += 1
    } else {
      counts.pending += 1
    }
  }
  const saved = run.value?.decisionSummary ?? {}
  return {
    ...counts,
    total: plainItems.value.length,
    decided: plainItems.value.length - counts.pending,
    dirty: DECISIONS.some((key) => (saved[key] ?? 0) !== counts[key]),
    fromParent: plainItems.value.filter((item) => item.inheritedFrom).length,
    carried: plainItems.value.filter((item) => (
      item.inheritedFrom
      && item.decidedInherited
      && item.decision !== 'pending'
      && item.decision === (item._savedDecision ?? 'pending')
    )).length,
  }
})
const pendingQuestions = computed(() => questions.value.filter(
  (row) => row.status !== 'clarified' && row.status !== 'ignored',
).length)
/** 当前编辑态快照：任一字段变化即视为有未保存修改。 */
function stateSignature(): string {
  return JSON.stringify({
    items: items.value.map((row) => [row.id, row.decision ?? 'pending', row.note ?? '']),
    questions: questions.value.map((row) => [row.id ?? '', row.question ?? '', row.answer ?? '', row.status ?? '']),
    criteria: criteria.value.map((row) => [row.id ?? '', row.text ?? '', row.checked ?? false]),
    drafts: drafts.value.map((row) => [
      row._baselineTitle ?? '', row.title ?? '', row.caseType ?? '', row.priority ?? '',
      row.preconditions ?? '', row.stepText ?? '', row.expectedResult ?? '',
    ]),
  })
}
const hasUnsaved = computed(() => baseline.value !== '' && stateSignature() !== baseline.value)
const itemGroups = computed(() => {
  const groups: Array<{ dimension: string; items: PipelineReviewItem[] }> = []
  for (const item of plainItems.value) {
    const dimension = item.dimension || '评审结论'
    let group = groups.find((entry) => entry.dimension === dimension)
    if (!group) {
      group = { dimension, items: [] }
      groups.push(group)
    }
    group.items.push(item)
  }
  return groups
})
const leafPaths = computed(() => {
  const artifact = run.value?.artifacts?.find((item) => item.artifactType === 'testpoints')
  const tree = artifact?.payload as TestpointNode | undefined
  return tree ? collectLeafPaths(tree) : []
})

function statusMeta(): { text: string; type: TagType } {
  switch (run.value?.status) {
    case 'running':
      return { text: '运行中', type: 'warning' }
    case 'awaiting_review':
      return { text: '待审核', type: 'primary' }
    case 'approved':
      return { text: '评审通过', type: 'success' }
    case 'rejected':
      return { text: '评审驳回', type: 'danger' }
    case 'adopted':
      return { text: '已采纳', type: 'success' }
    case 'failed':
      return { text: '失败', type: 'danger' }
    case 'cancelled':
      return { text: '已取消', type: 'info' }
    default:
      return { text: '未知', type: 'info' }
  }
}

function reviewMeta(): { text: string; type: TagType } {
  switch (run.value?.reviewStatus) {
    case 'approved':
      return { text: '评审通过', type: 'success' }
    case 'rejected':
      return { text: '评审驳回', type: 'danger' }
    default:
      return { text: '待评审', type: 'info' }
  }
}

// 评审正文里的 **加粗**、`代码` 等行内语法要按 Markdown 渲染，不能把符号直接甩给用户
const md = new MarkdownIt({ html: false, breaks: true, linkify: true })

function renderInline(text?: string): string {
  return DOMPurify.sanitize(md.renderInline(String(text || '')))
}

function stripCheckboxPrefix(text?: string): string {
  return String(text || '').replace(/^(?:\[[ xX]\]|☐|☑)\s*/, '')
}

function originMeta(origin?: string): { text: string; type: TagType } {
  if (origin === 'manual') return { text: '人工补', type: 'success' }
  if (origin === 'ai_edited') return { text: '已修订', type: 'warning' }
  return { text: 'AI', type: 'info' }
}

function collectLeafPaths(node: TestpointNode, prefix = ''): string[] {
  const name = String(node.name || '').trim()
  if (!name) return []
  const path = prefix ? `${prefix}/${name}` : name
  const children = (node.children ?? []).filter((child) => String(child?.name || '').trim())
  if (!children.length) return [path]
  return children.flatMap((child) => collectLeafPaths(child, path))
}

function stepsToText(steps: PipelineCaseDraft['steps'] | undefined): string {
  return (steps ?? []).map((step) => `${step.action ?? ''} | ${step.expected ?? ''}`).join('\n')
}

function textToSteps(text: string): PipelineCaseDraft['steps'] {
  return text
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => {
      const [action, expected] = line.split('|')
      return { action: (action ?? '').trim(), expected: (expected ?? '').trim() }
    })
}

function draftPayloadOf(detail: PipelineRun): PipelineCaseDraft[] {
  const artifact = detail.artifacts?.find((entry) => entry.artifactType === 'case_drafts')
  return Array.isArray(artifact?.payload) ? (artifact?.payload as PipelineCaseDraft[]) : []
}

/** 只填充本地状态，不通知父组件（打开详情时避免触发列表刷新循环）。 */
function fillState(detail: PipelineRun): void {
  current.value = detail
  items.value = (detail.reviewItems ?? []).map((item) => ({
    ...item,
    _savedDecision: item.decision ?? 'pending',
  }))
  questions.value = (detail.openQuestions ?? []).map((row) => ({ ...row }))
  criteria.value = (detail.acceptanceCriteria ?? []).map((row) => ({
    ...row,
    text: stripCheckboxPrefix(row.text),
  }))
  drafts.value = draftPayloadOf(detail).map((draft) => ({
    ...draft,
    // 记下 AI 原始标题：用户改标题后仍能认亲，服务端才会判成 ai_edited 而不是纯人工
    _baselineTitle: draft._baselineTitle ?? draft.title,
    stepText: stepsToText(draft.steps),
  }))
  diff.value = null
  baseline.value = stateSignature()
}

function applyRun(detail: PipelineRun): void {
  fillState(detail)
  emit('updated', detail)
}

async function hydrate(): Promise<void> {
  if (!props.runId) return
  loading.value = true
  try {
    const projectId = activeProjectId.value
    if (!projectId) {
      ElMessage.error('缺少项目上下文，无法加载运行详情')
      return
    }
    fillState(await labApi.pipelineRun(props.runId, projectId))
    activeTab.value = 'items'
    waiveReason.value = ''
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '加载运行详情失败')
  } finally {
    loading.value = false
  }
}

watch(() => props.modelValue, (value) => {
  if (value) void hydrate()
})
// 带修订重跑后同一弹窗切到新运行，runId 变了要重载，不能等再次打开
watch(() => props.runId, (runId) => {
  if (props.modelValue && runId) void hydrate()
})
watch(activeTab, (tab) => {
  if (tab === 'diff') void loadDiff()
})

async function loadDiff(): Promise<void> {
  if (!run.value?.parentRunId || diff.value) return
  diffLoading.value = true
  try {
    diff.value = await labApi.pipelineDiff(
      run.value.id, requireProjectId(), run.value.parentRunId,
    )
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '加载两轮差异失败')
  } finally {
    diffLoading.value = false
  }
}

async function persistItems(silent = false): Promise<boolean> {
  if (!run.value) return false
  saving.value = true
  try {
    const detail = await labApi.savePipelineReviewItems(
      run.value.id,
      requireProjectId(),
      items.value.map((item) => ({
        id: item.id,
        decision: item.decision,
        note: item.note ?? '',
      })),
    )
    applyRun(detail)
    if (!silent) ElMessage.success('逐条判定已保存')
    return true
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '保存逐条判定失败')
    return false
  } finally {
    saving.value = false
  }
}

async function persistClarifications(silent = false): Promise<boolean> {
  if (!run.value) return false
  saving.value = true
  try {
    const detail = await labApi.savePipelineClarifications(run.value.id, requireProjectId(), {
      questions: questions.value.map((row) => ({ ...row })),
      criteria: criteria.value.map((row) => ({ ...row })),
    })
    applyRun(detail)
    if (!silent) ElMessage.success('澄清与验收标准已保存')
    return true
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '保存澄清失败')
    return false
  } finally {
    saving.value = false
  }
}

async function syncToRequirement(): Promise<void> {
  if (!run.value) return
  if (!(await persistClarifications(true))) return
  saving.value = true
  try {
    applyRun(await labApi.syncPipelineClarifications(run.value.id, requireProjectId()))
    ElMessage.success('已把澄清与验收标准回写需求正文')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '同步到需求失败')
  } finally {
    saving.value = false
  }
}

function validateDrafts(): boolean {
  if (!drafts.value.length) {
    ElMessage.warning('至少保留一条用例草稿')
    return false
  }
  const empty = drafts.value.findIndex((row) => !row.title.trim())
  if (empty >= 0) {
    ElMessage.warning(`第 ${empty + 1} 条用例标题为空，请补充或删除`)
    return false
  }
  return true
}

function draftRowsToPayload(): PipelineCaseDraft[] {
  return drafts.value.map((row) => ({
    title: row.title.trim(),
    caseType: row.caseType,
    priority: row.priority,
    preconditions: row.preconditions,
    steps: textToSteps(row.stepText),
    expectedResult: row.expectedResult,
    tags: row.tags,
    origin: row.origin,
    ...(row._baselineTitle ? { _baselineTitle: row._baselineTitle } : {}),
  }))
}

async function persistDrafts(silent = false): Promise<boolean> {
  if (!run.value) return false
  if (!validateDrafts()) return false
  saving.value = true
  try {
    const detail = await labApi.savePipelineDrafts(
      run.value.id, requireProjectId(), draftRowsToPayload(),
    )
    applyRun(detail)
    if (!silent) ElMessage.success('用例草稿已保存')
    return true
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '保存用例草稿失败')
    return false
  } finally {
    saving.value = false
  }
}

function resetItemDecision(item: PipelineReviewItem): void {
  item.decision = 'pending'
  item.note = ''
}

function addQuestion(): void {
  questions.value.push({
    id: '',
    question: '',
    status: 'pending',
    answer: '',
    source: 'manual',
    dimension: '人工补充',
  })
}

function addCriterion(): void {
  criteria.value.push({
    id: '',
    text: '',
    checked: true,
    source: 'manual',
    alreadyCovered: false,
    synced: false,
  })
}

function addDraft(): void {
  drafts.value.push({
    title: '',
    caseType: 'functional',
    priority: 'P2',
    preconditions: '',
    steps: [],
    stepText: '',
    expectedResult: '',
    tags: '',
    origin: 'manual',
  })
}

async function waive(): Promise<void> {
  if (!run.value) return
  const reason = waiveReason.value.trim()
  if (!reason) {
    ElMessage.warning('请填写豁免理由')
    return
  }
  saving.value = true
  try {
    applyRun(await labApi.waivePipelineGate(run.value.id, requireProjectId(), reason))
    waiveReason.value = ''
    activeTab.value = 'items'
    ElMessage.success('已豁免并转入人工审核')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '豁免失败')
  } finally {
    saving.value = false
  }
}

async function reject(): Promise<void> {
  if (!run.value) return
  try {
    const { value } = await ElMessageBox.prompt('填写驳回意见（写清要改什么）', '评审驳回', {
      confirmButtonText: '驳回',
      cancelButtonText: '取消',
      inputPlaceholder: '例如：缺少边界与异常用例',
      inputValidator: (text: string) => (text.trim() ? true : '请填写驳回意见'),
    })
    saving.value = true
    applyRun(await labApi.reviewPipelineRun(run.value.id, requireProjectId(), {
      decision: 'rejected',
      comment: value,
    }))
    ElMessage.success('已驳回')
  } catch (err) {
    if (err !== 'cancel') ElMessage.error(err instanceof Error ? err.message : '驳回失败')
  } finally {
    saving.value = false
  }
}

function openAdopt(): void {
  adoptCases.value = drafts.value.map((_, index) => index)
  adoptPoints.value = [...leafPaths.value]
  adoptVisible.value = true
}

async function approveAndAdopt(): Promise<void> {
  if (!run.value) return
  if (!(await persistItems(true))) return
  if (!(await persistDrafts(true))) return
  if (run.value?.reviewStatus === 'pending') {
    saving.value = true
    try {
      applyRun(await labApi.reviewPipelineRun(run.value.id, requireProjectId(), {
        decision: 'approved',
      }))
    } catch (err) {
      ElMessage.error(err instanceof Error ? err.message : '评审通过失败')
      return
    } finally {
      saving.value = false
    }
  }
  openAdopt()
}

async function confirmAdopt(): Promise<void> {
  if (!run.value) return
  if (!adoptCases.value.length) {
    ElMessage.warning('至少勾选一条用例')
    return
  }
  adoptSaving.value = true
  try {
    if (!(await persistDrafts(true))) return
    const detail = await labApi.adoptPipelineRun(run.value.id, requireProjectId(), {
      caseIndexes: [...adoptCases.value].sort((left, right) => left - right),
      ...(adoptPoints.value.length ? { testpointKeys: [...adoptPoints.value] } : {}),
    })
    applyRun(detail)
    adoptVisible.value = false
    // 采纳新建了正式用例，导航角标（cases 分区）立即重算
    void badgeStore.load()
    ElMessage.success(`已采纳 ${detail.adopted?.casesCreated ?? 0} 条用例`)
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '采纳失败')
  } finally {
    adoptSaving.value = false
  }
}

async function rerun(): Promise<void> {
  if (!run.value) return
  try {
    await ElMessageBox.confirm(
      '将基于同一需求新起一轮，默认沿用本轮评审结论与逐条判定，只重跑测试点与用例生成。',
      '带修订重跑',
      { confirmButtonText: '开始重跑', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  saving.value = true
  try {
    const resp = await labApi.rerunPipelineRun(run.value.id, requireProjectId(), {
      reuseRevisions: true,
      async: true,
    })
    const detail = 'queued' in resp
      ? await waitRerunTask(Number(resp.task.id), requireProjectId())
      : resp
    if (!detail) {
      return
    }
    emit('rerun', detail)
    forceClose()
    ElMessage.success(`已发起第 ${detail.revisionRound ?? 2} 轮`)
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '重跑失败')
  } finally {
    saving.value = false
  }
}

/** 轮询重跑任务：成功后返回新运行详情，失败/取消提示后返回 null。 */
async function waitRerunTask(taskId: number, projectId: number): Promise<PipelineRun | null> {
  for (;;) {
    const task = await taskApi.get(taskId)
    if (['success', 'failed', 'cancelled'].includes(task.status)) {
      if (task.status !== 'success') {
        ElMessage.error(
          task.status === 'cancelled' ? '重跑已取消' : (task.errorMessage || '重跑失败'),
        )
        return null
      }
      const runId = Number((task.result as { runId?: number } | undefined)?.runId || 0)
      if (!runId) {
        ElMessage.error('任务完成但没有回传流水线运行号')
        return null
      }
      return labApi.pipelineRun(runId, projectId)
    }
    await new Promise((resolve) => setTimeout(resolve, 1500))
  }
}

/** 关闭前拦截：有未保存修改时二次确认，避免逐条判定/澄清/草稿被直接丢弃。 */
async function handleClose(done: () => void): Promise<void> {
  if (!hasUnsaved.value) {
    done()
    return
  }
  try {
    await ElMessageBox.confirm(
      '逐条判定、澄清或用例草稿还有未保存的修改，关闭后这些修改会丢失。',
      '有未保存的修改',
      {
        confirmButtonText: '仍要关闭',
        cancelButtonText: '继续编辑',
        type: 'warning',
      },
    )
  } catch {
    return
  }
  done()
}

/** 内部流程已自行处理保存/重跑，直接关闭不再弹确认。 */
function forceClose(): void {
  visible.value = false
}

function close(): void {
  void handleClose(forceClose)
}
</script>

<style scoped>
.rw-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.rw-head__main,
.rw-head__right {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.rw-title {
  font-size: 16px;
  font-weight: 600;
}
.rw-chip {
  font-size: 12px;
  padding: 2px 8px;
  border-radius: 10px;
  color: var(--el-text-color-regular);
  background: var(--el-fill-color-light);
}
.rw-chip--ok { color: var(--el-color-success); background: var(--el-color-success-light-9); }
.rw-chip--warn { color: var(--el-color-warning); background: var(--el-color-warning-light-9); }
.rw-chip--waived { color: var(--el-color-info); background: var(--el-color-info-light-9); }
.rw-help {
  font-size: 14px;
  color: var(--el-text-color-secondary);
  cursor: help;
}
.rw-body {
  max-height: calc(100vh - 168px);
  overflow: auto;
  padding-right: 4px;
}
.rw-block {
  margin-bottom: 12px;
}
.rw-gate {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  margin-top: 8px;
}
.rw-group {
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;
  padding: 10px 12px;
  margin-bottom: 12px;
  background: var(--el-bg-color);
}
.rw-group__title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  font-weight: 600;
  margin-bottom: 10px;
}
.rw-group__count {
  color: var(--el-text-color-secondary);
  font-size: 12px;
  font-weight: 400;
}
.rw-item {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 12px 14px;
  border: 1px solid var(--el-border-color-lighter);
  border-left: 3px solid var(--el-border-color);
  border-radius: 8px;
  background: var(--el-bg-color);
}
.rw-item + .rw-item { margin-top: 8px; }
.rw-item.is-ok { border-left-color: var(--el-color-success); }
.rw-item.is-disputed { border-left-color: var(--el-color-warning); }
.rw-item.is-waived { border-left-color: var(--el-color-info); }
.rw-item__bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.rw-item__id {
  color: var(--el-text-color-secondary);
  background: var(--el-fill-color-light);
  border-radius: 10px;
  padding: 1px 8px;
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}
.rw-item__actions {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.rw-item__text {
  line-height: 1.75;
  word-break: break-word;
  color: var(--el-text-color-primary);
}
.rw-item__text :deep(p) {
  margin: 0 0 6px;
}
.rw-item__text :deep(p:last-child) {
  margin-bottom: 0;
}
.rw-item__text :deep(strong) {
  font-weight: 600;
  color: var(--el-text-color-primary);
}
.rw-item__text :deep(code) {
  padding: 1px 5px;
  border-radius: 4px;
  background: var(--el-fill-color-light);
  color: var(--el-text-color-primary);
  font-family: var(--el-font-family-mono);
  font-size: 0.92em;
}
.rw-row {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 10px 4px;
  border-top: 1px dashed var(--el-border-color-lighter);
}
.rw-row__main {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}
.rw-row__side {
  display: flex;
  align-items: center;
  gap: 8px;
}
.rw-row__tags {
  display: flex;
  gap: 6px;
}
.rw-toolbar {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}
.rw-empty {
  color: var(--el-text-color-secondary);
  text-align: center;
  padding: 28px 12px;
}
.rw-table {
  margin-bottom: 8px;
}
.rw-diff {
  display: grid;
  gap: 12px;
}
.rw-diff__list {
  margin: 6px 0 0;
  padding-left: 0;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.rw-diff__list .is-add { color: var(--el-color-success); }
.rw-diff__list .is-del { color: var(--el-color-danger); }
.rw-diff__list .is-chg { color: var(--el-color-warning); }
.rw-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.rw-footer__left,
.rw-footer__right {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.rw-adopt {
  display: grid;
  gap: 12px;
  max-height: 60vh;
  overflow: auto;
}
.rw-adopt__list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-height: 220px;
  overflow: auto;
  padding: 4px;
}
.muted {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
</style>
