<template>
  <div class="page">
    <div class="page-header">
      <h2 class="page-title">项目</h2>
      <el-button type="primary" :icon="Plus" @click="openCreate">新建项目</el-button>
    </div>

    <el-tabs v-model="activeTab" class="ia-page-tabs" @tab-change="onTopTab">
      <el-tab-pane label="项目" name="projects" />
      <el-tab-pane label="项目干系人" name="stakeholders" />
      <el-tab-pane label="版本" name="versions" />
    </el-tabs>

    <div class="panel panel-pad">
      <BaseProTable
        ref="tableRef"
        :columns="columns"
        :fetcher="fetcher"
        :search-fields="searchFields"
        sync-query
        @row-click="onRowClick"
      >
        <template #status="{ row }">
          <el-tag :type="row.deleted ? 'danger' : row.status === 'active' ? 'success' : 'info'" size="small" effect="plain">
            {{ row.deleted ? '已删除' : row.status === 'archived' ? '归档' : '启用' }}
          </el-tag>
        </template>
        <template #actions="{ row }">
          <template v-if="row.deleted">
            <el-button link type="primary" @click.stop="restore(row)">恢复</el-button>
          </template>
          <template v-else>
            <el-button link type="primary" @click.stop="openEdit(row)">编辑</el-button>
            <el-button link type="danger" @click.stop="remove(row)">删除</el-button>
          </template>
        </template>
        <template #empty>
          <div class="project-empty">
            <p class="muted">当前列表还没有项目。可新建项目、载入示例，或在状态筛选选择「已删除（可恢复）」找回误删项目。</p>
            <el-button type="primary" size="small" @click="openCreate">新建项目</el-button>
            <el-button size="small" :loading="injectingDemo" @click="injectDemo">载入示例项目</el-button>
          </div>
        </template>
      </BaseProTable>
    </div>

    <el-dialog
      v-model="dialogVisible"
      :title="editing ? '编辑项目' : '新建项目'"
      width="480px"
      :before-close="(done: () => void) => requestClose(done)"
    >
      <el-form :model="form" label-width="80px">
        <el-form-item label="编号" required>
          <el-input v-model="form.code" placeholder="例如 ECOM" />
        </el-form-item>
        <el-form-item label="名称" required>
          <el-input v-model="form.name" placeholder="例如 示例电商项目" />
        </el-form-item>
        <el-form-item label="负责人">
          <el-input v-model="form.owner" placeholder="选填" />
        </el-form-item>
        <el-form-item label="描述">
          <el-input v-model="form.description" type="textarea" :rows="3" />
        </el-form-item>
        <el-form-item label="状态">
          <el-select v-model="form.status" popper-class="project-status-popper">
            <el-option label="启用" value="active">
              <div class="status-option">
                <span class="status-option__label">启用</span>
                <span class="status-option__desc">在用项目。出现在页头「项目」下拉与首页概览里，需求 / 用例 / 缺陷 / 报告等资产照常新建、统计和 AI 取数。</span>
              </div>
            </el-option>
            <el-option label="归档" value="archived">
              <div class="status-option">
                <span class="status-option__label">归档</span>
                <span class="status-option__desc">收尾停用的项目。列表标签变灰、状态栏显示「归档」，历史数据全部保留可查可导出；归档只是状态标记，不会删除数据，也不会阻止继续录入。</span>
              </div>
            </el-option>
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="requestClose()">取消</el-button>
        <el-button type="primary" :loading="saving" @click="save">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onActivated, onMounted, reactive, ref } from 'vue'
import { useDirtyGuard } from '@/composables/useDirtyGuard'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus } from '@element-plus/icons-vue'
import BaseProTable, { type ColumnDef, type SearchField, type TableExpose } from '@/components/BaseProTable.vue'
import { onboardingApi, projectApi } from '@/api'
import { get } from '@/api/request'
import type { Project } from '@/api/types'
import { useAppStore } from '@/stores/app'

