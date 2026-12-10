<template>
  <div class="page">
    <div class="page-header">
      <h2 class="page-title">MCP 服务</h2>
      <div class="toolbar" style="margin: 0">
        <el-button :icon="Back" @click="router.back()">返回</el-button>
        <el-button :loading="restoring" @click="restore">恢复默认</el-button>
        <el-button :icon="Refresh" :loading="loading" @click="loadAll">刷新</el-button>
      </div>
    </div>

    <div class="panel panel-pad settings-block">
      <div class="settings-block__head">
        <h3>AITP MCP 服务端</h3>
        <el-tag :type="settings?.enabled ? 'success' : 'info'" effect="plain" size="small">
          {{ settings?.enabled ? '已开启' : '未开启' }}
        </el-tag>
        <span class="muted">{{ settings?.protocol }}</span>
      </div>
      <el-alert type="info" :closable="false" show-icon title="只读优先，写入走待审">
        <div v-for="(note, index) in settings?.notes ?? []" :key="index" class="mcp-note">{{ note }}</div>
      </el-alert>

      <el-form label-width="110px" class="mcp-form" @submit.prevent>
        <el-form-item label="开放服务">
          <el-switch v-model="form.enabled" @change="saveSwitch" />
          <span class="muted mcp-hint">关闭时所有 JSON-RPC 请求返回 403，并同步收回写入 / 执行 / 生产执行权限。</span>
        </el-form-item>
        <el-form-item label="允许写入">
          <el-switch v-model="form.allowWrite" :disabled="!form.enabled" @change="saveSwitch" />
          <span class="muted mcp-hint">开启后仅开放 bugs.draft.create，且只落缺陷待审区。</span>
        </el-form-item>
        <el-form-item label="允许执行">
          <el-switch v-model="form.allowExecute" :disabled="!form.enabled" @change="saveSwitch" />
          <span class="muted mcp-hint">执行类工具（流水线 / 自动化 / 场景）需同时开启「允许写入」，结果进任务队列或人工审核。</span>
        </el-form-item>
        <el-form-item label="允许生产执行">
          <el-switch
            v-model="form.allowProductionExecute"
            :disabled="!form.enabled || !form.allowExecute"
            @change="saveSwitch"
          />
          <span class="muted mcp-hint">默认关闭；生产环境（env_kind=prod）的执行请求会被拒绝。</span>
        </el-form-item>
        <el-form-item label="调用限流">
          <el-input-number
            v-model="form.rateLimitPerMin"
            :min="0"
            :max="100000"
            :step="10"
            @change="saveSwitch"
          />
          <span class="muted mcp-hint">次/分钟；0 = 不限，默认 120。</span>
        </el-form-item>
        <el-form-item label="服务端点">
          <code class="mcp-endpoint">{{ settings?.endpoint || '-' }}</code>
          <el-button link type="primary" @click="copyText(settings?.endpoint || '', '端点')">复制</el-button>
        </el-form-item>
        <el-form-item label="令牌项目范围">
          <el-select
            v-model="projectScope"
            multiple
            collapse-tags
            clearable
            placeholder="全部项目"
            :disabled="!settings?.enabled"
            style="width: 100%"
          >
            <el-option
              v-for="item in projects"
              :key="item.id"
              :label="item.name"
              :value="Number(item.id)"
            />
          </el-select>
          <span class="muted mcp-hint">仅对下次生成/轮换的令牌生效；留空 = 全部项目。</span>
        </el-form-item>
        <el-form-item label="访问令牌">
          <template v-if="settings?.hasToken">
            <el-tag type="success" effect="plain" size="small">已配置</el-tag>
            <code class="mcp-token">{{ settings?.tokenPreview }}</code>
            <span class="muted mcp-token-meta">
              最后使用：{{ settings?.lastUsedAt || '尚未使用' }}
              <template v-if="settings?.lastClient">· {{ settings.lastClient }}</template>
            </span>
          </template>
          <el-tag
            v-else-if="settings?.tokenRequired"
            type="danger"
            effect="plain"
            size="small"
          >
            无生效令牌（客户端将被拒绝）
          </el-tag>
          <el-tag v-else type="warning" effect="plain" size="small">未配置（仅回环访问）</el-tag>
          <el-button type="primary" plain size="small" :loading="rotating" @click="requestToken">
            {{ settings?.hasToken ? '轮换令牌' : '生成令牌' }}
          </el-button>
        </el-form-item>
      </el-form>

      <div class="mcp-curl">
        <pre>{{ curlSample }}</pre>
        <el-button link type="primary" class="mcp-curl__copy" @click="copyText(curlSample, '调用示例')">
          复制示例
        </el-button>
      </div>
    </div>

    <div class="panel panel-pad settings-block">
      <div class="settings-block__head">
        <h3>令牌记录</h3>
        <span class="muted">明文只在生成时展示一次；停用可恢复，删除不可恢复</span>
      </div>
      <el-table :data="settings?.tokens ?? []" size="small" border>
        <el-table-column label="令牌" width="140">
          <template #default="{ row }">
            <code class="mcp-token">{{ row.preview }}</code>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="150">
          <template #default="{ row }">
            <el-tag :type="tokenStatusType(row)" size="small" effect="plain">
              {{ tokenStatusLabel(row) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="项目范围" min-width="160" show-overflow-tooltip>
          <template #default="{ row }">{{ scopeLabel(row.projectScope) }}</template>
        </el-table-column>
        <el-table-column label="创建时间" width="180">
          <template #default="{ row }">{{ dateTimeText(row.createdAt) }}</template>
        </el-table-column>
        <el-table-column label="最后使用" width="180">
          <template #default="{ row }">{{ row.lastUsedAt || '尚未使用' }}</template>
        </el-table-column>
        <el-table-column label="最后调用客户端" min-width="200" show-overflow-tooltip>
          <template #default="{ row }">{{ row.lastClient || '-' }}</template>
        </el-table-column>
        <el-table-column label="操作" width="160" fixed="right">
          <template #default="{ row }">
            <el-button
              v-if="row.status === 'active'"
              link
              type="warning"
              @click="disableToken(row)"
            >
              停用
            </el-button>
            <el-button
              v-else-if="row.status === 'disabled'"
              link
              type="primary"
              @click="enableToken(row)"
            >
              启用
            </el-button>
            <el-button
              v-if="row.status !== 'deleted'"
              link
              type="danger"
              @click="deleteToken(row)"
            >
              删除
            </el-button>
            <span v-else class="muted">不可恢复</span>
          </template>
        </el-table-column>
        <template #empty>
          <span class="muted">还没有生成过令牌</span>
        </template>
      </el-table>
    </div>

    <el-dialog
      v-model="tokenDialogVisible"
      title="新的访问令牌"
      width="560px"
      :close-on-click-modal="false"
      :before-close="handleTokenDialogClose"
      @closed="resetIssuedToken"
    >
      <el-alert
        type="warning"
        :closable="false"
        show-icon
        title="令牌只显示这一次，关闭后无法再次查看；请立即复制并保存到 AI 客户端配置"
      />
      <div class="mcp-token-reveal">
        <code>{{ issuedToken }}</code>
        <el-button type="primary" plain size="small" @click="copyIssuedToken">复制令牌</el-button>
      </div>
      <p class="muted mcp-token-reveal__hint">
        忘记令牌只能重新轮换；轮换后旧令牌立即失效，已配置的客户端需同步更新。
      </p>
      <template #footer>
        <el-button @click="handleTokenDialogClose()">关闭</el-button>
        <el-button type="primary" @click="confirmTokenSaved">我已保存</el-button>
      </template>
    </el-dialog>

    <div class="panel panel-pad settings-block">
      <div class="settings-block__head">
        <h3>工具清单</h3>
        <span class="muted">tools/list 返回的全部工具；展开任意一行看入参与可复制的调用代码；标注「写」的需开启允许写入，标注「执行」的还需开启允许执行</span>
      </div>
      <el-table :data="settings?.tools ?? []" size="small" border>
        <el-table-column type="expand">
          <template #default="{ row }">
            <div class="mcp-detail">
              <div class="settings-block__head">
                <h4>入参</h4>
                <span class="muted">只接受下列字段，多传字段会被拒（additionalProperties: false）</span>
              </div>
              <el-table :data="toolParams(row)" size="small" border>
                <el-table-column prop="name" label="参数" width="160">
                  <template #default="scope"><code>{{ scope.row.name }}</code></template>
                </el-table-column>
                <el-table-column prop="type" label="类型" width="90" />
                <el-table-column label="必填" width="70" align="center">
                  <template #default="scope">
                    <el-tag :type="scope.row.required ? 'danger' : 'info'" size="small" effect="plain">
                      {{ scope.row.required ? '是' : '否' }}
                    </el-tag>
                  </template>
                </el-table-column>
                <el-table-column prop="hint" label="说明" min-width="360" />
                <template #empty>
                  <span class="muted">该工具无需入参，按下方示例直接调用即可</span>
                </template>
              </el-table>
              <div class="mcp-curl mcp-curl--nested">
                <pre>{{ toolCallSample(row) }}</pre>
                <el-button
                  link
                  type="primary"
                  class="mcp-curl__copy"
                  @click="copyText(toolCallSample(row), `「${row.name}」调用代码`)"
                >
                  复制调用
                </el-button>
              </div>
              <p v-if="toolGuard(row)" class="mcp-detail__warn">{{ toolGuard(row) }}</p>
            </div>
          </template>
        </el-table-column>
        <el-table-column prop="name" label="工具" width="220">
          <template #default="{ row }">
            <code>{{ row.name }}</code>
            <el-tag v-if="toolKind(row) === 'write'" type="warning" size="small" effect="plain" class="mcp-write-tag">
              写
            </el-tag>
            <el-tag v-else-if="toolKind(row) === 'execute'" type="danger" size="small" effect="plain" class="mcp-execute-tag">
              执行
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="description" label="说明" min-width="420" show-overflow-tooltip />
        <template #empty>
          <span class="muted">加载中或没有可用工具</span>
        </template>
      </el-table>
    </div>

    <div class="panel panel-pad settings-block">
      <div class="settings-block__head">
        <h3>资源与提示词</h3>
        <span class="muted">MCP 原生 resources / prompts，由客户端按需读取；展开可看参数与可复制的读取/取用代码</span>
      </div>
      <el-table :data="settings?.prompts ?? []" size="small" border>
        <el-table-column type="expand">
          <template #default="{ row }">
            <div class="mcp-detail">
              <div class="settings-block__head">
                <h4>入参</h4>
                <span class="muted">提示词正文由客户端拉取，服务端按参数渲染</span>
              </div>
              <el-table :data="row.arguments ?? []" size="small" border>
                <el-table-column prop="name" label="参数" width="160">
                  <template #default="scope"><code>{{ scope.row.name }}</code></template>
                </el-table-column>
                <el-table-column label="必填" width="70" align="center">
                  <template #default="scope">
                    <el-tag :type="scope.row.required ? 'danger' : 'info'" size="small" effect="plain">
                      {{ scope.row.required ? '是' : '否' }}
                    </el-tag>
                  </template>
                </el-table-column>
                <el-table-column prop="description" label="说明" min-width="360" />
                <template #empty>
                  <span class="muted">该提示词无需入参</span>
                </template>
              </el-table>
              <div class="mcp-curl mcp-curl--nested">
                <pre>{{ promptGetSample(row) }}</pre>
                <el-button
                  link
                  type="primary"
                  class="mcp-curl__copy"
                  @click="copyText(promptGetSample(row), `提示词「${row.name}」调用代码`)"
                >
                  复制调用
                </el-button>
              </div>
            </div>
          </template>
        </el-table-column>
        <el-table-column prop="name" label="提示词" width="180">
          <template #default="{ row }"><code>{{ row.name }}</code></template>
        </el-table-column>
        <el-table-column prop="title" label="名称" width="140" />
        <el-table-column prop="description" label="说明" min-width="320" show-overflow-tooltip />
        <template #empty><span class="muted">没有可用提示词</span></template>
      </el-table>
      <el-table :data="settings?.resourceTemplates ?? []" size="small" border style="margin-top: 12px">
        <el-table-column type="expand">
          <template #default="{ row }">
            <div class="mcp-detail">
              <div class="settings-block__head">
                <h4>URI 变量</h4>
                <span class="muted">模板里的 <code>{变量}</code> 需替换成实际值后读取；资源不存在返回未找到而不是空内容</span>
              </div>
              <el-table :data="templateVars(row)" size="small" border>
                <el-table-column prop="name" label="变量" width="160">
                  <template #default="scope"><code v-text="`{${scope.row.name}}`" /></template>
                </el-table-column>
                <el-table-column prop="example" label="示例取值" width="160" />
                <template #empty>
                  <span class="muted">该模板无变量，URI 即最终值</span>
                </template>
              </el-table>
              <div class="mcp-curl mcp-curl--nested">
                <pre>{{ resourceReadSample(row) }}</pre>
                <el-button
                  link
                  type="primary"
                  class="mcp-curl__copy"
                  @click="copyText(resourceReadSample(row), `资源「${row.name}」读取代码`)"
                >
                  复制调用
                </el-button>
              </div>
            </div>
          </template>
        </el-table-column>
        <el-table-column prop="uriTemplate" label="资源模板" width="260">
          <template #default="{ row }"><code>{{ row.uriTemplate }}</code></template>
        </el-table-column>
        <el-table-column prop="name" label="名称" width="140" />
        <el-table-column prop="description" label="说明" min-width="320" show-overflow-tooltip />
        <template #empty><span class="muted">没有可用资源模板</span></template>
      </el-table>
    </div>

    <div class="panel panel-pad settings-block">
      <div class="settings-block__head">
        <h3>最近调用</h3>
        <span class="muted">initialize / tools/list / tools/call 的最近 30 条留痕</span>
      </div>
      <el-table :data="logs" size="small" border>
        <el-table-column label="时间" width="180">
          <template #default="{ row }">{{ dateTimeText(row.createdAt) }}</template>
        </el-table-column>
        <el-table-column prop="method" label="方法" width="140" />
        <el-table-column prop="tool" label="工具" width="180" />
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <el-tag :type="row.status === 'ok' ? 'success' : 'danger'" size="small" effect="plain">
              {{ callStatusText(row.status) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="durationMs" label="耗时(ms)" width="100" align="center" />
        <el-table-column prop="detail" label="详情" min-width="240" show-overflow-tooltip />
        <template #empty>
          <span class="muted">还没有调用记录</span>
        </template>
      </el-table>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Back, Refresh } from '@element-plus/icons-vue'
import { projectApi, settingsApi } from '@/api'
import { useRestoreDefaults } from '@/composables/useRestoreDefaults'
import { dateTimeText } from '@/utils/format'
import type {
  McpCallLog,
  McpPromptDefinition,
  McpResourceTemplate,
  McpSettings,
  McpTokenRecord,
  McpTool,
  Project,
} from '@/api/types'

const router = useRouter()
const loading = ref(false)
const rotating = ref(false)
const settings = ref<McpSettings | null>(null)
const logs = ref<McpCallLog[]>([])
/** 明文令牌：只存在弹窗生命周期内，关闭即清空，不写 localStorage。 */
const issuedToken = ref('')
const tokenCopied = ref(false)
const tokenDialogVisible = ref(false)
const projects = ref<Project[]>([])
const projectScope = ref<number[]>([])
const form = reactive({
  enabled: false,
  allowWrite: false,
  allowExecute: false,
  allowProductionExecute: false,
  rateLimitPerMin: 120,
})

const curlSample = computed(() => mcpCurl({ jsonrpc: '2.0', id: 1, method: 'tools/list' }))

/** 整页恢复默认：四个开关 + 调用限流；令牌本身不属于配置项，不随恢复删除。 */
const { restoring, restore } = useRestoreDefaults('mcp', loadAll, 'MCP 服务设置')

/** 统一拼 JSON-RPC 请求体：端点、令牌头都跟随当前设置，复制即可跑。 */
function mcpCurl(payload: Record<string, unknown>): string {
  const endpoint = settings.value?.endpoint || '/api/v1/mcp'
  const lines = [
    `curl -X POST "${endpoint}" \\`,
    '  -H "Content-Type: application/json" \\',
  ]
  if (settings.value?.tokenRequired) {
    lines.push('  -H "Authorization: Bearer <你的令牌>" \\')
  }
  lines.push(`  -d '${JSON.stringify(payload)}'`)
  return lines.join('\n')
}

type JsonSchemaProperty = {
  type?: string
  description?: string
  enum?: unknown[]
  minimum?: number
  maximum?: number
}

function toolParams(tool: McpTool): Array<{ name: string; type: string; required: boolean; hint: string }> {
  const schema = (tool.inputSchema ?? {}) as {
    properties?: Record<string, JsonSchemaProperty>
    required?: string[]
  }
  const required = new Set(schema.required ?? [])
  return Object.entries(schema.properties ?? {}).map(([name, prop]) => ({
    name,
    type: String(prop?.type ?? '任意'),
    required: required.has(name),
    hint: paramHint(prop),
  }))
}

function paramHint(prop: JsonSchemaProperty): string {
  const parts: string[] = []
  if (prop?.description) {
    parts.push(prop.description)
  }
  if (Array.isArray(prop?.enum)) {
    parts.push(`可选值：${prop.enum.join(' | ')}`)
  }
  if (prop?.minimum !== undefined || prop?.maximum !== undefined) {
    parts.push(`取值 ${prop?.minimum ?? '不限'} ~ ${prop?.maximum ?? '不限'}`)
  }
  return parts.join('；')
}

/** 按 schema 造一份能直接跑通的最小入参，整数类统一给 1。 */
function sampleArgs(tool: McpTool): Record<string, unknown> {
  const args: Record<string, unknown> = {}
  for (const item of toolParams(tool)) {
    if (!item.required) {
      continue
    }
    args[item.name] = sampleValue(item.name, item.type)
  }
  return args
}

function sampleValue(name: string, type: string): unknown {
  if (type === 'integer' || type === 'number') {
    return 1
  }
  if (type === 'boolean') {
    return true
  }
  if (type === 'array') {
    return []
  }
  if (type === 'object') {
    return {}
  }
  return name.toLowerCase().endsWith('id') ? '1' : `示例${name}`
}

function toolCallSample(tool: McpTool): string {
  return mcpCurl({
    jsonrpc: '2.0',
    id: 1,
    method: 'tools/call',
    params: { name: tool.name, arguments: sampleArgs(tool) },
  })
}

function toolGuard(tool: McpTool): string {
  const kind = toolKind(tool)
  if (kind === 'execute') {
    return '该工具会真实触发执行：需同时开启上方「允许写入」与「允许执行」，且执行结果会写回用例与轮次，先用测试项目验证。'
  }
  if (kind === 'write') {
    return '需开启上方「允许写入」；写类工具只落待审区，要在 AITP 里人工确认后才生成正式记录。'
  }
  return ''
}

function promptGetSample(prompt: McpPromptDefinition): string {
  const args: Record<string, unknown> = {}
  for (const item of prompt.arguments ?? []) {
    if (item.required) {
      args[item.name] = item.name.toLowerCase().endsWith('id') ? '1' : `示例${item.name}`
    }
  }
  return mcpCurl({
    jsonrpc: '2.0',
    id: 1,
    method: 'prompts/get',
    params: { name: prompt.name, arguments: args },
  })
}

function templateVars(tpl: McpResourceTemplate): Array<{ name: string; example: string }> {
  const seen = new Set<string>()
  const vars: Array<{ name: string; example: string }> = []
  for (const match of String(tpl.uriTemplate ?? '').matchAll(/\{([^}]+)\}/g)) {
    const name = match[1]
    if (name && !seen.has(name)) {
      seen.add(name)
      vars.push({ name, example: name.toLowerCase().endsWith('id') ? '1' : 'xxx' })
    }
  }
  return vars
}

function resourceReadSample(tpl: McpResourceTemplate): string {
  const uri = String(tpl.uriTemplate ?? '').replace(/\{([^}]+)\}/g, (_all, name: string) =>
    name.toLowerCase().endsWith('id') ? '1' : 'xxx')
  return mcpCurl({ jsonrpc: '2.0', id: 1, method: 'resources/read', params: { uri } })
}

function toolKind(row: McpTool): 'read' | 'write' | 'execute' {
  if (row.kind) {
    return row.kind
  }
  return row.annotations?.readOnlyHint === false ? 'write' : 'read'
}

function scopeLabel(ids: number[] | undefined): string {
  if (!ids || ids.length === 0) {
    return '全部项目'
  }
  return ids
    .map((id) => projects.value.find((item) => Number(item.id) === Number(id))?.name ?? `#${id}`)
    .join('、')
}

function copyText(text: string, label: string): void {
  if (!text) {
    ElMessage.warning('没有可复制的内容')
    return
  }
  void navigator.clipboard.writeText(text).then(
    () => ElMessage.success(`已复制${label}`),
    () => ElMessage.error('复制失败，请手动选择文本'),
  )
}

async function loadAll(): Promise<void> {
  loading.value = true
  try {
    const payload = await settingsApi.mcpSettings()
    settings.value = payload
    form.enabled = payload.enabled
    form.allowWrite = payload.allowWrite
    form.allowExecute = payload.allowExecute
    form.allowProductionExecute = payload.allowProductionExecute
    form.rateLimitPerMin = payload.rateLimitPerMin
    projectScope.value = [...(payload.tokenScope ?? [])]
    logs.value = (await settingsApi.mcpLogs()).list
    projects.value = await projectApi.options()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '加载 MCP 设置失败')
  } finally {
    loading.value = false
  }
}

