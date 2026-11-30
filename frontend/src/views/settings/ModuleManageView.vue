<template>
  <div class="page">
    <div class="page-header">
      <h2 class="page-title">测试节点层级</h2>
      <div class="toolbar" style="margin: 0">
        <el-select v-model="projectId" placeholder="选择项目" style="width: 180px" @change="onProjectChange">
          <el-option v-for="item in appStore.projects" :key="item.id" :label="item.name" :value="item.id" />
        </el-select>
        <el-select v-model="versionId" placeholder="版本（可选，筛需求）" clearable style="width: 190px" :disabled="!projectId">
          <el-option v-for="opt in versionOptions" :key="opt.value" :label="opt.label" :value="opt.value" />
        </el-select>
        <el-button :loading="autoCreating" :disabled="!projectId" @click="autoCreateFromRequirements">
          按需求自动创建
        </el-button>
        <el-button @click="goCapabilitySettings">测试节点AI能力</el-button>
        <el-button
          type="danger"
          plain
          :disabled="!selectedIds.length"
          :loading="batchRemoving"
          @click="batchRemove"
        >
          批量删除{{ selectedIds.length ? `（${selectedIds.length}）` : '' }}
        </el-button>
        <el-button type="primary" :icon="Plus" @click="openCreate">新增节点</el-button>
      </div>
    </div>
    <p class="muted module-batch-hint">
      勾选左侧节点可批量删除；父节点会连同下级一起处理，子树内仍有用例 / 缺陷 / 知识时整批拒绝。
    </p>

    <div class="panel panel-pad module-types-panel">
      <div class="module-types-head">
        <h3>层级角色名</h3>
        <el-button type="primary" size="small" :loading="savingTypes" @click="saveModuleTypes">保存</el-button>
      </div>
      <el-form label-width="140px" inline>
        <el-form-item label="层级角色名">
          <el-input v-model="moduleTypes" placeholder="module,submodule,feature" style="width: 320px" />
          <div class="muted module-types-hint">
            逗号分隔，1–6 个，顺序即层级；增删名称会同步到「层级类型」下拉与全局能力配置。
          </div>
        </el-form-item>
      </el-form>
    </div>

    <div class="module-layout">
      <div class="panel panel-pad module-tree-panel">
        <ModuleTree
          ref="moduleTreeRef"
          :nodes="tree"
          :loading="loading"
          selectable
          :active-query="current ? String(current.id) : undefined"
          :load-cases="loadNodeCases"
          :type-labels="roleLabels"
          @select="onSelect"
          @open-case="openCaseDetail"
          @selection-change="onSelectionChange"
        />
      </div>

      <div class="panel panel-pad module-detail">
        <el-empty v-if="!current" description="请选择左侧节点" :image-size="90" />
        <template v-else>
          <div class="module-detail__head">
            <el-tag size="small" effect="plain">{{ typeLabel(current.nodeType) }}</el-tag>
            <h3>{{ current.name }}</h3>
            <span class="muted text-mono">{{ current.path }}</span>
          </div>

          <el-form label-width="110px" class="module-detail__form">
            <el-form-item label="名称">
              <el-input v-model="editForm.name" />
            </el-form-item>
            <el-form-item label="层级类型">
              <el-select v-model="editForm.nodeType">
                <el-option
                  v-for="option in editRoleOptions"
                  :key="option.value"
                  :label="option.label"
                  :value="option.value"
                />
              </el-select>
            </el-form-item>
            <el-form-item label="编码">
              <el-input v-model="editForm.code" placeholder="可选" />
            </el-form-item>
            <el-form-item label="描述">
              <el-input v-model="editForm.description" type="textarea" :rows="3" />
            </el-form-item>
            <el-form-item label="父节点">
              <el-select v-model="parentId" filterable clearable placeholder="（顶级）">
                <el-option v-for="item in flatNodes" :key="item.id" :label="item.path" :value="item.id" />
              </el-select>
            </el-form-item>
            <el-form-item>
              <el-button type="primary" :loading="saving" @click="saveNode">保存</el-button>
              <el-button :loading="moving" @click="moveNode">换父节点</el-button>
              <el-button type="danger" :loading="removing" @click="removeNode">删除</el-button>
            </el-form-item>
          </el-form>

          <el-divider>测试节点 AI 能力</el-divider>
          <p class="muted module-detail__hint">
            启用后该节点可用对应 AI 能力；填写专属提示词 code 可覆盖全局提示词。
            节点未单独配置的能力按「测试节点AI能力」里的层级角色全局配置生效。
          </p>
          <div class="cap-list">
            <div v-for="item in capabilities" :key="item.code" class="cap-row">
              <el-switch v-model="item.enabled" />
              <span class="cap-row__label">{{ item.label }}</span>
              <el-input
                v-model="item.promptCode"
                size="small"
                placeholder="专属提示词 code（可空）"
                style="width: 220px"
              />
            </div>
          </div>
          <el-button type="primary" size="small" :loading="savingCaps" @click="saveCapabilities">
            保存能力绑定
          </el-button>
        </template>
      </div>
    </div>

    <el-dialog v-model="dialogVisible" title="新增测试节点" width="520px">
      <el-form :model="createForm" label-width="110px">
        <el-form-item label="名称" required>
          <el-input v-model="createForm.name" />
        </el-form-item>
        <el-form-item label="层级类型">
          <el-select v-model="createForm.nodeType">
            <el-option
              v-for="option in roleOptions"
              :key="option.value"
              :label="option.label"
              :value="option.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="父节点">
          <el-select v-model="createForm.parentId" clearable filterable placeholder="（顶级）">
            <el-option v-for="item in flatNodes" :key="item.id" :label="item.path" :value="item.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="描述">
          <el-input v-model="createForm.description" type="textarea" :rows="3" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="creating" @click="createNode">创建</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onActivated, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus } from '@element-plus/icons-vue'
