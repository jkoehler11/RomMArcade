/**
 * One linked machine as the phone sees it (#627): its games and downloads, and
 * whether it answers.  Polled while the page is open.  Changes need the machine
 * online, so `online` is what every button on its page depends on.
 */
import { computed, onBeforeUnmount, onMounted, ref, watch, type Ref } from 'vue'
import { api, ApiError } from '@/api/client'
import type { InstallJob, LinkedArcade, MachineState, Rom } from '@/api/types'
import { useToasts } from '@/composables/useToasts'

const BUSY_MS = 1500
const IDLE_MS = 6000
/** After linking, the machine learns of RomM's yes a few seconds later. */
const FINISHING_MS = 90_000
const MOVING = ['queued', 'downloading', 'verifying', 'extracting']

export function isMoving(job: InstallJob): boolean {
  return MOVING.includes(job.status)
}

export function useMachine(arcade: Ref<LinkedArcade | null>) {
  const toasts = useToasts()
  const state = ref<MachineState | null>(null)
  const status = ref<'checking' | 'online' | 'offline'>('checking')
  /** Why it cannot be managed right now. */
  const problem = ref('')
  /** The machine has to be linked again before it answers. */
  const linkAgain = ref(false)
  /** What is being changed: a game's id or a download's. */
  const busy = ref<string | number>('')
  let timer: ReturnType<typeof setTimeout> | undefined
  let closed = false
  let turn = 0

  const online = computed(() => status.value === 'online')
  const moving = computed(() => (state.value?.downloads || []).filter(isMoving))

  async function refresh(): Promise<void> {
    const machine = arcade.value
    clearTimeout(timer)
    if (!machine || closed) return
    const mine = ++turn
    if (!document.hidden) {
      try {
        const answer = await api.machine<MachineState>(machine.id, { action: 'state' })
        if (mine !== turn) return
        state.value = answer
        status.value = 'online'
        problem.value = ''
        linkAgain.value = false
      } catch (error) {
        if (mine !== turn) return
        const code = error instanceof ApiError ? String(error.payload.code || '') : ''
        const finishing = code === 'unknown_phone' && Date.now() - Date.parse(machine.linked_at) < FINISHING_MS
        status.value = finishing ? 'checking' : 'offline'
        problem.value = finishing ? '' : error instanceof Error ? error.message : String(error)
        linkAgain.value = !finishing && ['unknown_phone', 'link_again'].includes(code)
      }
    }
    if (!closed && !linkAgain.value) timer = setTimeout(refresh, moving.value.length ? BUSY_MS : IDLE_MS)
  }

  /** Ask for a change, then show the machine as it is after it. */
  async function change(key: string | number, request: Record<string, unknown>, done = ''): Promise<boolean> {
    if (!arcade.value || busy.value) return false
    busy.value = key
    try {
      await api.machine(arcade.value.id, request)
      if (done) toasts.toast(done, 'good')
      return true
    } catch (error) {
      toasts.toast(error instanceof Error ? error.message : String(error), 'bad', 7000)
      return false
    } finally {
      busy.value = ''
      void refresh()
    }
  }

  const name = computed(() => arcade.value?.name || 'the machine')
  const install = (rom: Pick<Rom, 'id' | 'name' | 'fs_name'>) =>
    change(rom.id, { action: 'install', rom_id: rom.id, fs_name: rom.fs_name || '' }, `${rom.name} is downloading on ${name.value}`)
  const uninstall = (rom: { id: number; name: string }) =>
    change(rom.id, { action: 'uninstall', rom_id: rom.id }, `${rom.name} is uninstalled from ${name.value}`)
  const cancel = (job: InstallJob) => change(job.id, { action: 'cancel', id: job.id })
  const clear = () => change('clear', { action: 'clear' })

  function onVisible(): void {
    if (!document.hidden) void refresh()
  }
  watch(() => arcade.value?.id, () => {
    state.value = null
    status.value = 'checking'
    problem.value = ''
    linkAgain.value = false
    void refresh()
  })
  onMounted(() => {
    void refresh()
    document.addEventListener('visibilitychange', onVisible)
  })
  onBeforeUnmount(() => {
    closed = true
    clearTimeout(timer)
    document.removeEventListener('visibilitychange', onVisible)
  })

  return { state, status, online, problem, linkAgain, busy, moving, refresh, install, uninstall, cancel, clear }
}
