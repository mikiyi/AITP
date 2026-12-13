<template>
  <div class="page">
    <div class="page-header">
      <h2 class="page-title">知识库设置</h2>
      <div class="toolbar" style="margin: 0">
        <el-button :icon="Refresh" @click="load">刷新</el-button>
        <el-button :icon="FolderOpened" @click="migrateVisible = true">迁移目录</el-button>
        <el-button :icon="RefreshRight" :loading="reindexing" @click="doReindex">重建索引</el-button>
        <el-button :loading="restoring" :disabled="loading" @click="restore">恢复默认</el-button>
        <el-button type="primary" :icon="Check" :loading="saving" @click="save">保存</el-button>
      </div>
    </div>

    <el-alert type="info" :closable="false" show-icon class="kb-retrieval-hint">
      <template #title>两条检索链路：正式知识库用 RAG，本地知识池用 SAG2</template>
      <div class="kb-retrieval-hint__row">
        <el-tag size="small" effect="plain" type="primary">RAG</el-tag>
        正式知识库：字面/同义词召回 + 向量召回（需配好向量模型）按 RRF 融合后再交给大模型整合；未配置向量模型时自动只用关键词，不阻塞问答。
      </div>
      <div class="kb-retrieval-hint__row">
        <el-tag size="small" effect="plain" type="success">SAG2</el-tag>
        本地知识池：本机加密索引 + 中文 2-gram 关键词召回，不依赖向量模型；命中结果再与正式库做二次 RRF 融合（同内容正式库优先），资料默认不出本机。
      </div>
    </el-alert>

    <div class="panel panel-pad">
      <div class="pool-head">
        <div>
          <h3>正式知识库（RAG）</h3>
          <div class="muted">
            条目以 Markdown 落盘、SQLite 只存索引与元数据；问答检索走 RAG，命中正文带引用编号交给模型整合。
          </div>
        </div>
      </div>
      <el-form label-width="180px" v-loading="loading">
        <el-form-item label="Markdown 存放目录">
          <el-input v-model="storagePath" placeholder="留空则使用默认目录（AITP_ROOT/knowledge）" />
          <div class="muted form-hint">
            正式知识条目以 .md 文件落盘，SQLite 只存索引与元数据；路径会展开 ~ 并转成绝对路径后写入配置。
          </div>
        </el-form-item>

        <el-form-item label="文件模式">
          <el-radio-group v-model="fileMode">
            <el-radio value="mirror">双写文件（mirror）</el-radio>
            <el-radio value="db_only">仅数据库（db_only）</el-radio>
          </el-radio-group>
        </el-form-item>

        <el-form-item label="启动时重建索引">
          <el-switch v-model="autoReindex" />
          <div class="muted form-hint">开启后启动会扫描知识库目录，按文件内容重建索引</div>
        </el-form-item>

        <el-form-item label="问答助手默认模式">
          <el-radio-group v-model="assistantDefaultMode">
            <el-radio value="llm">基于大模型回答</el-radio>
            <el-radio value="kb">基于知识库回答</el-radio>
            <el-radio value="hybrid">知识库+大模型补强</el-radio>
          </el-radio-group>
          <div class="muted form-hint">
            打开知识库问答助手时预选该模式；助手备注文案右侧的「默认」标识会跟随这里变化。默认为“知识库+大模型补强”模式。
          </div>
        </el-form-item>
      </el-form>

      <el-descriptions :column="4" border size="small" class="storage-info">
        <el-descriptions-item label="当前目录">{{ storage.storagePath || '-' }}</el-descriptions-item>
        <el-descriptions-item label="目录状态">
          <el-tag size="small" effect="plain" :type="storage.exists ? 'success' : 'info'">
            {{ storage.exists ? '已存在' : '不存在' }}
          </el-tag>
        </el-descriptions-item>
        <el-descriptions-item label="落盘文件">{{ storage.fileCount }}</el-descriptions-item>
        <el-descriptions-item label="正式条目">{{ storage.articleCount }}</el-descriptions-item>
      </el-descriptions>
    </div>

    <div class="panel panel-pad pool-panel">
      <div class="pool-head">
        <div>
          <h3>本地知识池（SAG2）</h3>
          <div class="muted">
            把本机目录里的资料建成加密索引参与问答检索：检索用中文 2-gram 关键词召回（SAG2），不依赖向量模型，命中后再与正式库做 RRF 融合；资料不出本机，也不开放给 MCP 调用。
          </div>
        </div>
        <div class="pool-head-actions">
          <el-button size="small" :loading="poolReleasing" @click="releaseAllPools">释放全部内存</el-button>
          <el-button size="small" :loading="poolLoading" @click="loadPoolState">刷新状态</el-button>
          <el-button size="small" type="primary" :icon="Plus" @click="openCreatePool">新建知识池</el-button>
        </div>
      </div>

      <el-form label-width="180px" class="pool-form">
        <el-form-item label="启用本地知识池">
          <el-switch v-model="poolSettings.enabled" :loading="poolSaving" @change="savePoolSettings" />
          <div class="muted form-hint">关闭后检索完全不合并本地资料，只有正式知识库参与</div>
        </el-form-item>

        <el-form-item label="参与的资料类型">
          <el-checkbox v-model="poolSettings.docs" :disabled="!poolSettings.enabled" @change="savePoolSettings">
            文档（md / txt / pdf / docx）
          </el-checkbox>
          <el-checkbox v-model="poolSettings.images" :disabled="!poolSettings.enabled" @change="savePoolSettings">
            图片（本地 OCR 取字，可选本地视觉模型补描述）
          </el-checkbox>
          <div class="muted form-hint">
            文字截图走本机 OCR；装了本地视觉模型才会给纯图补一句描述。图片不参与任何外发，也不离开本机。
          </div>
        </el-form-item>

        <el-form-item label="参与哪些问答">
          <el-checkbox v-model="poolSettings.answer_kb" :disabled="!poolSettings.enabled" @change="savePoolSettings">
            基于知识库回答
          </el-checkbox>
          <el-checkbox v-model="poolSettings.answer_hybrid" :disabled="!poolSettings.enabled" @change="savePoolSettings">
            知识库 + 大模型补强
          </el-checkbox>
        </el-form-item>

        <el-form-item label="外发方式">
          <el-checkbox v-model="poolSettings.egress_masked" :disabled="!poolSettings.enabled" @change="savePoolSettings">
            允许脱敏后的文字交给云端模型
          </el-checkbox>
          <div class="muted form-hint">
            默认不外发：本地资料只喂给本机模型；勾选后也只发脱敏后的文字，原始文件与图片始终留在本机。
          </div>
        </el-form-item>
      </el-form>

      <el-alert
        type="info"
        :closable="false"
        show-icon
        class="pool-hint"
        title="加载后的索引会常驻内存以便快速检索，不会自动释放；单池索引上限 1 GB，总占用不超过 2 GB 或可用内存的 25%，空闲 15 分钟后自动释放，也可手动释放。"
      />

      <el-descriptions :column="3" border size="small" class="pool-runtime">
        <el-descriptions-item label="常驻内存">{{ formatBytes(poolRuntime.residentBytes) }}</el-descriptions-item>
        <el-descriptions-item label="常驻池数">{{ poolRuntime.residentPools }}</el-descriptions-item>
        <el-descriptions-item label="上限">
          {{ formatBytes(poolRuntime.limitBytes) }}（单池 {{ formatBytes(poolRuntime.singlePoolLimitBytes) }}）
        </el-descriptions-item>
      </el-descriptions>

      <el-table :data="pools" size="small" class="pool-table" empty-text="还没有本地知识池">
        <el-table-column prop="name" label="池名称" min-width="140" />
        <el-table-column prop="rootPath" label="资料目录" min-width="220" show-overflow-tooltip />
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <el-tag size="small" :type="poolStateType(row.state)">{{ poolStateText(row.state) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="参与检索" width="90">
          <template #default="{ row }">
            <el-tag v-if="row.enabled" size="small" effect="plain" type="success">启用</el-tag>
            <span v-else class="muted">停用</span>
          </template>
        </el-table-column>
        <el-table-column label="文档 / 块" width="100">
          <template #default="{ row }">{{ row.docCount }} / {{ row.chunkCount }}</template>
        </el-table-column>
        <el-table-column label="索引大小" width="100">
          <template #default="{ row }">{{ row.hasIndex ? formatBytes(row.indexBytes) : '-' }}</template>
        </el-table-column>
        <el-table-column label="常驻" width="90">
          <template #default="{ row }">
            <el-tag v-if="residentOf(row.id)" size="small" effect="plain" type="success">已常驻</el-tag>
            <span v-else class="muted">-</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="360">
          <template #default="{ row }">
            <el-button
              link
              size="small"
              :loading="busyPools.includes(row.id)"
              :disabled="row.state === 'indexing'"
              @click="startPoolIndex(row)"
            >
              {{ row.hasIndex ? '重建索引' : '建索引' }}
            </el-button>
            <el-button
              link
              size="small"
              :loading="busyPools.includes(row.id)"
              :disabled="!row.hasIndex || row.state === 'indexing'"
              @click="toggleResident(row)"
            >
              {{ residentOf(row.id) ? '释放内存' : '加载到内存' }}
            </el-button>
            <el-button link size="small" :disabled="row.state === 'indexing'" @click="openEditPool(row)">
              编辑目录
            </el-button>
            <el-button link size="small" :disabled="!row.hasIndex" @click="clearPoolIndex(row)">
              清除索引
            </el-button>
            <el-button
              link
              size="small"
              type="danger"
              :disabled="row.state === 'indexing'"
              @click="deletePool(row)"
            >
              删除
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <div class="panel panel-pad notes">
      <h3>知识治理规则</h3>
      <ul>
        <li>AI 产出物先进「待审核池」，审核通过才成为正式知识库条目并计入数字资产。</li>
        <li>编辑已发布条目会产生新版本，旧版本仍可检索，直到新版本审核通过。</li>
        <li>被下游引用的条目禁止撤销与删除，会返回引用清单。</li>
        <li>撤销后的条目退出全文检索，但记录保留可追溯。</li>
        <li>改存放目录只改配置；要真正搬文件请用「迁移目录」，搬完自动按新目录重建索引。</li>
        <li>文件被外部改过或丢失时，用「重建索引」以文件为准回填数据库并重建全文索引。</li>
      </ul>
    </div>

    <el-dialog
      v-model="poolDialogVisible"
      :title="poolDialogMode === 'create' ? '新建知识池' : '编辑知识池'"
      width="560px"
    >
      <el-form label-width="110px">
        <el-form-item label="池名称" required>
          <el-input
            v-model="poolForm.name"
            :disabled="poolDialogMode === 'edit'"
            placeholder="如：研发规范"
          />
        </el-form-item>
        <el-form-item label="资料目录" required>
          <el-input v-model="poolForm.rootPath" placeholder="如 D:\docs\规范" />
          <div class="muted form-hint">
            填写本机绝对路径；只读扫描，不复制、不上传。更换目录会清除旧索引，需要重新建索引。
          </div>
        </el-form-item>
        <el-form-item label="参与的资料">
          <el-checkbox :model-value="true" disabled>文档（md / txt / pdf / docx）</el-checkbox>
          <el-checkbox v-model="poolForm.images" :disabled="poolImageMode === 'none'">
            图片（本地 OCR 取字）
          </el-checkbox>
          <div v-if="poolImageMode === 'none'" class="muted form-hint">
            本机未检测到 OCR 引擎或本地视觉模型，暂不能参与图片。
          </div>
        </el-form-item>
        <el-form-item label="启用">
          <el-switch v-model="poolForm.enabled" />
          <div class="muted form-hint">启用后该池资料才会参与知识库问答检索。</div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="poolDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="poolDialogSaving" @click="submitPool">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="migrateVisible" title="迁移知识库存放目录" width="560px">
      <el-alert
        type="warning"
        :closable="false"
        show-icon
        title="迁移会把当前目录下的 .md 复制到新目录，再以新目录重建索引，并清理旧目录里的同名文件"
      />
      <el-input v-model="migrateTarget" class="migrate-input" placeholder="新目录的绝对路径" />
      <div class="muted form-hint">
        当前目录：{{ storage.storagePath || '-' }}
      </div>
      <template #footer>
        <el-button @click="migrateVisible = false">取消</el-button>
        <el-button type="primary" :loading="migrating" @click="doMigrate">开始迁移</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onActivated, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Check, FolderOpened, Plus, Refresh, RefreshRight } from '@element-plus/icons-vue'
import { knowledgeApi } from '@/api'
import type {
  KnowledgePool,
  KnowledgePoolRuntime,
  KnowledgePoolSettings,
  KnowledgeStorage,
} from '@/api/types'
import { useRestoreDefaults } from '@/composables/useRestoreDefaults'
import { useKnowledgeAssistantStore } from '@/stores/knowledgeAssistant'

const assistantStore = useKnowledgeAssistantStore()

const storage = ref<KnowledgeStorage>({
  storagePath: '',
  fileMode: 'mirror',
  autoReindex: false,
  assistantDefaultMode: 'hybrid',
  articleCount: 0,
  fileCount: 0,
  exists: false,
})

const loading = ref(false)
const saving = ref(false)
const reindexing = ref(false)
const migrating = ref(false)
const migrateVisible = ref(false)
const migrateTarget = ref('')

const storagePath = ref('')
const fileMode = ref('mirror')
const autoReindex = ref(false)
const assistantDefaultMode = ref('hybrid')

/** 本地知识池：列表、常驻内存快照与参与范围设置。 */
const pools = ref<KnowledgePool[]>([])
const poolRuntime = ref<KnowledgePoolRuntime>({
  residentBytes: 0,
  residentPools: 0,
  limitBytes: 0,
  singlePoolLimitBytes: 0,
  availableBytes: 0,
  idleReleaseSeconds: 900,
  items: [],
})
const poolSettings = ref<KnowledgePoolSettings>({
  enabled: false,
  docs: true,
  images: false,
  answer_kb: true,
  answer_hybrid: true,
  egress_masked: false,
})
const poolLoading = ref(false)
const poolSaving = ref(false)
const poolReleasing = ref(false)
const busyPools = ref<number[]>([])

/** 新建 / 编辑池对话框：目录是页面上的唯一录入口，编辑时名称只读。 */
const poolDialogVisible = ref(false)
const poolDialogMode = ref<'create' | 'edit'>('create')
const poolDialogSaving = ref(false)
const poolImageMode = ref<'ocr+vlm' | 'ocr' | 'vlm' | 'none'>('none')
const poolForm = ref({ id: 0, name: '', rootPath: '', images: false, enabled: false })

async function load(): Promise<void> {
  loading.value = true
  try {
    const info = await knowledgeApi.storage()
    storage.value = info
    storagePath.value = info.storagePath
    fileMode.value = info.fileMode || 'mirror'
    autoReindex.value = info.autoReindex
    assistantDefaultMode.value = info.assistantDefaultMode || 'hybrid'
    assistantStore.setDefaultMode(assistantDefaultMode.value)
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '加载失败')
  } finally {
    loading.value = false
  }
}

