import { defineStore } from 'pinia'
import { computed, ref, watch } from 'vue'
import { projectApi } from '@/api'
import { setRequestProjectId } from '@/api/request'
import type { Project } from '@/api/types'
import {
  SIDEBAR_WIDTH_MIN,
  SIDEBAR_WIDTH_MAX,
  SIDEBAR_WIDTH_DEFAULT,
  SIDEBAR_COLLAPSED_WIDTH,
  clampSidebarWidth,
} from '@/utils/sidebar'

const PROJECT_STORAGE_KEY = 'aitp.currentProjectId'
const SIDEBAR_STORAGE_KEY = 'aitp.sidebarCollapsed'
const SIDEBAR_WIDTH_KEY = 'aitp.sidebarWidth'
const MENU_ORDER_KEY = 'aitp.menuOrder'

/**
 * 侧边栏宽度常量从 utils/sidebar.ts 统一导出，
 * 这里 re-export 保证已有 import { SIDEBAR_WIDTH_MIN } from '@/stores/app' 的调用方不受影响。
 */
export {
  SIDEBAR_WIDTH_MIN,
  SIDEBAR_WIDTH_MAX,
  SIDEBAR_WIDTH_DEFAULT,
  SIDEBAR_COLLAPSED_WIDTH,
}

function storedProjectId(): number | null {
  try {
    const raw = window.localStorage.getItem(PROJECT_STORAGE_KEY)
    const value = Number(raw)
    return Number.isInteger(value) && value > 0 ? value : null
  } catch {
    return null
  }
}

function storedSidebarCollapsed(): boolean {
  try {
    return window.localStorage.getItem(SIDEBAR_STORAGE_KEY) === '1'
  } catch {
    return false
  }
}

function storedSidebarWidth(): number {
  try {
    const raw = window.localStorage.getItem(SIDEBAR_WIDTH_KEY)
    // null = 从未存过 → 用默认值；Number(null) === 0 会被误当成合法值
    if (raw === null) return SIDEBAR_WIDTH_DEFAULT
    const value = Number(raw)
    if (Number.isInteger(value)) return clampSidebarWidth(value)
  } catch {
    // 隐私模式禁用存储
  }
  return SIDEBAR_WIDTH_DEFAULT
}

/**
 * 菜单排序持久化：
 * - 顶层用 item.path 或 group.key 做锚点
 * - 分组内子项用 child.path 做锚点
 * 只存顺序数组，不存图标/title/key 等可变元数据——升级时旧锚点失效直接退回默认序。
 */
export interface MenuOrderStore {
  /** 顶层顺序：['/', 'lab', 'task', ..., '/help'] */
  topLevel: string[]
  /** 分组内子项顺序：{ lab: ['/lab', '/lab/pipeline', ...], asset: [...] } */
  groups: Record<string, string[]>
}

function storedMenuOrder(): MenuOrderStore | null {
  try {
    const raw = window.localStorage.getItem(MENU_ORDER_KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw) as unknown
    if (
      parsed && typeof parsed === 'object' &&
      Array.isArray((parsed as MenuOrderStore).topLevel) &&
      typeof (parsed as MenuOrderStore).groups === 'object'
    ) {
      return parsed as MenuOrderStore
    }
  } catch {
    // 隐私模式禁用存储或 JSON 损坏
  }
  return null
}

