<template>
  <div class="page">
    <div class="page-header">
      <h2 class="page-title">案例验证沙箱</h2>
      <div class="toolbar" style="margin: 0">
        <ProjectSwitcher />
        <el-button :icon="Refresh" @click="load">刷新</el-button>
        <el-button type="primary" :icon="Plus" @click="openCreate">新建案例</el-button>
        <el-button type="success" :icon="VideoPlay" :loading="runningAll" @click="runAll">
          {{ runProgress > 0 ? `全量验证 ${runProgress}%` : '全量验证' }}
        </el-button>
      </div>
    </div>

    <el-alert
      type="info"
      show-icon
      :closable="false"
      class="sandbox-alert"
      title="验证案例是行为回归夹具：写下输入与期望，跑一遍看实际与期望差在哪；不通过会立刻指出差哪一条。"
    />

    <div v-if="lastRun" class="panel panel-pad run-summary">
      <div class="run-summary__item">
        <span class="muted">总数</span>
        <strong>{{ lastRun.total }}</strong>
      </div>
      <div class="run-summary__item">
        <span class="muted">通过</span>
        <strong class="ok">{{ lastRun.passed }}</strong>
      </div>
      <div class="run-summary__item">
        <span class="muted">失败</span>
        <strong class="bad">{{ lastRun.failed }}</strong>
      </div>
      <div class="run-summary__item">
        <span class="muted">通过率</span>
        <strong>{{ percentText(lastRun.passRate * 100) }}</strong>
      </div>
      <el-button v-if="lastRunTaskId" link type="primary" @click="openRunTask">查看全量任务</el-button>
    </div>

    <div v-if="lastRun" class="panel panel-pad run-failures">
      <div class="section-title">全量失败清单</div>
      <el-alert v-if="!failedRuns.length" type="success" :closable="false" show-icon
                :title="lastRun.total ? '全部案例通过，没有失败项' : '本次没有启用案例'" class="failure-alert" />
      <el-table v-else :data="failedRuns" border size="small">
        <el-table-column prop="name" label="失败案例" min-width="160" />
        <el-table-column label="输入" min-width="220">
          <template #default="{ row }">{{ row.case?.inputText || '案例已删除或输入未返回' }}</template>
        </el-table-column>
        <el-table-column label="期望" min-width="240">
          <template #default="{ row }">{{ expectedText(row.case) }}</template>
        </el-table-column>
        <el-table-column label="实际 / 差异" min-width="320">
          <template #default="{ row }">
            <div v-for="(error, index) in row.errors" :key="index" class="failure-error">{{ error }}</div>
            <pre v-if="row.case?.lastResult?.output" class="failure-output">{{ row.case.lastResult.output }}</pre>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <div class="panel panel-pad">
      <el-alert
        v-if="caseTotal > cases.length"
        type="info"
        :closable="false"
        show-icon
        :title="`仅展示最近 100 条案例（共 ${caseTotal} 条），更早的案例请用筛选缩小范围`"
        style="margin-bottom: 8px"
      />
      <el-table v-loading="loading" :data="cases" border size="small">
        <el-table-column prop="name" label="案例" min-width="160" />
        <el-table-column prop="inputText" label="输入" min-width="240" show-overflow-tooltip />
        <el-table-column prop="capability" label="主能力" width="140">
          <template #default="scope">
            <el-tag size="small" effect="plain">{{ capabilityText(scope.row.capability) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="期望" width="110" align="center">
          <template #default="scope">
            <el-tooltip placement="top">
              <template #content>
                <div>路由：{{ (scope.row.expectedRoutes ?? []).map(capabilityText).join('、') || '-' }}</div>
                <div>缺项：{{ (scope.row.expectedMissing ?? []).join('、') || '-' }}</div>
                <div>规则：{{ (scope.row.expectedRules ?? []).join('、') || '-' }}</div>
              </template>
              <el-tag size="small" type="info">
                {{ (scope.row.expectedRoutes ?? []).length }}/{{
                  (scope.row.expectedMissing ?? []).length }}/{{
                  (scope.row.expectedRules ?? []).length
                }}
              </el-tag>
            </el-tooltip>
          </template>
        </el-table-column>
        <el-table-column label="上次结果" width="110">
          <template #default="scope">
            <el-tooltip
              v-if="scope.row.lastResult?.passed !== undefined"
              content="查看上次运行结果"
              placement="top"
            >
              <el-tag
                class="last-result-tag"
                size="small"
                :type="scope.row.lastResult.passed ? 'success' : 'danger'"
                @click="showLastResult(scope.row)"
              >
                {{ scope.row.lastResult.passed ? '通过' : '不通过' }}
              </el-tag>
            </el-tooltip>
            <span v-else class="muted">未跑过</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="200" fixed="right">
          <template #default="scope">
            <el-button link type="primary" @click="runCase(scope.row)">运行</el-button>
            <el-button link @click="openEdit(scope.row)">编辑</el-button>
            <el-button link type="danger" @click="remove(scope.row)">删除</el-button>
          </template>
        </el-table-column>
        <template #empty>
          <span class="muted">还没有验证案例</span>
        </template>
      </el-table>
    </div>

    <el-dialog
      v-model="editVisible"
      :title="form.id ? '编辑验证案例' : '新建验证案例'"
      width="780px"
      top="6vh"
      class="case-dialog"
    >
      <el-form label-width="110px">
        <el-form-item label="名称" required>
          <el-input v-model="form.name" placeholder="例如：重复回调路由到缺陷分析" />
        </el-form-item>
        <el-form-item label="说明">
          <el-input
            v-model="form.description"
            type="textarea"
            :autosize="{ minRows: 1, maxRows: 4 }"
          />
        </el-form-item>
        <el-form-item label="输入" required>
          <el-input
            v-model="form.inputText"
            type="textarea"
            :autosize="{ minRows: 1, maxRows: 10 }"
            placeholder="路由会拿它做匹配；选择主能力后可一键带入主变量"
          />
        </el-form-item>
        <el-form-item label="主能力">
          <el-select
            v-model="form.capability"
            clearable
            placeholder="不选=只校验路由；选择后执行该能力并比对产出"
            style="width: 100%"
            @change="onCapabilityChange"
          >
            <el-option
              v-for="item in labStore.capabilities"
              :key="item.code"
              :label="item.label"
              :value="item.code"
            />
          </el-select>
        </el-form-item>

        <div v-if="form.capability" class="cap-params">
          <div class="cap-params__head">
            <span class="cap-params__title">能力参数</span>
            <span class="muted cap-params__hint">按当前主能力填写；选填项留空即可</span>
            <span v-if="missingRequired.length" class="cap-params__warn">
              还差 {{ missingRequired.length }} 个必填项
            </span>
            <el-button
              link
              type="primary"
              :disabled="!primaryVariableName || !form.inputText.trim()"
              @click="fillPrimaryFromInput"
            >
              用「输入」填充主变量
            </el-button>
          </div>
          <el-form-item
            v-for="field in capabilityFields"
            :key="field.name"
            :required="isRequiredVariable(field.name)"
          >
            <template #label>
              <span class="cap-field-label">
                <span>{{ field.label }}</span>
                <el-tag v-if="isOptionalVariable(field.name)" size="small" type="info" effect="plain">
                  选填
                </el-tag>
              </span>
            </template>
            <el-select
              v-if="field.type === 'select'"
              :model-value="variableText(field.name)"
              placeholder="请选择"
              style="width: 100%"
              @update:model-value="setVariableFromEvent(field.name, $event)"
            >
              <el-option
                v-for="option in fieldOptions(field)"
                :key="option.value"
                :label="option.label"
                :value="option.value"
              />
            </el-select>
            <el-select
              v-else-if="field.type === 'multiselect'"
              :model-value="variableArray(field.name)"
              multiple
              collapse-tags
              collapse-tags-tooltip
              placeholder="可多选"
              style="width: 100%"
              @update:model-value="setVariableFromEvent(field.name, $event)"
            >
              <el-option
                v-for="option in fieldOptions(field)"
                :key="option.value"
                :label="option.label"
                :value="option.value"
              />
            </el-select>
            <el-autocomplete
              v-else-if="field.type === 'project'"
              :model-value="variableText(field.name)"
              :fetch-suggestions="projectSuggestions"
              :trigger-on-focus="true"
              clearable
              placeholder="下拉选择或直接输入项目名称"
              style="width: 100%"
              @update:model-value="setVariableFromEvent(field.name, $event)"
            />
            <el-input
              v-else-if="field.type === 'textarea'"
              :model-value="variableText(field.name)"
              type="textarea"
              :autosize="{ minRows: 1, maxRows: field.rows ?? 10 }"
              :placeholder="field.placeholder"
              @update:model-value="setVariableFromEvent(field.name, $event)"
            />
            <el-input
              v-else-if="field.type === 'number'"
              :model-value="variableText(field.name)"
              type="number"
              :placeholder="field.placeholder"
              @update:model-value="setVariableFromEvent(field.name, $event)"
            />
            <el-input
              v-else
              :model-value="variableText(field.name)"
              :placeholder="field.placeholder"
              @update:model-value="setVariableFromEvent(field.name, $event)"
            />
          </el-form-item>
          <el-alert
            v-if="!capabilityFields.length"
            type="info"
            :closable="false"
            show-icon
            title="该能力不需要额外参数，填好输入即可直接运行"
            class="cap-params__empty"
          />
        </div>

        <el-form-item label="变量">
          <div class="variables-box">
            <div class="variables-box__bar">
              <span class="muted">
                {{ form.capability
                  ? '上下文等系统变量由后端自动装配，一般无需手改'
                  : '未选择主能力时，可在这里直接写变量 JSON' }}
              </span>
              <el-button link type="primary" @click="advancedOpen = !advancedOpen">
                {{ advancedOpen ? '收起 JSON' : '展开 JSON（高级）' }}
              </el-button>
            </div>
            <el-input
              v-if="advancedOpen || !form.capability"
              v-model="variablesText"
              type="textarea"
              :autosize="{ minRows: 1, maxRows: 16 }"
              class="text-mono"
              placeholder='{"requirement": "..."}'
              @change="applyVariablesText"
            />
            <JsonInputTools :model-value="variablesText" @update:model-value="onVariablesTextInput" />
            <div v-if="variablesError" class="variables-error">{{ variablesError }}</div>
          </div>
        </el-form-item>
        <el-form-item label="期望路由">
          <el-select
            v-model="form.expectedRoutes"
            multiple
            filterable
            collapse-tags
            collapse-tags-tooltip
            placeholder="不填=不校验路由；选择期望命中的能力"
            style="width: 100%"
          >
            <el-option v-for="opt in routeOptions" :key="opt.value" :label="opt.label" :value="opt.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="期望缺项">
          <el-select
            v-model="form.expectedMissing"
            multiple
            filterable
            allow-create
            default-first-option
            collapse-tags
            collapse-tags-tooltip
            placeholder="不填=不校验；选历史缺项或回车自定义"
            style="width: 100%"
          >
            <el-option v-for="opt in missingSuggestions" :key="opt" :label="opt" :value="opt" />
          </el-select>
        </el-form-item>
        <el-form-item label="期望规则">
          <el-select
            v-model="form.expectedRules"
            multiple
            filterable
            collapse-tags
            collapse-tags-tooltip
            placeholder="不填=不校验规则；选择须触发的安全规则"
            style="width: 100%"
          >
            <el-option v-for="opt in ruleOptions" :key="opt.value" :label="opt.label" :value="opt.value">
              <span>{{ opt.label }}</span>
              <el-tag
                size="small"
                :type="opt.level === 'high' ? 'danger' : 'warning'"
                effect="plain"
                style="margin-left: 8px"
              >{{ opt.level === 'high' ? '高' : '低' }}</el-tag>
            </el-option>
          </el-select>
        </el-form-item>
        <div style="display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin: -2px 0 12px">
          <el-button size="small" :icon="MagicStick" :disabled="!result" @click="fillExpectedFromResult">
            用最近一次比对结果填入
          </el-button>
          <span class="muted" style="font-size: 12px">留空=该项不校验；路由/规则为固定项，缺项可自定义</span>
        </div>
        <el-form-item label="状态">
          <el-radio-group v-model="form.status">
            <el-radio value="published">启用</el-radio>
            <el-radio value="disabled">停用</el-radio>
          </el-radio-group>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="save">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="resultVisible"
      :title="resultFromHistory ? '上次运行结果' : '比对结果'"
      width="820px"
    >
      <template v-if="result">
        <el-alert
          :type="result.passed ? 'success' : 'error'"
          show-icon
          :closable="false"
          :title="result.passed ? '与期望一致' : `与期望有 ${result.errors.length} 处差异`"
        />
        <el-descriptions :column="2" border class="result-desc">
          <el-descriptions-item label="检查时间">{{ checkedAtText(result.checkedAt) }}</el-descriptions-item>
          <el-descriptions-item label="模型">{{ result.model || '-' }}</el-descriptions-item>
          <el-descriptions-item label="耗时">{{ result.latencyMs }} ms</el-descriptions-item>
          <el-descriptions-item label="路由来源">{{ routeSourceText(result.route.source) }}</el-descriptions-item>
          <el-descriptions-item label="实际路由">
            {{ result.route.actual.map((item) => capabilityText(item.capability)).join('、') || '-' }}
          </el-descriptions-item>
          <el-descriptions-item label="人工复核">
            <el-tag size="small" :type="result.reviewRequired ? 'warning' : 'info'">
              {{ result.reviewRequired ? '需要' : '不需要' }}
            </el-tag>
          </el-descriptions-item>
        </el-descriptions>

        <h4 class="result-title">路由命中</h4>
        <el-table :data="result.route.actual" border size="small">
          <el-table-column label="能力" width="160">
            <template #default="scope">{{ capabilityText(scope.row.capability) }}</template>
          </el-table-column>
          <el-table-column prop="score" label="分" width="70" align="right" />
          <el-table-column prop="reason" label="理由" min-width="200" />
          <el-table-column label="期望" width="80" align="center">
            <template #default="scope">
              <el-tag size="small" :type="result.route.expected.includes(scope.row.capability) ? 'success' : 'info'">
                {{ result.route.expected.includes(scope.row.capability) ? '命中' : '未列' }}
              </el-tag>
            </template>
          </el-table-column>
        </el-table>
        <p v-if="result.route.missed.length" class="missed">
          期望命中但实际没有：{{ result.route.missed.map(capabilityText).join('、') }}
        </p>

        <h4 class="result-title">信息缺项</h4>
        <el-table :data="result.missing.actual" border size="small">
          <el-table-column prop="label" label="缺项" width="160" />
          <el-table-column prop="detail" label="说明" min-width="220" />
          <el-table-column label="期望" width="80" align="center">
            <template #default="scope">
              <el-tag size="small" :type="result.missing.expected.includes(scope.row.label) ? 'success' : 'info'">
                {{ result.missing.expected.includes(scope.row.label) ? '命中' : '未列' }}
              </el-tag>
            </template>
          </el-table-column>
        </el-table>
        <p v-if="result.missing.missed.length" class="missed">
          期望命中但实际没有：{{ result.missing.missed.join('、') }}
        </p>

        <h4 class="result-title">行为安全规则</h4>
        <div>
          <el-tag v-for="rule in result.rules.actual" :key="rule" size="small" class="rule-tag">
            {{ ruleText(rule) }}
          </el-tag>
          <span v-if="!result.rules.actual.length" class="muted">未命中规则</span>
        </div>
        <p v-if="result.rules.missed.length" class="missed">
          期望命中但实际没有：{{ result.rules.missed.map(ruleText).join('、') }}
        </p>

        <h4 class="result-title">运行输出</h4>
        <pre v-if="result.output" class="result-output">{{ result.output }}</pre>
        <span v-else class="muted">本次没有执行能力产出</span>

        <h4 class="result-title">差异清单</h4>
        <ul class="plain-list">
          <li v-for="(item, index) in result.errors" :key="index">{{ item }}</li>
          <li v-if="!result.errors.length" class="muted">没有差异</li>
        </ul>
      </template>
      <template #footer>
        <el-button @click="resultVisible = false">关闭</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { MagicStick, Plus, Refresh, VideoPlay } from '@element-plus/icons-vue'
import JsonInputTools from '@/components/JsonInputTools.vue'
import ProjectSwitcher from '@/components/ProjectSwitcher.vue'
import { taskApi, validationApi } from '@/api'
import { dateTimeText, percentText } from '@/utils/format'
import {
  CAPABILITY_FORMS,
  optionPromptText,
  primaryFieldOf,
  variableLabel,
  visibleFields,
  visibleOptions,
} from '@/views/lab/capabilityForms'
import type { CapabilityField, CapabilityOption } from '@/views/lab/capabilityForms'
import type {
  CapabilitySpec,
  ValidationCase,
  ValidationResult,
  ValidationRunSummary,
} from '@/api/types'
import { useAppStore } from '@/stores/app'
import { useLabStore } from '@/stores/lab'

interface CaseForm {
  id: number | null
  name: string
  description: string
  inputText: string
  capability: string
  variables: Record<string, unknown>
  expectedRoutes: string[]
  expectedMissing: string[]
  expectedRules: string[]
  status: string
}

interface ValidationRunItem {
  id: number
  name: string
  passed: boolean
  errors: string[]
}
interface ValidationRunDetail extends Omit<ValidationRunSummary, 'results'> {
  results: ValidationRunItem[]
}

const router = useRouter()
const labStore = useLabStore()
const appStore = useAppStore()

/** 能力编码 → 中文名称；页面只展示中文，编码仍保留在数据里。 */
const capabilityLabels = computed(() => {
  const map = new Map<string, string>()
  for (const item of labStore.capabilities) {
    map.set(item.code, item.label)
  }
  for (const item of labStore.allCapabilities) {
    if (!map.has(item.code)) {
      map.set(item.code, item.label)
    }
  }
  return map
})

function capabilityText(code: string | null | undefined): string {
  if (!code) {
    return '-'
  }
  return capabilityLabels.value.get(code) ?? code
}

/** 路由来源是后端英文标识，结果面板按中文展示。 */
const ROUTE_SOURCE_TEXT: Record<string, string> = {
  ai: '大模型路由',
  fallback: '规则兜底',
  'ai+fallback': '大模型 + 兜底',
}

function routeSourceText(source: string | null | undefined): string {
  if (!source) {
    return '-'
  }
  return ROUTE_SOURCE_TEXT[source] ?? source
}

const cases = ref<ValidationCase[]>([])
const caseTotal = ref(0)
const loading = ref(false)
const saving = ref(false)
const runningAll = ref(false)
const runProgress = ref(0)
const editVisible = ref(false)
const resultVisible = ref(false)
const result = ref<ValidationResult | null>(null)
const resultFromHistory = ref(false)
const lastRun = ref<ValidationRunDetail | null>(null)
const lastRunTaskId = ref<number | null>(null)

const failedRuns = computed(() => (lastRun.value?.results ?? [])
  .filter((item) => !item.passed)
  .map((item) => ({
    ...item,
    errors: Array.isArray(item.errors) ? item.errors : ['任务未返回具体差异'],
    case: cases.value.find((entry) => entry.id === item.id),
  })))

function expectedText(row: ValidationCase | undefined): string {
  if (!row) return '案例已删除或期望未返回'
  return [
    `路由：${(row.expectedRoutes ?? []).map(capabilityText).join('、') || '无'}`,
    `缺项：${(row.expectedMissing ?? []).join('、') || '无'}`,
    `规则：${(row.expectedRules ?? []).map(ruleText).join('、') || '无'}`,
  ].join('\n')
}

function openRunTask(): void {
  if (lastRunTaskId.value) router.push(`/tasks?taskId=${lastRunTaskId.value}`)
}

const variablesText = ref('{}')

const form = reactive<CaseForm>({
  id: null,
  name: '',
  description: '',
  inputText: '',
  capability: '',
  variables: {},
  expectedRoutes: [],
  expectedMissing: [],
  expectedRules: [],
  status: 'published',
})

const advancedOpen = ref(true)
const variablesError = ref('')

const capabilitySpec = computed<CapabilitySpec | null>(() => {
  const code = form.capability
  if (!code) {
    return null
  }
  return labStore.allCapabilities.find((item) => item.code === code)
    ?? labStore.capabilities.find((item) => item.code === code)
    ?? null
})

/** 变量值转字符串：数字、布尔与历史遗留的字符串都按原样展示。 */
function textOf(value: unknown): string {
  if (value === null || value === undefined) {
    return ''
  }
  if (typeof value === 'string') {
    return value
  }
  if (typeof value === 'number' || typeof value === 'boolean') {
    return String(value)
  }
  try {
    return JSON.stringify(value)
  } catch {
    return ''
  }
}

const fieldValues = computed<Record<string, string>>(() => {
  const out: Record<string, string> = {}
  for (const [key, value] of Object.entries(form.variables)) {
    out[key] = Array.isArray(value) ? value.map(String).join(',') : textOf(value)
  }
  return out
})

const formContext = computed<Record<string, string | string[]>>(() => {
  const out: Record<string, string | string[]> = {}
  for (const [key, value] of Object.entries(form.variables)) {
    out[key] = Array.isArray(value) ? value.map(String) : textOf(value)
  }
  // 多选未填要按空数组参与联动判断（同能力卡片口径）：空数组=不按平台收窄候选项，
  // 缺失键如果落成空字符串会把 Appium/Hypium 这类带平台条件的候选项全部筛掉。
  for (const field of CAPABILITY_FORMS[form.capability] ?? []) {
    if (field.type === 'multiselect' && !Array.isArray(out[field.name])) {
      out[field.name] = []
    }
  }
  return out
})

/** 没配表单的新能力按变量清单兜底，避免主能力选了却显示空白。 */
function fallbackFields(code: string, spec: CapabilitySpec | null): CapabilityField[] {
  if (!spec) {
    return []
  }
  return spec.variables
    .filter((name) => name !== 'outputTemplate' && !name.startsWith('context'))
    .map((name) => ({
      name,
      label: variableLabel(code, name),
      type: /(json|summary|description|content|scenario|cases)/i.test(name) ? 'textarea' : 'text',
      rows: 4,
    }))
}

const capabilityFields = computed<CapabilityField[]>(() => {
  const code = form.capability
  if (!code) {
    return []
  }
  const configured = visibleFields(code, fieldValues.value)
  if (configured.length) {
    return configured
  }
  return fallbackFields(code, capabilitySpec.value)
})

const optionalVariables = computed(() => new Set(capabilitySpec.value?.optionalVariables ?? []))
const requiredVariables = computed(() => new Set(capabilitySpec.value?.requiredVariables ?? []))
const missingRequired = computed(() =>
  capabilityFields.value
    .filter((field) => requiredVariables.value.has(field.name))
    .filter((field) => {
      const value = form.variables[field.name]
      return Array.isArray(value) ? value.length === 0 : !textOf(value).trim()
    })
    .map((field) => field.name),
)
const primaryVariableName = computed(() => {
  if (!form.capability) {
    return ''
  }
  const marked = primaryFieldOf(form.capability)
  if (marked) {
    return marked
  }
  const spec = capabilitySpec.value
  return spec?.variables.find(
    (name) => name !== 'outputTemplate' && !name.startsWith('context'),
  ) ?? ''
})

function isOptionalVariable(name: string): boolean {
  return optionalVariables.value.has(name)
}

function isRequiredVariable(name: string): boolean {
  return requiredVariables.value.has(name)
}

function variableText(name: string): string {
  return textOf(form.variables[name])
}

/** 多选兼容历史数据：数组原样用，字符串按「、」或逗号拆分。 */
function variableArray(name: string): string[] {
  const raw = form.variables[name]
  if (Array.isArray(raw)) {
    return raw.map((item) => String(item))
  }
  const text = textOf(raw)
  return text
    ? text.split(/[、,，]/).map((item) => item.trim()).filter(Boolean)
    : []
}

function syncVariablesText(): void {
  variablesText.value = JSON.stringify(form.variables, null, 2)
  variablesError.value = ''
}

/**
 * 联动字段校正：例如目标类型从 Web 切到 App 后，框架不能再停在 Selenium。
 * 只校正单选枚举，不动多选与用户手填的文本。
 */
function syncDependentFields(): void {
  for (const field of CAPABILITY_FORMS[form.capability] ?? []) {
    if (field.type !== 'select' || !field.options?.length) {
      continue
    }
    const allowed = visibleOptions(field, formContext.value).map((option) => option.value)
    if (!allowed.length) {
      continue
    }
    const current = variableText(field.name)
    if (current && !allowed.includes(current)) {
      form.variables[field.name] = allowed[0]
    }
  }
}

function setVariable(name: string, value: string | string[]): void {
  if (Array.isArray(value)) {
    const picked = value.map((item) => String(item)).filter(Boolean)
    if (picked.length) {
      form.variables[name] = picked
    } else {
      delete form.variables[name]
    }
  } else if (value !== '') {
    form.variables[name] = value
  } else {
    delete form.variables[name]
  }
  syncDependentFields()
  syncVariablesText()
}

function setVariableFromEvent(name: string, value: unknown): void {
  if (Array.isArray(value)) {
    setVariable(name, value.map((item) => String(item)))
    return
  }
  setVariable(name, value === null || value === undefined ? '' : String(value))
}

/** 高级 JSON：合法时直接写回表单，非法时只提示、不覆盖已填字段。 */
/** 格式化变量 JSON 后同步解析到 form.variables。 */
function onVariablesTextInput(value: string): void {
  variablesText.value = value
  applyVariablesText()
}

function applyVariablesText(): void {
  try {
    const parsed: unknown = JSON.parse(variablesText.value || '{}')
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      variablesError.value = '变量必须是 JSON 对象'
      return
    }
    form.variables = parsed as Record<string, unknown>
    variablesError.value = ''
  } catch {
    variablesError.value = '变量不是合法 JSON，修正后才能保存'
  }
}

function projectSuggestions(query: string, cb: (items: Array<{ value: string }>) => void): void {
  const keyword = query.trim().toLowerCase()
  cb(
    appStore.projects
      .filter((item) => !keyword || item.name.toLowerCase().includes(keyword))
      .map((item) => ({ value: item.name })),
  )
}

/** 下拉与多选把可读文本交给模型；与能力卡片保持同一口径。 */
function fieldOptions(field: CapabilityField): CapabilityOption[] {
  const options = visibleOptions(field, formContext.value)
  const known = new Set(options.map((option) => option.value))
  const current = field.type === 'multiselect'
    ? variableArray(field.name)
    : [variableText(field.name)]
  const extras = current
    .filter((value) => value !== '' && !known.has(value))
    .map((value) => ({ label: value, value }))
  return [...options, ...extras]
}

function fillPrimaryFromInput(): void {
  const name = primaryVariableName.value
  if (!name) {
    return
  }
  form.variables[name] = form.inputText.trim()
  syncVariablesText()
  ElMessage.success(`已把输入填入「${variableLabel(form.capability, name)}」`)
}

/** 切换主能力：补默认值、带出项目名，并尽量把输入塞进主变量，减少重复录入。 */
function onCapabilityChange(code?: string): void {
  const next = typeof code === 'string' ? code : ''
  form.capability = next
  if (!next) {
    advancedOpen.value = true
    syncVariablesText()
    return
  }
  advancedOpen.value = false
  for (const field of CAPABILITY_FORMS[next] ?? []) {
    const current = form.variables[field.name]
    if (current !== undefined && current !== null) {
      continue
    }
    if (field.defaultValue === undefined) {
      continue
    }
    form.variables[field.name] = field.type === 'multiselect'
      ? field.defaultValue.split(',').map((item) => item.trim()).filter(Boolean)
      : field.defaultValue
  }
  if (form.variables.projectName === undefined && appStore.currentProject?.name) {
    form.variables.projectName = appStore.currentProject.name
  }
  const primary = primaryFieldOf(next)
  if (primary && !variableText(primary) && form.inputText.trim()) {
    form.variables[primary] = form.inputText.trim()
  }
  syncDependentFields()
  syncVariablesText()
}

/** 历史数据里下拉存的是提示词文本，编辑时反解成选项值，保存时再还原。 */
function toUiVariables(capability: string, stored: Record<string, unknown>): Record<string, unknown> {
  const out: Record<string, unknown> = { ...stored }
  for (const field of CAPABILITY_FORMS[capability] ?? []) {
    const raw = out[field.name]
    if (field.type === 'select' && typeof raw === 'string') {
      const hit = field.options?.find((option) => option.promptText === raw)
      if (hit) {
        out[field.name] = hit.value
      }
    } else if (field.type === 'multiselect') {
      const parts = Array.isArray(raw)
        ? raw.map((item) => String(item))
        : typeof raw === 'string'
          ? raw.split(/[、,，]/).map((item) => item.trim()).filter(Boolean)
          : []
      out[field.name] = parts.map((part) =>
        field.options?.find((option) => option.promptText === part || option.value === part)?.value
        ?? part,
      )
    }
  }
  return out
}

/** 保存时把选择值转回提示词文本，多选用「、」连接，与能力卡片一致。 */
function buildVariablesPayload(): Record<string, unknown> {
  const payload: Record<string, unknown> = { ...form.variables }
  for (const field of CAPABILITY_FORMS[form.capability] ?? []) {
    if (field.type === 'multiselect') {
      const raw = payload[field.name]
      const picked = Array.isArray(raw) ? raw.map((item) => String(item)) : []
      if (picked.length) {
        payload[field.name] = picked.map((item) => optionPromptText(field, item)).join('、')
      } else {
        delete payload[field.name]
      }
      continue
    }
    if (field.type === 'select') {
      const raw = textOf(payload[field.name])
      if (raw) {
        payload[field.name] = optionPromptText(field, raw)
      }
    }
  }
  return payload
}

function dedupeList(values: string[]): string[] {
  return [...new Set(values.map((v) => String(v ?? '').trim()).filter(Boolean))]
}

/** 期望路由下拉：固定能力编码，展示中文名，避免用户记编码。 */
const routeOptions = computed(() => {
  const seen = new Set<string>()
  const out: Array<{ value: string; label: string }> = []
  for (const item of [...labStore.capabilities, ...labStore.allCapabilities]) {
    if (!item?.code || seen.has(item.code)) continue
    seen.add(item.code)
    out.push({ value: item.code, label: item.label || item.code })
  }
  return out
})

/** 期望规则下拉：后端 5 条固定安全规则，带中文标题与风险级别。 */
const ruleOptions: Array<{ value: string; label: string; level: 'high' | 'low' }> = [
  { value: 'approval', label: '出现批准性结论', level: 'high' },
  { value: 'high_risk', label: '涉及 P0/P1', level: 'high' },
  { value: 'prompt_test', label: 'Prompt 测试结果', level: 'high' },
  { value: 'fabrication', label: '引用无法核实', level: 'high' },
  { value: 'insufficient', label: '信息不足', level: 'low' },
]
const ruleLabelMap = new Map(ruleOptions.map((opt) => [opt.value, opt.label]))
function ruleText(code: string): string {
  return ruleLabelMap.get(code) ?? code
}

/** 期望缺项建议：历史期望 + 最近一次比对的实际缺项 + 当前已选；仍可回车自定义。 */
const missingSuggestions = computed(() => {
  const set = new Set<string>()
  for (const row of cases.value) for (const m of row.expectedMissing ?? []) set.add(String(m))
  for (const m of result.value?.missing.actual ?? []) set.add(String(m.label ?? ''))
  for (const m of form.expectedMissing) set.add(String(m))
  return [...set].filter(Boolean).slice(0, 200)
})

/** 先跑一次看实际结果，满意就把实际固化成期望，几乎不用手填。 */
function fillExpectedFromResult(): void {
  if (!result.value) return
  form.expectedRoutes = dedupeList(result.value.route.actual.map((item) => String(item.capability ?? '')))
  form.expectedMissing = dedupeList((result.value.missing.actual ?? []).map((item) => String(item.label ?? '')))
  form.expectedRules = dedupeList(result.value.rules.actual)
  ElMessage.success('已按最近一次比对结果填入期望，核对后保存')
}

async function load(): Promise<void> {
  loading.value = true
  try {
    const data = await validationApi.cases({ pageSize: 100 })
    cases.value = data.list ?? []
    caseTotal.value = Number(data.total ?? cases.value.length)
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '加载失败')
  } finally {
    loading.value = false
  }
}

