<template>
  <div class="page">
    <div class="page-header">
      <h2 class="page-title">测试环境配置</h2>
      <div class="page-header__actions">
        <el-button :icon="Back" @click="router.back()">返回</el-button>
        <el-button type="primary" :icon="Plus" @click="openCreate">新建环境</el-button>
      </div>
    </div>

    <RouteSubNav :items="EXEC_TABS" />

    <div v-loading="loading" class="panel panel-pad settings-block">
      <div class="settings-block__head">
        <h3>环境清单</h3>
        <span class="muted">首页环境健康监测会按这里配置的目标做本机可达性探测</span>
      </div>
      <p class="muted settings-block__hint">
        数据库口令加密存在本机系统密钥库（Windows DPAPI / macOS 钥匙串），页面只显示掩码。
        这些信息用于本机健康监测与<strong>只读查询检查点</strong>（接口 db: 断言、场景数据库步骤），不会发给任何大模型。
      </p>

      <el-alert
        v-if="loadError"
        type="error"
        :closable="false"
        show-icon
        :title="`环境清单加载失败：${loadError}`"
      >
        <el-button link type="primary" @click="load">重试</el-button>
      </el-alert>
      <el-table v-else-if="envs.length" :data="envs" border size="small">
        <el-table-column label="环境" min-width="180">
          <template #default="{ row }">
            <div class="env-name">
              {{ row.name }}
              <el-tag v-if="row.kind && row.kind !== 'test'" size="small" :type="kindTagType(row.kind)" effect="plain">
                {{ row.kindLabel || row.kind }}
              </el-tag>
              <el-tag v-if="row.isDefault" size="small" type="success" effect="plain">默认</el-tag>
            </div>
            <div v-if="row.description" class="muted env-desc">{{ row.description }}</div>
          </template>
        </el-table-column>
        <el-table-column label="应用服务器" min-width="200">
          <template #default="{ row }">
            <div class="app-targets">
              <span>{{ row.app.servers?.[0]?.baseUrl || row.app.baseUrl || '—' }}</span>
              <el-tag v-if="(row.app.servers?.length ?? 0) > 1" size="small" effect="plain">
                共 {{ row.app.servers?.length }} 台
              </el-tag>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="数据库" min-width="200">
          <template #default="{ row }">
            {{ dbTypeLabel(row.db.type) }} · {{ row.db.host || '—' }}{{ row.db.port ? ':' + row.db.port : '' }}
            <el-icon v-if="row.db.hasPassword" class="env-lock"><Lock /></el-icon>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="230" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="probe(row)">探测</el-button>
            <el-button link type="primary" size="small" @click="openEdit(row)">编辑</el-button>
            <el-button v-if="!row.isDefault" link size="small" @click="setDefault(row)">设为默认</el-button>
            <el-button link type="danger" size="small" @click="remove(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-empty v-else description="还没有测试环境，点右上角「新建环境」添加一套" :image-size="90" />
    </div>

    <div class="panel panel-pad settings-block">
      <div class="settings-block__head">
        <h3>登录态档案</h3>
        <span class="muted">保存浏览器认证态，执行时跳过重复登录；只存本机，不进备份与导出</span>
      </div>
      <p class="muted settings-block__hint">
        粘贴 Playwright 导出的 <code>storageState</code> JSON（含 cookies / origins）。
        保存时会做过期预检：cookie 或 JWT 已过期会直接标记为「已过期」，执行前再预检一次。
        登录态含会话凭据，页面不展示明文，也不外发给任何大模型。
      </p>
      <div class="auth-form">
        <el-select v-model="authForm.envId" placeholder="绑定环境（可选）" clearable style="width: 200px">
          <el-option v-for="item in envs" :key="item.id" :label="item.name" :value="item.id" />
        </el-select>
        <el-input v-model="authForm.role" placeholder="角色，如 admin / user" style="width: 180px" />
        <el-button link size="small" @click="authForm.role = 'admin'">恢复默认</el-button>
        <el-button type="primary" :loading="authSaving" @click="saveAuthSession">导入登录态</el-button>
      </div>
      <el-input
        v-model="authForm.text"
        type="textarea"
        :rows="4"
        class="auth-json"
        placeholder='{"cookies": [...], "origins": [...]}'
      />
      <el-table v-if="authSessions.length" :data="authSessions" border size="small" class="auth-table">
        <el-table-column prop="role" label="角色" width="120" />
        <el-table-column label="绑定环境" width="160">
          <template #default="{ row }">{{ envName(row.envId) }}</template>
        </el-table-column>
        <el-table-column label="凭据" width="150">
          <template #default="{ row }">{{ row.cookieCount }} cookie / {{ row.originCount }} origin</template>
        </el-table-column>
        <el-table-column label="状态" width="130">
          <template #default="{ row }">
            <el-tag :type="row.expired ? 'danger' : 'success'" size="small" effect="plain">
              {{ row.expired ? '已过期' : '可用' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="lastUsedAt" label="最近使用" min-width="170" />
        <el-table-column label="操作" width="150" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="precheckAuth(row)">预检</el-button>
            <el-button link type="danger" size="small" @click="removeAuth(row)">清除</el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-empty v-else description="还没有登录态档案" :image-size="72" />
    </div>

    <div v-if="probeResult" class="panel panel-pad settings-block">
      <div class="settings-block__head">
        <h3>探测结果 · {{ probeTargetName }}</h3>
        <el-tag :type="probeResult.overall === 'healthy' ? 'success' : 'danger'" size="small" effect="plain">
          {{ probeResult.overall === 'healthy' ? '整体健康' : '存在异常' }}
        </el-tag>
      </div>
      <el-descriptions :column="1" border size="small" class="settings-desc">
        <el-descriptions-item label="应用服务器">
          <el-tag :type="probeResult.app.ok ? 'success' : 'danger'" size="small" effect="plain">
            {{ probeResult.app.ok ? '可达' : '不可达' }}
          </el-tag>
          {{ probeResult.app.message }}
          <div v-if="(probeResult.app.servers?.length ?? 0) > 1" class="probe-servers">
            <div v-for="(server, index) in probeResult.app.servers" :key="index" class="probe-server">
              <span class="text-mono">{{ server.baseUrl || '未配置' }}</span>
              <el-tag :type="server.ok ? 'success' : 'danger'" size="small" effect="plain">
                {{ server.ok ? '可达' : '不可达' }}
              </el-tag>
              <span class="muted">{{ server.message }}</span>
            </div>
          </div>
        </el-descriptions-item>
        <el-descriptions-item label="数据库服务器">
          <el-tag :type="probeResult.db.ok ? 'success' : 'danger'" size="small" effect="plain">
            {{ probeResult.db.ok ? '可达' : '不可达' }}
          </el-tag>
          {{ probeResult.db.message }}
        </el-descriptions-item>
      </el-descriptions>
    </div>

    <el-dialog v-model="dialogVisible" :title="form.id ? '编辑环境' : '新建环境'" width="640px" destroy-on-close>
      <el-form label-width="130px">
        <el-divider content-position="left">基本信息</el-divider>
        <el-form-item label="环境名称" required>
          <el-input v-model="form.name" placeholder="例如：测试环境、预发环境" maxlength="100" />
        </el-form-item>
        <el-form-item label="环境类型">
          <el-radio-group v-model="form.kind">
            <el-radio-button v-for="item in envKinds" :key="item.value" :value="item.value">
              {{ item.label }}
            </el-radio-button>
          </el-radio-group>
          <span class="muted form-hint">生产环境在发起轮次时会额外弹窗确认</span>
        </el-form-item>
        <el-form-item label="说明">
          <el-input v-model="form.description" placeholder="选填，用途备注" maxlength="500" />
        </el-form-item>
        <el-form-item label="环境变量">
          <el-input v-model="form.variablesText" type="textarea" :rows="3"
                    placeholder='JSON，如 {"tenant":"acme"}；注入接口/场景的 {{var}} 占位符' />
          <JsonInputTools v-model="form.variablesText" />
        </el-form-item>
        <el-form-item label="全局变量">
          <el-input v-model="globalVarsText" type="textarea" :rows="3"
                    placeholder='项目级 JSON 变量，所有环境共享；环境变量优先覆盖' />
          <JsonInputTools v-model="globalVarsText" />
        </el-form-item>
        <el-form-item label="设为默认">
          <el-switch v-model="form.isDefault" />
          <span class="muted form-hint">首页健康监测默认监测这套环境</span>
        </el-form-item>

        <el-divider content-position="left">应用服务器（可多台）</el-divider>
        <div v-for="(server, index) in form.app.servers" :key="index" class="app-server">
          <div class="app-server__head">
            <span>应用服务器 {{ index + 1 }}</span>
            <el-button
              link
              type="danger"
              size="small"
              :disabled="form.app.servers.length === 1"
              @click="removeAppServer(index)"
            >
              删除
            </el-button>
          </div>
          <el-form-item label="访问地址">
            <el-input v-model="server.baseUrl" placeholder="例如 http://192.168.1.10:8080" />
          </el-form-item>
          <el-form-item label="健康检查路径">
            <el-input v-model="server.healthPath" placeholder="例如 /actuator/health，留空则探测根路径" />
          </el-form-item>
          <el-form-item label="资源监控地址">
            <el-input v-model="server.metricsUrl" placeholder="选填，例如 http://192.168.1.10:9100/metrics" />
          </el-form-item>
        </div>
        <el-form-item>
          <el-button link type="primary" :icon="Plus" @click="addAppServer">新增一台</el-button>
          <span class="muted form-hint">网关 / 多节点 / 前后端分离时可分别登记；整体健康要求全部可达</span>
        </el-form-item>

        <el-divider content-position="left">数据库服务器</el-divider>
        <el-form-item label="数据库类型">
          <el-select v-model="form.db.type" @change="onDbTypeChange">
            <el-option v-for="t in dbTypes" :key="t" :label="dbTypeLabel(t)" :value="t" />
          </el-select>
          <div class="muted form-hint">
            检查点查询支持：MySQL/PostgreSQL 协议族（含 OceanBase、TiDB、GBase、金仓、瀚高、OpenGauss、GaussDB、神通）、达梦、ClickHouse、Oracle、SQL Server、SQLite、MongoDB、Redis、Elasticsearch、Cassandra、InfluxDB；写路径（执行前后造数/清理）另支持 MongoDB 与 Redis，其余非关系库只读，其他类型暂不支持。
          </div>
        </el-form-item>
        <el-form-item label="主机">
          <el-input v-model="form.db.host" placeholder="数据库主机或 IP" />
        </el-form-item>
        <el-form-item label="端口">
          <el-input v-model.number="form.db.port" placeholder="留空用该类型默认端口" />
        </el-form-item>
        <el-form-item label="库名">
          <el-input v-model="form.db.name" placeholder="数据库名 / 实例名" />
        </el-form-item>
        <el-form-item label="用户名">
          <el-input v-model="form.db.username" placeholder="登录用户名" />
        </el-form-item>
        <el-form-item label="口令">
          <el-input
            v-model="form.db.password"
            type="password"
            show-password
            :placeholder="form.id && form.db.hasPassword ? `已加密保存（${form.db.passwordMasked}），留空则不变` : '加密存入本机密钥库'"
          />
        </el-form-item>
        <el-form-item label="资源监控地址">
          <el-input v-model="form.db.metricsUrl" placeholder="选填，例如 http://192.168.1.20:9100/metrics" />
          <span class="muted form-hint">远程数据库服务器填 node_exporter 的 /metrics 或 JSON 指标接口；本机地址留空即自动采集</span>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="resetForm">恢复默认</el-button>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button :loading="probingDraft" @click="probeDraft">试连</el-button>
        <el-button type="primary" :loading="saving" @click="save">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onActivated, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Back, Lock, Plus } from '@element-plus/icons-vue'
import JsonInputTools from '@/components/JsonInputTools.vue'
import RouteSubNav from '@/components/RouteSubNav.vue'
import { EXEC_TABS } from '@/router/subnav'
import { authSessionApi, testEnvApi, settingsApi } from '@/api'
import type { AuthSession, TestEnv, TestEnvListResult, TestEnvProbe } from '@/api/types'
import { useAppStore } from '@/stores/app'

const router = useRouter()

const envs = ref<TestEnv[]>([])
const loading = ref(false)
const loadError = ref('')
const dbTypes = ref<string[]>([])
const dbTypeLabels = ref<Record<string, string>>({})
const dbDefaultPorts = ref<Record<string, number>>({})
const dialogVisible = ref(false)
const saving = ref(false)
const probingDraft = ref(false)
const probeResult = ref<TestEnvProbe | null>(null)
const probeTargetName = ref('')

function dbTypeLabel(type: string): string {
  return dbTypeLabels.value[type] ?? type
}

const envKinds = [
  { value: 'dev', label: '开发' },
  { value: 'test', label: '测试' },
  { value: 'staging', label: '预发' },
  { value: 'prod', label: '生产' },
]

function kindTagType(kind: string): 'success' | 'warning' | 'danger' | 'info' {
  if (kind === 'prod') return 'danger'
  if (kind === 'staging') return 'warning'
  if (kind === 'dev') return 'info'
  return 'success'
}

function emptyAppServer() {
  return { baseUrl: '', healthPath: '', metricsUrl: '' }
}

const emptyForm = () => ({
  id: null as number | null,
  name: '',
  description: '',
  variablesText: '',
  kind: 'test',
  isDefault: false,
  app: { servers: [emptyAppServer()] },
  db: { type: 'mysql', host: '', port: null as number | null, name: '', username: '', password: '', hasPassword: false, passwordMasked: '', metricsUrl: '' },
})

const form = reactive(emptyForm())
const appStore = useAppStore()
const globalVarsText = ref('')

function globalVarsKey(): string {
  return `api.global_vars.${appStore.currentProjectId ?? 0}`
}

async function loadGlobalVars(): Promise<void> {
  try {
    const configs = await settingsApi.config()
    globalVarsText.value = configs.find((c) => c.key === globalVarsKey())?.value || ''
  } catch {
    globalVarsText.value = ''
  }
}

function parseVars(text: string): Record<string, string> {
  if (!text.trim()) return {}
  try {
    const obj = JSON.parse(text)
    return typeof obj === 'object' && obj !== null ? obj as Record<string, string> : {}
  } catch {
    return {}
  }
}

async function load(): Promise<void> {
  loading.value = true
  loadError.value = ''
  try {
    const result: TestEnvListResult = await testEnvApi.list()
    envs.value = result.list
    dbTypes.value = result.dbTypes
    dbTypeLabels.value = result.dbTypeLabels ?? {}
    dbDefaultPorts.value = result.dbDefaultPorts
    await loadAuthSessions()
  } catch (err) {
    // 失败不能落成「还没有环境」，否则会诱导用户重复新建
    loadError.value = err instanceof Error ? err.message : '加载环境配置失败'
    ElMessage.error(loadError.value)
  } finally {
    loading.value = false
  }
}

// ---- 四期专项 F：登录态档案 ----
const authSessions = ref<AuthSession[]>([])
const authSaving = ref(false)
const authForm = reactive({ envId: null as number | null, role: 'admin', text: '' })

async function loadAuthSessions(): Promise<void> {
  if (!appStore.currentProjectId) {
    authSessions.value = []
    return
  }
  const payload = await authSessionApi.list()
  authSessions.value = payload.list
}

function envName(envId: number | null): string {
  if (!envId) return '全部环境'
  return envs.value.find((item) => item.id === envId)?.name ?? String(envId)
}

async function saveAuthSession(): Promise<void> {
  if (!authForm.text.trim()) {
    ElMessage.warning('请先粘贴 storageState JSON')
    return
  }
  let parsed: unknown
  try {
    parsed = JSON.parse(authForm.text)
  } catch {
    ElMessage.error('不是合法 JSON，请检查格式')
    return
  }
  authSaving.value = true
  try {
    await authSessionApi.save({
      envId: authForm.envId ?? null,
      role: authForm.role.trim() || 'default',
      storageState: parsed,
    })
    ElMessage.success('登录态已保存到本机')
    authForm.text = ''
    await loadAuthSessions()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '保存登录态失败')
  } finally {
    authSaving.value = false
  }
}

