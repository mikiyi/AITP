<template>
  <div class="page">
    <div class="page-header">
      <h2 class="page-title">需求</h2>
      <div class="toolbar" style="margin: 0">
        <ProjectSwitcher />
        <BaseExportMenu :resolve-url="resolveExportUrl" />
        <el-button :icon="Upload" @click="openImport">文档批量导入</el-button>
        <el-button type="primary" :icon="Plus" @click="openCreate">新建需求</el-button>
      </div>
    </div>

    <div class="panel panel-pad">
      <BaseProTable
        ref="tableRef"
        :columns="columns"
        :fetcher="fetcher"
        :search-fields="searchFields"
        :extra-query="extraQuery"
        selectable
        sync-query
        @row-click="openEdit"
      >
        <template #batch="{ rows }">
          <el-dropdown trigger="click" @command="(v: unknown) => batchUpdate(rows, { priority: v })">
            <el-button size="small" :loading="batchUpdating">改优先级</el-button>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item v-for="p in CASE_PRIORITY_OPTIONS" :key="p.value" :command="p.value">
                  {{ p.label }}
                </el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
          <el-dropdown trigger="click" @command="(v: unknown) => batchUpdate(rows, { status: v })">
            <el-button size="small" :loading="batchUpdating">改状态</el-button>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item v-for="item in requirementStatusOptions" :key="item.value" :command="item.value">
                  {{ item.label }}
                </el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
          <el-dropdown trigger="click" @command="(v: unknown) => batchUpdate(rows, { versionId: v })">
            <el-button size="small" :loading="batchUpdating">改版本</el-button>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item v-for="opt in versionOptions" :key="opt.value" :command="opt.value">
                  {{ opt.label }}
                </el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
          <el-button size="small" type="danger" plain :loading="batchRemoving" @click="batchRemove(rows)">
            批量删除
          </el-button>
        </template>
        <template #priority="{ row }">
          <el-tag :type="priorityTag(row.priority)" size="small" effect="plain">{{ row.priority }}</el-tag>
        </template>
        <template #status="{ row }">
          <el-tag size="small" effect="plain">{{ statusLabel(row.status) }}</el-tag>
        </template>
        <template #actions="{ row }">
          <el-button link type="primary" @click.stop="openEdit(row)">编辑</el-button>
          <el-button link type="warning" @click.stop="openPipeline(row)">流水线增补</el-button>
          <el-button link type="success" @click.stop="openKnowledge(row)">加入知识库</el-button>
          <el-button link type="danger" @click.stop="remove(row)">删除</el-button>
        </template>
      </BaseProTable>
    </div>

    <el-dialog
      v-model="dialogVisible"
      :title="editing ? '编辑需求' : '新建需求'"
      width="640px"
      :before-close="(done: () => void) => requestClose(done)"
    >
      <el-form :model="form" label-width="80px">
        <el-form-item label="标题" required>
          <el-input v-model="form.title" placeholder="例如 手机号+验证码登录" />
        </el-form-item>
        <el-form-item label="项目">
          <el-select v-model="form.projectId" placeholder="选择项目" clearable @change="onProjectChange">
            <el-option
              v-for="item in appStore.projects"
              :key="item.id"
              :label="item.name"
              :value="item.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="版本">
          <el-select v-model="form.versionId" placeholder="选择版本" clearable style="width: 100%">
            <el-option v-for="item in formVersionOptions" :key="item.value" :label="item.label" :value="item.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="优先级">
          <el-select v-model="form.priority">
            <el-option v-for="p in CASE_PRIORITY_OPTIONS" :key="p.value" :label="p.label" :value="p.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="状态">
          <el-select v-model="form.status">
            <el-option
              v-for="item in requirementStatusOptions"
              :key="item.value"
              :label="item.label"
              :value="item.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="来源">
          <el-input v-model="form.source" placeholder="例如 客户访谈 / 需求文档" />
        </el-form-item>
        <el-form-item label="内容">
          <el-input v-model="form.content" type="textarea" :rows="8" placeholder="粘贴需求原文" />
        </el-form-item>
        <el-form-item label="附件">
          <AttachmentManager
            ref="reqAttachmentRef"
            owner-type="requirement"
            :owner-id="editing?.id ?? null"
            title="需求附件"
            hint="上传需求相关的文档、截图或图片；新建时先选文件，保存后自动上传到该需求。支持多文件，单个 ≤ 32MB。"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="requestClose()">取消</el-button>
        <el-button type="primary" :loading="saving" @click="save">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="importVisible"
      title="文档批量拆分导入"
      width="880px"
      class="req-import-dialog"
      @closed="onImportClosed"
    >
      <el-alert
        type="info"
        :closable="false"
        show-icon
        title="AI 只产出拆分建议，勾选后才落库；同一文档重复导入时，已采纳的条目会自动跳过"
      />
      <el-form label-width="92px" class="req-import-form">
        <el-form-item label="需求文档">
          <el-input
            v-model="importForm.text"
            class="req-import-text"
            type="textarea"
            :rows="8"
            placeholder="粘贴需求文档正文，或先上传 Word / Excel / PDF / Markdown 自动抽取文本"
          />
          <div class="req-import-actions">
            <AiAttachmentInput
              ref="importAttachmentRef"
              v-model:attachment-ids="importAttachmentIds"
              @document="onImportDocument"
            />
            <span v-if="importForm.fileName" class="req-import-file">已载入：{{ importForm.fileName }}</span>
          </div>
        </el-form-item>
        <el-form-item label="最多拆几条">
          <el-input-number v-model="importForm.maxItems" :min="1" :max="50" />
        </el-form-item>
        <el-form-item label="版本">
          <el-select v-model="importForm.versionId" clearable placeholder="采纳时写入该版本（可选）" style="width: 100%">
            <el-option v-for="opt in versionOptions" :key="opt.value" :label="opt.label" :value="opt.value" />
          </el-select>
        </el-form-item>
      </el-form>

      <el-alert
        v-if="importMessage"
        class="req-import-msg"
        :type="importError ? 'error' : importResult && !importResult.generated ? 'warning' : 'success'"
        :closable="false"
        :title="importMessage"
      />

      <el-table
        v-if="importRows.length"
        :data="importRows"
        row-key="title"
        class="req-import-table"
        @selection-change="onImportSelection"
      >
        <el-table-column type="selection" width="44" />
        <el-table-column prop="title" label="需求标题" min-width="180" />
        <el-table-column prop="description" label="描述" min-width="240" show-overflow-tooltip />
        <el-table-column prop="modulePath" label="建议功能点" width="150" show-overflow-tooltip />
        <el-table-column prop="priority" label="优先级" width="80" />
      </el-table>

      <template #footer>
        <el-button @click="importVisible = false">取消</el-button>
        <el-button type="primary" :loading="importSplitting" @click="runSplit">
          {{ importRows.length || importResult ? '重新拆分' : '开始拆分' }}
        </el-button>
        <el-button
          type="success"
          :loading="importAdopting"
          :disabled="!canAdopt"
          @click="confirmImportAdopt"
        >
          采纳 {{ importSelection.length }} 条
        </el-button>
      </template>
    </el-dialog>
  </div>

  <el-dialog v-model="pipelineVisible" title="来自流水线的澄清与验收标准" width="760px">
    <p class="muted">
      这些增补项由「需求→用例流水线」的人工审阅写入需求正文，正文里带「运行 #id」小节可追溯。
    </p>
    <el-table v-loading="pipelineLoading" :data="pipelineSyncedRows" size="small" border>
      <el-table-column label="运行" width="120">
        <template #default="{ row }">
          #{{ row.id }}
          <el-tag v-if="(row.revisionRound ?? 1) > 1" size="small" type="info" effect="plain">
            第 {{ row.revisionRound }} 轮
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="同步时间" width="170">
        <template #default="{ row }">{{ dateTimeText(row.clarificationSync?.syncedAt) }}</template>
      </el-table-column>
      <el-table-column label="增补内容" min-width="200">
        <template #default="{ row }">
          澄清 {{ row.clarificationSync?.questions ?? 0 }} 条 · 验收标准 {{ row.clarificationSync?.criteria ?? 0 }} 条
        </template>
      </el-table-column>
      <el-table-column label="操作" width="110">
        <template #default="{ row }">
          <el-button link type="primary" @click="goPipeline(row)">查看运行</el-button>
        </template>
      </el-table-column>
    </el-table>
    <el-alert
      v-if="!pipelineLoading && !pipelineSyncedRows.length"
      type="info"
      :closable="false"
      show-icon
      title="这个需求还没有流水线回写的澄清或验收标准"
    />
    <template #footer>
      <el-button @click="pipelineVisible = false">关闭</el-button>
    </template>
  </el-dialog>

    <AddToKnowledgeDialog
      v-model="knowledgeVisible"
      :title="knowledgePayload.title"
      :content="knowledgePayload.content"
      ref-type="requirement"
      :ref-id="knowledgePayload.refId"
      :ref-label="knowledgePayload.refLabel"
    />
