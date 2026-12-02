<template>
  <div class="page">
    <div class="page-header">
      <h2 class="page-title">项目干系人</h2>
      <el-button type="primary" :icon="Plus" @click="openCreate">新增干系人</el-button>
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
      >
        <template #entityType="{ row }">
          <el-tag size="small" :type="row.entityType === 'external' ? 'warning' : 'info'" effect="plain">
            {{ row.entityType === 'external' ? '外部' : '内部' }}
          </el-tag>
        </template>
        <template #status="{ row }">
          <el-tag size="small" :type="row.status === 'left' ? 'info' : 'success'" effect="plain">
            {{ row.status === 'left' ? '离岗' : '在岗' }}
          </el-tag>
        </template>
        <template #actions="{ row }">
          <el-button link type="primary" @click.stop="openEdit(row)">编辑</el-button>
          <el-button link type="danger" @click.stop="remove(row)">删除</el-button>
        </template>
        <template #empty>
          <div class="stakeholder-empty">
            <p class="muted">当前还没有干系人。点右上角「新增干系人」录入姓名、角色岗位与联系方式。</p>
          </div>
        </template>
      </BaseProTable>
    </div>

    <el-dialog v-model="dialogVisible" :title="editing ? '编辑项目干系人' : '新增项目干系人'" width="640px">
      <el-form ref="formRef" :model="form" :rules="rules" label-width="110px">
        <el-form-item label="项目">
          <el-select v-model="form.projectId" filterable style="width: 100%">
            <el-option
              v-for="item in appStore.projects"
              :key="item.id"
              :label="item.name"
              :value="item.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="干系人姓名">
          <el-input v-model="form.name" placeholder="选填" />
        </el-form-item>
        <el-form-item label="角色岗位">
          <el-input v-model="form.roleTitle" placeholder="例如：产品经理、测试负责人" />
        </el-form-item>
        <el-form-item label="内部 / 外部">
          <el-select v-model="form.entityType" style="width: 100%">
            <el-option label="内部" value="internal" />
            <el-option label="外部" value="external" />
          </el-select>
        </el-form-item>
        <el-form-item label="干系人电话">
          <el-input v-model="form.phone" placeholder="选填" />
        </el-form-item>
        <el-form-item label="干系人邮箱" prop="email">
          <el-input v-model="form.email" placeholder="选填；填写时校验邮箱格式" />
        </el-form-item>
        <el-form-item label="在岗 / 离岗">
          <el-select v-model="form.status" style="width: 100%">
            <el-option label="在岗" value="active" />
            <el-option label="离岗" value="left" />
          </el-select>
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="form.remark" type="textarea" :rows="3" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="save">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onActivated, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { FormInstance, FormRules } from 'element-plus'
import { Plus } from '@element-plus/icons-vue'
import BaseProTable, { type ColumnDef, type SearchField, type TableExpose } from '@/components/BaseProTable.vue'
import { projectStakeholderApi } from '@/api'
import type { ProjectStakeholder } from '@/api/types'
import { useAppStore } from '@/stores/app'

const appStore = useAppStore()
const router = useRouter()
const route = useRoute()
const tableRef = ref<TableExpose | null>(null)
const formRef = ref<FormInstance | null>(null)
const activeTab = ref('stakeholders')

/** 页签被 keep-alive 缓存时，回到本页要把高亮拉回当前真实页面。 */
onActivated(() => {
  activeTab.value = 'stakeholders'
  syncProjectFromRoute()
})

/** 从项目 / 版本页带过来的 projectId 写入当前项目，切页签时继续携带。 */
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

/** 「项目与版本」页签：干系人页切到项目 / 版本。 */
function onTopTab(name: string | number): void {
  if (String(name) === 'projects') {
    void router.push({ path: '/projects', query: tabQuery() })
  } else if (String(name) === 'versions') {
    void router.push({ path: '/projects/versions', query: tabQuery() })
  }
}

const columns: ColumnDef[] = [
  { prop: 'projectName', label: '项目', minWidth: 160 },
  { prop: 'name', label: '干系人姓名', minWidth: 130 },
  { prop: 'roleTitle', label: '角色岗位', minWidth: 150 },
  { prop: 'entityType', label: '内部 / 外部', width: 110, slot: 'entityType' },
  { prop: 'phone', label: '干系人电话', width: 140 },
  { prop: 'email', label: '干系人邮箱', minWidth: 180 },
  { prop: 'status', label: '在岗 / 离岗', width: 110, slot: 'status' },
  { prop: 'remark', label: '备注', minWidth: 180 },
  { prop: 'id', label: '操作', width: 130, slot: 'actions' },
]

const searchFields: SearchField[] = [
  { prop: 'keyword', label: '姓名 / 邮箱' },
]

function fetcher(query: Record<string, unknown>) {
  return projectStakeholderApi.list(query)
}

const dialogVisible = ref(false)
const saving = ref(false)
const editing = ref<ProjectStakeholder | null>(null)

interface StakeholderForm {
  projectId: number | null
  name: string
  roleTitle: string
  entityType: 'internal' | 'external'
  phone: string
  email: string
  status: 'active' | 'left'
  remark: string
}

const form = reactive<StakeholderForm>({
  projectId: null,
  name: '',
  roleTitle: '',
  entityType: 'internal',
  phone: '',
  email: '',
  status: 'active',
  remark: '',
})

/** 只校验邮箱格式；空值放行，其他字段不做校验。 */
const rules: FormRules = {
  email: [{
    validator: (_rule: unknown, value: unknown, callback: (error?: string | Error) => void) => {
      const text = String(value ?? '').trim()
      if (text && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(text)) {
        callback(new Error('邮箱格式不正确'))
        return
      }
      callback()
    },
    trigger: 'blur',
  }],
}

function defaultProjectId(): number | null {
  const fromQuery = Number(route.query.projectId ?? 0)
  return fromQuery || appStore.currentProjectId || appStore.projects[0]?.id || null
}

function openCreate(): void {
  editing.value = null
  Object.assign(form, {
    projectId: defaultProjectId(),
    name: '',
    roleTitle: '',
    entityType: 'internal',
    phone: '',
    email: '',
    status: 'active',
    remark: '',
  })
  formRef.value?.clearValidate()
  dialogVisible.value = true
}

function openEdit(row: ProjectStakeholder): void {
  editing.value = row
  Object.assign(form, {
    projectId: row.projectId,
    name: row.name,
    roleTitle: row.roleTitle,
    entityType: row.entityType === 'external' ? 'external' : 'internal',
    phone: row.phone,
    email: row.email,
    status: row.status === 'left' ? 'left' : 'active',
    remark: row.remark,
  })
  formRef.value?.clearValidate()
  dialogVisible.value = true
}

async function save(): Promise<void> {
  const projectId = form.projectId
  if (!projectId) {
    ElMessage.warning('请选择项目')
    return
  }
  try {
    await formRef.value?.validate()
  } catch {
    return
  }
  saving.value = true
  try {
    const payload = { ...form, projectId }
    if (editing.value) {
      await projectStakeholderApi.update(editing.value.id, payload)
    } else {
      await projectStakeholderApi.create(payload)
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

async function remove(row: ProjectStakeholder): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `确认删除干系人「${row.name || '未命名'}」？`,
      '删除确认',
      { type: 'warning' },
    )
  } catch {
    return
  }
  try {
    await projectStakeholderApi.remove(row.id)
    ElMessage.success('已删除')
    tableRef.value?.reload()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '删除失败')
  }
}
</script>

<style scoped>
.stakeholder-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
}
</style>