import ModuleTree, { type ModuleTreeExpose } from '@/components/ModuleTree.vue'
import { caseApi, labApi, moduleApi, settingsApi } from '@/api'
import type { PagePayload } from '@/api/request'
import { NODE_CASE_PAGE_SIZE } from '@/composables/useNodeCases'
import type { CapabilitySpec, ModuleNode, TestCase } from '@/api/types'
import { useAppStore } from '@/stores/app'
import { useProjectVersionOptions } from '@/composables/useProjectOptions'

interface CapabilityRow {
  code: string
  label: string
  enabled: boolean
  promptCode: string
}

const appStore = useAppStore()
const router = useRouter()
const route = useRoute()

const projectId = ref<number | null>(null)
const versionId = ref<number | null>(null)
const { versionOptions, loadVersionOptions } = useProjectVersionOptions()
const autoCreating = ref(false)
const tree = ref<ModuleNode[]>([])
const moduleTreeRef = ref<ModuleTreeExpose | null>(null)
const loading = ref(false)
const current = ref<ModuleNode | null>(null)

const MODULE_TYPES_KEY = 'module.default_types'
const moduleTypes = ref('module,submodule,feature')
const savingTypes = ref(false)

const LEGACY_ROLE_LABELS: Record<string, string> = {
  module: '模块',
  submodule: '子模块',
  feature: '功能',
}

function normalizeRoleNames(raw: string): string[] {
  const names: string[] = []
  raw.split(',').forEach((segment) => {
    const name = segment.trim()
    if (name && !names.includes(name)) {
      names.push(name)
    }
  })
  return names.slice(0, 6)
}

const roleNames = computed(() => normalizeRoleNames(moduleTypes.value))
const roleOptions = computed(() => roleNames.value.map((name) => ({
  value: name,
  label: LEGACY_ROLE_LABELS[name] ?? name,
})))
const roleLabels = computed(() => Object.fromEntries(
  roleOptions.value.map((option) => [option.value, option.label]),
))
/** 老节点可能还保留旧角色 token；编辑下拉里补一项，避免保存时把角色清空。 */
const editRoleOptions = computed(() => {
  const options = [...roleOptions.value]
  const currentType = current.value?.nodeType
  if (currentType && !options.some((option) => option.value === currentType)) {
    options.push({ value: currentType, label: LEGACY_ROLE_LABELS[currentType] ?? currentType })
  }
  return options
})