</template>

<script setup lang="ts">
import { computed, onActivated, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus, Upload } from '@element-plus/icons-vue'
import BaseProTable, { type ColumnDef, type SearchField, type TableExpose } from '@/components/BaseProTable.vue'
import BaseExportMenu from '@/components/BaseExportMenu.vue'
import AddToKnowledgeDialog from '@/components/AddToKnowledgeDialog.vue'
import AiAttachmentInput from '@/components/AiAttachmentInput.vue'
import AttachmentManager from '@/components/AttachmentManager.vue'
import ProjectSwitcher from '@/components/ProjectSwitcher.vue'
import { labApi, projectVersionApi, requirementApi } from '@/api'
import { CASE_PRIORITY_OPTIONS } from '@/constants/enums'
import type {
  DocumentAttachment,
  PipelineRun,
  Requirement,
  RequirementImportItem,
  RequirementImportSplit,
} from '@/api/types'
import { useProjectScope } from '@/composables/useProjectScope'
import { useProjectExtraQuery, useProjectVersionOptions } from '@/composables/useProjectOptions'
import { useDirtyGuard } from '@/composables/useDirtyGuard'
import { dateTimeText } from '@/utils/format'
import { useAppStore } from '@/stores/app'

const appStore = useAppStore()
const router = useRouter()