async function precheckAuth(row: AuthSession): Promise<void> {
  try {
    const result = await authSessionApi.precheck(row.id)
    ElMessage.success(
      `登录态可用：${result.precheck.cookieCount} 个 cookie / ${result.precheck.originCount} 个 origin`,
    )
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '登录态已过期，请重新保存')
  }
}

async function removeAuth(row: AuthSession): Promise<void> {
  try {
    await ElMessageBox.confirm(`确认清除角色「${row.role}」的登录态？`, '清除登录态', { type: 'warning' })
  } catch {
    return
  }
  await authSessionApi.remove(row.id)
  ElMessage.success('已清除')
  await loadAuthSessions()
}

function resetForm(): void {
  Object.assign(form, emptyForm())
}

function openCreate(): void {
  resetForm()
  probeResult.value = null
  void loadGlobalVars()
  dialogVisible.value = true
}

function openEdit(row: TestEnv): void {
  resetForm()
  form.id = row.id
  form.name = row.name
  form.description = row.description
  form.variablesText = JSON.stringify((row as TestEnv & { variables?: Record<string, string> }).variables ?? {}, null, 2)
  void loadGlobalVars()
  form.kind = row.kind || 'test'
  form.isDefault = row.isDefault
  form.app.servers = (row.app.servers?.length ? row.app.servers : [row.app]).map((server) => ({
    baseUrl: server.baseUrl ?? '',
    healthPath: server.healthPath ?? '',
    metricsUrl: server.metricsUrl ?? '',
  }))
  form.db.type = row.db.type
  form.db.host = row.db.host
  form.db.port = row.db.port
  form.db.name = row.db.name
  form.db.username = row.db.username
  form.db.hasPassword = row.db.hasPassword
  form.db.passwordMasked = row.db.passwordMasked
  form.db.metricsUrl = row.db.metricsUrl ?? ''
  probeResult.value = null
  dialogVisible.value = true
}