/** 开关逐级依赖：关闭上层要同步收回下层，否则界面置灰、库里却还留着开启。 */
function cascadeSwitches(): void {
  if (!form.enabled) form.allowWrite = false
  if (!form.allowWrite) form.allowExecute = false
  if (!form.allowExecute) form.allowProductionExecute = false
}

async function saveSwitch(): Promise<void> {
  cascadeSwitches()
  try {
    const payload = await settingsApi.saveMcpSettings({
      enabled: form.enabled,
      allowWrite: form.allowWrite,
      allowExecute: form.allowExecute,
      allowProductionExecute: form.allowProductionExecute,
      rateLimitPerMin: form.rateLimitPerMin,
    })
    settings.value = payload
    form.enabled = payload.enabled
    form.allowWrite = payload.allowWrite
    form.allowExecute = payload.allowExecute
    form.allowProductionExecute = payload.allowProductionExecute
    form.rateLimitPerMin = payload.rateLimitPerMin
    ElMessage.success('MCP 设置已保存')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '保存 MCP 设置失败')
    await loadAll()
  }
}

async function requestToken(): Promise<void> {
  if (settings.value?.hasToken) {
    try {
      await ElMessageBox.confirm(
        '轮换后旧令牌立即失效，已配置的 AI 客户端需要更新令牌，是否继续？',
        '轮换 MCP 令牌',
        { type: 'warning', confirmButtonText: '继续轮换', cancelButtonText: '取消' },
      )
    } catch {
      return
    }
  }
  rotating.value = true
  try {
    const result = await settingsApi.rotateMcpToken(projectScope.value)
    issuedToken.value = result.token
    tokenCopied.value = false
    tokenDialogVisible.value = true
    await loadAll()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '生成令牌失败')
  } finally {
    rotating.value = false
  }
}

