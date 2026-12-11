<template>
  <div class="page">
    <div class="page-header">
      <h2 class="page-title">回归清单明细</h2>
      <div class="toolbar" style="margin: 0">
        <el-button :icon="Back" @click="router.push('/regressions')">返回列表</el-button>
        <el-button v-if="detail" type="success" plain :icon="Collection" @click="openKnowledge">
          加入知识库
        </el-button>
        <el-button :icon="Refresh" @click="load">刷新</el-button>
      </div>
    </div>

    <el-skeleton v-if="loading && !detail" :rows="8" animated />

    <el-empty v-else-if="!detail" description="回归清单不存在，可能已被删除">
      <el-button type="primary" @click="router.push('/regressions')">回到列表</el-button>
    </el-empty>

    <template v-else>
      <div class="panel panel-pad">
        <div class="reg-head">
          <div>
            <h3 class="reg-head__title">{{ detail.title }}</h3>
            <div class="reg-head__sub muted">
              项目 {{ projectNameText }} · 版本 {{ versionText }} · 更新于 {{ dateTimeText(detail.updatedAt) }}
            </div>
          </div>
          <div class="reg-head__tags">
            <el-tag size="small" :type="riskTagType(detail.riskLevel)">风险 {{ riskText(detail.riskLevel) }}</el-tag>
            <el-tag size="small" effect="plain" :type="statusTagType(detail.status)">
              {{ statusText(detail.status) }}
            </el-tag>
            <el-tooltip
              :content="detail.source === 'ai' ? '本清单的回归点由 AI 生成过' : '本清单由手工维护'"
              placement="top"
            >
              <el-tag size="small" effect="plain">{{ detail.source === 'ai' ? 'AI 生成' : '手工维护' }}</el-tag>
            </el-tooltip>
          </div>
        </div>
        <el-alert
          v-if="nextStep"
          class="reg-head__next"
          type="info"
          show-icon
          :closable="false"
          :title="nextStep"
        />
      </div>

      <div class="panel panel-pad">
        <el-tabs v-model="tab">
          <el-tab-pane label="基本信息" name="info">
            <el-form label-width="100px" class="reg-form">
              <el-form-item label="标题" required>
                <el-input v-model="infoForm.title" placeholder="例如：支付链路 2.4 版本回归" />
              </el-form-item>
              <el-form-item label="变更范围">
                <el-input
                  v-model="infoForm.changeScope"
                  type="textarea"
                  :rows="4"
                  placeholder="本次改了什么。写不清楚就点右边「按项目版本带入」，系统会把这个版本的需求与缺陷汇总成草稿。"
                />
                <div class="reg-form__inline">
                  <el-button size="small" :loading="scopeLoading" @click="fillFromVersion">
                    按项目版本带入
                  </el-button>
                  <span class="muted">读本项目已有事实拼草稿，不消耗模型额度</span>
                </div>
                <el-alert
                  v-if="scopeReasons.length"
                  class="reg-form__reasons"
                  type="success"
                  show-icon
                  :closable="false"
                  :title="`草稿依据：${scopeReasons.join('；')}`"
                />
              </el-form-item>
              <el-form-item label="影响模块">
                <el-input v-model="infoForm.affectedModules" placeholder="例如：支付/退款、订单中心" />
              </el-form-item>
              <el-form-item label="项目版本">
                <el-select v-model="infoForm.versionId" placeholder="不指定版本" clearable style="width: 260px">
                  <el-option v-for="item in versionOptions" :key="item.value" :label="item.label" :value="item.value" />
                </el-select>
              </el-form-item>
              <el-form-item label="风险等级">
                <el-radio-group v-model="infoForm.riskLevel">
                  <el-radio value="low">低</el-radio>
                  <el-radio value="medium">中</el-radio>
                  <el-radio value="high">高</el-radio>
                </el-radio-group>
              </el-form-item>
              <el-form-item label="说明">
                <el-input v-model="infoForm.content" type="textarea" :rows="3" />
              </el-form-item>
              <el-form-item>
                <el-button type="primary" :loading="savingInfo" @click="saveInfo">保存基本信息</el-button>
                <el-button @click="resetInfoForm">放弃修改</el-button>
                <span v-if="infoHint" class="muted reg-form__hint">{{ infoHint }}</span>
              </el-form-item>
            </el-form>
          </el-tab-pane>

          <el-tab-pane name="items">
            <template #label>回归点（{{ items.length }}）</template>

            <div class="toolbar">
              <el-button type="primary" :icon="MagicStick" @click="openDraft">AI 生成回归点</el-button>
              <el-button :icon="Plus" @click="openAddItem">手工添加回归点</el-button>
              <el-button
                :icon="VideoPlay"
                :loading="runningAuto"
                :disabled="!autoItems.length"
                @click="runAutoItems"
              >
                真跑自动项（{{ autoItems.length }}）
              </el-button>
              <div class="spacer" />
              <span v-if="saveHint" class="muted save-hint">{{ saveHint }}</span>
            </div>

            <el-table :data="items" border size="small" row-key="id">
              <el-table-column prop="seq" label="#" width="52" align="center" />
              <el-table-column prop="title" label="回归点" min-width="200" show-overflow-tooltip />
              <el-table-column prop="module" label="模块" width="120" show-overflow-tooltip />
              <el-table-column prop="priority" label="优先级" width="80" align="center" />
              <el-table-column prop="verifyTarget" label="验证目标" min-width="180" show-overflow-tooltip />
              <el-table-column label="执行方式" width="92" align="center">
                <template #default="{ row }">
                  <el-tooltip
                    :content="
                      row.execMode === 'auto'
                        ? '自动：由服务端真跑绑定的接口用例，结论只认真实执行结果'
                        : '手工：由执行人回写结论，标记「通过」必须附证据'
                    "
                    placement="top"
                  >
                    <el-tag :type="row.execMode === 'auto' ? 'primary' : 'info'" size="small" effect="plain">
                      {{ row.execMode === 'auto' ? '自动' : '手工' }}
                    </el-tag>
                  </el-tooltip>
                </template>
              </el-table-column>
              <el-table-column label="结果" width="150">
                <template #default="{ row }">
                  <el-select
                    :model-value="row.result"
                    size="small"
                    style="width: 110px"
                    :disabled="row.execMode === 'auto' || isSaving(row)"
                    @change="(value: string) => onResultChange(row, value)"
                  >
                    <el-option label="通过" value="passed" />
                    <el-option label="失败" value="failed" />
                    <el-option label="阻塞" value="blocked" />
                    <el-option label="跳过" value="skipped" />
                    <el-option label="未执行" value="not_executed" />
                  </el-select>
                  <div v-if="row.executedAt" class="muted executed-at">
                    {{ row.executedBy || 'local' }} · {{ dateTimeText(row.executedAt) }}
                  </div>
                </template>
              </el-table-column>
              <el-table-column label="备注" min-width="150">
                <template #default="{ row }">
                  <el-input
                    v-model="row.remark"
                    size="small"
                    placeholder="备注"
                    @change="() => void patchItem(row, { remark: row.remark })"
                  />
                </template>
              </el-table-column>
              <el-table-column label="证据" width="128">
                <template #default="{ row }">
                  <el-button
                    v-if="row.evidenceId"
                    link
                    type="success"
                    size="small"
                    @click="openItemEvidence(row)"
                  >
                    EV-{{ row.evidenceId }}
                  </el-button>
                  <el-button
                    v-else-if="row.execMode !== 'auto'"
                    link
                    type="primary"
                    size="small"
                    @click="openEvidenceForm(row)"
                  >
                    {{ hasEvidence(row) ? '已填证据' : '填证据' }}
                  </el-button>
                  <span v-else class="muted">真跑后生成</span>
                </template>
              </el-table-column>
              <el-table-column label="操作" width="110" fixed="right">
                <template #default="{ row }">
                  <el-button link type="primary" @click="openEditItem(row)">编辑</el-button>
                  <el-button link type="danger" @click="removeItem(row)">删除</el-button>
                </template>
              </el-table-column>
              <template #empty>
                <span class="muted">
                  还没有回归点：可以点「AI 生成回归点」出草稿，也可以「手工添加回归点」一条条写
                </span>
              </template>
            </el-table>
          </el-tab-pane>

          <el-tab-pane label="执行结论" name="result">
            <el-descriptions v-if="detail.coverage" :column="2" border size="small">
              <el-descriptions-item v-for="row in coverageRows" :key="row.label" :label="row.label">
                <span class="coverage-rate">{{ row.rateText }}</span>
                <span class="muted coverage-parts">{{ row.part }}/{{ row.whole }} 条</span>
                <div class="muted coverage-hint">{{ row.hint }}</div>
              </el-descriptions-item>
            </el-descriptions>

            <div class="section-title">还差什么</div>
            <ul v-if="blockers.length" class="blocker-list">
              <li v-for="line in blockers" :key="line">{{ line }}</li>
            </ul>
            <el-alert
              v-else
              type="success"
              show-icon
              :closable="false"
              title="这份清单已经闭环：每条回归点都有结论，通过的都带了证据。"
            />
          </el-tab-pane>
        </el-tabs>
      </div>
    </template>

    <el-dialog v-model="itemVisible" :title="itemForm.id ? '编辑回归点' : '手工添加回归点'" width="620px">
      <el-form label-width="96px">
        <el-form-item label="标题" required>
          <el-input v-model="itemForm.title" placeholder="要验证什么，写具体一点" />
        </el-form-item>
        <el-form-item label="模块">
          <el-input v-model="itemForm.module" placeholder="例如：支付回调" />
        </el-form-item>
        <el-form-item label="优先级">
          <el-select v-model="itemForm.priority" style="width: 100%">
            <el-option v-for="p in CASE_PRIORITY_OPTIONS" :key="p.value" :label="p.label" :value="p.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="原因">
          <el-input v-model="itemForm.reason" type="textarea" :rows="2" placeholder="为什么要回归这条" />
        </el-form-item>
        <el-form-item label="验证目标">
          <el-input v-model="itemForm.verifyTarget" type="textarea" :rows="2" placeholder="看到什么算通过" />
        </el-form-item>
        <el-form-item label="执行方式">
          <el-radio-group v-model="itemForm.execMode">
            <el-radio-button value="manual">手工</el-radio-button>
            <el-radio-button value="auto">自动</el-radio-button>
          </el-radio-group>
          <div class="muted form-hint">
            {{
              itemForm.execMode === 'auto'
                ? '自动：由服务端真跑下面绑定的接口用例，结论和证据都是跑出来的，不能手填'
                : '手工：由执行人回填结论，标「通过」必须附证据'
            }}
          </div>
        </el-form-item>
        <template v-if="itemForm.execMode === 'auto'">
          <el-form-item label="绑定用例" required>
            <el-select
              v-model="itemForm.caseId"
              filterable
              placeholder="选择要真跑的接口用例"
              style="width: 100%"
              :loading="caseLoading"
            >
              <el-option v-for="item in caseOptions" :key="item.value" :label="item.label" :value="item.value" />
            </el-select>
          </el-form-item>
          <el-form-item label="执行环境">
            <el-select v-model="itemForm.envId" clearable placeholder="默认环境" style="width: 100%">
              <el-option v-for="item in envOptions" :key="item.value" :label="item.label" :value="item.value" />
            </el-select>
          </el-form-item>
        </template>
      </el-form>
      <template #footer>
        <el-button @click="itemVisible = false">取消</el-button>
        <el-button type="primary" :loading="savingItem" @click="saveItem">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="draftVisible" title="AI 生成回归点" width="860px" :close-on-click-modal="false">
      <el-alert
        type="info"
        show-icon
        :closable="false"
        title="AI 先只出草稿，不会直接改这份清单。你确认后再决定追加还是替换。"
      />
      <div class="draft-scope">
        <div class="draft-scope__row">
          <span class="muted">发给模型的变更范围</span>
          <span>{{ draftScope.changeScope || '（空）' }}</span>
        </div>
        <div class="draft-scope__row">
          <span class="muted">影响模块</span>
          <span>{{ draftScope.affectedModules || '（空）' }}</span>
        </div>
        <div class="draft-scope__row">
          <el-button size="small" :loading="draftLoading" type="primary" @click="generateDraft">
            {{ draft ? '重新生成草稿' : '生成草稿' }}
          </el-button>
          <span class="muted">改动没写清楚？先去「基本信息」用「按项目版本带入」拼一份草稿</span>
        </div>
      </div>

      <template v-if="draft">
        <el-alert
          v-if="!draft.items.length"
          class="draft-empty"
          type="warning"
          show-icon
          :closable="false"
          title="模型这次没有产出可用的回归点（没有标题的行会被丢弃）。可以换一句更具体的变更范围再试。"
        />
        <template v-else>
          <div class="toolbar draft-toolbar">
            <span>
              草稿 {{ draft.items.length }} 条；现有清单 {{ draft.existing.total }} 条
              （已执行 {{ draft.existing.executed }} 条、带证据 {{ draft.existing.evidenced }} 条）
            </span>
            <div class="spacer" />
            <el-radio-group v-model="adoptMode" size="small">
              <el-radio-button value="append">追加到现有清单</el-radio-button>
              <el-radio-button value="replace">替换整个清单</el-radio-button>
            </el-radio-group>
          </div>
          <el-alert
            v-if="adoptMode === 'replace' && draft.existing.evidenced"
            type="error"
            show-icon
            :closable="false"
            :title="`替换会软删现有 ${draft.existing.total} 条回归点，连同 ${draft.existing.evidenced} 条已填证据的执行留痕。确认要替换吗？`"
          />
          <el-table
            :data="draft.items"
            border
            size="small"
            max-height="320"
            @selection-change="(rows: RegressionDraftItem[]) => (draftSelected = rows)"
          >
            <el-table-column type="selection" width="46" />
            <el-table-column prop="title" label="回归点" min-width="200" show-overflow-tooltip />
            <el-table-column prop="module" label="模块" width="120" show-overflow-tooltip />
            <el-table-column prop="priority" label="优先级" width="80" align="center" />
            <el-table-column prop="verifyTarget" label="验证目标" min-width="200" show-overflow-tooltip />
          </el-table>
        </template>
      </template>

      <template #footer>
        <el-button @click="draftVisible = false">先不要</el-button>
        <el-button
          type="primary"
          :disabled="!draft || !draftSelected.length"
          :loading="adopting"
          @click="adoptDraft"
        >
          采纳选中的 {{ draftSelected.length }} 条
        </el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="evidenceVisible" title="填执行证据" width="600px" append-to-body>
      <el-alert
        type="info"
        :closable="false"
        show-icon
        title="标记「通过」必须至少填一项证据；备注不算证据。还没验证的点请标「未执行」或「阻塞」。"
      />
      <el-form label-width="96px" style="margin-top: 12px">
        <el-form-item label="回归点">
          <span class="muted">{{ evidenceForm.title || '-' }}</span>
        </el-form-item>
        <el-form-item label="日志摘要">
          <el-input v-model="evidenceForm.logSummary" type="textarea" :rows="3" placeholder="关键日志、命令输出片段" />
        </el-form-item>
        <el-form-item label="请求摘要">
          <el-input v-model="evidenceForm.requestSummary" type="textarea" :rows="2" placeholder="方法 + 地址 + 关键参数" />
        </el-form-item>
        <el-form-item label="响应摘要">
          <el-input v-model="evidenceForm.responseSummary" type="textarea" :rows="2" placeholder="状态码 + 关键返回字段" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="evidenceVisible = false">取消</el-button>
        <el-button type="primary" :loading="savingEvidence" @click="applyEvidence">保存证据</el-button>
      </template>
    </el-dialog>

    <EvidenceDrawer v-model="itemEvidenceVisible" :locator="evidenceLocator" title="回归点执行证据" />

    <AddToKnowledgeDialog
      v-model="knowledgeVisible"
      :title="knowledgePayload.title"
      :content="knowledgePayload.content"
      ref-type="regression"
      :ref-id="knowledgePayload.refId"
      :ref-label="knowledgePayload.refLabel"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Back, Collection, MagicStick, Plus, Refresh, VideoPlay } from '@element-plus/icons-vue'