interface ProjectAssetImpact {
  key: string
  label: string
  count: number
}
interface ProjectImpact {
  projectId: number
  assets: ProjectAssetImpact[]
  total: number
}

const tableRef = ref<TableExpose | null>(null)
const router = useRouter()
const route = useRoute()
const activeTab = ref('projects')

/** 页签被 keep-alive 缓存时，回到本页要把高亮拉回当前真实页面。 */
onActivated(() => {
  activeTab.value = 'projects'
  syncProjectFromRoute()
})

/** 从其它页签带过来的 projectId 同步为当前项目。 */
function syncProjectFromRoute(): void {
  const requested = Number(route.query.projectId ?? 0)
  if (requested && requested !== appStore.currentProjectId) {
    appStore.selectProject(requested)
  }
}

function tabQuery(): Record<string, string> {
  const requested = Number(route.query.projectId ?? 0) || appStore.currentProjectId || 0
  return requested ? { projectId: String(requested) } : {}
}

onMounted(() => {
  syncProjectFromRoute()
})

/** 「项目与版本」页签：项目/干系人/版本共用入口，切 tab 走各自路由。 */
function onTopTab(name: string | number): void {
  if (String(name) === 'versions') {
    void router.push({ path: '/projects/versions', query: tabQuery() })
  } else if (String(name) === 'stakeholders') {
    void router.push({ path: '/projects/stakeholders', query: tabQuery() })
  }
}
const injectingDemo = ref(false)
const appStore = useAppStore()

async function injectDemo(): Promise<void> {
  injectingDemo.value = true
  try {
    await onboardingApi.injectDemo()
    ElMessage.success('示例项目 DEMO-EC 已载入，点击行即可查看')
    tableRef.value?.reload()
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : '示例注入失败')
  } finally {
    injectingDemo.value = false
  }
}

const columns: ColumnDef[] = [
  { prop: 'code', label: '编号', width: 130 },
  { prop: 'name', label: '名称', minWidth: 160 },
  { prop: 'owner', label: '负责人', width: 110 },
  { prop: 'status', label: '状态', width: 90, slot: 'status' },
  { prop: 'updatedAt', label: '更新时间', width: 170 },
  { prop: 'id', label: '操作', width: 130, slot: 'actions' },
]

const searchFields: SearchField[] = [
  { prop: 'keyword', label: '名称 / 编号' },
  {
    prop: 'status', label: '状态', type: 'select',
    options: [
      { label: '启用', value: 'active' },
      { label: '归档', value: 'archived' },
      { label: '已删除（可恢复）', value: 'deleted' },
    ],
  },
]

function fetcher(query: Record<string, unknown>) {
  return projectApi.list(query)
}

