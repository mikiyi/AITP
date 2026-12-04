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
  let inflight: { pid: number | null; promise: Promise<void> } | null = null
  let loadSeq = 0

  async function fetchVersionOptions(pid: number, seq: number): Promise<void> {
    try {
      const result = await projectVersionApi.list(pid)
      // 切项目或更新的一次加载已发起：旧响应不能覆盖当前项目的选项
      if (seq !== loadSeq || pid !== appStore.currentProjectId) return
      versionOptions.value = result.list.map((v) => ({
        label: v.versionCode,
        value: v.id as number,
      }))
    } catch {
      if (seq === loadSeq && pid === appStore.currentProjectId) {
        versionOptions.value = []
      }
    }
  }

  // 同一项目的并发触发合并；项目变了必须另发请求，不能复用旧项目的 inflight。
  function loadVersionOptions(): Promise<void> {
    const pid = appStore.currentProjectId ?? null
    if (inflight && inflight.pid === pid) {
      return inflight.promise
    }
    const seq = ++loadSeq
    if (!pid) {
      versionOptions.value = []
      inflight = null
      return Promise.resolve()
    }
    const promise = fetchVersionOptions(pid, seq).finally(() => {
      if (inflight?.promise === promise) inflight = null
    })
    inflight = { pid, promise }
    return promise
  }

  useActivateOnce(() => void loadVersionOptions())

  return { versionOptions, loadVersionOptions }
}

/** 当前项目的功能点选项，供列表列渲染与筛选。 */
export function useProjectModuleOptions() {
  const appStore = useAppStore()
  const moduleOptions = ref<ModuleOption[]>([])
  let inflight: { pid: number | null; promise: Promise<void> } | null = null
  let loadSeq = 0

  async function fetchModuleOptions(pid: number, seq: number): Promise<void> {
    try {
      const result = await moduleApi.options(pid, true)
      if (seq !== loadSeq || pid !== appStore.currentProjectId) return
      moduleOptions.value = result
    } catch {
      if (seq === loadSeq && pid === appStore.currentProjectId) {
        moduleOptions.value = []
      }
    }
  }

  function loadModuleOptions(): Promise<void> {
    const pid = appStore.currentProjectId ?? null
    if (inflight && inflight.pid === pid) {
      return inflight.promise
    }
    const seq = ++loadSeq
    if (!pid) {
      moduleOptions.value = []
      inflight = null
      return Promise.resolve()
    }
    const promise = fetchModuleOptions(pid, seq).finally(() => {
      if (inflight?.promise === promise) inflight = null
    })
    inflight = { pid, promise }
    return promise
  }

  useActivateOnce(() => void loadModuleOptions())

  return { moduleOptions, loadModuleOptions }
}