import { caseApi, projectVersionApi, regressionApi, testEnvApi } from '@/api'
import { dateTimeText } from '@/utils/format'
import { fetchAllPages } from '@/utils/fetchAll'
import { CASE_PRIORITY_OPTIONS } from '@/constants/enums'
import { useAppStore } from '@/stores/app'
import type {
  Regression,
  RegressionDraft,
  RegressionDraftItem,
  RegressionItem,
  RegressionScopeDraft,
} from '@/api/types'
import EvidenceDrawer from '@/components/EvidenceDrawer.vue'
import AddToKnowledgeDialog from '@/components/AddToKnowledgeDialog.vue'

interface InfoForm {
  title: string
  changeScope: string
  affectedModules: string
  versionId: number | null
  riskLevel: string
  content: string
}

interface ItemForm {
  id: number | null
  title: string
  module: string
  priority: string
  reason: string
  verifyTarget: string
  execMode: string
  caseId: number | null
  envId: number | null
}

const route = useRoute()
const router = useRouter()
const appStore = useAppStore()
const projectNameText = computed(() => {
  const pid = detail.value?.projectId
  if (!pid) return '-'
  return appStore.projects.find((p) => Number(p.id) === Number(pid))?.name ?? String(pid)
})

const loading = ref(false)
const detail = ref<Regression | null>(null)
const items = ref<RegressionItem[]>([])
const tab = ref<'info' | 'items' | 'result'>('items')

