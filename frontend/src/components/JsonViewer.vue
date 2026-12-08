<template>
  <div class="json-viewer">
    <div class="json-viewer__bar">
      <span class="json-viewer__title">{{ title }}</span>
      <span class="json-viewer__actions">
        <el-button link size="small" @click="expandAll">全部展开</el-button>
        <el-button link size="small" @click="collapseAll">全部折叠</el-button>
        <el-button link size="small" @click="copy">复制</el-button>
      </span>
    </div>
    <div v-if="parsed.error" class="json-viewer__fallback">
      <div class="json-viewer__note">内容不是合法 JSON，按原文展示</div>
      <pre class="json-viewer__raw">{{ rawText }}</pre>
    </div>
    <div v-else class="json-viewer__body">
      <div v-for="(line, idx) in lines" :key="idx" class="json-line">
        <span class="json-line__no">{{ idx + 1 }}</span>
        <span class="json-line__content" :style="{ paddingLeft: `${line.depth * 14}px` }">
          <span v-if="line.toggle" class="json-toggle" @click="toggle(line.path)">
            {{ line.collapsed ? '▸' : '▾' }}
          </span>
          <span v-if="line.keyLabel !== null" class="json-key">"{{ line.keyLabel }}"</span>
          <span v-if="line.keyLabel !== null" class="json-punc">: </span>
          <template v-if="line.type === 'open'">
            <span class="json-punc">{{ line.bracket }}</span>
            <template v-if="line.collapsed">
              <span class="json-punc">…</span>
              <span class="json-punc">{{ line.closeBracket }}</span>
              <span class="json-punc">{{ line.comma }}</span>
              <span class="json-meta">{{ line.count }} 项</span>
            </template>
          </template>
          <template v-else-if="line.type === 'close'">
            <span class="json-punc">{{ line.bracket }}</span>
            <span class="json-punc">{{ line.comma }}</span>
          </template>
          <template v-else>
            <span :class="line.valueClass">{{ line.valueText }}</span>
            <span class="json-punc">{{ line.comma }}</span>
          </template>
        </span>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
/** 只读 JSON 查看器：语法高亮 + 行号 + 折叠/展开 + 复制，无需触发条件直接渲染。 */
import { computed, ref, watch } from 'vue'
import { parseJson } from '@/utils/json'

interface JsonLine {
  depth: number
  keyLabel: string | null
  type: 'open' | 'close' | 'primitive'
  bracket?: string
  closeBracket?: string
  comma: string
  toggle: boolean
  collapsed: boolean
  path: string
  count?: number
  valueText?: string
  valueClass?: string
}

const props = withDefaults(
  defineProps<{
    /** JSON 值或 JSON 文本 */
    value: unknown
    /** 标题 */
    title?: string
  }>(),
  { title: 'JSON' },
)

const collapsed = ref<Set<string>>(new Set())

/** 统一成 { value, error, raw }：字符串按 JSON 解析，对象直接用。 */
const parsed = computed<{ value?: unknown; error: string; raw: string }>(() => {
  if (typeof props.value === 'string') {
    const result = parseJson(props.value)
    if (result.ok) return { value: result.value, error: '', raw: '' }
    return { value: undefined, error: result.error || '不是合法的 JSON', raw: props.value }
  }
  return { value: props.value, error: '', raw: '' }
})

const rawText = computed(() => {
  if (typeof props.value === 'string') return props.value
  try {
    return JSON.stringify(props.value, null, 2)
  } catch {
    return String(props.value)
  }
})

function isContainer(value: unknown): boolean {
  return typeof value === 'object' && value !== null
}

function entriesOf(value: unknown): Array<[string, unknown]> {
  if (Array.isArray(value)) return value.map((item, index) => [String(index), item])
  return Object.entries(value as Record<string, unknown>)
}

function renderPrimitive(value: unknown): { text: string; cls: string } {
  if (value === null) return { text: 'null', cls: 'json-null' }
  if (typeof value === 'string') return { text: JSON.stringify(value), cls: 'json-string' }
  if (typeof value === 'number') return { text: String(value), cls: 'json-number' }
  if (typeof value === 'boolean') return { text: String(value), cls: 'json-boolean' }
  return { text: JSON.stringify(value) ?? String(value), cls: 'json-punc' }
}

