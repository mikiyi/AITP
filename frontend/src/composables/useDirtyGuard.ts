import { ElMessageBox } from 'element-plus'

export function useDirtyGuard(isDirty: () => boolean, message = '当前有未保存的修改，确定放弃吗？') {
  async function confirmDiscard(): Promise<boolean> {
    if (!isDirty()) return true
    try {
      await ElMessageBox.confirm(message, '放弃未保存的修改', {
        confirmButtonText: '放弃修改',
        cancelButtonText: '继续编辑',
        type: 'warning',
        distinguishCancelAndClose: true,
      })
      return true
    } catch {
      return false
    }
  }

  return { confirmDiscard }
}