const regId = computed(() => Number(route.params.id) || 0)

const savingInfo = ref(false)
const infoHint = ref('')
const scopeLoading = ref(false)
const scopeReasons = ref<string[]>([])
const versionOptions = ref<Array<{ label: string; value: number }>>([])

const infoForm = reactive<InfoForm>({
  title: '',
  changeScope: '',
  affectedModules: '',
  versionId: null,
  riskLevel: 'low',
  content: '',
})

const savingItem = ref(false)
const itemVisible = ref(false)
const caseLoading = ref(false)
const caseOptions = ref<Array<{ label: string; value: number }>>([])
const envOptions = ref<Array<{ label: string; value: number }>>([])
const itemForm = reactive<ItemForm>({
  id: null,
  title: '',
  module: '',
  priority: 'P1',
  reason: '',
  verifyTarget: '',
  execMode: 'manual',
  caseId: null,
  envId: null,
})

const draftVisible = ref(false)
const draftLoading = ref(false)
const adopting = ref(false)
const draft = ref<RegressionDraft | null>(null)
const draftSelected = ref<RegressionDraftItem[]>([])
const adoptMode = ref<'append' | 'replace'>('append')
const draftScope = reactive({ changeScope: '', affectedModules: '' })

const evidenceVisible = ref(false)
const savingEvidence = ref(false)
const itemEvidenceVisible = ref(false)
const evidenceLocator = ref<Record<string, string | number>>({})
const evidenceForm = reactive({ itemId: 0, title: '', logSummary: '', requestSummary: '', responseSummary: '' })
const pendingResult = ref('')