async function save(): Promise<void> {
  saving.value = true
  try {
    const info = await knowledgeApi.updateStorage({
      storagePath: storagePath.value.trim(),
      fileMode: fileMode.value,
      autoReindex: autoReindex.value,
      assistantDefaultMode: assistantDefaultMode.value,
    })
    assistantStore.setDefaultMode(info.assistantDefaultMode)
    ElMessage.success('已保存')
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '保存失败')
  } finally {
    saving.value = false
  }
}

/** 知识库设置整页恢复默认：目录、文件模式、启动重建索引、问答助手默认模式。 */
const { restoring, restore } = useRestoreDefaults(
  'knowledge',
  load,
  '知识库设置（存放目录会回到默认，已有文件不会自动搬动）',
)

function revivedText(revived: number): string {
  return revived > 0 ? `，找回已删除条目 ${revived}` : ''
}

async function doReindex(): Promise<void> {
  reindexing.value = true
  try {
    const result = await knowledgeApi.reindex()
    if (result.mode === 'db_only') {
      ElMessage.info('仅数据库模式不读取目录文件，已按库里内容重建全文索引')
    } else {
      ElMessage.success(
        `索引已重建：扫描 ${result.scanned} 个文件，新增 ${result.imported}，更新 ${result.updated}${revivedText(result.revived)}，跳过 ${result.skipped}`,
      )
    }
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '重建索引失败')
  } finally {
    reindexing.value = false
  }
}

