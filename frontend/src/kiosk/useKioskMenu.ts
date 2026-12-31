/**
 * What the menus of Big Picture offer, for a game and for a platform.
 *
 * A locked cabinet refuses every change, so it is offered none: its menus play,
 * open and show the controller.  The system menu is the exception, behind the PIN.
 */
import { computed, ref, shallowRef, type ComputedRef } from 'vue'
import { useQueryClient } from '@tanstack/vue-query'
import { api } from '@/api/client'
import { keys } from '@/api/keys'
import { machineLabel } from '@/api/machine'
import type { Emulator, HighScoresResponse, InstallJob, Rom, ScreensaverKind, ServerAccount } from '@/api/types'
import type { IconName } from '@/components/ui/icons'
import { plural } from '@/lib/format'
import { SCREENSAVERS, screensaverWaits, type ScreensaverChoice } from '@/lib/screensaver'
import type { ShelfEntry } from './shelf'

export interface MenuItem {
  id: string
  label: string
  icon: IconName
  hint?: string
  danger?: boolean
  disabled?: boolean
  /** The menu stays up when it is picked, as for a switch. */
  stays?: boolean
  run: () => void
}

export interface Menu {
  title: string
  note?: string
  items: () => MenuItem[]
  /** The menu this one was opened from, for the way back to it. */
  back?: () => void
  /** The item the ring starts on, if not the first. */
  at?: string
}

interface Deps {
  canChange: ComputedRef<boolean>
  play: (rom: Rom) => void
  install: (rom: Rom) => void
  cancel: (job: InstallJob) => void
  jobFor: (id: number) => InstallJob | undefined
  open: (entry: ShelfEntry, tab: 'installed' | 'missing') => void
  controller: (entry: ShelfEntry | undefined, rom?: Rom) => void
  scores: (rom: Rom, scores: HighScoresResponse) => void
  themes: () => void
  screensaver: () => ScreensaverChoice
  setScreensaver: (choice: Partial<ScreensaverChoice>) => Promise<unknown>
  /** Whether the highlighted game's video plays, and whether this computer can play one. */
  videos: () => { on: boolean; able: boolean }
  setVideos: (on: boolean) => Promise<unknown>
  /** The RomM accounts signed in here, and which one plays (#679). */
  accounts: () => { all: ServerAccount[]; current?: ServerAccount; switching: boolean }
  useAccount: (id: number) => Promise<unknown>
  /** The games on this machine changed. */
  changed: () => Promise<unknown>
  say: (text: string, tone: 'good' | 'bad') => void
}

/** Why a game whose scores can be read has none to show. */
const NO_SCORES: Partial<Record<HighScoresResponse['state'], string>> = { 'no-file': 'None yet', 'no-decoder': 'Needs hi2txt' }

const SAVER_ICONS: Record<ScreensaverKind, IconName> = { art: 'image', videos: 'play', off: 'close' }
const SAVER_HINTS: Record<ScreensaverKind, string> = { art: 'Game art', videos: 'Game videos', off: 'Off' }

const said = (error: unknown): string => (error instanceof Error ? error.message : String(error))