const saveHint = ref('')
const savingIds = ref<number[]>([])
const runningAuto = ref(false)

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

function statusText(status: string): string {
  if (status === 'ready') return '待执行'
  if (status === 'executing') return '执行中'
  if (status === 'done') return '已完成'
  return '待补充'
}

function statusTagType(status: string): 'success' | 'warning' | 'info' | 'primary' {
  if (status === 'done') return 'success'
  if (status === 'executing') return 'warning'
  if (status === 'ready') return 'primary'
  return 'info'
}

const versionText = computed(() => {
  const row = detail.value
  if (!row) return '-'
  return row.versionCode || row.versionName || row.version || '-'
})

const autoItems = computed(() => items.value.filter((item) => item.execMode === 'auto'))

function countResult(result: string): number {
  return items.value.filter((item) => item.result === result).length
}

function hasEvidence(item: RegressionItem): boolean {
  return !!(item.evidenceId || item.logSummary || item.requestSummary || item.responseSummary)
}

/** 覆盖率一律用服务端 coverage 口径，前端不自己算分母。 */
const coverageRows = computed<Array<{ label: string; rateText: string; part: number; whole: number; hint: string }>>(
  () => {
    const coverage = detail.value?.coverage
    const num = (value?: number) => (typeof value === 'number' ? value : 0)
    return [
      {
        label: '执行覆盖率',
        rateText: `${num(coverage?.executedRate)}%`,
        part: num(coverage?.executed),
        whole: num(coverage?.total),
        hint: '已回填结论的回归点 / 全部回归点（手工与自动都算）',
      },
      {
        label: '自动项占比',
        rateText: `${num(coverage?.autoShare)}%`,
        part: num(coverage?.autoTotal),
        whole: num(coverage?.total),
        hint: '标为自动执行的回归点占比；在回归点的「编辑」里把执行方式改成自动并绑定接口用例',
      },
      {
        label: '自动项真跑率',
        rateText: `${num(coverage?.autoRate)}%`,
        part: num(coverage?.autoExecuted),
        whole: num(coverage?.autoTotal),
        hint: '自动项里由服务端真实执行并落证据的占比',
      },
      {
        label: '证据覆盖率',
        rateText: `${num(coverage?.evidenceRate)}%`,
        part: num(coverage?.evidenced),
        whole: num(coverage?.executed),
        hint: '已执行条目中带请求 / 响应摘要或附件证据的占比',
      },
    ]
  },
)

