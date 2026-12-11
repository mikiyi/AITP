<template>
  <el-radio-group
    :model-value="decision"
    size="small"
    :disabled="disabled"
    @update:model-value="onChange"
  >
    <el-radio-button v-for="opt in options" :key="opt.value" :value="opt.value">
      {{ opt.label }}
    </el-radio-button>
  </el-radio-group>
</template>

<script setup lang="ts">
/**
 * 条目级判定条：认可 / 有异议 / 豁免。
 *
 * 从流水线审阅工作台的逐条判定抽出来，能力卡采纳弹窗复用同一套判定语义，
 * 避免两处各写一份 radio 导致口径漂移。选项可配：流水线用三态，能力卡用两态。
 */
import type { PropType } from 'vue'

export interface ReviewBarOption {
  value: string
  label: string
}

const props = defineProps({
  /** 当前判定值。 */
  decision: { type: String, default: 'ok' },
  /** 是否只读（非可编辑状态禁用）。 */
  disabled: { type: Boolean, default: false },
  /** 可选判定项，默认三态。 */
  options: {
    type: Array as PropType<ReviewBarOption[]>,
    default: () => [
      { value: 'ok', label: '认可' },
      { value: 'disputed', label: '有异议' },
      { value: 'waived', label: '豁免' },
    ],
  },
})

const emit = defineEmits<{ (e: 'update:decision', value: string): void }>()

function onChange(value: string | number | boolean | undefined): void {
  emit('update:decision', String(value ?? props.decision))
}
</script>