function walk(
  value: unknown,
  keyLabel: string | null,
  depth: number,
  path: string,
  isLast: boolean,
  collapsedSet: Set<string>,
  lines: JsonLine[],
): void {
  const comma = isLast ? '' : ','
  if (isContainer(value)) {
    const isArray = Array.isArray(value)
    const entries = entriesOf(value)
    if (!entries.length) {
      lines.push({
        depth, keyLabel, type: 'primitive', comma, toggle: false, collapsed: false, path,
        valueText: isArray ? '[]' : '{}', valueClass: 'json-punc',
      })
      return
    }
    const isCollapsed = collapsedSet.has(path)
    lines.push({
      depth, keyLabel, type: 'open', bracket: isArray ? '[' : '{',
      closeBracket: isArray ? ']' : '}', comma: isCollapsed ? comma : '',
      toggle: true, collapsed: isCollapsed, path, count: entries.length,
    })
    if (!isCollapsed) {
      entries.forEach(([key, child], index) => {
        walk(child, isArray ? null : key, depth + 1, `${path}/${key}`,
          index === entries.length - 1, collapsedSet, lines)
      })
      lines.push({
        depth, keyLabel: null, type: 'close', bracket: isArray ? ']' : '}',
        comma, toggle: false, collapsed: false, path,
      })
    }
    return
  }
  const rendered = renderPrimitive(value)
  lines.push({
    depth, keyLabel, type: 'primitive', comma, toggle: false, collapsed: false, path,
    valueText: rendered.text, valueClass: rendered.cls,
  })
}

const lines = computed<JsonLine[]>(() => {
  if (parsed.value.error) return []
  const result: JsonLine[] = []
  walk(parsed.value.value, null, 0, '$', true, collapsed.value, result)
  return result
})

function toggle(path: string): void {
  const next = new Set(collapsed.value)
  if (next.has(path)) next.delete(path)
  else next.add(path)
  collapsed.value = next
}

function expandAll(): void {
  collapsed.value = new Set()
}

function collectPaths(value: unknown, path: string, out: string[]): void {
  if (!isContainer(value)) return
  const entries = entriesOf(value)
  if (!entries.length) return
  out.push(path)
  entries.forEach(([key, child]) => collectPaths(child, `${path}/${key}`, out))
}

function collapseAll(): void {
  const paths: string[] = []
  collectPaths(parsed.value.value, '$', paths)
  collapsed.value = new Set(paths)
}

async function copy(): Promise<void> {
  try {
    await navigator.clipboard.writeText(rawText.value)
  } catch {
    /* 剪贴板不可用时静默 */
  }
}

watch(
  () => props.value,
  () => {
    collapsed.value = new Set()
  },
)
</script>

<style scoped>
.json-viewer {
  border: 1px solid var(--el-border-color);
  border-radius: 6px;
  overflow: hidden;
  background: var(--el-fill-color-blank);
}

.json-viewer__bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 4px 10px;
  background: var(--el-fill-color-light);
  border-bottom: 1px solid var(--el-border-color-lighter);
}

.json-viewer__title {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.json-viewer__actions {
  display: flex;
  gap: 4px;
}

.json-viewer__body {
  max-height: 420px;
  overflow: auto;
  padding: 6px 0;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  line-height: 1.6;
}

.json-viewer__fallback {
  padding: 10px;
}

.json-viewer__note {
  color: var(--el-text-color-secondary);
  font-size: 12px;
  margin-bottom: 4px;
}

.json-viewer__raw {
  margin: 6px 0 0;
  color: var(--el-text-color-regular);
  white-space: pre-wrap;
  word-break: break-all;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}

.json-line {
  display: flex;
  align-items: flex-start;
}

.json-line__no {
  flex: 0 0 44px;
  text-align: right;
  padding-right: 10px;
  color: var(--el-text-color-placeholder);
  user-select: none;
}

.json-line__content {
  flex: 1;
  white-space: pre-wrap;
  word-break: break-word;
}

.json-toggle {
  display: inline-block;
  width: 14px;
  cursor: pointer;
  color: var(--el-color-primary);
  user-select: none;
}

.json-key {
  color: #0550ae;
}

.json-string {
  color: #0a7d33;
}

.json-number {
  color: #b35c00;
}

.json-boolean {
  color: #8250df;
}

.json-null {
  color: #9a6700;
}

.json-punc {
  color: var(--el-text-color-secondary);
}

.json-meta {
  margin-left: 8px;
  color: var(--el-text-color-placeholder);
  font-size: 11px;
}
</style>
