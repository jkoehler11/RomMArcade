/**
 * The machine the app acts on (#627).
 *
 * With a linked machine picked in the header, everything that happens on a
 * machine happens on that one: installing, playing and removing games,
 * downloads, saves and states, emulators and BIOS files.  `machineRoute`
 * decides that for each request, so no page has to.
 *
 * The library itself is still read by this phone, and what the lists say about
 * a game on "this machine" (installed, which emulator) is filled in from the
 * picked one.  Settings, sign-ins and RomM's own data stay with the phone.
 */
import { computed, ref } from 'vue'
import { isPhone } from '@/lib/tauri'
import type { InstalledRom, InstallJob, LinkedArcade, MachineState, Platform, PlatformMapping } from './types'
import type { CommandRoute } from './transport'

type Invoke = (command: string, args: Record<string, unknown>) => Promise<unknown>
type Row = Record<string, unknown>

const machine = ref<LinkedArcade | null>(null)
/** The picked machine's id, '' for this phone. */
export const machineId = computed(() => machine.value?.id || '')
export const machineName = computed(() => machine.value?.name || '')
/** Where things happen, in words: "Den", or "this machine". */
export const machineLabel = computed(() => machine.value?.name || 'this machine')

/** Commands `commands/remote.rs` runs on the machine as they are. */
const THERE = new Set([
  'core_installs', 'core_installs_repair', 'core_history',
  'core_play', 'core_play_stop', 'core_game_session',
  'core_rom_playtime', 'core_rom_playtime_reset', 'core_rom_troubleshoot', 'core_rom_highscores', 'core_rom_patch',
  'core_rom_saves', 'core_save_channels', 'core_save_bind', 'core_save_snapshot', 'core_save_restore',
  'core_save_upload', 'core_save_slot', 'core_save_slot_create',
  'core_rom_states', 'core_state_download', 'core_state_play', 'core_state_upload', 'core_states_clear',
  'core_emulation_status', 'core_emulation_layout', 'core_emulation_emulators', 'core_emulation_platform',
  'core_emulation_choose_emulator', 'core_emulation_launch_plan', 'core_emulation_configs', 'core_emulation_config',
  'core_emulation_input', 'core_emulation_prepare_input', 'core_emulation_bios', 'core_emulation_saves',
  'core_emulation_cores', 'core_emulation_core_install', 'core_emulation_core_uninstall',
  'core_emulation_install', 'core_emulation_uninstall', 'core_emulation_jobs', 'core_emulation_job',
  'core_emulation_updates', 'core_emulation_updates_check', 'core_emulation_update',
  'core_emulation_cheevos', 'core_emulation_cheevos_login', 'core_emulation_cheevos_logout',
  'core_bios_fetch', 'core_bios_local', 'core_bios_local_upload', 'core_bios_local_delete', 'core_bios_repair',
])

/** Reads of the library whose rows say what is on the machine. */
const LISTS = new Set([
  'core_roms', 'core_genre_shelves', 'core_collection_roms', 'core_virtual_collection_roms', 'core_search',
  'core_platforms', 'core_platforms_all',
])

/** What only the machine knows about a game. */
const ITS_OWN = ['installed', 'mapping', 'target', 'target_name', 'patch_folder', 'has_playtime', 'highscore_supported', 'highscore_game']

/** Errors that ask to open something on the device that has the problem. */
const FIXES = ['needs_storage_access', 'open_app', 'open_app_name', 'needs_emulator_files', 'emulator_name']

const PLATFORMS_MS = 60_000
const STATE_MS = 15_000

interface Known<T> { id: string; at: number; value: T | null }
let state: Known<MachineState> | null = null
let platforms: Known<Map<string, PlatformMapping>> | null = null
let stateAsk: { id: string; answer: Promise<MachineState | null> } | null = null
let platformsAsk: { id: string; answer: Promise<Map<string, PlatformMapping> | null> } | null = null

/** What was read from the machine may have changed: read it again. */
function forget(): void {
  state = null
  platforms = null
  stateAsk = null
  platformsAsk = null
}

