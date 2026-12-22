import type { Rom } from '@/api/types'
import type { IconName } from '@/components/ui/icons'
import { installLabel } from '@/lib/format'
import { gameState, romRoute } from '@/lib/rom'

/** The pending emulator update prompt carries the row's own fields. */
export interface PendingEmulatorUpdate {
  name?: string
  emulator?: string
  app_id?: string
  current_version?: string
  latest_version?: string
  [key: string]: unknown
}

export interface GameActionEnv {
  busy: boolean
  serverUrl: string
  update: PendingEmulatorUpdate | null
  play: () => void
  install: (play: boolean) => void
  uninstall: () => void
  toggleFavorite: () => void
  pinned: boolean
  togglePin: () => void
  togglePlayNext: () => void
  go: (path: string) => void
  openInRomM: (url: string) => void
  updateEmulator: (pending: PendingEmulatorUpdate) => void
  troubleshoot: () => void
  resetPlaytime: () => void
  hasPlaytime: boolean
}

export interface GameActionItem {
  id: string
  label: string
  icon: IconName
  hint?: string
  tone?: 'danger'
  disabled?: boolean
  /** Draw a hairline above this item: one group is one kind of decision. */
  divider?: boolean
  run: () => void
}

/**
 * The one action registry (#266).  A card's right-click menu renders exactly
 * this list, in this order, calling the same surfaces the existing buttons
 * call; the game page's `...` button renders `gamePageActions()`, below.  Pinned games are a local
 * sidebar shortcut (the RecompLauncher shape), not the RomM Favorites
 * collection.  Items are gated on producers that exist: no hide, no artwork
 * edit, no GitHub link.
 *
 * Achievements is offered when the game page would offer its tab; a card
 * summary carries no achievement count, so only a known zero hides it.
 */
export function gameActions(rom: Rom, env: GameActionEnv): GameActionItem[] {
  const state = gameState(rom)
  const items: GameActionItem[] = []

  if (state.installing) {
    items.push({
      id: 'install',
      label: installLabel(state.job),
      icon: 'download',
      disabled: true,
      run: () => {},
    })
  } else if (state.installed) {
    items.push({
      id: 'play',
      label: env.busy ? 'Syncing saves…' : 'Play',
      icon: 'play',
      disabled: env.busy,
      run: env.play,
    })
  } else if (state.canPlay) {
    items.push({ id: 'install', label: 'Install & play', icon: 'download', run: () => env.install(true) })
  } else {
    items.push({ id: 'install', label: 'Install game', icon: 'download', run: () => env.install(false) })
  }

  if (env.update && (env.update.emulator || env.update.name)) {
    const name = String(env.update.name || env.update.emulator || 'emulator')
    const from = String(env.update.current_version || '')
    const to = String(env.update.latest_version || '')
    items.push({
      id: 'update',
      label: `Update ${name}`,
      hint: from && to ? `${from} → ${to}` : 'Then play this game',
      icon: 'refresh',
      run: () => env.updateEmulator(env.update!),
    })
  }

  items.push({
    id: 'page',
    label: 'Game page',
    icon: 'arrow',
    divider: true,
    run: () => env.go(romRoute(rom)),
  })

  items.push({
    id: 'favorite',
    label: rom.favorite ? 'Remove from Favorites' : 'Add to Favorites',
    icon: 'star',
    divider: true,
    run: env.toggleFavorite,
  })
  items.push({
    id: 'pin',
    label: env.pinned ? 'Unpin from sidebar' : 'Pin to sidebar',
    icon: 'pin',
    run: env.togglePin,
  })
  items.push({
    id: 'queue',
    label: rom.play_next ? 'Remove from Play Next' : 'Queue in Play Next',
    icon: rom.play_next ? 'minus' : 'plus',
    run: env.togglePlayNext,
  })

  items.push({
    id: 'saves',
    label: 'Saves',
    icon: 'clock',
    divider: true,
    run: () => env.go(`${romRoute(rom)}/saves`),
  })
  const achievementCount = (rom as Rom & { achievement_count?: number }).achievement_count
  if (achievementCount === undefined || Number(achievementCount) > 0) {
    items.push({
      id: 'achievements',
      label: 'Achievements',
      icon: 'trophy',
      run: () => env.go(`${romRoute(rom)}/achievements`),
    })
  }
  if (env.serverUrl) {
    items.push({
      id: 'romm',
      label: 'Open in RomM',
      icon: 'external',
      run: () => env.openInRomM(`${env.serverUrl}/rom/${encodeURIComponent(String(rom.id))}`),
    })
  }

  if (state.installed) {
    items.push({
      id: 'troubleshoot',
      label: 'Troubleshoot',
      icon: 'wrench',
      divider: true,
      run: env.troubleshoot,
    })
    if (env.hasPlaytime) {
      items.push({
        id: 'reset-playtime',
        label: 'Reset Play Time',
        icon: 'history',
        run: env.resetPlaytime,
      })
    }
    items.push({
      id: 'uninstall',
      label: 'Uninstall',
      icon: 'trash',
      tone: 'danger',
      divider: true,
      run: env.uninstall,
    })
  }

  return items
}

/** The actions the game page has no button, link or tab for. */
const GAME_PAGE_ACTIONS = new Set(['update', 'troubleshoot', 'reset-playtime'])

/**
 * The game page's `...` menu.  Play, Favorite, Pin, Play Next, Uninstall and
 * Open in RomM are buttons on the page and Saves and Achievements are its tabs,
 * so the menu holds only what is left.
 */
export function gamePageActions(rom: Rom, env: GameActionEnv): GameActionItem[] {
  return gameActions(rom, env)
    .filter((item) => GAME_PAGE_ACTIONS.has(item.id))
    .map((item, index) => (index === 0 ? { ...item, divider: false } : item))
}
