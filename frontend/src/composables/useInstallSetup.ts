import { useConfirm } from 'primevue/useconfirm'
import { setupText, type InstallMethodLike } from '@/lib/emulatorState'

/**
 * Asks before an install that has to add something to the system first, so the
 * password question that follows is no surprise.  Resolves true at once when
 * the system has all it needs.
 */
export function useInstallSetup(): (name: string, method: InstallMethodLike) => Promise<boolean> {
  const confirm = useConfirm()
  return (name, method) => {
    const message = setupText(name, method)
    if (!message) return Promise.resolve(true)
    return new Promise((resolve) => {
      confirm.require({
        header: method.setup === 'flatpak' ? 'Set up Flatpak first' : 'Add a system library first',
        message,
        icon: 'pi pi-info-circle',
        acceptLabel: 'Continue',
        rejectLabel: 'Cancel',
        accept: () => resolve(true),
        reject: () => resolve(false),
        onHide: () => resolve(false),
      })
    })
  }
}
