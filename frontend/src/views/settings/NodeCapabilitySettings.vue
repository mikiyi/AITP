<template>
  <div class="node-cap-settings">
    <div class="toolbar node-cap-toolbar">
      <el-button @click="goTree">前往测试节点层级</el-button>
      <el-button :icon="Refresh" :loading="loading" @click="load">刷新角色</el-button>
      <el-button :loading="restoring" :disabled="loading" @click="restore">恢复默认</el-button>
      <el-button type="primary" :loading="saving" @click="save">保存全局能力</el-button>
    </div>

    <el-alert
      type="info"
      show-icon
      :closable="false"
      title="按层级角色配置全局 AI 能力：节点没有单独配置时按角色配置生效，节点单独配置优先。"
    />
    <p class="muted node-cap-hint">
      角色名来自「测试节点层级」的层级角色名配置；改名称或增减层级后，点「刷新角色」同步。
    </p>

    <el-collapse v-model="expanded" class="node-cap-list" v-loading="loading">
      <el-collapse-item v-for="role in roles" :key="role.role" :name="role.role">
        <template #title>
          <span class="node-cap-title">{{ role.label }}</span>
        </template>
        <div class="node-cap-grid">
          <div v-for="capability in capabilities" :key="capability.code" class="node-cap-row">
            <el-switch v-model="state[role.role][capability.code]" />
            <span>{{ capability.label }}</span>
          </div>
        </div>
      </el-collapse-item>
    </el-collapse>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Refresh } from '@element-plus/icons-vue'
import { labApi, moduleApi } from '@/api'
import type { CapabilitySpec } from '@/api/types'
import { useRestoreDefaults } from '@/composables/useRestoreDefaults'

interface RoleRow {
  role: string
  label: string
}

const router = useRouter()
const roles = ref<RoleRow[]>([])
const capabilities = ref<CapabilitySpec[]>([])
const state = ref<Record<string, Record<string, boolean>>>({})
const expanded = ref<string[]>([])
const loading = ref(false)
const saving = ref(false)

function goTree(): void {
  void router.push('/assets/nodes')
}

async function load(): Promise<void> {
  loading.value = true
  try {
    const [payload, specs] = await Promise.all([moduleApi.roleCapabilities(), labApi.capabilities()])
    roles.value = payload.roles ?? []
    capabilities.value = (specs as CapabilitySpec[]).filter((item) => item.bindable !== false)
    const next: Record<string, Record<string, boolean>> = {}
    roles.value.forEach((role) => {
      const enabled = new Set(payload.bindings?.[role.role] ?? [])
      next[role.role] = {}
      capabilities.value.forEach((capability) => {
        next[role.role][capability.code] = enabled.has(capability.code)
      })
    })
    state.value = next
    if (roles.value.length && !expanded.value.length) {
      expanded.value = [roles.value[0].role]
    }
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '加载角色能力失败')
  } finally {
    loading.value = false
  }
}

/** 角色×能力矩阵整页恢复默认：删掉全局配置键，读取时回落「全部可绑定能力开启」。 */
const { restoring, restore } = useRestoreDefaults(
  'node-capability',
  load,
  '层级角色全局能力（恢复后每个角色都开启全部可绑定能力）',
)

async function save(): Promise<void> {
  saving.value = true
  try {
    const bindings: Record<string, string[]> = {}
    roles.value.forEach((role) => {
      bindings[role.role] = capabilities.value
        .filter((capability) => state.value[role.role]?.[capability.code])
        .map((capability) => capability.code)
    })
    await moduleApi.setRoleCapabilities(bindings)
    ElMessage.success('层级角色全局能力已保存')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '保存失败')
  } finally {
    saving.value = false
  }
}

onMounted(() => {
  void load()
})
</script>

<style scoped>
.node-cap-toolbar {
  margin-bottom: 10px;
}

.node-cap-hint {
  margin: 6px 0 12px;
  font-size: 12px;
}

.node-cap-list {
  border-top: none;
}

.node-cap-title {
  font-weight: 600;
}

.node-cap-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  gap: 8px 16px;
}

.node-cap-row {
  display: flex;
  align-items: center;
  gap: 8px;
}
</style>