const blockers = computed<string[]>(() => {
  const lines: string[] = []
  if (!items.value.length) {
    lines.push('还没有回归点：先去「回归点」页用 AI 生成草稿或手工添加，否则这份清单等于没写。')
    return lines
  }
  const pendingItems = items.value.filter((item) => item.result === 'not_executed')
  if (pendingItems.length) {
    lines.push(
      `还有 ${pendingItems.length} 条回归点没有结论：${pendingItems
        .slice(0, 3)
        .map((item) => String(item.title ?? item.id))
        .join('、')}${pendingItems.length > 3 ? ' 等' : ''}，请逐条标「通过 / 失败 / 阻塞 / 跳过」，改完自动保存。`,
    )
  }
  const passedNoEvidence = items.value.filter(
    (item) => item.execMode !== 'auto' && item.result === 'passed' && !item.evidenceId,
  )
  if (passedNoEvidence.length) {
    lines.push(
      `${passedNoEvidence.length} 条手工项标了「通过」但库里没有证据：${passedNoEvidence
        .slice(0, 3)
        .map((item) => String(item.title ?? item.id))
        .join('、')}${passedNoEvidence.length > 3 ? ' 等' : ''}，点该行「填证据」补上。`,
    )
  }
  const failed = countResult('failed')
  if (failed) lines.push(`有 ${failed} 条执行失败，建议到缺陷管理建单并在备注里写跟踪号。`)
  return lines
})

const nextStep = computed(() => {
  const row = detail.value
  if (!row) return ''
  if (!items.value.length) return '下一步：先补「变更范围」，然后到「回归点」页生成或手工添加回归点。'
  const pending = items.value.filter((item) => item.result === 'not_executed').length
  if (pending) return `下一步：还有 ${pending} 条回归点没有执行结论，直接在「回归点」页逐行选结果即可，改完自动保存。`
  if (blockers.value.length) return '下一步：还有要补的内容，见「执行结论」页的清单。'
  return '这份清单已闭环。'
})

function isSaving(row: RegressionItem): boolean {
  return savingIds.value.includes(Number(row.id))
}

