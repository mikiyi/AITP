<template>
  <div class="page">
    <div class="page-header">
      <h2 class="page-title">测试用例</h2>
      <div class="toolbar" style="margin: 0">
        <el-button
          v-if="detail?.caseType === 'interface'"
          type="primary"
          :icon="VideoPlay"
          :loading="running"
          @click="runInterface"
        >
          执行接口用例
        </el-button>
        <el-button :icon="Refresh" :loading="loading" @click="load">刷新</el-button>
        <el-button :icon="Back" @click="router.back()">返回</el-button>
      </div>
    </div>

    <el-skeleton v-if="loading" :rows="6" animated />

    <div v-else-if="detail" class="case-detail">
      <div class="panel panel-pad">
        <div class="case-detail__head">
          <div>
            <div class="case-detail__no muted">{{ detail.caseNo }}</div>
            <h3 class="case-detail__title">{{ detail.title }}</h3>
          </div>
          <div class="case-detail__tags">
            <el-tag size="small" effect="plain">{{ caseTypeText(detail.caseType) }}</el-tag>
            <el-tag :type="priorityTag(detail.priority)" size="small" effect="plain">{{ detail.priority }}</el-tag>
            <el-tag :type="statusTag(detail.status)" size="small" effect="plain">
              {{ statusLabel(detail.status) }}
            </el-tag>
          </div>
        </div>

        <el-descriptions :column="3" border size="small" class="case-detail__desc">
          <el-descriptions-item label="项目">{{ detail.projectName || detail.projectId }}</el-descriptions-item>
          <el-descriptions-item label="功能点">
            <span :title="detail.modulePath || undefined">{{ (detail.modulePath || '').split('/').filter(Boolean).pop() || (detail.moduleId ?? '-') }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="需求">{{ detail.requirementTitle || (detail.requirementId ?? '-') }}</el-descriptions-item>
          <el-descriptions-item label="来源">{{ caseSourceText(detail.source ?? '') || '-' }}</el-descriptions-item>
          <el-descriptions-item label="标签">{{ detail.tags ?? '-' }}</el-descriptions-item>
          <el-descriptions-item label="创建时间">{{ dateTimeText(detail.createdAt) }}</el-descriptions-item>
        </el-descriptions>
      </div>

      <div class="panel panel-pad">
        <div class="section-title">前置条件</div>
        <div class="pre">{{ detail.preconditions || '无' }}</div>

        <div class="section-title">执行步骤</div>
        <el-table :data="detail.steps || []" size="small" border>
          <el-table-column type="index" label="#" width="50" />
          <el-table-column label="操作步骤" min-width="220">
            <template #default="{ row }"><span class="pre-line">{{ row.action }}</span></template>
          </el-table-column>
          <el-table-column label="预期结果" min-width="220">
            <template #default="{ row }"><span class="pre-line">{{ row.expected }}</span></template>
          </el-table-column>
        </el-table>

        <div class="section-title">整体预期结果</div>
        <div class="pre">{{ detail.expectedResult || '无' }}</div>

        <template v-if="testDataRaw">
          <div class="section-title">测试数据</div>
          <div class="pre">{{ testDataRaw }}</div>
          <div class="test-data-meta">
            <el-button size="small" :loading="previewLoading" @click="loadTestDataPreview">解析预览</el-button>
            <el-tag v-if="testDataPreview" size="small" effect="plain" :type="testDataPreview.kind === 'empty' ? 'info' : 'success'">
              {{ testDataPreviewLabel }}
            </el-tag>
            <span class="muted test-data-meta__hint">自动化 / 性能执行自动消费该数据</span>
          </div>
          <div v-if="testDataPreview && testDataPreview.sampleRows.length" class="pre text-mono">
            {{ testDataPreview.sampleRows.map((r) => r.join(' | ')).join('\n') }}
          </div>
          <div v-else-if="testDataPreview && testDataPreview.textSample" class="pre text-mono">
            {{ testDataPreview.textSample }}
          </div>
        </template>
      </div>

      <div v-if="detail.caseType === 'interface'" class="panel panel-pad">
        <div class="section-title">接口定义</div>
        <el-descriptions v-if="interfaceEntries.length" :column="2" border size="small">
          <el-descriptions-item v-for="item in interfaceEntries" :key="item.key" :label="item.key">
            <span class="iface-value">{{ item.value || '-' }}</span>
          </el-descriptions-item>
        </el-descriptions>
        <el-empty v-else description="还没有填写接口URL、请求参数与断言" :image-size="60" />
      </div>

      <div class="panel panel-pad">
        <div class="section-title">执行证据</div>
        <p class="muted">查看这条用例最近执行留下的请求 / 响应 / 断言快照，定位失败原因时不用再翻轮次。</p>
        <el-button :icon="Document" @click="evidenceVisible = true">查看执行证据</el-button>
      </div>

      <div class="panel panel-pad">
        <AttachmentManager
          owner-type="test_case"
          :owner-id="detail.id"
          title="用例附件"
          hint="接口报文样例、测试数据文件、需求截图等参考资料，随用例长期保留。"
        />
      </div>
    </div>

    <el-empty v-else description="用例不存在" />

    <InterfaceResultDialog v-model="resultVisible" :result="result" />

    <EvidenceDrawer
      v-model="evidenceVisible"
      :locator="evidenceLocator"
      title="用例执行证据"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Back, Document, Refresh, VideoPlay } from '@element-plus/icons-vue'
