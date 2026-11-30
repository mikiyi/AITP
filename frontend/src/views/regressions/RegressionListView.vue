<template>
  <div class="page">
    <div class="page-header">
      <h2 class="page-title">回归清单</h2>
      <div class="toolbar" style="margin: 0">
        <ProjectSwitcher />
        <el-button :icon="Refresh" @click="load">刷新</el-button>
        <el-button type="primary" :icon="Plus" @click="openCreate">新建清单</el-button>
      </div>
    </div>

    <el-alert
      type="info"
      :closable="false"
      show-icon
      class="page-tip"
      title="这一页只看全局：点标题或「明细」进入清单页，添加回归点、AI 生成、回填执行结果都在那一页完成。"
    />

    <div class="panel panel-pad">
      <div class="toolbar">
        <el-input
          v-model="filters.keyword"
          placeholder="搜索标题"
          clearable
          style="width: 200px"
          @input="scheduleQuery"
          @keyup.enter="reload"
          @clear="reload"
        />
        <el-select v-model="filters.status" placeholder="状态" clearable style="width: 150px" @change="reload">
          <el-option label="待补充" value="draft" />
          <el-option label="待执行" value="ready" />
          <el-option label="执行中" value="executing" />
          <el-option label="已完成" value="done" />
        </el-select>
        <el-select v-model="filters.riskLevel" placeholder="风险" clearable style="width: 140px" @change="reload">
          <el-option label="低" value="low" />
          <el-option label="中" value="medium" />
          <el-option label="高" value="high" />
        </el-select>
        <el-select v-model="filters.versionId" placeholder="版本" clearable style="width: 140px" @change="reload">
          <el-option v-for="item in versionOptions" :key="item.value" :label="item.label" :value="item.value" />
        </el-select>
        <el-button :icon="RefreshLeft" @click="resetFilters">重置</el-button>
      </div>

      <el-table v-loading="loading" :data="rows" border stripe>
        <el-table-column label="标题" min-width="200" show-overflow-tooltip>
          <template #default="scope">
            <el-button link type="primary" class="title-link" @click="openDetail(scope.row)">
              {{ scope.row.title }}
            </el-button>
          </template>
        </el-table-column>
        <el-table-column label="版本" width="160" show-overflow-tooltip>
          <template #default="scope">
            <span class="muted">{{ versionText(scope.row) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="回归点进度" width="230">
          <template #default="scope">
            <div v-if="num(scope.row.itemTotal)" class="progress">
              <el-progress
                :percentage="donePercent(scope.row)"
                :stroke-width="6"
                :show-text="false"
                :status="progressStatus(scope.row)"
              />
              <div class="progress-line">
                <span>共 {{ num(scope.row.itemTotal) }} 条</span>
                <span class="muted">已回填 {{ executedOf(scope.row) }}</span>
                <span v-if="num(scope.row.itemPending)" class="muted">待执行 {{ num(scope.row.itemPending) }}</span>
                <span v-if="num(scope.row.itemFailed)" class="progress-failed">失败 {{ num(scope.row.itemFailed) }}</span>
              </div>
            </div>
            <span v-else class="muted">未添加回归点</span>
          </template>
        </el-table-column>
        <el-table-column label="风险" width="90">
          <template #default="scope">
            <el-tag size="small" :type="riskTagType(scope.row.riskLevel)">
              {{ riskText(scope.row.riskLevel) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="100">
          <template #default="scope">
            <el-tooltip :content="statusHint(scope.row.status)" placement="top">
              <el-tag size="small" :type="statusTagType(scope.row.status)" effect="plain">
                {{ statusText(scope.row.status) }}
              </el-tag>
            </el-tooltip>
          </template>
        </el-table-column>
        <el-table-column label="更新时间" width="165">
          <template #default="scope">{{ dateTimeText(scope.row.updatedAt) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="150" fixed="right">
          <template #default="scope">
            <el-button link type="primary" @click="openDetail(scope.row)">明细</el-button>
            <el-button link @click="openEdit(scope.row)">编辑</el-button>
            <el-button link type="danger" @click="remove(scope.row)">删除</el-button>
          </template>
        </el-table-column>
        <template #empty>
          <div class="empty">
            <p class="muted">{{ emptyText }}</p>
            <el-button type="primary" plain :icon="Plus" @click="openCreate">新建回归清单</el-button>
          </div>
        </template>
      </el-table>

      <div class="pager">
        <el-pagination
          v-model:current-page="pageNum"
          v-model:page-size="pageSize"
          :total="total"
          :page-sizes="[20, 50, 100]"
          layout="total, sizes, prev, pager, next"
          @current-change="load"
          @size-change="reload"
        />
      </div>
    </div>

    <el-dialog v-model="editVisible" :title="form.id ? '编辑回归清单' : '新建回归清单'" width="680px">
      <el-form label-width="100px">
        <el-form-item label="项目" required>
          <el-select v-model="form.projectId" placeholder="选择项目" style="width: 100%" @change="onFormProjectChange">
            <el-option
              v-for="item in appStore.projects"
              :key="item.id"
              :label="item.name"
              :value="item.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="标题" required>
          <el-input v-model="form.title" placeholder="例如：支付链路 2.4 版本回归" />
        </el-form-item>
        <el-form-item label="变更范围">
          <el-input v-model="form.changeScope" type="textarea" :rows="3" placeholder="本次改了什么" />
        </el-form-item>
        <el-form-item label="影响模块">
          <el-input v-model="form.affectedModules" placeholder="例如：支付/退款、订单中心" />
        </el-form-item>
        <el-form-item label="项目版本">
          <el-select v-model="form.versionId" placeholder="不指定版本" clearable style="width: 100%">
            <el-option v-for="item in formVersionOptions" :key="item.value" :label="item.label" :value="item.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="版本备注">
          <el-input v-model="form.version" placeholder="例如：v2.4.0" />
        </el-form-item>
        <el-form-item label="风险等级">
          <el-radio-group v-model="form.riskLevel">
            <el-radio value="low">低</el-radio>
            <el-radio value="medium">中</el-radio>
            <el-radio value="high">高</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="说明">
          <el-input v-model="form.content" type="textarea" :rows="3" />
        </el-form-item>
        <el-form-item>
          <span class="muted">
            「来源」和「状态」不用手工选：新建即手工，采纳 AI 草稿后自动转 AI；状态跟着回归点的结论回推。
          </span>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="save">保存</el-button>
      </template>
    </el-dialog>

  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus, Refresh, RefreshLeft } from '@element-plus/icons-vue'
import { projectVersionApi, regressionApi } from '@/api'
import { dateTimeText } from '@/utils/format'
import { useAutoQuery } from '@/composables/useAutoQuery'
import { useProjectScope } from '@/composables/useProjectScope'
import type { Regression } from '@/api/types'
import { useAppStore } from '@/stores/app'
import ProjectSwitcher from '@/components/ProjectSwitcher.vue'

interface RegressionForm {
  id: number | null
  projectId: number | null
  title: string
  changeScope: string
  affectedModules: string
  version: string
  versionId: number | null
  riskLevel: string
  content: string
}

const appStore = useAppStore()
const router = useRouter()

const rows = ref<Regression[]>([])
const total = ref(0)
const pageNum = ref(1)
const pageSize = ref(20)
const loading = ref(false)
const saving = ref(false)
const editVisible = ref(false)

const filters = reactive({ keyword: '', status: '', riskLevel: '', versionId: null as number | null })

const form = reactive<RegressionForm>({
  id: null,
  projectId: null,
  title: '',
  changeScope: '',
  affectedModules: '',
  version: '',
  versionId: null,
  riskLevel: 'low',
  content: '',
})

/** 筛选下拉跟随本页项目，表单下拉跟随表单里选的项目。 */
const versionOptions = ref<Array<{ label: string; value: number }>>([])
const formVersionOptions = ref<Array<{ label: string; value: number }>>([])

async function versionsOf(projectId: number | null | undefined): Promise<Array<{ label: string; value: number }>> {
  if (!projectId) return []
  try {
    const result = await projectVersionApi.list(projectId)
    return (result.list ?? []).map((v) => ({ label: v.versionCode, value: v.id as number }))
  } catch {
    return []
  }
}

async function loadVersionOptions(): Promise<void> {
  versionOptions.value = await versionsOf(appStore.currentProjectId)
}

async function loadFormVersionOptions(): Promise<void> {
  formVersionOptions.value = await versionsOf(form.projectId)
}

function onFormProjectChange(): void {
  form.versionId = null
  void loadFormVersionOptions()
}

function num(value?: number): number {
  return typeof value === 'number' ? value : 0
}

function riskText(level: string): string {
  if (level === 'high') return '高'
  if (level === 'medium') return '中'
  return '低'
}

function riskTagType(level: string): 'danger' | 'warning' | 'info' {
  if (level === 'high') return 'danger'
  if (level === 'medium') return 'warning'
  return 'info'
}

/** 四态文案对齐后端回推口径：状态由回归点结论算出来，清单页不给手工改状态的入口。 */
function statusText(status: string): string {
  if (status === 'ready') return '待执行'
  if (status === 'executing') return '执行中'
  if (status === 'done') return '已完成'
  return '待补充'
}

function statusHint(status: string): string {
  if (status === 'ready') return '已有回归点、一条都没回填结论，进清单页执行或回填'
  if (status === 'executing') return '部分回归点已有结论，进清单页继续回填'
  if (status === 'done') return '全部回归点都已回填结论'
  return '还没有回归点，进清单页手工添加或用 AI 生成'
}

function statusTagType(status: string): 'success' | 'warning' | 'info' {
  if (status === 'done') return 'success'
  if (status === 'executing') return 'warning'
  return 'info'
}

function versionText(row: Regression): string {
  return [row.versionCode || row.version, row.versionName].filter(Boolean).join(' · ') || '-'
}

function executedOf(row: Regression): number {
  return num(row.itemTotal) - num(row.itemPending)
}

function donePercent(row: Regression): number {
  const count = num(row.itemTotal)
  return count ? Math.round((executedOf(row) / count) * 100) : 0
}

function progressStatus(row: Regression): 'exception' | 'success' | undefined {
  if (num(row.itemFailed) > 0) return 'exception'
  return num(row.itemTotal) > 0 && donePercent(row) === 100 ? 'success' : undefined
}

const emptyText = computed(() =>
  filters.keyword || filters.status || filters.riskLevel || filters.versionId
    ? '没有符合筛选条件的回归清单，试试重置筛选'
    : '还没有回归清单。新建一份，再到清单页用 AI 生成或手工添加回归点',
)

async function load(): Promise<void> {
  loading.value = true
  try {
    const page = await regressionApi.list({
      keyword: filters.keyword,
      status: filters.status,
      riskLevel: filters.riskLevel,
      versionId: filters.versionId ?? undefined,
      projectId: appStore.currentProjectId ?? undefined,
      pageNum: pageNum.value,
      pageSize: pageSize.value,
    })
    rows.value = page.list ?? []
    total.value = page.total ?? 0
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '加载失败')
  } finally {
    loading.value = false
  }
}

function reload(): void {
  pageNum.value = 1
  void load()
}

const scheduleQuery = useAutoQuery(reload)

function resetFilters(): void {
  filters.keyword = ''
  filters.status = ''
  filters.riskLevel = ''
  filters.versionId = null
  reload()
}

function openDetail(row: Regression): void {
  void router.push(`/regressions/${Number(row.id)}`)
}

function openCreate(): void {
  form.id = null
  form.projectId = appStore.currentProjectId
  form.title = ''
  form.changeScope = ''
  form.affectedModules = ''
  form.version = ''
  form.versionId = null
  form.riskLevel = 'low'
  form.content = ''
  void loadFormVersionOptions()
  editVisible.value = true
}

function openEdit(row: Regression): void {
  form.id = row.id
  form.projectId = row.projectId
  form.title = row.title
  form.changeScope = row.changeScope
  form.affectedModules = row.affectedModules
  form.version = row.version
  form.versionId = Number(row.versionId ?? 0) || null
  form.riskLevel = row.riskLevel
  form.content = row.content
  void loadFormVersionOptions()
  editVisible.value = true
}

async function save(): Promise<void> {
  if (!form.projectId) {
    ElMessage.warning('请选择项目')
    return
  }
  if (!form.title.trim()) {
    ElMessage.warning('标题为必填')
    return
  }
  saving.value = true
  try {
    const isCreate = !form.id
    const saved = isCreate
      ? await regressionApi.create({ ...form })
      : await regressionApi.update(form.id as number, { ...form })
    ElMessage.success('已保存')
    editVisible.value = false
    if (isCreate) {
      // 建完的下一步就是补回归点，直接送到清单页，免得用户对着空列表发愣
      void router.push(`/regressions/${Number(saved.id)}`)
      return
    }
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '保存失败')
  } finally {
    saving.value = false
  }
}

async function remove(row: Regression): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `确认删除回归清单「${row.title}」？清单下的 ${num(row.itemTotal)} 个回归点与执行留痕一并移除。`,
      '删除确认',
      { type: 'warning' },
    )
  } catch {
    return
  }
  try {
    await regressionApi.remove(row.id)
    ElMessage.success('已删除')
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '删除失败')
  }
}

/** 列表按本页当前项目过滤，切换项目要重拉版本清单并清掉跨项目的版本筛选。 */
useProjectScope({
  load: () => void loadVersionOptions(),
  resetScopedFilters: () => {
    filters.versionId = null
    reload()
  },
})

onMounted(async () => {
  await appStore.loadProjects()
  await load()
})
</script>

<style scoped>
.page-tip {
  margin-bottom: 12px;
}

.pager {
  display: flex;
  justify-content: flex-end;
  margin-top: 12px;
}

.title-link {
  max-width: 100%;
  overflow: hidden;
  font-weight: 500;
  text-align: left;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.progress {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.progress-line {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 12px;
  line-height: 1.4;
}

.progress-failed {
  color: var(--el-color-danger);
}

.empty {
  display: flex;
  flex-direction: column;
  gap: 8px;
  align-items: center;
  padding: 12px 0;
}
</style>