async function doMigrate(): Promise<void> {
  if (!migrateTarget.value.trim()) {
    ElMessage.warning('请填写新目录')
    return
  }
  try {
    await ElMessageBox.confirm(
      `确认把知识库文件迁移到「${migrateTarget.value.trim()}」？旧目录中的同名文件会被清理。`,
      '迁移确认',
      { type: 'warning' },
    )
  } catch {
    return
  }
  migrating.value = true
  try {
    const result = await knowledgeApi.migrateStorage({ targetPath: migrateTarget.value.trim() })
    ElMessage.success(
      `迁移完成：复制 ${result.copied} 个文件，新增 ${result.imported}，更新 ${result.updated}${revivedText(result.revived)}，跳过 ${result.skipped}`,
    )
    migrateVisible.value = false
    migrateTarget.value = ''
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '迁移失败')
  } finally {
    migrating.value = false
  }
}

/** 读取本地知识池的列表、常驻内存与设置项；任一失败只提示，不阻断页面其余部分。 */
async function loadPoolState(): Promise<void> {
  poolLoading.value = true
  try {
    const [list, runtime, settings] = await Promise.all([
      knowledgeApi.pools(),
      knowledgeApi.poolRuntime(),
      knowledgeApi.poolSettings(),
    ])
    pools.value = list.items
    poolRuntime.value = runtime
    poolSettings.value = settings.settings
    poolImageMode.value = settings.imageMode ?? 'none'
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '本地知识池状态加载失败')
  } finally {
    poolLoading.value = false
  }
}