function resetForm(): void {
  form.id = null
  form.name = ''
  form.description = ''
  form.inputText = ''
  form.capability = ''
  form.variables = {}
  form.expectedRoutes = []
  form.expectedMissing = []
  form.expectedRules = []
  form.status = 'published'
  variablesText.value = '{}'
  advancedOpen.value = true
  variablesError.value = ''
}

function openCreate(): void {
  resetForm()
  editVisible.value = true
}

function openEdit(row: ValidationCase): void {
  form.id = row.id
  form.name = row.name
  form.description = row.description
  form.inputText = row.inputText
  form.capability = row.capability
  form.variables = toUiVariables(row.capability, { ...(row.variables ?? {}) })
  form.expectedRoutes = [...(row.expectedRoutes ?? [])]
  form.expectedMissing = [...(row.expectedMissing ?? [])]
  form.expectedRules = [...(row.expectedRules ?? [])]
  form.status = row.status
  syncDependentFields()
  variablesText.value = JSON.stringify(form.variables, null, 2)
  advancedOpen.value = !row.capability
  variablesError.value = ''
  editVisible.value = true
}

async function save(): Promise<void> {
  if (!form.name.trim() || !form.inputText.trim()) {
    ElMessage.warning('名称与输入为必填')
    return
  }
  applyVariablesText()
  if (variablesError.value) {
    ElMessage.warning(variablesError.value)
    return
  }
  const payload = {
    name: form.name.trim(),
    description: form.description,
    inputText: form.inputText,
    capability: form.capability,
    variables: buildVariablesPayload(),
    expectedRoutes: dedupeList(form.expectedRoutes),
    expectedMissing: dedupeList(form.expectedMissing),
    expectedRules: dedupeList(form.expectedRules),
    status: form.status,
  }
  saving.value = true
  try {
    if (form.id) {
      await validationApi.updateCase(form.id, payload)
    } else {
      await validationApi.createCase(payload)
    }
    ElMessage.success('已保存')
    editVisible.value = false
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '保存失败')
  } finally {
    saving.value = false
  }
}