// ---------------- 流水线回写的澄清/验收标准 ----------------

const pipelineVisible = ref(false)
const pipelineLoading = ref(false)
const pipelineRows = ref<PipelineRun[]>([])
const pipelineTarget = ref<Requirement | null>(null)

const pipelineSyncedRows = computed(() => pipelineRows.value)

async function openPipeline(requirement: Requirement): Promise<void> {
  pipelineTarget.value = requirement
  pipelineVisible.value = true
  pipelineLoading.value = true
  pipelineRows.value = []
  try {
    const projectId = appStore.currentProjectId
    if (!projectId) return
    // 过滤下推到数据库，total 只统计已回写运行；再按过滤后的 total 翻页，
    // 既不会被大量未回写运行拖慢，也不会在已回写记录超过 5000 条时截断。
    const all: PipelineRun[] = []
    const pageSize = 100
    let pageNum = 1
    let total = 0
    do {
      const result = await labApi.pipelineRuns(projectId, {
        requirementId: requirement.id,
        clarificationSynced: true,
        pageNum,
        pageSize,
      })
      const batch = result.list ?? []
      if (!batch.length) break
      all.push(...batch)
      total = Number(result.total ?? all.length)
      pageNum += 1
    } while (all.length < total)
    pipelineRows.value = all
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '加载流水线运行失败')
  } finally {
    pipelineLoading.value = false
  }
}

async function goPipeline(run: PipelineRun): Promise<void> {
  pipelineVisible.value = false
  await router.push({
    path: '/lab/pipeline',
    query: {
      ...(pipelineTarget.value ? { requirementId: String(pipelineTarget.value.id) } : {}),
      runId: String(run.id),
      mode: 'requirement',
    },
  })
}

/** 列表只展示本页当前项目的需求。 */
const extraQuery = useProjectExtraQuery()

/** 列表筛选用的版本清单，跟随本页当前项目。 */
const { versionOptions, loadVersionOptions } = useProjectVersionOptions()

const knowledgeVisible = ref(false)
const knowledgePayload = reactive({
  title: '',
  content: '',
  refId: null as number | null,
  refLabel: '',
})

function openKnowledge(row: Requirement): void {
  knowledgePayload.title = row.title
  knowledgePayload.content = [`# ${row.title}`, row.content].filter(Boolean).join('\n\n')
  knowledgePayload.refId = Number(row.id)
  knowledgePayload.refLabel = row.title
  knowledgeVisible.value = true
}
const tableRef = ref<TableExpose | null>(null)

