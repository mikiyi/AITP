<template>
  <div v-if="suiteId" class="panel panel-pad eval-context">
    <span class="muted">当前评测集</span>
    <el-select
      :model-value="suiteId ?? undefined"
      filterable
      style="width: 260px"
      @update:model-value="onPick"
    >
      <el-option v-for="item in suites" :key="item.id" :label="item.name" :value="item.id" />
    </el-select>
    <el-tag v-if="suite" size="small" effect="plain">
      {{ targetLabel }} · v{{ suite.version }} · {{ suite.caseCount }} 条
    </el-tag>
    <el-tag v-if="suite" size="small" :type="suite.visibility === 'holdout' ? 'warning' : 'info'" effect="plain">
      {{ visibilityLabel }}
    </el-tag>
    <div class="eval-context-actions">
      <el-button type="primary" plain @click="emit('back')">返回评测集列表</el-button>
      <slot name="actions" />
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { EVAL_TARGET_TYPE_LABELS, EVAL_VISIBILITY_LABELS } from '@/constants/eval'

interface SuiteOption {
  id: number
  name: string
}

interface SuiteInfo {
  targetType: string
  version: number
  caseCount: number
  visibility: string
}

const props = defineProps<{
  suiteId: number | null
  suites: SuiteOption[]
  suite: SuiteInfo | null
}>()

const emit = defineEmits<{
  (e: 'update:suiteId', value: number): void
  (e: 'change', value: number): void
  (e: 'back'): void
}>()

const targetLabel = computed(() => EVAL_TARGET_TYPE_LABELS[props.suite?.targetType ?? ''] ?? props.suite?.targetType ?? '-')
const visibilityLabel = computed(
  () => EVAL_VISIBILITY_LABELS[props.suite?.visibility ?? ''] ?? props.suite?.visibility ?? '-',
)

function onPick(value: number): void {
  emit('update:suiteId', value)
  emit('change', value)
}
</script>

<style scoped>
.eval-context {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 12px;
}

.eval-context-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-left: auto;
  flex-shrink: 0;
}

.eval-context-actions :deep(.el-button) {
  height: 32px;
}
</style>