function applySummary(row: Regression): void {
  // 只回写汇总字段，不用服务端 items 覆盖表格：行内正在编辑的行不能被打回
  const current = detail.value
  if (!current) {
    detail.value = row
    return
  }
  Object.assign(current, { ...row, items: current.items })
}

async function load(): Promise<void> {
  if (!regId.value) {
    detail.value = null
    return
  }
  loading.value = true
  try {
    const full = await regressionApi.get(regId.value)
    detail.value = full
    items.value = full.items ?? []
    resetInfoForm()
    void refreshSummary()
  } catch (err) {
    detail.value = null
    ElMessage.error(err instanceof Error ? err.message : '加载回归清单失败')
  } finally {
    loading.value = false
  }
}

/** 状态与覆盖率跟着每次落库走，但保留本地表格行，避免打断连续回填。 */
async function refreshSummary(): Promise<void> {
  if (!regId.value || !detail.value) return
  try {
    const row = await regressionApi.get(regId.value)
    applySummary(row)
  } catch {
    // 汇总刷新失败不影响已经落库的行内结果
  }
}

async function patchItem(row: RegressionItem, patch: Record<string, unknown>): Promise<boolean> {
  const snapshot: RegressionItem = { ...row }
  Object.assign(row, patch)
  savingIds.value = [...savingIds.value, Number(row.id)]
  try {
    const saved = await regressionApi.updateItem(regId.value, Number(row.id), patch)
    Object.assign(row, saved)
    saveHint.value = `已保存：${String(row.title ?? '').slice(0, 20) || `#${row.seq}`}（${statusOfResult(saved.result)}）`
    void refreshSummary()
    return true
  } catch (err) {
    Object.assign(row, snapshot)
    ElMessage.error(err instanceof Error ? err.message : '保存失败，已改回原值')
    return false
  } finally {
    savingIds.value = savingIds.value.filter((id) => id !== Number(row.id))
  }
}

function statusOfResult(result: string): string {
  const map: Record<string, string> = {
    passed: '通过',
    failed: '失败',
    blocked: '阻塞',
    skipped: '跳过',
    not_executed: '未执行',
  }
  return map[result] ?? result
}

function onResultChange(row: RegressionItem, next: string): void {
  if (next === 'passed' && !hasEvidence(row)) {
    // 服务端不允许无证据标通过：先让用户补证据，别等报错再回头
    openEvidenceForm(row, next)
    return
  }
  void patchItem(row, { result: next })
}

function resetInfoForm(): void {
  const row = detail.value
  infoForm.title = row?.title ?? ''
  infoForm.changeScope = row?.changeScope ?? ''
  infoForm.affectedModules = row?.affectedModules ?? ''
  infoForm.versionId = Number(row?.versionId ?? 0) || null
  infoForm.riskLevel = row?.riskLevel ?? 'low'
  infoForm.content = row?.content ?? ''
  scopeReasons.value = []
  infoHint.value = ''
}

async function loadVersionOptions(): Promise<void> {
  const projectId = detail.value?.projectId
  if (!projectId) {
    versionOptions.value = []
    return
  }
  try {
    const result = await projectVersionApi.list(Number(projectId))
    versionOptions.value = (result.list ?? []).map((v) => ({
      label: v.versionCode,
      value: Number(v.id),
    }))
  } catch {
    versionOptions.value = []
  }
}

async function fillFromVersion(): Promise<void> {
  scopeLoading.value = true
  try {
    const draftRow: RegressionScopeDraft = await regressionApi.suggestScope(regId.value)
    if (draftRow.changeScope) infoForm.changeScope = draftRow.changeScope
    if (draftRow.affectedModules) infoForm.affectedModules = draftRow.affectedModules
    infoForm.riskLevel = draftRow.riskLevel || infoForm.riskLevel
    scopeReasons.value = draftRow.reasons ?? []
    infoHint.value = '已把草稿填到表单里，确认无误后点「保存基本信息」'
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '带入失败')
  } finally {
    scopeLoading.value = false
  }
}

async function saveInfo(): Promise<void> {
  if (!infoForm.title.trim()) {
    ElMessage.warning('标题不能清空')
    return
  }
  savingInfo.value = true
  try {
    const saved = await regressionApi.update(regId.value, { ...infoForm })
    applySummary(saved)
    resetInfoForm()
    infoHint.value = `已保存 ${dateTimeText(saved.updatedAt)}`
    saveHint.value = ''
    await loadVersionOptions()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '保存失败')
  } finally {
    savingInfo.value = false
  }
}

