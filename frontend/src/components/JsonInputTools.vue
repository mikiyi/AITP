<template>
  <div class="json-tools">
    <el-button size="small" :disabled="disabled || !parsed.ok" @click="format">
      格式化 JSON
    </el-button>
    <el-tag
      v-if="showStatus && !parsed.empty"
      size="small"
      effect="plain"
      :type="parsed.ok ? 'success' : 'danger'"
    >
      {{ parsed.ok ? 'JSON 合法' : 'JSON 非法' }}
    </el-tag>
    <span v-if="showStatus && !parsed.empty && !parsed.ok" class="json-tools__error">
      {{ parsed.error }}
    </span>
  </div>
</template>

<script setup lang="ts">
/** JSON 输入框辅助控件：内容合法时才能点「格式化」，并与输入实时联动。 */
import { computed } from 'vue'
import { parseJson, prettyJson } from '@/utils/json'

const props = withDefaults(
  defineProps<{
    /** 与输入框双向绑定的文本 */
    modelValue: string
    /** 是否展示合法/非法状态标签与错误提示 */
    showStatus?: boolean
    /** 外部禁用 */
    disabled?: boolean
  }>(),
  { showStatus: true, disabled: false },
)

const emit = defineEmits<{ (e: 'update:modelValue', value: string): void }>()

const parsed = computed(() => parseJson(props.modelValue))

function format(): void {
  if (!parsed.value.ok) return
  const result = prettyJson(props.modelValue)
  if (result.ok && result.text !== undefined) {
    emit('update:modelValue', result.text)
  }
}
</script>

<style scoped>
.json-tools {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-top: 6px;
}

.json-tools__error {
  color: var(--el-color-danger);
  font-size: 12px;
  line-height: 1.4;
}
</style>