function onDbTypeChange(): void {
  // 切类型时自动带出该库默认端口，用户仍可手改
  const preset = dbDefaultPorts.value[form.db.type]
  if (preset) form.db.port = preset
}

function addAppServer(): void {
  form.app.servers.push(emptyAppServer())
}

function removeAppServer(index: number): void {
  if (form.app.servers.length > 1) form.app.servers.splice(index, 1)
}

function payload(): Record<string, unknown> {
  return {
    name: form.name,
    description: form.description,
    variables: parseVars(form.variablesText),
    kind: form.kind,
    isDefault: form.isDefault,
    app: {
      servers: form.app.servers.map((server) => ({
        baseUrl: server.baseUrl,
        healthPath: server.healthPath,
        metricsUrl: server.metricsUrl,
      })),
    },
    db: {
      type: form.db.type,
      host: form.db.host,
      port: form.db.port,
      name: form.db.name,
      username: form.db.username,
      password: form.db.password,
      metricsUrl: form.db.metricsUrl,
    },
  }
}

async function save(): Promise<void> {
  if (!form.name.trim()) {
    ElMessage.warning('请填写环境名称')
    return
  }
  saving.value = true
  try {
    if (form.id) {
      await testEnvApi.update(form.id, payload())
      await settingsApi.updateConfig([
        { key: globalVarsKey(), value: globalVarsText.value || '{}', valueType: 'json' },
      ])
      ElMessage.success('环境已更新')
    } else {
      await testEnvApi.create(payload())
      await settingsApi.updateConfig([
        { key: globalVarsKey(), value: globalVarsText.value || '{}', valueType: 'json' },
      ])
      ElMessage.success('环境已创建')
    }
    dialogVisible.value = false
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '保存失败')
  } finally {
    saving.value = false
  }
}

