import { defineStore } from 'pinia'
import { computed, ref, watch } from 'vue'
import { projectApi } from '@/api'
import { setRequestProjectId } from '@/api/request'
import type { Project } from '@/api/types'

const PROJECT_STORAGE_KEY = 'aitp.currentProjectId'
const SIDEBAR_STORAGE_KEY = 'aitp.sidebarCollapsed'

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

/** 全局应用状态：当前项目、侧栏、后端连通性。 */
export const useAppStore = defineStore('app', () => {
  const projects = ref<Project[]>([])
  const currentProjectId = ref<number | null>(storedProjectId())
  const projectsLoaded = ref(false)
  /** 项目列表最近一次加载是否失败：页头据此提示重试，而不是误报「还没有项目」。 */
  const projectLoadFailed = ref(false)
  const sidebarCollapsed = ref(storedSidebarCollapsed())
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
  }

  return {
    projects,
    currentProjectId,
    projectsLoaded,
    projectLoadFailed,
    currentProject,
    sidebarCollapsed,
    backendOnline,
    loadProjects,
    ensureProjects,
    selectProject,
    toggleSidebar,
  }
})