function goCapabilitySettings(): void {
  void router.push('/settings/ai?tab=node-capabilities')
}

const saving = ref(false)
const moving = ref(false)
const removing = ref(false)
const batchRemoving = ref(false)
const savingCaps = ref(false)
const selectedIds = ref<number[]>([])

const editForm = reactive({ name: '', nodeType: 'module', code: '', description: '' })
const parentId = ref<number | null>(null)

const dialogVisible = ref(false)
const creating = ref(false)
const createForm = reactive({
  name: '',
  nodeType: 'module',
  parentId: null as number | null,
  description: '',
})

const capabilities = ref<CapabilityRow[]>([])
let consumedModuleId = 0

const flatNodes = computed(() => {
  const result: ModuleNode[] = []
  const walk = (list: ModuleNode[]): void => {
    list.forEach((node) => {
      result.push(node)
      if (node.children?.length) {
        walk(node.children)
      }
    })
  }
  walk(tree.value)
  return result
})

function typeLabel(nodeType: string): string {
  return roleLabels.value[nodeType] ?? LEGACY_ROLE_LABELS[nodeType] ?? nodeType
}

async function loadTree(): Promise<void> {
  if (!projectId.value) {
    tree.value = []
    moduleTreeRef.value?.resetDrilldown()
    return
  }
  loading.value = true
  try {
    const payload = await moduleApi.tree(projectId.value)
    tree.value = payload.tree ?? []
    // 节点增删改后重拉树：旧钻取缓存的页码不再可信
    moduleTreeRef.value?.invalidateCases()
    const requestedId = Number(route.query.moduleId ?? 0)
    const requested = flatNodes.value.find((node) => node.id === requestedId)
    if (requested && requested.id !== current.value?.id && requested.id !== consumedModuleId) {
      consumedModuleId = requested.id
      await onSelect(requested)
    }
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '加载测试节点失败')
    tree.value = []
  } finally {
    loading.value = false
  }
}

/** 节点用例钻取：moduleId 取本级，与节点上的「用例 N」引用数同口径；一页 100 条按 pageNum 续取。 */
function loadNodeCases(node: ModuleNode, pageNum: number): Promise<PagePayload<TestCase>> {
  return caseApi.list({
    projectId: projectId.value ?? undefined,
    moduleId: String(node.id),
    pageNum,
    pageSize: NODE_CASE_PAGE_SIZE,
  })
}

/** 面板里的用例行：点标题进用例详情，与用例列表的行点击同一条路径。 */
function openCaseDetail(item: TestCase): void {
  void router.push(`/test-cases/${item.id}`)
}

async function onSelect(node: ModuleNode): Promise<void> {
  current.value = node
  Object.assign(editForm, {
    name: node.name,
    nodeType: node.nodeType,
    code: node.code ?? '',
    description: node.description ?? '',
  })
  parentId.value = node.parentId
  await loadCapabilities(node.id)
}

async function loadCapabilities(nodeId: number): Promise<void> {
  try {
    const [all, bound] = await Promise.all([labApi.capabilities(), moduleApi.capabilities(nodeId)])
    const boundMap = new Map<string, { enabled: boolean; promptCode: string | null }>()
    const payload = bound as { capabilities?: Array<{ capability: string; enabled: boolean; promptCode: string | null }> }
    ;(payload.capabilities ?? []).forEach((item) => {
      boundMap.set(item.capability, { enabled: item.enabled, promptCode: item.promptCode })
    })
    capabilities.value = (all as CapabilitySpec[])
      .filter((item) => item.code !== 'prompt_optimize')
      .map((item) => {
        const hit = boundMap.get(item.code)
        return {
          code: item.code,
          label: item.label,
          enabled: hit?.enabled ?? false,
          promptCode: hit?.promptCode ?? '',
        }
      })
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '加载能力绑定失败')
    capabilities.value = []
  }
}

async function saveNode(): Promise<void> {
  if (!current.value) {
    return
  }
  saving.value = true
  try {
    await moduleApi.update(current.value.id, {
      name: editForm.name,
      nodeType: editForm.nodeType,
      code: editForm.code,
      description: editForm.description,
    })
    ElMessage.success('已保存')
    await loadTree()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '保存失败')
  } finally {
    saving.value = false
  }
}