const dialogVisible = ref(false)
const saving = ref(false)
const editing = ref<Project | null>(null)
const form = reactive({
  code: '',
  name: '',
  owner: '',
  description: '',
  status: 'active',
})
/** 弹窗打开时的表单快照：关闭前比对，防止误点遮罩/取消丢输入。 */
const formBaseline = ref('')
function formSnapshot(): string {
  return JSON.stringify({ ...form })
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

function openCreate(): void {
  editing.value = null
  Object.assign(form, { code: '', name: '', owner: '', description: '', status: 'active' })
  formBaseline.value = formSnapshot()
  dialogVisible.value = true
}

function openEdit(row: Project): void {
  editing.value = row
  Object.assign(form, {
    code: row.code,
    name: row.name,
    owner: row.owner ?? '',
    description: row.description ?? '',
    status: row.status ?? 'active',
  })
  formBaseline.value = formSnapshot()
  dialogVisible.value = true
}

async function save(): Promise<void> {
  if (!form.code.trim() || !form.name.trim()) {
    ElMessage.warning('编号与名称为必填项')
    return
  }
  saving.value = true
  try {
    if (editing.value) {
      await projectApi.update(editing.value.id, { ...form })
    } else {
      await projectApi.create({ ...form })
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

async function remove(row: Project): Promise<void> {
  if (row.status === 'archived') {
    try {
      await ElMessageBox.confirm(
        `「${row.name}」已归档，历史资产仍保留在项目列表中，可继续查看。确定还要软删除吗？`,
        '已归档项目',
        { type: 'warning', confirmButtonText: '继续删除', cancelButtonText: '取消' },
      )
    } catch {
      return
    }
  }
  let impact: ProjectImpact
  try {
    impact = await get<ProjectImpact>(`/projects/${row.id}/impact`, { projectId: row.id })
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '无法读取项目资产影响')
    return
  }
  const assetText = impact.assets.length
    ? impact.assets.map((item) => `${item.label} ${item.count}`).join('、')
    : '无业务资产'
  const message = `项目「${row.name}」共有 ${impact.total} 项资产：${assetText}。\n\n`
    + '删除是软删除：历史资产不会物理清除，但项目会立即从项目选项与默认列表隐藏。'
    + '删除后可在项目列表的状态筛选中选择「已删除（可恢复）」，随时恢复。\n\n'
    + '建议先归档：资产与历史记录全部保留，项目仍可在列表查看和导出。'
  let chooseArchive = 'confirm'
  try {
    chooseArchive = await ElMessageBox.confirm(message, '删除影响确认', {
      type: 'warning',
      confirmButtonText: '优先归档',
      cancelButtonText: '仍要删除',
      distinguishCancelAndClose: true,
      customClass: 'project-delete-message',
    })
  } catch (action) {
    if (action !== 'cancel') return
    chooseArchive = 'cancel'
  }
  if (chooseArchive !== 'cancel') {
    await archive(row)
    return
  }
  try {
    await ElMessageBox.confirm(
      `已了解：项目「${row.name}」及其 ${impact.total} 项资产将从项目选项隐藏。确定仍要软删除？`,
      '再次确认删除',
      { type: 'warning', confirmButtonText: '仍然删除', cancelButtonText: '取消', customClass: 'project-delete-message' },
    )
  } catch {
    return
  }
  try {
    await projectApi.remove(row.id)
    ElMessage.success('项目已软删除，历史资产仍保留；可在「已删除（可恢复）」筛选中找回')
    tableRef.value?.reload()
    await appStore.loadProjects()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '删除失败')
  }
}

async function restore(row: Project): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `恢复后项目「${row.name}」会重新出现在项目选项中，历史资产一并恢复可用。`,
      '恢复已删除项目',
      { type: 'warning', confirmButtonText: '恢复项目' },
    )
  } catch {
    return
  }
  try {
    await projectApi.restore(row.id)
    ElMessage.success('项目及历史资产已恢复')
    tableRef.value?.reload()
    await appStore.loadProjects()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '恢复失败')
  }
}

async function archive(row: Project): Promise<void> {
  try {
    await projectApi.update(row.id, { status: 'archived' })
    ElMessage.success('项目已归档，历史资产保留且仍可在项目列表查看')
    tableRef.value?.reload()
    await appStore.loadProjects()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '归档失败')
  }
}

function onRowClick(row: Project): void {
  if (!row.deleted) openEdit(row)
}
</script>

<style scoped>
:global(.project-delete-message .el-message-box__message) {
  white-space: pre-wrap;
  max-height: 320px;
  overflow: auto;
  line-height: 1.6;
}

.status-option {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.status-option__label {
  font-size: 14px;
}

.status-option__desc {
  font-size: 12px;
  line-height: 1.5;
  color: var(--el-text-color-secondary);
  white-space: normal;
}

/* 下拉面板挂在 body 上，且选项默认固定 34px 高，两行文案会被裁掉 */
:global(.project-status-popper .el-select-dropdown__item) {
  height: auto;
  padding: 8px 12px;
  line-height: 1.4;
}

:global(.project-status-popper .el-select-dropdown__item.is-selected .status-option__label) {
  color: var(--el-color-primary);
  font-weight: 600;
}

.project-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  padding: 24px 0;
}

.project-empty p {
  margin: 0;
}
</style>