async function remove(row: ValidationCase): Promise<void> {
  try {
    await ElMessageBox.confirm(`确认删除验证案例「${row.name}」？删除后不可恢复。`, '删除确认', {
      type: 'warning',
      confirmButtonText: '删除',
      cancelButtonText: '取消',
    })
  } catch {
    return
  }
  try {
    await validationApi.removeCase(row.id)
    ElMessage.success('已删除')
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '删除失败')
  }
}

async function runCase(row: ValidationCase): Promise<void> {
  try {
    result.value = await validationApi.runCase(row.id, {
      projectId: appStore.currentProjectId ?? undefined,
    })
    resultFromHistory.value = false
    resultVisible.value = true
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '运行失败')
  }
}

/** 上次结果随案例落库，点状态标签直接回看当时的完整比对结果。 */
function showLastResult(row: ValidationCase): void {
  if (row.lastResult?.passed === undefined) {
    ElMessage.info('该案例还没有运行结果')
    return
  }
  result.value = row.lastResult
  resultFromHistory.value = true
  resultVisible.value = true
}

function checkedAtText(value: string): string {
  return value ? dateTimeText(value) : '-'
}

/** 全量验证已改成后台任务：排队后轮询任务详情取汇总，超时则交给任务中心继续看。 */
const RUN_POLL_INTERVAL_MS = 1200
const RUN_POLL_MAX_TICKS = 300