async function moveNode(): Promise<void> {
  if (!current.value) {
    return
  }
  moving.value = true
  try {
    await moduleApi.move(current.value.id, parentId.value)
    ElMessage.success('已换父节点')
    current.value = null
    await loadTree()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '换父失败')
  } finally {
    moving.value = false
  }
}

function onSelectionChange(ids: number[]): void {
  selectedIds.value = ids
}

async function removeNode(): Promise<void> {
  if (!current.value) {
    return
  }
  try {
    await ElMessageBox.confirm(
      `确认删除测试节点「${current.value.name}」？会连同其下级节点一起删除；`
      + '子树内仍有用例 / 缺陷 / 知识时会被拒绝。',
      '删除确认',
      { type: 'warning' },
    )
  } catch {
    return
  }
  removing.value = true
  try {
    const result = await moduleApi.remove(current.value.id)
    ElMessage.success(result.nodes > 1 ? `已删除 ${result.nodes} 个节点` : '已删除')
    selectedIds.value = []
    moduleTreeRef.value?.clearSelection()
    current.value = null
    await loadTree()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '删除失败')
  } finally {
    removing.value = false
  }
}

async function batchRemove(): Promise<void> {
  if (!selectedIds.value.length || !projectId.value) {
    return
  }
  try {
    await ElMessageBox.confirm(
      `确认删除选中的 ${selectedIds.value.length} 个测试节点？父节点会连同下级一起删除；`
      + '任一子树内仍有用例 / 缺陷 / 知识时，本次不会删除任何节点。',
      '批量删除确认',
      { type: 'warning' },
    )
  } catch {
    return
  }
  batchRemoving.value = true
  try {
    const result = await moduleApi.batchRemove(selectedIds.value, projectId.value)
    ElMessage.success(`已删除 ${result.deleted} 个节点（${result.roots} 棵子树）`)
    selectedIds.value = []
    moduleTreeRef.value?.clearSelection()
    current.value = null
    await loadTree()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '批量删除失败')
  } finally {
    batchRemoving.value = false
  }
}

async function saveCapabilities(): Promise<void> {
  if (!current.value) {
    return
  }
  savingCaps.value = true
  try {
    await moduleApi.setCapabilities(
      current.value.id,
      capabilities.value.map((item) => ({
        capability: item.code,
        enabled: item.enabled,
        promptCode: item.promptCode || null,
      })),
    )
    ElMessage.success('能力绑定已保存')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '保存失败')
  } finally {
    savingCaps.value = false
  }
}

function openCreate(): void {
  const roles = roleNames.value
  const index = current.value ? roles.indexOf(current.value.nodeType) : -1
  Object.assign(createForm, {
    name: '',
    nodeType: roles[Math.min(index + 1, roles.length - 1)] ?? roles[0],
    parentId: current.value?.id ?? null,
    description: '',
  })
  dialogVisible.value = true
}

async function createNode(): Promise<void> {
  if (!createForm.name.trim()) {
    ElMessage.warning('名称为必填项')
    return
  }
  if (!projectId.value) {
    ElMessage.warning('请先选择项目')
    return
  }
  creating.value = true
  try {
    await moduleApi.create({
      projectId: projectId.value,
      name: createForm.name,
      nodeType: createForm.nodeType,
      parentId: createForm.parentId,
      description: createForm.description,
    })
    ElMessage.success('已创建')
    dialogVisible.value = false
    await loadTree()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '创建失败')
  } finally {
    creating.value = false
  }
}

/** 换项目后旧节点的勾选不再有效，清干净避免误删别的项目。 */
function resetSelection(): void {
  selectedIds.value = []
  moduleTreeRef.value?.clearSelection()
}

/** 页面里的项目下拉与顶栏共用同一份选择，两处切换都要互相跟随。 */
function onProjectChange(value: number | null): void {
  if (value) {
    appStore.selectProject(value)
  }
  versionId.value = null
  resetSelection()
  void loadVersionOptions()
  void loadTree()
}