async function probeDraft(): Promise<void> {
  probingDraft.value = true
  try {
    const result = await testEnvApi.probeDraft(payload())
    probeResult.value = result
    probeTargetName.value = form.name || '未命名环境'
    dialogVisible.value = false
    ElMessage({
      type: result.overall === 'healthy' ? 'success' : 'warning',
      message: result.overall === 'healthy' ? '试连通过' : '试连发现异常，详见下方结果',
    })
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '试连失败')
  } finally {
    probingDraft.value = false
  }
}

async function probe(row: TestEnv): Promise<void> {
  try {
    const result = await testEnvApi.probe(row.id)
    probeResult.value = result
    probeTargetName.value = row.name
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '探测失败')
  }
}

async function setDefault(row: TestEnv): Promise<void> {
  try {
    await testEnvApi.update(row.id, { isDefault: true })
    ElMessage.success(`已将「${row.name}」设为默认监测环境`)
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '设置默认失败')
  }
}

async function remove(row: TestEnv): Promise<void> {
  try {
    await ElMessageBox.confirm(`确定删除环境「${row.name}」吗？其加密口令会一并清除。`, '删除确认', {
      type: 'warning',
      confirmButtonText: '删除',
      cancelButtonText: '取消',
    })
  } catch {
    return
  }
  try {
    await testEnvApi.remove(row.id)
    ElMessage.success('已删除')
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '删除失败')
  }
}