export function useKioskMenu(deps: Deps) {
  const client = useQueryClient()
  const menu = shallowRef<Menu | null>(null)
  const items = computed(() => menu.value?.items() ?? [])

  function close(): void {
    menu.value = null
  }

  /** An item that opens another menu leaves that one up. */
  function pick(item: MenuItem): void {
    const from = menu.value
    item.run()
    if (menu.value === from && !item.stays) close()
  }

  /** Back to the menu this one came from, or out of it. */
  function back(): void {
    if (menu.value?.back) menu.value.back()
    else close()
  }

  /** The changes still being saved: a lock must not get in before them. */
  const saving = new Set<Promise<unknown>>()
  const settled = (): Promise<unknown> => Promise.allSettled([...saving])

  async function change(work: () => Promise<unknown>, done: string): Promise<boolean> {
    const doing = work()
    saving.add(doing)
    try {
      await doing
      deps.say(done, 'good')
      return true
    } catch (error) {
      deps.say(said(error), 'bad')
      return false
    } finally {
      saving.delete(doing)
    }
  }

  function openGame(rom: Rom, entry?: ShelfEntry): void {
    // An installed game's row doesn't say what lists it is on; RomM does.
    const lists = ref<{ favorite: boolean; next: boolean } | null>(null)
    const emulators = ref<{ slug: string; own: string; platform: string; offered: Emulator[] } | null>(null)
    /** Only for a game whose scores can be read; without `found` while they are, and when there are none. */
    const scores = shallowRef<{ found?: HighScoresResponse; hint: string } | null>(null)
    const known = deps.canChange.value || rom.installed
      ? client.fetchQuery({ queryKey: keys.rom(rom.id), queryFn: () => api.rom(rom.id).then((answer) => answer.rom), staleTime: 30_000 })
      : undefined
    if (rom.installed) {
      void known?.then(async (detail) => {
        if (!detail?.highscore_supported) return
        scores.value = { hint: '' }
        // The last game may have changed them.
        const found = await client.fetchQuery({ queryKey: keys.romHighscores(rom.id), queryFn: () => api.romHighscores(rom.id), staleTime: 0 })
        scores.value = found.state === 'ok' && found.tables.length ? { found, hint: '' } : { hint: NO_SCORES[found.state] ?? 'Can\'t be read' }
      }).catch(() => { if (scores.value) scores.value = { hint: 'Can\'t be read' } })
    }
    if (deps.canChange.value) {
      void known
        ?.then(async (detail) => {
          lists.value = { favorite: Boolean(detail?.favorite), next: Boolean(detail?.play_next) }
          const slug = detail?.platform_fs_slug || detail?.platform_slug || rom.platform_fs_slug || rom.platform_slug || ''
          if (!slug) return
          const answer = await api.emulationPlatform(slug)
          const offered = (answer.emulators ?? []).filter((one) => one.installed)
          emulators.value = {
            slug,
            own: detail?.mapping?.game_emulator ?? '',
            platform: offered.find((one) => one.id === answer.emulator?.id)?.name ?? answer.emulator?.name ?? '',
            offered,
          }
        })
        .catch(() => { /* What they fill in stays unavailable. */ })
    }
    const mark = (work: () => Promise<unknown>, done: string): void => {
      void change(work, done).then(() => client.invalidateQueries({ queryKey: keys.rom(rom.id) }))
    }
    const pickEmulator = (): void => {
      const now = emulators.value
      if (!now) return
      const row = (id: string, label: string, hint: string, done: string): MenuItem => ({
        id: id || 'platform',
        label,
        icon: id === now.own ? 'check' : 'chip',
        hint: id && id === now.own ? 'In use' : hint,
        run: () => mark(() => api.emulationChooseEmulator(now.slug, id, rom.id), done),
      })
      menu.value = {
        title: `Emulator for ${rom.name}`,
        note: 'Another emulator may not see the saves this game already has.',
        items: () => [
          row('', 'Same as the platform', now.platform, `${rom.name} uses its platform's emulator.`),
          ...now.offered.map((one) => row(one.id, one.name, '', `${rom.name} uses ${one.name}.`)),
        ],
      }
    }
    menu.value = {
      title: rom.name,
      items: () => {
        const out: MenuItem[] = []
        const job = deps.jobFor(rom.id)
        if (rom.installed) out.push({ id: 'play', label: 'Play', icon: 'play', run: () => deps.play(rom) })
        else if (job) out.push({ id: 'cancel', label: 'Cancel install', icon: 'close', run: () => deps.cancel(job) })
        else if (deps.canChange.value) out.push({ id: 'install', label: 'Install', icon: 'download', run: () => deps.install(rom) })
        const board = scores.value
        if (board) {
          out.push({
            id: 'scores',
            label: 'High scores',
            icon: 'leaderboard',
            hint: board.hint,
            disabled: !board.found,
            run: () => { if (board.found) deps.scores(rom, board.found) },
          })
        }
        if (deps.canChange.value) {
          const now = lists.value
          out.push({
            id: 'favorite',
            label: now?.favorite ? 'Remove from favorites' : 'Add to favorites',
            icon: now?.favorite ? 'heart-filled' : 'heart',
            disabled: !now,
            run: () => mark(() => api.setFavorite(rom.id, !now?.favorite), now?.favorite ? `${rom.name} is off your favorites.` : `${rom.name} is in your favorites.`),
          }, {
            id: 'next',
            label: now?.next ? 'Remove from Play Next' : 'Add to Play Next',
            icon: 'list',
            disabled: !now,
            run: () => mark(() => api.setPlayNext(rom.id, !now?.next), now?.next ? `${rom.name} is off Play Next.` : `${rom.name} is in Play Next.`),
          })
        }
        if (deps.canChange.value) {
          const now = emulators.value
          out.push({
            id: 'emulator',
            label: 'Emulator',
            icon: 'chip',
            hint: now ? now.offered.find((one) => one.id === now.own)?.name ?? (now.own || now.platform) : '',
            // One emulator is no choice, unless there is an old one to undo.
            disabled: !now || (now.offered.length < 2 && !now.own),
            run: pickEmulator,
          })
        }
        out.push({ id: 'controller', label: 'Controller layout', icon: 'controller', run: () => deps.controller(entry, rom) })
        if (rom.installed && deps.canChange.value) {
          out.push({ id: 'uninstall', label: 'Uninstall', icon: 'trash', danger: true, run: () => askUninstall(rom) })
        }
        return out
      },
    }
  }

  function askUninstall(rom: Rom): void {
    menu.value = {
      title: `Uninstall ${rom.name}?`,
      note: `This removes the installed game from ${machineLabel.value}. RomM keeps its copy.`,
      items: () => [
        { id: 'keep', label: 'Keep it', icon: 'check', run: () => {} },
        {
          id: 'remove',
          label: 'Uninstall',
          icon: 'trash',
          danger: true,
          run: () => {
            void change(() => api.uninstall(rom.id, true), `${rom.name} is uninstalled.`).then((done) => {
              if (!done) return
              void client.invalidateQueries({ queryKey: keys.rom(rom.id) })
              void deps.changed()
            })
          },
        },
      ],
    }
  }

  /** What Big Picture itself does; from here a pick goes back to it, not out. */
  function openSystem(at?: string): void {
    menu.value = {
      title: 'System',
      at,
      items: () => {
        const videos = deps.videos()
        const { all, current, switching } = deps.accounts()
        return [
          // One player has nobody to switch to.
          ...(all.length > 1 ? [{
            id: 'account',
            label: 'Who\'s playing',
            icon: 'people',
            hint: switching ? 'Switching…' : current?.name ?? '',
            // Not disabled meanwhile: the ring is on it, and would be lost.
            stays: true,
            run: () => { if (!switching) openAccounts(() => openSystem('account')) },
          } satisfies MenuItem] : []),
          {
            id: 'videos',
            label: 'Game videos',
            icon: 'play',
            hint: !videos.able ? 'Can\'t play here' : videos.on ? 'On' : 'Off',
            disabled: !videos.able,
            stays: true,
            run: () => { void change(() => deps.setVideos(!videos.on), videos.on ? 'Game videos are off.' : 'Game videos are on.') },
          },
          {
            id: 'screensaver',
            label: 'Screensaver',
            icon: 'bigpicture',
            hint: SAVER_HINTS[deps.screensaver().shows],
            run: () => openScreensaver(() => openSystem('screensaver')),
          },
        ]
      },
    }
  }

  function openAccounts(back: () => void): void {
    const { all, current } = deps.accounts()
    menu.value = {
      title: 'Who\'s playing?',
      back,
      at: `account-${current?.id}`,
      items: () => all.map(({ id, name }): MenuItem => ({
        id: `account-${id}`,
        label: name,
        icon: id === current?.id ? 'check' : 'people',
        hint: id === current?.id ? 'Playing' : '',
        run: () => {
          if (id !== current?.id) void change(() => deps.useAccount(id), `Now playing as ${name}.`)
          back()
        },
      })),
    }
  }

  function openScreensaver(back?: () => void): void {
    const now = deps.screensaver()
    const wait = plural(now.minutes, 'minute')
    menu.value = {
      title: 'Screensaver',
      back,
      note: 'What Big Picture shows when nobody has touched it for a while.',
      items: () => [
        ...SCREENSAVERS.map(({ value, label }): MenuItem => ({
          id: value,
          label,
          icon: value === now.shows ? 'check' : SAVER_ICONS[value],
          hint: value === now.shows ? 'In use' : '',
          run: () => {
            void change(() => deps.setScreensaver({ shows: value }), value === 'off' ? 'The screensaver is off.' : `The screensaver starts after ${wait}.`)
            back?.()
          },
        })),
        { id: 'wait', label: 'Start after', icon: 'clock', hint: wait, disabled: now.shows === 'off', run: () => openWait(back) },
      ],
    }
  }

  function openWait(back?: () => void): void {
    const now = deps.screensaver()
    menu.value = {
      title: 'Start the screensaver after',
      back: back && (() => openScreensaver(back)),
      items: () => screensaverWaits(now.minutes).map(({ value, label }) => ({
        id: `wait-${value}`,
        label,
        icon: value === now.minutes ? 'check' : 'clock',
        hint: value === now.minutes ? 'In use' : '',
        run: () => {
          void change(() => deps.setScreensaver({ minutes: value }), `The screensaver starts after ${label}.`)
          back?.()
        },
      })),
    }
  }

  function openPlatform(entry: ShelfEntry): void {
    const slug = entry.platform?.fs_slug || entry.platform?.slug || ''
    const emulators = ref<Emulator[]>([])
    const chosen = ref('')
    const canPick = Boolean(slug) && deps.canChange.value
    if (canPick) {
      void api.emulationPlatform(slug).then((answer) => {
        emulators.value = (answer.emulators ?? []).filter((one) => one.installed)
        chosen.value = answer.emulator?.id ?? ''
      }).catch(() => { /* The entry stays unavailable. */ })
    }
    const pickEmulator = (): void => {
      menu.value = {
        title: `Emulator for ${entry.name}`,
        items: () => emulators.value.map((one) => ({
          id: one.id,
          label: one.name,
          icon: one.id === chosen.value ? 'check' : 'chip',
          hint: one.id === chosen.value ? 'In use' : '',
          run: () => { void change(() => api.emulationChooseEmulator(slug, one.id), `${entry.name} uses ${one.name}.`) },
        })),
      }
    }
    menu.value = {
      title: entry.name,
      items: () => {
        const out: MenuItem[] = []
        if (entry.count || !entry.missing) {
          out.push({ id: 'open', label: 'Installed games', icon: 'list', hint: String(entry.games.length), run: () => deps.open(entry, 'installed') })
        }
        if (entry.missing && deps.canChange.value) {
          out.push({ id: 'missing', label: 'Not installed', icon: 'download', hint: String(entry.missing), run: () => deps.open(entry, 'missing') })
        }
        if (entry.games.length > 1) {
          out.push({
            id: 'random',
            label: 'Play a random game',
            icon: 'shuffle',
            run: () => {
              const rom = entry.games[Math.floor(Math.random() * entry.games.length)]
              if (rom) deps.play(rom)
            },
          })
        }
        if (canPick) {
          out.push({
            id: 'emulator',
            label: 'Emulator',
            icon: 'chip',
            hint: emulators.value.find((one) => one.id === chosen.value)?.name ?? '',
            disabled: emulators.value.length < 2,
            run: pickEmulator,
          })
        }
        out.push({ id: 'controller', label: 'Controller layout', icon: 'controller', run: () => deps.controller(entry) })
        if (deps.canChange.value) {
          const { shows } = deps.screensaver()
          out.push(
            { id: 'themes', label: 'Themes', icon: 'image', run: deps.themes },
            { id: 'screensaver', label: 'Screensaver', icon: 'bigpicture', hint: SAVER_HINTS[shows], run: () => openScreensaver() },
          )
        }
        return out
      },
    }
  }

  return { menu, items, openGame, openPlatform, openSystem, pick, back, close, settled }
}