const requirementStatusOptions = [
  { label: '草稿', value: 'draft' },
  { label: '评审中', value: 'reviewing' },
  { label: '已通过', value: 'approved' },
  { label: '已实现', value: 'implemented' },
  { label: '已否决', value: 'rejected' },
]

const columns: ColumnDef[] = [
  { prop: 'reqNo', label: '编号', width: 110, sortable: true, sortProp: 'req_no' },
  { prop: 'title', label: '标题', minWidth: 180, sortable: true, sortProp: 'title' },
  { prop: 'priority', label: '优先级', width: 90, slot: 'priority', sortable: true, sortProp: 'priority' },
  { prop: 'status', label: '状态', width: 100, slot: 'status', sortable: true, sortProp: 'status' },
  { prop: 'versionCode', label: '版本号', width: 110 },
  { prop: 'versionName', label: '版本名称', width: 130 },
  { prop: 'source', label: '来源', width: 120 },
  { prop: 'updatedAt', label: '更新时间', width: 170, sortable: true, sortProp: 'updated_at' },
  { prop: 'id', label: '操作', width: 210, slot: 'actions' },
]

const searchFields = computed<SearchField[]>(() => [
  { prop: 'keyword', label: '标题 / 编号' },
  { prop: 'status', label: '状态', type: 'select', options: requirementStatusOptions },
  { prop: 'priority', label: '优先级', type: 'select', options: CASE_PRIORITY_OPTIONS.map((p) => ({ label: p.label, value: p.value })) },
  { prop: 'versionId', label: '版本', type: 'select', options: versionOptions.value },
])

useProjectScope({
  load: () => void loadVersionOptions(),
  // 旧项目的版本筛选在新项目里不存在，留着会把列表筛成空。
  resetScopedFilters: () => tableRef.value?.clearFilter('versionId'),
})

function fetcher(query: Record<string, unknown>) {
  return requirementApi.list(query)
}

function resolveExportUrl(format: string): string {
  return requirementApi.exportUrl({
    format,
    projectId: appStore.currentProjectId,
    ...tableRef.value?.filterQuery(),
  })
}

const dialogVisible = ref(false)
const saving = ref(false)
const editing = ref<Requirement | null>(null)
const form = reactive({
  title: '',
  content: '',
  projectId: null as number | null,
  versionId: null as number | null,
  priority: 'P1',
  status: 'draft',
  source: '',
})
/** 弹窗打开时的表单+待上传附件快照：关闭前比对，防止误点遮罩/取消丢输入。 */
const formBaseline = ref('')
function formSnapshot(): string {
  return JSON.stringify({
    form: { ...form },
    pending: reqAttachmentRef.value?.pendingCount ?? 0,
  })
}
const { confirmDiscard } = useDirtyGuard(() => formSnapshot() !== formBaseline.value)

async function requestClose(done?: () => void): Promise<void> {
  if (!(await confirmDiscard())) return
  if (done) {
    done()
  } else {
    dialogVisible.value = false
  }
}

/** 表单里的版本下拉跟随表单中选的项目。 */
const formVersionOptions = ref<Array<{ label: string; value: number }>>([])
const formVersionProjectId = ref<number | null>(null)

async function loadFormVersionOptions(pid: number | null): Promise<void> {
  if (!pid) {
    formVersionOptions.value = []
    formVersionProjectId.value = null
    return
  }
  formVersionProjectId.value = pid
  try {
    const result = await projectVersionApi.list(pid)
    if (formVersionProjectId.value === pid) {
      formVersionOptions.value = result.list.map((v) => ({
        label: v.versionCode,
        value: v.id as number,
      }))
    }
  } catch {
    formVersionOptions.value = []
  }
}

watch(() => form.projectId, (pid) => void loadFormVersionOptions(pid), { immediate: true })

// keep-alive 缓存下返回本页不会重新挂载：版本管理页新增的版本要靠激活时重拉
let formVersionActivated = false
onActivated(() => {
  if (!formVersionActivated) {
    formVersionActivated = true
    return
  }
  void loadFormVersionOptions(form.projectId ?? null)
})