function copyIssuedToken(): void {
  const text = issuedToken.value
  if (!text) {
    ElMessage.warning('没有可复制的内容')
    return
  }
  void navigator.clipboard.writeText(text).then(
    () => {
      tokenCopied.value = true
      ElMessage.success('已复制令牌')
    },
    () => ElMessage.error('复制失败，请手动选择文本'),
  )
}

function confirmTokenSaved(): void {
  tokenCopied.value = true
  tokenDialogVisible.value = false
}

/** 关闭弹窗前确认：没复制就关闭时提示令牌将无法再次查看。 */
function handleTokenDialogClose(done?: () => void): void {
  const close = (): void => {
    tokenDialogVisible.value = false
    if (done) {
      done()
    }
  }
  if (tokenCopied.value || !issuedToken.value) {
    close()
    return
  }
  void ElMessageBox.confirm(
    '还没有复制令牌，关闭后将无法再次查看，只能重新轮换。确定关闭吗？',
    '令牌尚未保存',
    { type: 'warning', confirmButtonText: '仍然关闭', cancelButtonText: '返回复制' },
  ).then(close, () => undefined)
}

function resetIssuedToken(): void {
  issuedToken.value = ''
  tokenCopied.value = false
}

/** 调用留痕状态：ok / error 是内部枚举，页面上只给中文。 */
function callStatusText(status: string): string {
  return status === 'ok' ? '成功' : '失败'
}