import AttachmentManager from '@/components/AttachmentManager.vue'
import EvidenceDrawer from '@/components/EvidenceDrawer.vue'
import { caseApi } from '@/api'
import type { InterfaceExecution, TestCase, TestDataPreview } from '@/api/types'
import InterfaceResultDialog from '@/components/InterfaceResultDialog.vue'
import { dateTimeText, caseSourceText, caseTypeText } from '@/utils/format'
import { useAppStore } from '@/stores/app'

const route = useRoute()
const router = useRouter()
const appStore = useAppStore()
const detail = ref<TestCase | null>(null)
const loading = ref(true)
const running = ref(false)
const result = ref<InterfaceExecution | null>(null)
const resultVisible = ref(false)
const evidenceVisible = ref(false)
/** 证据下钻定位：caseId 必带；有当前项目时一并带上，便于后端做归属校验。 */
const evidenceLocator = computed<Record<string, string | number>>(() => {
  const locator: Record<string, string | number> = { caseId: Number(detail.value?.id ?? 0) }
  if (appStore.currentProjectId) locator.projectId = appStore.currentProjectId
  return locator
})
const caseId = computed(() => {
  const id = Number(route.params.id)
  return Number.isInteger(id) && id > 0 ? id : 0
})
let loadSequence = 0

const interfaceEntries = computed(() =>
  Object.entries(detail.value?.extra ?? {}).map(([key, value]) => ({ key, value })),
)

const testDataRaw = computed(() => String(detail.value?.extra?.['测试数据'] ?? ''))
const previewLoading = ref(false)
const testDataPreview = ref<TestDataPreview | null>(null)
const testDataPreviewLabel = computed(() => {
  const p = testDataPreview.value
  if (!p) return ''
  if (p.kind === 'empty') return '空数据'
  const labels: Record<string, string> = {
    excel: 'Excel', json: 'JSON', 'inline-json': 'JSON', sql: 'SQL', txt: '文本', 'inline-text': '文本',
  }
  const base = labels[p.kind] ?? p.kind
  return p.rowCount > 0 ? `${base} · ${p.rowCount} 条记录` : `${base} · 文本`
})

async function loadTestDataPreview(): Promise<void> {
  previewLoading.value = true
  try {
    testDataPreview.value = await caseApi.previewTestData(testDataRaw.value)
  } catch (err) {
    testDataPreview.value = null
    ElMessage.error(err instanceof Error ? err.message : '测试数据解析失败')
  } finally {
    previewLoading.value = false
  }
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

function statusTag(value: string): 'success' | 'danger' | 'warning' | 'info' {
  if (value === 'pass') {
    return 'success'
  }
  if (value === 'fail') {
    return 'danger'
  }
  if (value === 'blocked') {
    return 'warning'
  }
  return 'info'
}

function statusLabel(value: string): string {
  const map: Record<string, string> = {
    not_executed: '未执行',
    pass: '通过',
    fail: '失败',
    blocked: '阻塞',
  }
  return map[value] ?? value
}

async function runInterface(): Promise<void> {
  if (!detail.value) return
  running.value = true
  try {
    result.value = await caseApi.runInterface(detail.value.id)
    resultVisible.value = true
    detail.value = await caseApi.get(detail.value.id)
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '接口执行失败')
  } finally {
    running.value = false
  }
}

async function load(): Promise<void> {
  const sequence = ++loadSequence
  const id = caseId.value
  loading.value = true
  testDataPreview.value = null
  if (!id) {
    detail.value = null
    loading.value = false
    return
  }
  try {
    const next = await caseApi.get(id)
    if (sequence === loadSequence && caseId.value === id) detail.value = next
  } catch (err) {
    if (sequence !== loadSequence || caseId.value !== id) return
    detail.value = null
    ElMessage.error(err instanceof Error ? err.message : '加载用例失败')
  } finally {
    if (sequence === loadSequence) loading.value = false
  }
}

watch(caseId, () => {
  void load()
})

onMounted(load)
</script>

<style scoped>
.case-detail__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
}

.case-detail__title {
  margin: 4px 0 0;
  font-size: 17px;
}

.case-detail__tags {
  display: flex;
  gap: 6px;
}

.case-detail__desc {
  margin-bottom: 4px;
}

.section-title {
  font-weight: 600;
  font-size: 13px;
  margin: 14px 0 8px;
}

.pre {
  white-space: pre-wrap;
  line-height: 1.7;
  background: var(--aitp-subtle);
  border: 1px solid var(--aitp-border);
  border-radius: 6px;
  padding: 10px 12px;
}

.iface-value {
  white-space: pre-wrap;
  word-break: break-all;
}

.pre-line {
  white-space: pre-line;
  word-break: break-word;
}

.test-data-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin: 8px 0;
}

.test-data-meta__hint {
  font-size: 12px;
}
</style>