async function loadPickers(): Promise<void> {
  const projectId = detail.value?.projectId
  caseLoading.value = true
  try {
    // 候选用例是全量语义：逐页取完（后端单页上限 100），不能只取第一页当全量
    const cases = projectId
      ? await fetchAllPages((pageNum, pageSize) => caseApi.list({
          projectId: Number(projectId), caseType: 'interface', pageNum, pageSize,
        }))
      : null
    const envs = await testEnvApi.list()
    caseOptions.value = (cases ?? []).map((item) => ({
      label: `${item.caseNo} ${item.title}`,
      value: Number(item.id),
    }))
    envOptions.value = (envs.list ?? []).map((item) => ({
      label: item.isDefault ? `${item.name}（默认）` : item.name,
      value: Number(item.id),
    }))
  } catch {
    caseOptions.value = []
    envOptions.value = []
  } finally {
    caseLoading.value = false
  }
}

function openAddItem(): void {
  Object.assign(itemForm, {
    id: null,
    title: '',
    module: '',
    priority: 'P1',
    reason: '',
    verifyTarget: '',
    execMode: 'manual',
    caseId: null,
    envId: null,
  })
  void loadPickers()
  itemVisible.value = true
}

function openEditItem(row: RegressionItem): void {
  Object.assign(itemForm, {
    id: Number(row.id),
    title: row.title,
    module: row.module ?? '',
    priority: row.priority ?? 'P1',
    reason: row.reason ?? '',
    verifyTarget: row.verifyTarget ?? '',
    execMode: row.execMode ?? 'manual',
    caseId: Number(row.caseId ?? 0) || null,
    envId: Number(row.envId ?? 0) || null,
  })
  void loadPickers()
  itemVisible.value = true
}

async function saveItem(): Promise<void> {
  if (!itemForm.title.trim()) {
    ElMessage.warning('标题为必填')
    return
  }
  if (itemForm.execMode === 'auto' && !itemForm.caseId) {
    ElMessage.warning('标为自动执行的回归点要绑定一条接口用例，否则服务端没法真跑')
    return
  }
  const payload: Record<string, unknown> = {
    title: itemForm.title,
    module: itemForm.module,
    priority: itemForm.priority,
    reason: itemForm.reason,
    verifyTarget: itemForm.verifyTarget,
    execMode: itemForm.execMode,
    caseId: itemForm.caseId,
    envId: itemForm.envId,
  }
  savingItem.value = true
  try {
    if (itemForm.id) {
      const saved = await regressionApi.updateItem(regId.value, itemForm.id, payload)
      const target = items.value.find((item) => Number(item.id) === itemForm.id)
      if (target) Object.assign(target, saved)
    } else {
      const created = await regressionApi.addItem(regId.value, payload)
      items.value = [...items.value, created]
    }
    itemVisible.value = false
    saveHint.value = itemForm.id ? `已保存：${itemForm.title.slice(0, 20)}` : '已添加回归点'
    void refreshSummary()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '保存失败')
  } finally {
    savingItem.value = false
  }
}

async function removeItem(row: RegressionItem): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `删除回归点「${row.title}」？已执行过的证据留痕仍保留在执行证据库里，但这条会从清单里移除。`,
      '删除确认',
      { type: 'warning' },
    )
  } catch {
    return
  }
  try {
    await regressionApi.removeItem(regId.value, Number(row.id))
    items.value = items.value.filter((item) => Number(item.id) !== Number(row.id))
    ElMessage.success('已删除')
    void refreshSummary()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '删除失败')
  }
}

function openEvidenceForm(row: RegressionItem, nextResult = ''): void {
  pendingResult.value = nextResult
  Object.assign(evidenceForm, {
    itemId: Number(row.id),
    title: row.title ?? '',
    logSummary: row.logSummary ?? '',
    requestSummary: row.requestSummary ?? '',
    responseSummary: row.responseSummary ?? '',
  })
  evidenceVisible.value = true
}

async function applyEvidence(): Promise<void> {
  if (!evidenceForm.logSummary.trim() && !evidenceForm.requestSummary.trim() && !evidenceForm.responseSummary.trim()) {
    ElMessage.warning('至少要填一项摘要；备注不算证据')
    return
  }
  const row = items.value.find((item) => Number(item.id) === evidenceForm.itemId)
  if (!row) {
    ElMessage.error('这条回归点已不在清单里，请刷新后重试')
    return
  }
  const payload: Record<string, unknown> = {
    logSummary: evidenceForm.logSummary,
    requestSummary: evidenceForm.requestSummary,
    responseSummary: evidenceForm.responseSummary,
  }
  if (pendingResult.value) payload.result = pendingResult.value
  savingEvidence.value = true
  try {
    const ok = await patchItem(row, payload)
    if (ok) evidenceVisible.value = false
  } finally {
    savingEvidence.value = false
  }
}

function openItemEvidence(row: RegressionItem): void {
  evidenceLocator.value = row.evidenceId
    ? { evidenceId: Number(row.evidenceId) }
    : { regressionItemId: Number(row.id) }
  itemEvidenceVisible.value = true
}