/** 表单里换了项目，版本必须跟着换，否则会挂到别的项目的版本上。 */
function onProjectChange(): void {
  form.versionId = null
}

function priorityTag(priority: string): 'danger' | 'warning' | 'info' | 'primary' {
  if (priority === 'P0') {
    return 'danger'
  }
  if (priority === 'P1') {
    return 'warning'
  }
  if (priority === 'P2') {
    return 'info'
  }
  return 'primary'
}

function statusLabel(status: string): string {
  const map: Record<string, string> = {
    draft: '草稿',
    reviewing: '评审中',
    approved: '已通过',
    implemented: '已实现',
    rejected: '已否决',
  }
  return map[status] ?? status
}

function openCreate(): void {
  editing.value = null
  const fq = tableRef.value?.filterQuery() ?? {}
  Object.assign(form, {
    title: '',
    content: '',
    projectId: appStore.currentProjectId,
    // 列表正按版本筛选时，新建的需求直接挂到该版本下，保存后不会从列表里消失。
    versionId: fq.versionId ? Number(fq.versionId) : null,
    priority: 'P1',
    status: 'draft',
    source: '',
  })
  formBaseline.value = formSnapshot()
  dialogVisible.value = true
}

function openEdit(row: Requirement): void {
  editing.value = row
  Object.assign(form, {
    title: row.title ?? '',
    content: row.content ?? '',
    projectId: row.projectId ?? null,
    versionId: row.versionId ?? null,
    priority: row.priority ?? 'P1',
    status: row.status ?? 'draft',
    source: row.source ?? '',
  })
  formBaseline.value = formSnapshot()
  dialogVisible.value = true
}

async function save(): Promise<void> {
  if (!form.title.trim()) {
    ElMessage.warning('标题为必填项')
    return
  }
  saving.value = true
  try {
    const payload = { ...form, projectId: form.projectId ?? undefined }
    let requirementId = editing.value?.id ?? 0
    if (editing.value) {
      await requirementApi.update(editing.value.id, payload)
    } else {
      const created = await requirementApi.create(payload)
      requirementId = Number(created.id ?? 0)
    }
    // 需求落库拿到 id 后，再把新建时选中的附件统一挂到该需求上
    if (requirementId > 0) {
      await reqAttachmentRef.value?.flush(requirementId)
    }
    ElMessage.success('保存成功')
    dialogVisible.value = false
    tableRef.value?.reload()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '保存失败')
  } finally {
    saving.value = false
  }
}

async function remove(row: Requirement): Promise<void> {
  try {
    await ElMessageBox.confirm(`确认删除需求「${row.title}」？`, '删除确认', { type: 'warning' })
  } catch {
    return
  }
  try {
    await requirementApi.remove(row.id)
    ElMessage.success('已删除')
    tableRef.value?.reload()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '删除失败')
  }
}

const batchRemoving = ref(false)
const batchUpdating = ref(false)

/** 批量改优先级 / 状态 / 版本号；版本名称由版本号联动，无需单独改。 */
async function batchUpdate(rows: Record<string, any>[], patch: Record<string, unknown>): Promise<void> {
  const ids = rows.map((row) => Number(row.id)).filter((id) => Number.isInteger(id) && id > 0)
  if (!ids.length) {
    return
  }
  batchUpdating.value = true
  try {
    const result = await requirementApi.batchUpdate(ids, patch)
    const skipped = result.skipped?.length ? `，跳过 ${result.skipped.length} 条` : ''
    ElMessage.success(`已修改 ${result.count} 条需求${skipped}`)
    tableRef.value?.clearSelection()
    tableRef.value?.reload()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '批量修改失败')
  } finally {
    batchUpdating.value = false
  }
}

async function batchRemove(rows: Record<string, any>[]): Promise<void> {
  const ids = rows.map((row) => Number(row.id)).filter((id) => Number.isInteger(id) && id > 0)
  if (!ids.length) {
    return
  }
  try {
    await ElMessageBox.confirm(
      `确认删除选中的 ${ids.length} 条需求？关联的用例不会一起删除，但覆盖矩阵会失去这些行。`,
      '批量删除确认',
      { type: 'warning' },
    )
  } catch {
    return
  }
  batchRemoving.value = true
  try {
    const result = await requirementApi.batchRemove(ids)
    const skipped = result.skipped?.length ? `，跳过 ${result.skipped.length} 条` : ''
    ElMessage.success(`已删除 ${result.count} 条${skipped}`)
    tableRef.value?.clearSelection()
    tableRef.value?.reload()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '批量删除失败')
  } finally {
    batchRemoving.value = false
  }
}

