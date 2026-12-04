import { computed, onActivated, ref } from 'vue'
import { moduleApi, projectVersionApi } from '@/api'
import type { ModuleOption } from '@/api/types'
import { useAppStore } from '@/stores/app'

export interface OptionItem {
  label: string
  value: number
}

/** keep-alive 页面首次激活与挂载同时触发，用它跳过一次重复请求。 */
function useActivateOnce(run: () => void): void {
  let activated = false
  onActivated(() => {
    // 页面被按路径缓存，切走再回来不会重新挂载；不重拉就看不到其他页新增的版本/功能点
    if (activated) {
      run()
      return
    }
    activated = true
  })
}

/** 资产列表页统一的项目过滤条件。 */
export function useProjectExtraQuery() {
  const appStore = useAppStore()
  return computed(() => ({
    projectId: appStore.currentProjectId ?? undefined,
  }))
}

/** 当前项目的版本清单，供版本下拉筛选；换项目时由调用方的 useProjectScope 触发重拉。 */
export function useProjectVersionOptions() {
  const appStore = useAppStore()
  const versionOptions = ref<OptionItem[]>([])
  let inflight: Promise<void> | null = null

  async function fetchVersionOptions(): Promise<void> {
    const pid = appStore.currentProjectId
    if (!pid) {
      versionOptions.value = []
      return
    }
    try {
      const result = await projectVersionApi.list(pid)
      versionOptions.value = result.list.map((v) => ({
        label: v.versionCode,
        value: v.id as number,
      }))
    } catch {
      versionOptions.value = []
    }
  }

  // 切项目、返回页面、下拉里的刷新按钮会在同一轮里各打一枪，合并成一次请求
  function loadVersionOptions(): Promise<void> {
    inflight ??= fetchVersionOptions().finally(() => {
      inflight = null
    })
    return inflight
  }

  useActivateOnce(() => void loadVersionOptions())

  return { versionOptions, loadVersionOptions }
}

/** 当前项目的功能点选项，供列表列渲染与筛选。 */
export function useProjectModuleOptions() {
  const appStore = useAppStore()
  const moduleOptions = ref<ModuleOption[]>([])
  let inflight: Promise<void> | null = null

  async function fetchModuleOptions(): Promise<void> {
    const pid = appStore.currentProjectId
    if (!pid) {
      moduleOptions.value = []
      return
    }
    try {
      moduleOptions.value = await moduleApi.options(pid, true)
    } catch {
      moduleOptions.value = []
    }
  }

  function loadModuleOptions(): Promise<void> {
    inflight ??= fetchModuleOptions().finally(() => {
      inflight = null
    })
    return inflight
  }

  useActivateOnce(() => void loadModuleOptions())

  return { moduleOptions, loadModuleOptions }
}