/** Counts changes a page made to the machine directly, for the lists to follow. */
export const machineChanges = ref(0)
export function machineChanged(): void {
  forget()
  machineChanges.value += 1
}

export function setMachine(next: LinkedArcade | null): void {
  if (next?.id !== machine.value?.id) forget()
  machine.value = next
}

/** Pages ask before the picker has loaded: find out once what was picked. */
let picked: Promise<void> | null = null
async function ready(invoke: Invoke): Promise<void> {
  if (!isPhone()) return
  picked ??= invoke('core_arcades', {}).then((answer) => {
    const list = answer as { arcades?: LinkedArcade[]; selected?: string }
    if (!machine.value) setMachine((list.arcades || []).find((entry) => entry.id === list.selected) || null)
  }).catch(() => { picked = null })
  await picked
}

function refuse(message: string): never {
  throw { status: 409, error: message }
}

async function ask(invoke: Invoke, id: string, request: Row, named = false): Promise<unknown> {
  try {
    return await invoke('core_arcade_manage', { body: { id, request, ...(named ? { named } : {}) } })
  } catch (error) {
    if (!error || typeof error !== 'object') throw error
    const seen = { ...error } as Row
    for (const key of FIXES) delete seen[key]
    throw seen
  }
}

async function readState(invoke: Invoke, id: string): Promise<MachineState> {
  try {
    const value = await ask(invoke, id, { action: 'state' }) as MachineState
    if (machineId.value === id) state = { id, at: Date.now(), value }
    return value
  } catch (error) {
    // Unreachable: keep what it last said, so the library still opens.
    if (machineId.value === id) state = { id, at: Date.now(), value: state?.id === id ? state.value : null }
    throw error
  }
}

function knownState(invoke: Invoke, id: string): Promise<MachineState | null> {
  if (state?.id === id && Date.now() - state.at < STATE_MS) return Promise.resolve(state.value)
  if (stateAsk?.id === id) return stateAsk.answer
  const asked = {
    id,
    answer: readState(invoke, id)
      .catch(() => (state?.id === id ? state.value : null))
      .finally(() => { if (stateAsk === asked) stateAsk = null }),
  }
  stateAsk = asked
  return asked.answer
}

function knownPlatforms(invoke: Invoke, id: string): Promise<Map<string, PlatformMapping> | null> {
  if (platforms?.id === id && Date.now() - platforms.at < PLATFORMS_MS) return Promise.resolve(platforms.value)
  if (platformsAsk?.id === id) return platformsAsk.answer
  const asked = {
    id,
    answer: ask(invoke, id, { action: 'call', command: 'core_platforms_all', args: {} })
      .then((answer) => {
        const rows = (answer as { platforms?: Platform[] }).platforms || []
        const value = new Map(rows.map((row) => [slugOf(row as unknown as Row), row.local || {}]))
        if (platformsAsk === asked) platforms = { id, at: Date.now(), value }
        return value as Map<string, PlatformMapping> | null
      })
      .catch(() => {
        if (platformsAsk === asked) platforms = { id, at: Date.now(), value: null }
        return null
      })
      .finally(() => { if (platformsAsk === asked) platformsAsk = null }),
  }
  platformsAsk = asked
  return asked.answer
}

function slugOf(row: Row): string {
  return String(row.fs_slug || row.slug || '').toLowerCase()
}

/**
 * A machine that did not say how it plays a platform: offline, or an older
 * RomMArcade.  Its buttons stay, and pressing one says which of the two it is.
 */
function unknownMapping(own: unknown): PlatformMapping {
  const { platform = '', path = '' } = (own || {}) as PlatformMapping
  return { platform, enabled: true, path: path || platform || 'games', launcher: 'emulator', launcher_name: 'its emulator' }
}