let activatedOnce = false
onMounted(() => {
  void load()
})
onActivated(() => {
  // keep-alive 首次挂载时 onActivated 也会触发，跳过以免重复请求
  if (activatedOnce) {
    void load()
  }
  activatedOnce = true
})
</script>

<style scoped>
.page-header__actions {
  display: flex;
  gap: 8px;
}

.settings-block {
  margin-bottom: 16px;
}

.settings-block__head {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 12px;
}

.settings-block__head h3 {
  margin: 0;
  font-size: 15px;
}

.settings-block__hint {
  margin: 0 0 12px;
  font-size: 12px;
  line-height: 1.7;
}

.auth-form {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 8px;
}

.auth-json {
  margin-bottom: 12px;
}

.auth-table {
  margin-top: 4px;
}

.env-name {
  display: flex;
  align-items: center;
  gap: 6px;
  font-weight: 600;
}

.env-desc {
  font-size: 12px;
  margin-top: 2px;
}

.env-lock {
  vertical-align: -2px;
  color: var(--el-color-success);
  margin-left: 4px;
}

.settings-desc {
  margin-top: 4px;
}

.form-hint {
  margin-left: 10px;
  font-size: 12px;
}

/* 多台应用服务器：每台一块，边界清楚但不抢表单主线 */
.app-server {
  width: 100%;
  margin-bottom: 10px;
  padding: 10px 12px 0;
  border: 1px solid var(--aitp-border);
  border-radius: 10px;
  background: var(--aitp-subtle);
}

.app-server__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
  font-size: 12px;
  color: var(--aitp-text-weak);
}

.app-targets {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.probe-servers {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin-top: 6px;
}

.probe-server {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  font-size: 12px;
}
</style>