/** 全局应用状态：当前项目、侧栏、后端连通性。 */
export const useAppStore = defineStore('app', () => {
  const projects = ref<Project[]>([])
  const currentProjectId = ref<number | null>(storedProjectId())
  const projectsLoaded = ref(false)
  /** 项目列表最近一次加载是否失败：页头据此提示重试，而不是误报「还没有项目」。 */
  const projectLoadFailed = ref(false)
  const sidebarCollapsed = ref(storedSidebarCollapsed())
  /** 展开态侧边栏宽度（px），折叠态固定 SIDEBAR_COLLAPSED_WIDTH。 */
  const sidebarWidth = ref<number>(storedSidebarWidth())
  /**
   * 折叠态 hover 整个侧边栏临时浮出的状态——这是**临时态**，绝不写入 localStorage。
   * 与 sidebarCollapsed（持久态）做严格互斥：hoverExpand=true 时视觉上展开，
   * 鼠标离开后立即回到 sidebarCollapsed 的状态。
   */
  const sidebarHoverExpanded = ref(false)
  /** 菜单排序持久化（用户拖拽过才会有值）；为空时用默认序。 */
  const menuOrder = ref<MenuOrderStore | null>(storedMenuOrder())
  const backendOnline = ref<boolean | null>(null)

  watch(currentProjectId, (value) => {
    setRequestProjectId(value)
    try {
      if (value) {
        window.localStorage.setItem(PROJECT_STORAGE_KEY, String(value))
      } else {
        window.localStorage.removeItem(PROJECT_STORAGE_KEY)
      }
    } catch {
      // 隐私模式禁用存储时只影响记住项目，不影响本次会话
    }
  }, { immediate: true })

  watch(sidebarCollapsed, (value) => {
    try {
      window.localStorage.setItem(SIDEBAR_STORAGE_KEY, value ? '1' : '0')
    } catch {
      // 隐私模式禁用存储时只影响记住折叠态，不影响本次会话
    }
  })

  watch(sidebarWidth, (value) => {
    try {
      const clamped = Math.min(Math.max(value, SIDEBAR_WIDTH_MIN), SIDEBAR_WIDTH_MAX)
      if (clamped !== value) {
        sidebarWidth.value = clamped
        return
      }
      window.localStorage.setItem(SIDEBAR_WIDTH_KEY, String(clamped))
    } catch {
      // 隐私模式禁用存储时只影响记住宽度，不影响本次会话
    }
  })

  watch(menuOrder, (value) => {
    try {
      if (value) {
        window.localStorage.setItem(MENU_ORDER_KEY, JSON.stringify(value))
      } else {
        window.localStorage.removeItem(MENU_ORDER_KEY)
      }
    } catch {
      // 隐私模式禁用存储
    }
  })

  const currentProject = computed(
    () => projects.value.find((item) => item.id === currentProjectId.value) ?? null,
  )

  async function loadProjects(): Promise<void> {
    try {
      const list = await projectApi.options()
      projects.value = list
      if (list.length && !list.some((item) => item.id === currentProjectId.value)) {
        currentProjectId.value = list[0].id
      }
      if (!list.length) {
        currentProjectId.value = null
      }
      projectLoadFailed.value = false
      projectsLoaded.value = true
    } catch {
      // 失败不清空已有列表、也不再自动重试，避免路由切换时请求风暴；由页头「重试」手动触发
      projectLoadFailed.value = true
      projectsLoaded.value = true
    }
  }

  async function ensureProjects(): Promise<void> {
    if (!projectsLoaded.value) {
      await loadProjects()
    }
  }

  function selectProject(id: number | null): void {
    currentProjectId.value = id
  }

  function toggleSidebar(): void {
    sidebarCollapsed.value = !sidebarCollapsed.value
    sidebarHoverExpanded.value = false
  }

  /** 当前视觉上的侧栏宽度：折叠态取固定值，展开态取用户拖拽值。 */
  const visualSidebarWidth = computed((): number => {
    if (sidebarCollapsed.value && !sidebarHoverExpanded.value) {
      return SIDEBAR_COLLAPSED_WIDTH
    }
    return sidebarWidth.value
  })

  /** 当前视觉上是否「展开」——hover 临时浮出也算。 */
  const isSidebarExpanded = computed((): boolean => {
    return !sidebarCollapsed.value || sidebarHoverExpanded.value
  })

  function setSidebarWidth(value: number): void {
    sidebarWidth.value = Math.min(Math.max(value, SIDEBAR_WIDTH_MIN), SIDEBAR_WIDTH_MAX)
  }

  function setSidebarHoverExpanded(value: boolean): void {
    sidebarHoverExpanded.value = value
  }

  function setMenuOrder(value: MenuOrderStore | null): void {
    menuOrder.value = value
  }

  return {
    projects,
    currentProjectId,
    projectsLoaded,
    projectLoadFailed,
    currentProject,
    sidebarCollapsed,
    sidebarWidth,
    sidebarHoverExpanded,
    visualSidebarWidth,
    isSidebarExpanded,
    menuOrder,
    backendOnline,
    loadProjects,
    ensureProjects,
    selectProject,
    toggleSidebar,
    setSidebarWidth,
    setSidebarHoverExpanded,
    setMenuOrder,
  }
})