/** 按当前项目(+版本)需求的建议功能点补全功能点树；只追加，不覆盖已有节点。 */
async function autoCreateFromRequirements(): Promise<void> {
  if (!projectId.value) {
    ElMessage.warning('请先选择项目')
    return
  }
  autoCreating.value = true
  try {
    const result = await moduleApi.autoCreateFromRequirements(projectId.value, versionId.value ?? undefined)
    ElMessage.success(
      `已按需求补全测试节点：新建 ${result.created} 个节点，关联 ${result.linked} 条需求`
      + (result.skipped ? `，跳过 ${result.skipped} 条` : ''),
    )
    await loadTree()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '自动创建失败')
  } finally {
    autoCreating.value = false
  }
}

watch(
  () => appStore.currentProjectId,
  (value) => {
    const requestedProjectId = Number(route.query.projectId ?? 0)
    if (requestedProjectId > 0) {
      appStore.selectProject(requestedProjectId)
      void router.replace({ query: { ...route.query, projectId: undefined } })
      if (requestedProjectId === value && requestedProjectId !== projectId.value) {
        current.value = null
        projectId.value = requestedProjectId
        resetSelection()
        void loadTree()
      }
      return
    }
    if (value && value !== projectId.value) {
      current.value = null
      projectId.value = value
      resetSelection()
      void loadTree()
    }
  },
  { immediate: true },
)

/** 加载模块层级角色名配置。 */
async function loadModuleTypes(): Promise<void> {
  try {
    const configs = await settingsApi.config()
    moduleTypes.value =
      configs.find((item) => item.key === MODULE_TYPES_KEY)?.value || 'module,submodule,feature'
  } catch {
    // 加载失败保留默认值，不阻塞模块树
  }
}

async function saveModuleTypes(): Promise<void> {
  const seen: string[] = []
  moduleTypes.value.split(',').forEach((segment) => {
    const name = segment.trim()
    if (name && !seen.includes(name)) {
      seen.push(name)
    }
  })
  if (!seen.length) {
    ElMessage.warning('层级角色名不能为空')
    return
  }
  if (seen.length > 6) {
    ElMessage.warning('最多支持 6 个层级角色名，超出部分已忽略')
  }
  const names = seen.slice(0, 6)
  moduleTypes.value = names.join(',')
  savingTypes.value = true
  try {
    await settingsApi.updateConfig([
      { key: MODULE_TYPES_KEY, value: moduleTypes.value, valueType: 'string' },
    ])
    ElMessage.success('已保存')
    await loadModuleTypes()
    await loadTree()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '保存失败')
  } finally {
    savingTypes.value = false
  }
}

const activatedOnce = ref(false)

onMounted(() => {
  void loadModuleTypes()
  void loadVersionOptions()
})
onActivated(() => {
  // keep-alive 首次激活与 mount 同时发生，跳过以免重复拉取
  if (activatedOnce.value) {
    void loadTree()
    void loadModuleTypes()
    void loadVersionOptions()
  }
  activatedOnce.value = true
})
</script>

<style scoped>
.module-types-panel {
  margin-bottom: 14px;
}

.module-batch-hint {
  margin: -4px 0 12px;
  font-size: 12px;
  line-height: 1.5;
}

.module-types-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 6px;
}

.module-types-head h3 {
  margin: 0;
  font-size: 15px;
}

.module-types-hint {
  font-size: 12px;
  line-height: 1.5;
  margin-top: 4px;
}

.module-layout {
  display: grid;
  grid-template-columns: minmax(280px, 360px) 1fr;
  gap: 12px;
  align-items: start;
}

.module-tree-panel {
  min-height: 420px;
}

.module-detail {
  min-height: 420px;
}

.module-detail__head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
  flex-wrap: wrap;
}

.module-detail__head h3 {
  margin: 0;
  font-size: 16px;
}

.module-detail__form {
  max-width: 520px;
}

.module-detail__hint {
  font-size: 12px;
  margin: 0 0 10px;
}

.cap-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-bottom: 12px;
}

.cap-row {
  display: flex;
  align-items: center;
  gap: 10px;
}

.cap-row__label {
  width: 140px;
}
</style>
