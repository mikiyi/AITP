import { ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { settingsApi } from '@/api'

/**
 * 设置页「恢复默认」：二次确认 → 后端删键回落内置默认 → 交由页面回读。
 *
 * 默认值只由后端提供，这里不接收任何默认常量；`onRestored` 必须重新拉一次配置，
 * 不能把按钮点击当作「已恢复」直接改前端控件。
 *
 * @param scope       后端 RESET_SCOPES 里的范围名
 * @param onRestored  恢复成功后重新加载配置（同步刷新页面控件）
 * @param label       确认框里的中文范围名，例如「MCP 服务设置」
 */
export function useRestoreDefaults(
  scope: string,
  onRestored: () => void | Promise<void>,
  label: string,
) {
  const restoring = ref(false)

  async function restore(): Promise<void> {
    try {
      await ElMessageBox.confirm(
        `将把${label}恢复为系统内置默认值，自定义过的配置会被清除，操作立即生效。`,
        '恢复默认',
        {
          confirmButtonText: '恢复默认',
          cancelButtonText: '取消',
          type: 'warning',
          distinguishCancelAndClose: true,
        },
      )
    } catch {
      return
    }
    restoring.value = true
    try {
      const result = await settingsApi.resetSettings(scope)
      ElMessage.success(
        result.removed.length
          ? `已恢复默认：清理 ${result.removed.length} 项自定义配置`
          : '当前已是默认值，无需恢复',
      )
      await onRestored()
    } catch (err) {
      ElMessage.error(err instanceof Error ? err.message : '恢复默认失败')
    } finally {
      restoring.value = false
    }
  }

  return { restoring, restore }
}