/** 建索引是后台任务：轮询到所有池都不再 indexing 为止。 */
let poolPollTimer: ReturnType<typeof setTimeout> | null = null

function stopPoolPolling(): void {
  if (poolPollTimer !== null) {
    clearTimeout(poolPollTimer)
    poolPollTimer = null
  }
}

async function pollPoolState(): Promise<void> {
  try {
    const list = await knowledgeApi.pools()
    pools.value = list.items
  } catch {
    // 轮询失败不打扰用户，下一次刷新会回读真实状态
  }
  if (pools.value.some((item) => item.state === 'indexing')) {
    poolPollTimer = setTimeout(() => void pollPoolState(), 1000)
  } else {
    poolPollTimer = null
  }
}

function openCreatePool(): void {
  poolDialogMode.value = 'create'
  poolForm.value = { id: 0, name: '', rootPath: '', images: false, enabled: true }
  poolDialogVisible.value = true
}

function openEditPool(row: KnowledgePool): void {
  poolDialogMode.value = 'edit'
  poolForm.value = {
    id: row.id,
    name: row.name,
    rootPath: row.rootPath,
    images: row.modalities.includes('image'),
    enabled: row.enabled,
  }
  poolDialogVisible.value = true
}

async function submitPool(): Promise<void> {
  const name = poolForm.value.name.trim()
  const rootPath = poolForm.value.rootPath.trim()
  if (!name) {
    ElMessage.warning('请填写池名称')
    return
  }
  if (!rootPath) {
    ElMessage.warning('请填写资料目录的绝对路径')
    return
  }
  const modalities = poolForm.value.images ? 'doc,image' : 'doc'
  poolDialogSaving.value = true
  try {
    if (poolDialogMode.value === 'create') {
      await knowledgeApi.poolCreate({ name, rootPath, modalities, enabled: poolForm.value.enabled })
      ElMessage.success('已创建知识池，请点「建索引」开始索引资料')
    } else {
      const updated = await knowledgeApi.poolUpdate(poolForm.value.id, {
        rootPath,
        modalities,
        enabled: poolForm.value.enabled,
      })
      ElMessage.success(
        updated.reindexRequired ? '目录已更新，旧索引已清除，请重新建索引' : '已保存',
      )
    }
    poolDialogVisible.value = false
    await loadPoolState()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '保存失败')
  } finally {
    poolDialogSaving.value = false
  }
}