function tokenStatusLabel(row: McpTokenRecord): string {
  if (row.status === 'active') {
    return '生效中'
  }
  if (row.status === 'deleted') {
    return '已删除'
  }
  if (row.disableReason === 'rotated') {
    return '已停用（已轮换）'
  }
  if (row.disableReason === 'replaced') {
    return '已停用（被替换）'
  }
  return '已停用'
}

function tokenStatusType(row: McpTokenRecord): 'success' | 'info' | 'danger' {
  if (row.status === 'active') {
    return 'success'
  }
  return row.status === 'deleted' ? 'danger' : 'info'
}

async function disableToken(row: McpTokenRecord): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `停用 ${row.preview} 后，使用该令牌的客户端将立即失效；记录会保留，可以再次启用。`,
      '停用令牌',
      { type: 'warning', confirmButtonText: '停用', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  await runTokenAction(() => settingsApi.disableMcpToken(Number(row.id)), '令牌已停用')
}

async function enableToken(row: McpTokenRecord): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `启用 ${row.preview} 后，当前生效令牌会被自动停用（同时只能有一个生效令牌）。`,
      '启用令牌',
      { type: 'warning', confirmButtonText: '启用', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  await runTokenAction(() => settingsApi.enableMcpToken(Number(row.id)), '令牌已启用')
}