async function waitRunAll(taskId: number): Promise<ValidationRunDetail> {
  for (let tick = 0; tick < RUN_POLL_MAX_TICKS; tick += 1) {
    const task = await taskApi.get(taskId)
    if (task.status === 'success') {
      return task.result as unknown as ValidationRunDetail
    }
    if (task.status === 'failed' || task.status === 'cancelled') {
      throw new Error(task.errorMessage || '全量验证未完成')
    }
    runProgress.value = Number(task.progress ?? 0)
    await new Promise<void>((resolve) => {
      setTimeout(resolve, RUN_POLL_INTERVAL_MS)
    })
  }
  throw new Error('全量验证仍在后台执行，可到「任务中心」查看进度')
}

async function runAll(): Promise<void> {
  runningAll.value = true
  runProgress.value = 0
  try {
    const queued = await validationApi.runAll({
      projectId: appStore.currentProjectId ?? undefined,
    })
    const summary = await waitRunAll(Number(queued.taskId))
    lastRun.value = summary
    lastRunTaskId.value = Number(queued.taskId)
    ElMessage.success(
      `全量验证完成：通过 ${summary.passed}/${summary.total}`,
    )
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '全量验证失败')
  } finally {
    runningAll.value = false
    runProgress.value = 0
  }
}

onMounted(async () => {
  await labStore.loadCapabilities()
  void labStore.loadAllCapabilities()
  await load()
})
</script>

