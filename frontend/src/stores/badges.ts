import { defineStore } from 'pinia'
import { ref } from 'vue'
import { badgeApi } from '@/api'

/** 导航路径 → 角标分区；详情页按前缀命中同一分区。 */
export const SECTION_BY_PATH: Record<string, string> = {
  '/requirements': 'requirements',
  '/test-cases': 'cases',
  '/bugs': 'bugs',
  '/sql-analyses': 'sql_analyses',
  '/regressions': 'regressions',
  '/reports': 'reports',
  '/automation/web': 'automation_web',
  '/automation/app': 'automation_app',
  '/automation/api': 'automation_api',
  '/automation/performance': 'automation_performance',
  '/sql-scripts': 'sql_scripts',
  '/knowledge': 'knowledge',
  '/lab/records': 'review',
  '/todos': 'todos',
  '/ui-heal': 'ui_heal',
}

/**
 * 不随「进入页面」清零的分区：它们的数字是实时状态而非未读累加。
 * knowledge = 待审池真实条数，review = 待复核 AI 产出条数，
 * todos = 全部未完成任务数，ui_heal = 待确认自愈事件，点进页面都不归零。
 */
const PERSISTENT_SECTIONS = new Set(['knowledge', 'review', 'todos', 'ui_heal'])

export function sectionOfPath(path: string): string {
  for (const [prefix, section] of Object.entries(SECTION_BY_PATH)) {
    if (path === prefix || path.startsWith(`${prefix}/`)) {
      return section
    }
  }
  return ''
}

/**
 * 导航未读角标：AI 产出一键添加后 +N，进入对应列表页查看后清零。
 */
export const useBadgeStore = defineStore('badges', () => {
  const items = ref<Record<string, number>>({})
  const overdue = ref<Record<string, boolean>>({})
  let loading: Promise<void> | null = null
  let seq = 0

  const total = () => Object.values(items.value).reduce((sum, value) => sum + value, 0)

  async function load(): Promise<void> {
    if (loading) {
      return loading
    }
    const my = ++seq
    loading = badgeApi
      .list()
      .then((result) => {
        // 加载途中已清零的分区不能被旧响应重新点亮
        if (my === seq) {
          items.value = result.items
          overdue.value = result.overdue ?? {}
        }
      })
      .catch(() => {
        // 角标失败不影响主流程
      })
      .finally(() => {
        loading = null
      })
    return loading
  }

  function countOf(path: string): number {
    const section = SECTION_BY_PATH[path]
    return section ? items.value[section] ?? 0 : 0
  }

  function isOverdue(path: string): boolean {
    const section = SECTION_BY_PATH[path]
    return section ? overdue.value[section] === true : false
  }

  /** 进入某分区页面时清零；持久分区（实时状态）与无未读的跳过。 */
  async function clearForPath(path: string): Promise<void> {
    const section = sectionOfPath(path)
    if (!section || PERSISTENT_SECTIONS.has(section)) {
      return
    }
    // 首次进入时角标可能还在加载，先等它落地再判断，否则会漏清
    if (loading) {
      await loading
    }
    if (!(items.value[section] ?? 0)) {
      return
    }
    try {
      await badgeApi.clear(section)
      seq += 1
      items.value = { ...items.value, [section]: 0 }
    } catch {
      await load()
    }
  }

  /**
   * 业务动作（审核 / 采纳）改变实时分区计数后重算：持久分区不走未读累加，
   * 不能本地 +N/-N，只能重新拉一次全量；load 自带并发去重。
   */
  function invalidate(section: string): void {
    if (!section || !PERSISTENT_SECTIONS.has(section)) {
      return
    }
    void load()
  }

  return { items, total, load, countOf, isOverdue, clearForPath, invalidate }
})