async function deleteToken(row: McpTokenRecord): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `删除 ${row.preview} 后不可恢复，使用该令牌的客户端将立即失效。确定删除吗？`,
      '删除令牌',
      { type: 'error', confirmButtonText: '删除', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  await runTokenAction(() => settingsApi.deleteMcpToken(Number(row.id)), '令牌已删除')
}

async function runTokenAction(
  action: () => Promise<McpSettings>,
  successText: string,
): Promise<void> {
  try {
    settings.value = await action()
    ElMessage.success(successText)
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '操作失败')
  }
}

onMounted(loadAll)
</script>

<style scoped>
.settings-block {
  margin-bottom: 16px;
}

.settings-block__head {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 12px;
  flex-wrap: wrap;
}

.settings-block__head h3 {
  margin: 0;
  font-size: 15px;
}

.mcp-note {
  line-height: 1.7;
  font-size: 12px;
}

.mcp-form {
  margin-top: 12px;
}

.mcp-hint {
  margin-left: 10px;
  font-size: 12px;
}

.mcp-endpoint,
.mcp-token {
  padding: 0 4px;
  background: var(--aitp-subtle);
  border-radius: 3px;
  font-family: Consolas, monospace;
  word-break: break-all;
}

.mcp-token {
  margin: 0 8px;
}