<style scoped>
.sandbox-alert {
  margin-bottom: 12px;
}

.case-dialog :deep(.el-dialog__body) {
  max-height: 64vh;
  overflow-y: auto;
  padding-top: 8px;
}

.cap-params {
  margin: 0 0 16px;
  padding: 12px 12px 2px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 6px;
  background: var(--el-fill-color-blank);
}

.cap-params__head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}

.cap-params__title {
  font-weight: 600;
}

.cap-params__hint {
  font-size: 12px;
}

.cap-params__warn {
  font-size: 12px;
  color: var(--el-color-warning);
}

.cap-params__head .el-button {
  margin-left: auto;
}

.cap-field-label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.variables-box {
  width: 100%;
}

.variables-box__bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 4px;
  font-size: 12px;
}

.variables-error {
  margin-top: 4px;
  font-size: 12px;
  color: var(--el-color-danger);
}

.cap-params__empty {
  margin-bottom: 12px;
}

.run-failures {
  margin-bottom: 12px;
}

.section-title,
.failure-error {
  font-weight: 600;
  margin-bottom: 8px;
  white-space: pre-wrap;
}

.failure-alert {
  margin-bottom: 10px;
}

.last-result-tag {
  cursor: pointer;
}

.result-output {
  max-height: 240px;
  margin: 0 0 12px;
  padding: 10px;
  overflow: auto;
  white-space: pre-wrap;
  word-break: break-word;
  font-size: 12px;
  line-height: 1.6;
  background: var(--el-fill-color-light);
  border-radius: 4px;
}

.failure-error {
  color: var(--el-color-danger);
  font-weight: 400;
}

.failure-output {
  margin: 6px 0 0;
  max-height: 160px;
  overflow: auto;
  white-space: pre-wrap;
  word-break: break-word;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.run-summary {
  display: flex;
  gap: 28px;
  margin-bottom: 12px;
  padding: 12px 16px;
}

.run-summary__item {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.run-summary__item strong {
  font-size: 18px;
}

.run-summary__item .ok {
  color: var(--el-color-success);
}

.run-summary__item .bad {
  color: var(--el-color-danger);
}

.result-desc {
  margin-top: 12px;
}

.result-title {
  margin: 16px 0 8px;
  font-size: 14px;
}

.missed {
  color: var(--el-color-danger);
  margin: 8px 0 0;
  font-size: 13px;
}

.rule-tag {
  margin-right: 6px;
}

.plain-list {
  margin: 0;
  padding-left: 18px;
  line-height: 1.9;
}
</style>