/** Every game and platform in an answer, as the machine has them. */
function fill(value: unknown, installs: Map<number, InstalledRom>, mappings: Map<string, PlatformMapping> | null): unknown {
  if (Array.isArray(value)) return value.map((entry) => fill(entry, installs, mappings))
  if (!value || typeof value !== 'object') return value
  const row = value as Row
  if ('installed' in row && 'mapping' in row && 'id' in row) {
    const slug = String(row.platform_fs_slug || row.platform_slug || '').toLowerCase()
    return {
      ...row,
      installed: installs.get(Number(row.id)) || null,
      mapping: mappings ? mappings.get(slug) || {} : unknownMapping(row.mapping),
      target: '',
      has_playtime: false,
    }
  }
  if ('local' in row && 'slug' in row) {
    const slug = slugOf(row)
    const count = [...installs.values()].filter((entry) => String(entry.platform).toLowerCase() === slug).length
    const local = mappings ? mappings.get(slug) || {} : unknownMapping(row.local)
    return { ...row, local: { ...local, installed_count: count } }
  }
  return Object.fromEntries(Object.entries(row).map(([key, entry]) => [key, fill(entry, installs, mappings)]))
}

async function filled(invoke: Invoke, id: string, own: Promise<unknown>): Promise<unknown> {
  const about = (async () => {
    const known = await knownState(invoke, id)
    return [known, known ? await knownPlatforms(invoke, id) : null] as const
  })()
  const [answer, [known, mappings]] = await Promise.all([own, about])
  return fill(answer, new Map((known?.installs || []).map((entry) => [Number(entry.rom_id), entry])), mappings)
}

/** Run a page's command where it belongs: here, or on the picked machine. */
export async function machineRoute(invoke: Invoke, route: CommandRoute): Promise<unknown> {
  const { command, args } = route
  const here = () => invoke(command, args)
  const concerned = THERE.has(command) || LISTS.has(command)
    || ['core_rom', 'core_pulse', 'core_install', 'core_uninstall'].includes(command)
    || command.startsWith('core_downloads_')
  if (!concerned) return here()
  await ready(invoke)
  const id = machineId.value
  if (!id) return here()

  const body = (args.body || {}) as Row
  const changed = async (request: Row, named = false): Promise<unknown> => {
    try {
      return await ask(invoke, id, request, named)
    } finally {
      if (machineId.value === id) forget()
    }
  }
  if (LISTS.has(command)) return filled(invoke, id, here())
  switch (command) {
    case 'core_rom': {
      const own = filled(invoke, id, here()) as Promise<{ rom: Row }>
      const there = ask(invoke, id, { action: 'call', command, args }).catch(() => null) as Promise<{ rom?: Row } | null>
      const [answer, theirs] = await Promise.all([own, there])
      if (!theirs?.rom) return answer
      const rom = { ...answer.rom }
      for (const key of ITS_OWN) if (key in theirs.rom) rom[key] = theirs.rom[key]
      return { ...answer, rom }
    }
    case 'core_pulse': {
      // The phone's own links and notices, with the machine's downloads.
      const [own, there] = await Promise.all([here() as Promise<Row>, readState(invoke, id).catch(() => null)])
      const downloads: InstallJob[] = there?.downloads || (state?.id === id && state.value?.downloads) || []
      return { ...own, downloads }
    }
    case 'core_downloads_list':
      return { downloads: (await readState(invoke, id)).downloads }
    case 'core_install':
      return changed({ action: 'install', rom_id: body.rom_id }, true)
    case 'core_uninstall':
      return changed({ action: 'uninstall', rom_id: args.rom }, true)
    case 'core_downloads_cancel':
      return changed({ action: 'cancel', id: args.jobId })
    case 'core_downloads_clear':
      return changed({ action: 'clear' })
    case 'core_emulation_cheevos_login':
      if (body.password) {
        refuse(`Sign in to RetroAchievements on ${machineName.value} itself. The phone doesn't send passwords over your network.`)
      }
      break
    case 'core_rom_patch':
      if (body.patch) {
        refuse(`A patch file on this phone can't be used on ${machineName.value}. Add it to the game in RomM, then choose it here.`)
      }
      break
  }
  const request = { action: 'call', command, args }
  // Reads leave the machine as it was; anything else may not.
  const reads = !args.body && !/_(repair|reset|stop|play|clear|download)$/.test(command)
  return reads ? ask(invoke, id, request) : changed(request)
}
