<template>
  <div>
    <!-- 未闭合代码块会让后续全文塌进一个 pre：渲染前自动补全并给提示 -->
    <div v-if="fenceAutoClosed" class="markdown-note">检测到代码块未闭合，已自动补全</div>
    <!-- markdown-it 渲染 + DOMPurify 消毒：报告里的 <script> 必须被转义且不执行 -->
    <div class="markdown-body" v-html="rendered" @click="onBodyClick" />
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import MarkdownIt from 'markdown-it'
import DOMPurify from 'dompurify'

const props = withDefaults(
  defineProps<{
    source: string
    breaks?: boolean
    linkify?: boolean
  }>(),
  { breaks: true, linkify: true },
)

const md = new MarkdownIt({
  html: false,
  breaks: props.breaks,
  linkify: props.linkify,
  typographer: false,
})

//: 外链图片占位：不主动向第三方发请求，点击后才用真实地址加载（数据主权口径）
const IMG_PLACEHOLDER =
  'data:image/svg+xml,' +
  encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="90">' +
      '<rect width="100%" height="100%" fill="#f5f7fa"/>' +
      '<text x="50%" y="50%" font-size="13" fill="#909399" text-anchor="middle" dominant-baseline="middle">外链图片 · 点击加载</text>' +
      '</svg>',
  )

DOMPurify.addHook('afterSanitizeAttributes', (node) => {
  // 链接统一 noopener noreferrer，避免打开新页时反向拿到本页句柄
  if (node.tagName === 'A') {
    node.setAttribute('rel', 'noopener noreferrer')
    node.setAttribute('target', '_blank')
  }
  if (node.tagName === 'IMG') {
    const src = node.getAttribute('src') || ''
    if (/^https?:\/\//i.test(src)) {
      node.setAttribute('data-external-src', src)
      node.setAttribute('src', IMG_PLACEHOLDER)
      const cls = node.getAttribute('class')
      node.setAttribute('class', [cls, 'md-img-external'].filter(Boolean).join(' '))
    }
  }
})

/** 奇数个 ```/~~~ 围栏时补一个闭合围栏，避免全文塌进一个 pre。 */
function closeOpenFences(source: string): { text: string; closed: boolean } {
  let open = ''
  for (const line of source.split('\n')) {
    const match = line.match(/^\s{0,3}(```+|~~~+)/)
    if (!match) {
      continue
    }
    const marker = match[1]
    if (!open) {
      open = marker
    } else if (marker[0] === open[0] && marker.length >= open.length) {
      open = ''
    }
  }
  if (!open) {
    return { text: source, closed: false }
  }
  return { text: `${source}\n${open}`, closed: true }
}

const fixed = computed(() => closeOpenFences(props.source || ''))
const fenceAutoClosed = computed(() => fixed.value.closed)

const rendered = computed(() =>
  DOMPurify.sanitize(md.render(fixed.value.text), {
    ADD_ATTR: ['target', 'rel', 'data-external-src'],
  }),
)

/** 点击外链图片占位时，用真实地址重新加载一次。 */
function onBodyClick(event: MouseEvent): void {
  const target = event.target as HTMLElement
  if (target.tagName !== 'IMG' || !target.getAttribute('data-external-src')) {
    return
  }
  target.setAttribute('src', target.getAttribute('data-external-src') || '')
  target.removeAttribute('data-external-src')
  target.classList.remove('md-img-external')
}
</script>

<style scoped>
.markdown-note {
  font-size: 12px;
  color: #e6a23c;
  padding: 4px 10px;
  margin-bottom: 8px;
  background: #fdf6ec;
  border-radius: 4px;
  border-left: 3px solid #e6a23c;
}

.markdown-body :deep(img.md-img-external) {
  min-width: 160px;
  min-height: 48px;
  cursor: pointer;
  background: #f5f7fa;
  border-radius: 4px;
}
</style>