/** 手动触发建索引；后台线程跑完后由轮询把状态刷新到可用。 */
async function startPoolIndex(row: KnowledgePool): Promise<void> {
  busyPools.value = [...busyPools.value, row.id]
  try {
    await knowledgeApi.poolIndex(row.id)
    ElMessage.success('已开始建索引，完成后状态会自动更新')
    stopPoolPolling()
    await pollPoolState()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '建索引失败')
  } finally {
    busyPools.value = busyPools.value.filter((id) => id !== row.id)
  }
}

async function clearPoolIndex(row: KnowledgePool): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `确认清除「${row.name}」的索引？原目录中的资料不会被删除。`,
      '清除索引',
      { type: 'warning' },
    )
  } catch {
    return
  }
  try {
    await knowledgeApi.poolClear(row.id)
    ElMessage.success('索引已清除')
    await loadPoolState()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '清除失败')
  }
}

async function deletePool(row: KnowledgePool): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `确认删除「${row.name}」？只删除池配置与加密索引，不会动原目录中的任何文件。`,
      '删除知识池',
      { type: 'warning' },
    )
  } catch {
    return
  }
  try {
    await knowledgeApi.poolDelete(row.id)
    ElMessage.success('已删除')
    await loadPoolState()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '删除失败')
  }
}