// ---------------- 四期专项 D：文档批量拆分导入 ----------------

const importVisible = ref(false)
const importSplitting = ref(false)
const importAdopting = ref(false)
const importRows = ref<RequirementImportItem[]>([])
const importSelection = ref<RequirementImportItem[]>([])
const importMessage = ref('')
const importError = ref(false)
const importResult = ref<RequirementImportSplit | null>(null)
const canAdopt = computed(() => !importError.value && Boolean(importResult.value?.generated) && importSelection.value.length > 0)
const importForm = reactive({ text: '', fileName: '', maxItems: 30, versionId: null as number | null })
const importAttachmentIds = ref<string[]>([])
const importAttachmentRef = ref<InstanceType<typeof AiAttachmentInput> | null>(null)
const reqAttachmentRef = ref<InstanceType<typeof AttachmentManager> | null>(null)

function openImport(): void {
  Object.assign(importForm, { text: '', fileName: '', maxItems: 30, versionId: null })
  void loadVersionOptions()
  importAttachmentIds.value = []
  importAttachmentRef.value?.reset()
  importRows.value = []
  importSelection.value = []
  importMessage.value = ''
  importError.value = false
  importResult.value = null
  importVisible.value = true
}

function onImportDocument(result: DocumentAttachment): void {
  importForm.fileName = result.fileName
  ElMessage.success(`文档已作为附件，《${result.fileName}》拆分时自动读取正文`)
}

/** 关闭弹窗后删除未采用的附件，避免 data/attachments 越积越多。 */
function onImportClosed(): void {
  if (importSplitting.value) return
  void importAttachmentRef.value?.dispose()
}

async function runSplit(): Promise<void> {
  if (!importForm.text.trim() && !importAttachmentIds.value.length) {
    ElMessage.warning('请先粘贴需求文档，或上传文档/截图')
    return
  }
  if (!appStore.currentProjectId) {
    ElMessage.warning('请先在顶部选择项目')
    return
  }
  // 每轮先清空上一文档的结果，避免 B 拆分失败后误采纳 A 的勾选项。
  importResult.value = null
  importRows.value = []
  importSelection.value = []
  importMessage.value = ''
  importError.value = false
  importSplitting.value = true
  try {
    const result = await requirementApi.splitImport({
      projectId: appStore.currentProjectId,
      text: importForm.text,
      fileName: importForm.fileName || undefined,
      maxItems: importForm.maxItems,
      attachmentIds: importAttachmentIds.value,
    })
    importResult.value = result
    importRows.value = result.items
    if (!result.generated) {
      importMessage.value = result.message || '未能拆出可用需求，请调整文档内容后重试'
      return
    }
    importMessage.value = result.duplicated
      ? result.message
      : `已拆出 ${result.items.length} 条需求，勾选后批量采纳`
  } catch (err) {
    importResult.value = null
    importRows.value = []
    importSelection.value = []
    importError.value = true
    importMessage.value = `拆分失败：${err instanceof Error ? err.message : '未知错误'}。请调整文档后重试，旧文档结果已清空，不可采纳。`
  } finally {
    importSplitting.value = false
  }
}

function onImportSelection(rows: RequirementImportItem[]): void {
  importSelection.value = rows
}

async function confirmImportAdopt(): Promise<void> {
  if (!canAdopt.value || !appStore.currentProjectId) {
    return
  }
  importAdopting.value = true
  try {
    const result = await requirementApi.adoptImport({
      projectId: appStore.currentProjectId,
      items: importSelection.value,
      importId: importResult.value?.importId ?? undefined,
      fingerprint: importResult.value?.fingerprint || undefined,
      fileName: importForm.fileName || undefined,
      versionId: importForm.versionId ?? undefined,
    })
    ElMessage.success(result.message)
    importVisible.value = false
    tableRef.value?.reload()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '批量采纳失败')
  } finally {
    importAdopting.value = false
  }
}
</script>
