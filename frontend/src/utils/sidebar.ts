/**
 * 侧边栏相关纯函数工具集。
 *
 * 这些函数不依赖 Vue/Pinia/浏览器 DOM——只做数据变换和逻辑判断，
 * 可以独立写单元测试（本项目目前用 Playwright E2E，
 * 将来引入 Vitest 时直接 import 进来即可）。
 */

import type { MenuChild, MenuNode } from '@/router/menu'

/** 侧边栏宽度允许范围（px）。 */
export const SIDEBAR_WIDTH_MIN = 180
export const SIDEBAR_WIDTH_MAX = 320
export const SIDEBAR_WIDTH_DEFAULT = 216
export const SIDEBAR_COLLAPSED_WIDTH = 64

/** 拖拽交互中标识菜单项归属的最小信息。 */
export interface MenuDndInfo {
  /** 菜单项唯一锚点：顶层项为 path 或 group.key；子项为 path */
  key: string
  /** 子项所属分组 key；undefined 表示顶层项 */
  group?: string
}

/**
 * 将侧边栏宽度限制在合法范围内。
 *
 * @param value  输入宽度（可能来自拖拽过程中的中间值）
 * @returns      clamp 后的合法宽度
 */
export function clampSidebarWidth(value: number): number {
  if (!Number.isFinite(value)) return SIDEBAR_WIDTH_DEFAULT
  return Math.min(Math.max(value, SIDEBAR_WIDTH_MIN), SIDEBAR_WIDTH_MAX)
}

/**
 * 数组内把 fromIdx 位置的元素移到 toIdx 位置（原地不修改原数组，返回新数组）。
 *
 * @param arr     原数组（不会被修改）
 * @param fromIdx 源索引
 * @param toIdx   目标索引
 * @returns       重排后的新数组；索引越界或相同则返回原数组副本
 */
export function reorderArray<T>(arr: readonly T[], fromIdx: number, toIdx: number): T[] {
  const len = arr.length
  if (fromIdx < 0 || fromIdx >= len || toIdx < 0 || toIdx >= len || fromIdx === toIdx) {
    return arr.slice()
  }
  const next = arr.slice()
  const [moved] = next.splice(fromIdx, 1)
  next.splice(toIdx, 0, moved)
  return next
}

/**
 * 判断一次拖拽放置是否合法。
 *
 * 规则：
 * 1. 不能放到自己身上（key 相同）
 * 2. 顶层源 → 只能放到顶层目标（target.group 必须 undefined）
 * 3. 子项源 → 只能放到**同组内**的子项目标（target.group === source.group）
 *
 * @param source 拖拽源
 * @param target 放置目标
 * @returns      true = 允许放置
 */
export function canDropMenuOn(source: MenuDndInfo, target: MenuDndInfo): boolean {
  if (!source.key || !target.key) return false
  if (source.key === target.key) return false
  // 顶层项只能跟顶层项重排
  if (!source.group) {
    return !target.group
  }
  // 子项只能在同组内重排
  return target.group === source.group
}

/**
 * 按持久化的锚点顺序重排顶层菜单。
 *
 * 算法：
 * 1. 遍历持久化 order，按锚点从 base 里取对应节点 → 放入结果
 * 2. base 里有但 order 里没有的锚点（升级新增菜单项）→ 追加尾部
 * 3. order 里有但 base 里找不到的锚点（升级移除菜单项）→ 丢弃
 *
 * @param order 持久化的锚点序列；null/空 = 直接返回 base 原序
 * @param base  当前生效的顶层菜单节点（通常是 MENU_NODES）
 * @returns     重排后的顶层菜单节点数组
 */
export function applyTopLevelOrder(order: string[] | null, base: MenuNode[]): MenuNode[] {
  if (!order || !order.length) return base.slice()
  const byAnchor = new Map<string, MenuNode>()
  for (const node of base) {
    byAnchor.set(node.type === 'group' ? node.key : node.path, node)
  }
  const seen = new Set<string>()
  const result: MenuNode[] = []
  for (const anchor of order) {
    const node = byAnchor.get(anchor)
    if (node) {
      result.push(node)
      seen.add(anchor)
    }
  }
  for (const node of base) {
    const anchor = node.type === 'group' ? node.key : node.path
    if (!seen.has(anchor)) {
      result.push(node)
    }
  }
  return result
}

/**
 * 按持久化的路径顺序重排分组内子项。
 *
 * 逻辑与 {@link applyTopLevelOrder} 相同——锚点换成子项的 path。
 *
 * @param order 持久化的子项 path 序列；null/空 = 返回 base 原序副本
 * @param base  当前分组的 children 数组
 * @returns     重排后的子项数组
 */
export function applyGroupChildOrder(order: string[] | null, base: MenuChild[]): MenuChild[] {
  if (!order || !order.length) return base.slice()
  const byPath = new Map<string, MenuChild>()
  for (const child of base) byPath.set(child.path, child)
  const seen = new Set<string>()
  const result: MenuChild[] = []
  for (const path of order) {
    const node = byPath.get(path)
    if (node) {
      result.push(node)
      seen.add(path)
    }
  }
  for (const child of base) {
    if (!seen.has(child.path)) result.push(child)
  }
  return result
}

/**
 * 根据 source→target 的位移，计算新的顶层菜单锚点序列。
 * 不直接操作 store——AppLayout.vue 的 DnD 回调拿到这个结果再 commit。
 *
 * @param currentOrder 当前 store 里的 topLevel（或默认序）
 * @param sourceKey    被拖拽的顶层锚点
 * @param targetKey    放置目标的顶层锚点
 * @returns            重排后的锚点序列；非法位移返回原序列副本
 */
export function computeReorderedTopLevel(
  currentOrder: readonly string[],
  sourceKey: string,
  targetKey: string,
): string[] {
  const idxS = currentOrder.indexOf(sourceKey)
  const idxT = currentOrder.indexOf(targetKey)
  if (idxS < 0 || idxT < 0) return currentOrder.slice()
  return reorderArray(currentOrder, idxS, idxT)
}

/**
 * 根据 source→target 的位移，计算新的分组内子项路径序列。
 *
 * @param currentOrder 当前 store 里该 group 的子项路径（或默认序）
 * @param sourcePath   被拖拽的子项 path
 * @param targetPath   放置目标的子项 path
 * @returns            重排后的路径序列；非法位移返回原序列副本
 */
export function computeReorderedGroupChildren(
  currentOrder: readonly string[],
  sourcePath: string,
  targetPath: string,
): string[] {
  const idxS = currentOrder.indexOf(sourcePath)
  const idxT = currentOrder.indexOf(targetPath)
  if (idxS < 0 || idxT < 0) return currentOrder.slice()
  return reorderArray(currentOrder, idxS, idxT)
}