/** 勾选即保存：总开关、资料类型、问答模式、外发方式都走这里。 */
async function savePoolSettings(): Promise<void> {
  poolSaving.value = true
  try {
    const payload = await knowledgeApi.updatePoolSettings({ ...poolSettings.value })
    poolSettings.value = payload.settings
    ElMessage.success('已保存')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '保存失败')
    // 后端拒绝（例如没有本地视觉模型却勾了图片）时回读真实状态，避免页面显示与实际不一致
    await loadPoolState()
  } finally {
    poolSaving.value = false
  }
}

function residentOf(id: number): boolean {
  return poolRuntime.value.items.some((item) => item.poolId === id)
}

async function toggleResident(row: KnowledgePool): Promise<void> {
  busyPools.value = [...busyPools.value, row.id]
  const wasResident = residentOf(row.id)
  try {
    const resp = wasResident
      ? await knowledgeApi.poolRelease(row.id)
      : await knowledgeApi.poolLoad(row.id)
    poolRuntime.value = resp.runtime
    ElMessage.success(wasResident ? '已释放内存' : '已加载到内存')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '操作失败')
  } finally {
    busyPools.value = busyPools.value.filter((id) => id !== row.id)
  }
}

async function releaseAllPools(): Promise<void> {
  poolReleasing.value = true
  try {
    const resp = await knowledgeApi.poolReleaseAll()
    poolRuntime.value = resp.runtime
    ElMessage.success(resp.released > 0 ? `已释放 ${resp.released} 份常驻索引` : '当前没有常驻索引')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '释放失败')
  } finally {
    poolReleasing.value = false
  }
}

/** 容量显示与后端提示同一套换算，避免两边数字对不上。 */
function formatBytes(size: number): string {
  const value = Math.max(0, Number(size) || 0)
  if (value < 1024) return `${value.toFixed(0)} B`
  if (value < 1024 ** 2) return `${(value / 1024).toFixed(1)} KB`
  if (value < 1024 ** 3) return `${(value / 1024 ** 2).toFixed(1)} MB`
  return `${(value / 1024 ** 3).toFixed(1)} GB`
}

const POOL_STATE_TEXT: Record<string, string> = {
  empty: '未建索引',
  indexing: '建索引中',
  ready: '可用',
  failed: '失败',
}

function poolStateText(state: string): string {
  return POOL_STATE_TEXT[state] ?? state
}

function poolStateType(state: string): 'success' | 'warning' | 'danger' | 'info' {
  if (state === 'ready') return 'success'
  if (state === 'indexing') return 'warning'
  if (state === 'failed') return 'danger'
  return 'info'
}

let activatedOnce = false
onMounted(() => {
  void load()
  void loadPoolState()
})
onActivated(() => {
  // keep-alive 首次挂载时 onActivated 也会触发，跳过以免重复请求
  if (activatedOnce) {
    void load()
    void loadPoolState()
  }
  activatedOnce = true
})
onBeforeUnmount(stopPoolPolling)
</script>

<style scoped>
.form-hint {
  width: 100%;
  font-size: 12px;
  line-height: 1.5;
  margin-top: 4px;
}

.kb-retrieval-hint {
  margin-bottom: 16px;
}

.kb-retrieval-hint__row {
  margin-top: 6px;
  line-height: 1.6;
}

.kb-retrieval-hint__row .el-tag {
  margin-right: 6px;
}

.storage-info {
  margin-top: 8px;
}

.migrate-input {
  margin: 12px 0 6px;
}

.notes {
  margin-top: 16px;
}

.pool-panel {
  margin-top: 16px;
}

.pool-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.pool-head h3 {
  margin: 0 0 4px;
  font-size: 15px;
}

.pool-head-actions {
  display: flex;
  gap: 8px;
  flex-shrink: 0;
}

.pool-form {
  margin-top: 12px;
}

.pool-hint {
  margin: 4px 0 12px;
}

.pool-runtime {
  margin-bottom: 12px;
}

.pool-table {
  width: 100%;
}

.notes h3 {
  margin: 0 0 8px;
  font-size: 15px;
}

.notes ul {
  margin: 0;
  padding-left: 18px;
  color: var(--aitp-text-weak);
  line-height: 1.9;
}
</style>