.mcp-token-meta {
  margin-right: 10px;
  font-size: 12px;
}

.mcp-token-reveal {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-top: 14px;
  padding: 12px;
  background: var(--aitp-subtle);
  border-radius: 6px;
}

.mcp-token-reveal code {
  flex: 1;
  font-family: Consolas, monospace;
  font-size: 13px;
  word-break: break-all;
  user-select: all;
}

.mcp-token-reveal__hint {
  margin: 10px 0 0;
  font-size: 12px;
}

.mcp-write-tag,
.mcp-execute-tag {
  margin-left: 6px;
}

.mcp-curl {
  position: relative;
  margin-top: 8px;
  padding: 12px 64px 12px 12px;
  background: var(--aitp-subtle);
  border-radius: 6px;
}

.mcp-curl pre {
  margin: 0;
  overflow-x: auto;
  font-family: Consolas, monospace;
  font-size: 12px;
  line-height: 1.7;
}

.mcp-curl__copy {
  position: absolute;
  top: 8px;
  right: 8px;
}

.mcp-detail {
  padding: 4px 16px 12px;
}

.mcp-detail .settings-block__head {
  margin-bottom: 6px;
}

.mcp-detail h4 {
  margin: 0;
  font-size: 13px;
  font-weight: 600;
}

.mcp-curl--nested {
  margin-top: 10px;
}

.mcp-detail__warn {
  margin: 8px 0 0;
  padding-left: 10px;
  border-left: 3px solid var(--aitp-note-warning);
  color: var(--aitp-note-warning);
  font-size: 12px;
  line-height: 1.7;
}
</style>