function openDraft(): void {
  draft.value = null
  draftSelected.value = []
  draftScope.changeScope = infoForm.changeScope || detail.value?.changeScope || ''
  draftScope.affectedModules = infoForm.affectedModules || detail.value?.affectedModules || ''
  adoptMode.value = 'append'
  draftVisible.value = true
  if (!items.value.length && draftScope.changeScope) void generateDraft()
}

async function generateDraft(): Promise<void> {
  draftLoading.value = true
  try {
    const result = await regressionApi.generateDraft(regId.value, {
      changeScope: draftScope.changeScope || undefined,
      affectedModules: draftScope.affectedModules || undefined,
    })
    draft.value = result
    draftSelected.value = result.items
    draftScope.changeScope = result.changeScope
    draftScope.affectedModules = result.affectedModules
    if (result.autoFilled?.length) {
      ElMessage.info(`已按本版本事实自动补齐：${result.autoFilled.join('、')}`)
      const fresh = await regressionApi.get(regId.value)
      applySummary(fresh)
      resetInfoForm()
    }
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '生成失败')
  } finally {
    draftLoading.value = false
  }
}

async function adoptDraft(): Promise<void> {
  if (!draft.value || !draftSelected.value.length) return
  adopting.value = true
  try {
    const result = await regressionApi.adopt(regId.value, {
      items: draftSelected.value,
      mode: adoptMode.value,
      output: draft.value.output,
    })
    items.value = result.items ?? []
    draftVisible.value = false
    ElMessage.success(`已${adoptMode.value === 'replace' ? '替换' : '追加'} ${result.created} 条回归点`)
    await refreshSummary()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '采纳失败')
  } finally {
    adopting.value = false
  }
}

async function runAutoItems(): Promise<void> {
  if (!autoItems.value.length) return
  runningAuto.value = true
  try {
    const payload = await regressionApi.execute(
      regId.value,
      autoItems.value.map((item) => ({ itemId: Number(item.id) })),
    )
    ElMessage.success(
      `已真跑 ${payload.executed?.length ?? 0} 条自动项，回写 ${payload.updated.length} 条` +
        (payload.skipped.length ? `，跳过 ${payload.skipped.length} 条` : ''),
    )
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '真跑失败')
  } finally {
    runningAuto.value = false
  }
}

function openKnowledge(): void {
  const row = detail.value
  if (!row) return
  knowledgePayload.title = row.title
  knowledgePayload.content = [
    `# ${row.title}`,
    row.changeScope ? `**变更范围**：${row.changeScope}` : '',
    row.affectedModules ? `**影响模块**：${row.affectedModules}` : '',
    row.content || '',
    `**回归点**：共 ${items.value.length} 条，通过 ${countResult('passed')} 条，失败 ${countResult('failed')} 条`,
  ]
    .filter(Boolean)
    .join('\n\n')
  knowledgePayload.refId = Number(row.id)
  knowledgePayload.refLabel = row.title
  knowledgeVisible.value = true
}

const knowledgeVisible = ref(false)
const knowledgePayload = reactive({
  title: '',
  content: '',
  refId: null as number | null,
  refLabel: '',
})

watch(regId, () => void load())

onMounted(async () => {
  await load()
  await loadVersionOptions()
})
</script>

<style scoped>
.reg-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}

.reg-head__title {
  margin: 0;
  font-size: 16px;
}

.reg-head__sub {
  margin-top: 4px;
  font-size: 12px;
}

.reg-head__tags {
  display: flex;
  gap: 6px;
  flex-shrink: 0;
}

.reg-head__next {
  margin-top: 12px;
}

.reg-form {
  max-width: 880px;
}

.reg-form__inline {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 6px;
}

.reg-form__reasons {
  margin-top: 8px;
}

.reg-form__hint {
  margin-left: 10px;
  font-size: 12px;
}

.save-hint {
  font-size: 12px;
}

.executed-at {
  font-size: 11px;
  line-height: 1.4;
}

.form-hint {
  font-size: 12px;
  line-height: 1.5;
}

.section-title {
  margin: 18px 0 8px;
  font-weight: 600;
}

.coverage-rate {
  font-weight: 600;
}

.coverage-parts {
  margin-left: 6px;
}

.coverage-hint {
  font-size: 12px;
  line-height: 1.5;
}

.blocker-list {
  margin: 0;
  padding-left: 20px;
  line-height: 1.9;
}

.draft-scope {
  margin: 12px 0;
  padding: 10px 12px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 4px;
}

.draft-scope__row {
  display: flex;
  gap: 10px;
  align-items: center;
  line-height: 1.8;
}

.draft-empty {
  margin-top: 12px;
}

.draft-toolbar {
  margin: 12px 0 8px;
  align-items: center;
}
</style>
