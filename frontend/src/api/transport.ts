/**
 * Tauri transport for the Rust core (Phase 5 of #264).
 *
 * `request()` asks this module first.  A mapped route is answered by a Rust
 * command; the rest (uploads, whose body is the file) returns
 * `{ handled: false }` and goes over HTTP to the app's own loopback server.
 * `docs/rewrite-parity.md` has a row for each route.
 */
import { isTauri } from '@/lib/tauri'
import { machineRoute } from './machine'

export class TransportError extends Error {
  readonly status: number
  readonly payload: Record<string, unknown>

  constructor(message: string, status = 0, payload: Record<string, unknown> = {}) {
    super(message)
    this.name = 'TransportError'
    this.status = status
    this.payload = payload
  }
}

export interface CommandRoute {
  command: string
  args: Record<string, unknown>
}

function invocation(command: string, args: Record<string, unknown>): CommandRoute {
  return { command, args }
}

/** Query parameters as they came: a key may repeat. */
function pairs(url: URL): string[][] {
  return Array.from(url.searchParams)
}

/** Query parameters as an object, repeated `platform_ids` kept as a list. */
function musicQuery(url: URL): Record<string, unknown> {
  const out: Record<string, unknown> = {}
  for (const key of Array.from(new Set(url.searchParams.keys()))) {
    if (key === 'platform_ids') out[key] = url.searchParams.getAll(key)
    else out[key] = url.searchParams.getAll(key).slice(-1)[0] ?? ''
  }
  return out
}

/** Emulation writes that hand their body to one command. */
const EMULATION_WRITES: Record<string, string> = {
  '/api/emulation/cores/install': 'core_emulation_core_install',
  '/api/emulation/cores/uninstall': 'core_emulation_core_uninstall',
  '/api/emulation/install': 'core_emulation_install',
  '/api/emulation/uninstall': 'core_emulation_uninstall',
  '/api/emulation/update': 'core_emulation_update',
  '/api/emulation/cheevos/login': 'core_emulation_cheevos_login',
  '/api/emulation/cheevos/logout': 'core_emulation_cheevos_logout',
}

/** One game's saves and states, by method and the path after its id. */
const GAME_SAVES: Record<string, string> = {
  'GET saves': 'core_rom_saves',
  'GET saves/channels': 'core_save_channels',
  'POST saves/bind': 'core_save_bind',
  'POST saves/restore': 'core_save_restore',
  'POST saves/slot': 'core_save_slot',
  'POST saves/slots': 'core_save_slot_create',
  'POST saves/snapshots': 'core_save_snapshot',
  'POST saves/upload': 'core_save_upload',
  'GET states': 'core_rom_states',
  'POST states/clear': 'core_states_clear',
  'POST states/upload': 'core_state_upload',
}

/**
 * Map a request to its Rust command, or `null` to leave it on HTTP.
 * Exported for the transport contract test.
 */
export function routeToCommand(
  method: string,
  pathWithQuery: string,
  body?: unknown,
): CommandRoute | null {
  const url = new URL(pathWithQuery, 'http://rommarcade.local')
  const path = url.pathname
  const upper = method.toUpperCase()
  if (upper === 'GET' && path === '/api/log') {
    const parsed = Number.parseInt(url.searchParams.get('lines') ?? '200', 10)
    return invocation('core_log_tail', { lines: Number.isFinite(parsed) ? parsed : 200 })
  }
  if (upper === 'GET' && path === '/api/config') {
    const fresh = url.searchParams.get('fresh')
    return invocation('core_config_get', {
      ...(fresh === '1' || fresh === 'true' ? { fresh: true } : {}),
    })
  }
  // `/api/lock/*` is the same family under its new name.
  const lockRoute = path.match(/^\/api\/(?:kiosk|lock)(?:\/(unlock|lock|enable|disable|pin))?$/)
  if (lockRoute) {
    const action = lockRoute[1]
    if (upper === 'GET' && !action) return invocation('core_lock_status', {})
    if (upper === 'POST' && action === 'lock') return invocation('core_lock_relock', {})
    if (upper === 'POST' && action) {
      const command = action === 'pin' ? 'core_lock_set_pin' : `core_lock_${action}`
      return invocation(command, { body: body ?? {} })
    }
  }
  if (upper === 'GET' && path === '/api/debug') {
    return invocation('core_debug', {})
  }
  if (upper === 'GET' && path === '/api/status') {
    const fresh = (url.searchParams.get('fresh') ?? '').toLowerCase()
    return invocation('core_status', { fresh: ['1', 'true', 'yes'].includes(fresh) })
  }
  if (upper === 'GET' && path === '/api/game-session') return invocation('core_game_session', {})
  if (upper === 'POST' && path === '/api/play') return invocation('core_play', { body: body ?? {} })
  if (upper === 'POST' && path === '/api/play/stop') return invocation('core_play_stop', {})
  if (upper === 'GET' && path === '/api/displays') {
    return invocation('core_displays', {})
  }
  if (upper === 'GET' && path === '/api/controllers') {
    const freshParam = (url.searchParams.get('fresh') ?? '').toLowerCase()
    return invocation('core_controllers', {
      fresh: ['1', 'true', 'yes'].includes(freshParam),
    })
  }
  const windowActionRoute = path.match(/^\/api\/window\/(minimize|maximize|close|drag)$/)
  if (upper === 'POST' && windowActionRoute) {
    return invocation('core_window_action', {
      action: windowActionRoute[1] ?? '',
      body: body ?? {},
    })
  }
  if (upper === 'POST' && path === '/api/window/fullscreen') {
    return invocation('core_window_fullscreen', { body: body ?? {} })
  }
  if (upper === 'GET' && path === '/api/music') {
    const freshParam = (url.searchParams.get('fresh') ?? '').toLowerCase()
    return invocation('core_music_home', {
      fresh: ['1', 'true', 'yes'].includes(freshParam),
    })
  }
  if (upper === 'GET' && path === '/api/music/games') {
    return invocation('core_music_games', { params: musicQuery(url) })
  }
  const musicFacetRoute = path.match(/^\/api\/music\/facets\/([a-z-]+)$/)
  if (upper === 'GET' && musicFacetRoute) {
    return invocation('core_music_facets', {
      kind: decodeURIComponent(musicFacetRoute[1] ?? ''),
      params: musicQuery(url),
    })
  }
  if (upper === 'GET' && path === '/api/music/tracks') {
    return invocation('core_music_tracks', { params: musicQuery(url) })
  }
  if (upper === 'GET' && path === '/api/music/favorites') {
    return invocation('core_music_favorites', { params: musicQuery(url) })
  }
  const playlistTracksRoute = path.match(/^\/api\/music\/playlists\/(\d+)\/tracks$/)
  if (upper === 'GET' && playlistTracksRoute) {
    return invocation('core_music_playlist_tracks', {
      playlist: Number(playlistTracksRoute[1]),
      params: musicQuery(url),
    })
  }
  const soundtracksRoute = path.match(/^\/api\/roms\/(\d+)\/soundtracks$/)
  if (soundtracksRoute) {
    const rom = Number(soundtracksRoute[1])
    if (upper === 'GET') return invocation('core_rom_soundtracks', { rom })
    if (upper === 'POST') return invocation('core_rom_soundtrack_upload', { rom, body: body ?? {} })
  }
  const retagRoute = path.match(/^\/api\/roms\/(\d+)\/soundtracks\/retag$/)
  if (upper === 'POST' && retagRoute) {
    return invocation('core_rom_soundtracks_retag', { rom: Number(retagRoute[1]), body: body ?? {} })
  }
  const soundtrackRoute = path.match(/^\/api\/roms\/(\d+)\/soundtracks\/(\d+)$/)
  if (upper === 'DELETE' && soundtrackRoute) {
    return invocation('core_rom_soundtrack_delete', {
      rom: Number(soundtrackRoute[1]),
      file: Number(soundtrackRoute[2]),
    })
  }
  if (upper === 'GET' && path === '/api/update') return invocation('core_update_get', {})
  if (upper === 'POST' && path === '/api/update/check') {
    return invocation('core_update_check', { body: body ?? {} })
  }
  if (upper === 'POST' && path === '/api/update/install') {
    return invocation('core_update_install', {})
  }
  if (upper === 'POST' && path === '/api/update/dismiss') {
    const version = (body as { version?: unknown } | undefined)?.version
    return invocation('core_update_dismiss', { version: String(version ?? '') })
  }
  if (path === '/api/player') {
    if (upper === 'GET') return invocation('core_player_get', {})
    if (upper === 'POST') return invocation('core_player_update', { body: body ?? {} })
  }
  if (upper === 'GET' && path === '/api/player/command') {
    return invocation('core_player_command', {})
  }
  if (upper === 'GET' && path === '/api/music/playlists') {
    return invocation('core_music_playlists', {})
  }
  if (upper === 'POST' && path === '/api/music/favorite') {
    return invocation('core_music_favorite', { body: body ?? {} })
  }
  if (upper === 'GET' && path === '/api/deeplink') {
    return invocation('core_deeplink_get', {})
  }
  if (upper === 'POST' && path === '/api/deeplink') {
    return invocation('core_deeplink_push', { body: body ?? {} })
  }
  const toolRoute = path.match(/^\/api\/roms\/(\d+)\/(troubleshoot|highscores|patch)$/)
  if (toolRoute && upper === (toolRoute[2] === 'patch' ? 'POST' : 'GET')) {
    const rom = Number(toolRoute[1])
    return invocation(`core_rom_${toolRoute[2]}`, toolRoute[2] === 'patch' ? { rom, body: body ?? {} } : { rom })
  }
  if (upper === 'GET' && path === '/api/highscores/status') {
    return invocation('core_highscores_status', {})
  }
  if (upper === 'GET' && path === '/api/pulse') {
    return invocation('core_pulse', {})
  }
  if (upper === 'GET' && path === '/api/downloads') {
    return invocation('core_downloads_list', {})
  }
  if (upper === 'POST' && path === '/api/downloads/clear') {
    return invocation('core_downloads_clear', {})
  }
  const cancelRoute = path.match(/^\/api\/downloads\/([A-Za-z0-9_-]+)\/cancel$/)
  if (upper === 'POST' && cancelRoute) {
    return invocation('core_downloads_cancel', { jobId: cancelRoute[1] ?? '' })
  }
  if (upper === 'POST' && path === '/api/install') {
    return invocation('core_install', { body: body ?? {} })
  }
  const uninstallRoute = path.match(/^\/api\/installs\/(\d+)\/uninstall$/)
  if (upper === 'POST' && uninstallRoute) {
    return invocation('core_uninstall', { rom: Number(uninstallRoute[1] ?? '') })
  }
  if (upper === 'POST' && path === '/api/bios') {
    return invocation('core_bios_fetch', { body: body ?? {} })
  }
  const savesRoute = path.match(/^\/api\/roms\/(\d+)\/(saves|states)(?:\/([a-z]+))?$/)
  if (savesRoute) {
    const [, rom, kind, action = ''] = savesRoute
    const command = GAME_SAVES[`${upper} ${kind}${action && `/${action}`}`]
    if (command === 'core_save_channels') {
      return invocation(command, { rom: Number(rom), query: [...url.searchParams.entries()] })
    }
    if (command && (upper === 'GET' || command === 'core_states_clear')) {
      return invocation(command, { rom: Number(rom) })
    }
    if (command) return invocation(command, { rom: Number(rom), body: body ?? {} })
  }
  const stateRoute = path.match(/^\/api\/roms\/(\d+)\/states\/(\d+)\/(download|play)$/)
  if (upper === 'POST' && stateRoute) {
    return invocation(`core_state_${stateRoute[3]}`, { rom: Number(stateRoute[1]), state: Number(stateRoute[2]) })
  }
  const assetsRoute = path.match(/^\/api\/(saves|states)\/delete$/)
  if (upper === 'POST' && assetsRoute) {
    return invocation('core_assets_delete', { kind: assetsRoute[1], body: body ?? {} })
  }
  const saveRoute = path.match(/^\/api\/saves\/(\d+)\/(favorite|rename|visibility|delete|labels)$/)
  if (upper === 'POST' && saveRoute) {
    return invocation('core_save_change', { save: Number(saveRoute[1]), action: saveRoute[2], body: body ?? {} })
  }
  if (upper === 'PUT' && path === '/api/config') {
    return invocation('core_config_save', { body: body ?? {} })
  }
  if (upper === 'GET' && path === '/api/search') {
    return invocation('core_search', { query: [...url.searchParams.entries()] })
  }
  const localBiosRoute = path.match(/^\/api\/bios\/local\/(\d+)$/)
  if (upper === 'GET' && localBiosRoute) {
    return invocation('core_bios_local', { platform: Number(localBiosRoute[1] ?? '') })
  }
  if (upper === 'POST' && path === '/api/bios/local/upload') {
    return invocation('core_bios_local_upload', { body: body ?? {} })
  }
  if (upper === 'POST' && path === '/api/bios/local/delete') {
    return invocation('core_bios_local_delete', { body: body ?? {} })
  }
  if (upper === 'POST' && path === '/api/bios/repair') {
    return invocation('core_bios_repair', { body: body ?? {} })
  }
  if (upper === 'POST' && path === '/api/firmware/upload') {
    return invocation('core_firmware_upload', { body: body ?? {} })
  }
  const firmwareRoute = path.match(/^\/api\/firmware\/(\d+)$/)
  if (upper === 'GET' && firmwareRoute) {
    return invocation('core_firmware', { platform: Number(firmwareRoute[1] ?? '') })
  }
  const firmwareDeleteRoute = path.match(/^\/api\/firmware\/(\d+)\/delete$/)
  if (upper === 'POST' && firmwareDeleteRoute) {
    return invocation('core_firmware_delete', {
      firmware: Number(firmwareDeleteRoute[1] ?? ''),
    })
  }
  if (upper === 'POST' && path === '/api/soundtracks/inspect') {
    return invocation('core_soundtrack_inspect', { body: body ?? {} })
  }
  if (upper === 'POST' && path === '/api/config/test') {
    return invocation('core_config_test', { body: body ?? {} })
  }
  if (upper === 'GET' && path === '/api/servers') {
    return invocation('core_servers_list', {})
  }
  if (upper === 'POST' && path === '/api/servers') {
    return invocation('core_servers_add', { body: body ?? {} })
  }
  const serverRoute = path.match(/^\/api\/servers\/([A-Za-z0-9_-]+)(\/activate)?$/)
  if (serverRoute) {
    const id = decodeURIComponent(serverRoute[1] ?? '')
    if (upper === 'DELETE' && !serverRoute[2]) {
      return invocation('core_servers_remove', { id })
    }
    if (upper === 'POST' && serverRoute[2]) {
      return invocation('core_servers_activate', { id })
    }
  }
  if (upper === 'POST' && path === '/api/accounts') {
    return invocation('core_account_add', { body: body ?? {} })
  }
  const accountRoute = path.match(/^\/api\/accounts\/(\d+)(\/use)?$/)
  if (accountRoute) {
    const id = Number(accountRoute[1])
    if (upper === 'POST' && accountRoute[2]) return invocation('core_account_use', { id })
    if (upper === 'DELETE' && !accountRoute[2]) return invocation('core_account_remove', { id })
  }
  if (upper === 'POST' && path === '/api/config/pair/start') {
    return invocation('core_pair_start', { body: body ?? {} })
  }
  if (upper === 'POST' && path === '/api/config/pair/poll') {
    return invocation('core_pair_poll', { body: body ?? {} })
  }
  if (upper === 'GET' && path === '/api/server/permissions') {
    return invocation('core_server_permissions', {})
  }
  if (upper === 'POST' && path === '/api/link/open') {
    return invocation('core_link_open', { manage: Boolean((body as { manage?: boolean } | undefined)?.manage) })
  }
  if (upper === 'GET' && path === '/api/arcades') {
    return invocation('core_arcades', {})
  }
  const arcadeRoute = path.match(/^\/api\/arcades\/(send|pending|approve|deny|select|forget|link|manage)$/)
  if (upper === 'POST' && arcadeRoute) {
    return invocation(`core_arcade_${arcadeRoute[1]}`, { body: body ?? {} })
  }
  if (upper === 'GET' && path === '/api/requests') return invocation('core_requests', {})
  const storeTheme = path.match(/^\/api\/theme-store\/([\w.-]+)$/)
  if (storeTheme && upper === 'POST') return invocation('core_theme_install', { id: storeTheme[1] })
  if (storeTheme && upper === 'DELETE') return invocation('core_theme_remove', { id: storeTheme[1] })
  if (upper === 'POST' && path === '/api/page-settings') {
    const settings = (body as { settings?: unknown } | undefined)?.settings
    return invocation('core_page_settings_save', { settings: settings ?? {} })
  }
  if (upper === 'GET' && path === '/api/screenscraper') return invocation('core_screenscraper', {})
  if (upper === 'GET' && path === '/api/phones') return invocation('core_phones', {})
  const phoneRoute = path.match(/^\/api\/phones\/([^/]+)$/)
  if (upper === 'DELETE' && phoneRoute) {
    return invocation('core_phone_forget', { id: decodeURIComponent(phoneRoute[1] ?? '') })
  }
  if (upper === 'GET' && path === '/api/link') {
    return invocation('core_link_status', {})
  }
  if (upper === 'POST' && path === '/api/link/close') {
    return invocation('core_link_close', {})
  }
  if (upper === 'GET' && path === '/api/emulation') {
    return invocation('core_emulation_status', {})
  }
  if (upper === 'GET' && path === '/api/emulation/layout') {
    return invocation('core_emulation_layout', {})
  }
  if (upper === 'PUT' && path === '/api/emulation/layout') {
    return invocation('core_emulation_layout_set', { body: body ?? {} })
  }
  const achievementsRoute = path.match(/^\/api\/roms\/(\d+)\/achievements$/)
  if (upper === 'GET' && achievementsRoute) {
    const fresh = ['1', 'true', 'yes'].includes((url.searchParams.get('fresh') ?? '').toLowerCase())
    return invocation('core_rom_achievements', { rom: Number(achievementsRoute[1] ?? ''), fresh })
  }
  if (upper === 'GET' && path === '/api/favorites') {
    const fresh = ['1', 'true', 'yes'].includes((url.searchParams.get('fresh') ?? '').toLowerCase())
    return invocation('core_favorites', { fresh })
  }
  const favoriteRoute = path.match(/^\/api\/roms\/(\d+)\/favorite$/)
  if (upper === 'POST' && favoriteRoute) {
    return invocation('core_set_favorite', { rom: Number(favoriteRoute[1] ?? ''), body: body ?? {} })
  }
  if (upper === 'GET' && path === '/api/collections') {
    const fresh = ['1', 'true', 'yes'].includes((url.searchParams.get('fresh') ?? '').toLowerCase())
    return invocation('core_collections', { fresh })
  }
  if (upper === 'POST' && path === '/api/collections') {
    return invocation('core_collection_create', { body: body ?? {} })
  }
  if (upper === 'GET' && path === '/api/collections/virtual') {
    return invocation('core_virtual_collections', {
      kind: url.searchParams.get('type') ?? '',
    })
  }
  if (upper === 'GET' && path === '/api/collections/virtual/roms') {
    return invocation('core_virtual_collection_roms', { query: pairs(url) })
  }
  const collectionRomsRoute = path.match(/^\/api\/collections\/(\d+)\/roms$/)
  if (collectionRomsRoute) {
    const id = Number(collectionRomsRoute[1] ?? '')
    if (upper === 'GET') {
      return invocation('core_collection_roms', { id, query: pairs(url) })
    }
    if (upper === 'POST') {
      return invocation('core_collection_roms_add', { id, body: body ?? {} })
    }
    if (upper === 'DELETE') {
      return invocation('core_collection_roms_remove', { id, body: body ?? {} })
    }
  }
  const collectionRoute = path.match(/^\/api\/collections\/(\d+)$/)
  if (collectionRoute) {
    const id = Number(collectionRoute[1] ?? '')
    if (upper === 'GET') {
      return invocation('core_collection_get', { id })
    }
    if (upper === 'PUT') {
      return invocation('core_collection_update', { id, body: body ?? {} })
    }
    if (upper === 'DELETE') {
      return invocation('core_collection_delete', { id })
    }
  }
  if (upper === 'GET' && path === '/api/play-next') {
    const fresh = ['1', 'true', 'yes'].includes((url.searchParams.get('fresh') ?? '').toLowerCase())
    return invocation('core_play_next', { fresh })
  }
  const playNextRoute = path.match(/^\/api\/roms\/(\d+)\/play-next$/)
  if (upper === 'POST' && playNextRoute) {
    return invocation('core_set_play_next', {
      rom: Number(playNextRoute[1] ?? ''),
      body: body ?? {},
    })
  }
  const similarRoute = path.match(/^\/api\/roms\/(\d+)\/similar$/)
  if (upper === 'GET' && similarRoute) {
    const fresh = (url.searchParams.get('fresh') ?? '').toLowerCase()
    return invocation('core_rom_similar', {
      rom: Number(similarRoute[1] ?? ''),
      ...(fresh === '1' || fresh === 'true' || fresh === 'yes' ? { fresh: true } : {}),
    })
  }
  const mediaRoute = path.match(/^\/api\/roms\/(\d+)\/media$/)
  if (upper === 'GET' && mediaRoute) {
    const fresh = (url.searchParams.get('fresh') ?? '').toLowerCase()
    return invocation('core_rom_media', {
      rom: Number(mediaRoute[1] ?? ''),
      ...(fresh === '1' || fresh === 'true' || fresh === 'yes' ? { fresh: true } : {}),
    })
  }
  const rescanRoute = path.match(/^\/api\/roms\/(\d+)\/rescan$/)
  if (upper === 'POST' && rescanRoute) {
    return invocation('core_rom_rescan', { rom: Number(rescanRoute[1] ?? '') })
  }
  const docUploadRoute = path.match(/^\/api\/roms\/(\d+)\/media\/(manual|walkthrough)\/upload$/)
  if (upper === 'POST' && docUploadRoute) {
    return invocation('core_rom_doc_upload', {
      rom: Number(docUploadRoute[1] ?? ''),
      category: docUploadRoute[2] ?? 'manual',
      body: body ?? {},
    })
  }
  const gamefaqsRoute = path.match(/^\/api\/roms\/(\d+)\/media\/walkthrough\/gamefaqs$/)
  if (upper === 'POST' && gamefaqsRoute) {
    return invocation('core_rom_gamefaqs', {
      rom: Number(gamefaqsRoute[1] ?? ''),
      body: body ?? {},
    })
  }
  const docDeleteRoute = path.match(/^\/api\/roms\/(\d+)\/media\/doc\/delete$/)
  if (upper === 'POST' && docDeleteRoute) {
    return invocation('core_rom_doc_delete', {
      rom: Number(docDeleteRoute[1] ?? ''),
      body: body ?? {},
    })
  }
  const manualRedownloadRoute = path.match(/^\/api\/roms\/(\d+)\/media\/manual\/redownload$/)
  if (upper === 'POST' && manualRedownloadRoute) {
    return invocation('core_rom_manual_redownload', {
      rom: Number(manualRedownloadRoute[1] ?? ''),
    })
  }
  const scrapedManualRoute = path.match(/^\/api\/media\/(\d+)\/manual$/)
  if (upper === 'DELETE' && scrapedManualRoute) {
    return invocation('core_rom_manual_delete', { rom: Number(scrapedManualRoute[1] ?? '') })
  }
  const screenshotUploadRoute = path.match(/^\/api\/roms\/(\d+)\/media\/screenshot\/upload$/)
  if (upper === 'POST' && screenshotUploadRoute) {
    return invocation('core_rom_screenshot_upload', {
      rom: Number(screenshotUploadRoute[1] ?? ''),
      body: body ?? {},
    })
  }
  const screenshotDeleteRoute = path.match(/^\/api\/roms\/(\d+)\/media\/screenshot\/(\d+)$/)
  if (upper === 'DELETE' && screenshotDeleteRoute) {
    return invocation('core_rom_screenshot_delete', {
      rom: Number(screenshotDeleteRoute[1] ?? ''),
      screenshot: Number(screenshotDeleteRoute[2] ?? ''),
    })
  }
  const fileDeleteRoute = path.match(/^\/api\/roms\/(\d+)\/files\/(\d+)$/)
  if (upper === 'DELETE' && fileDeleteRoute) {
    return invocation('core_rom_file_delete', {
      rom: Number(fileDeleteRoute[1] ?? ''),
      file: Number(fileDeleteRoute[2] ?? ''),
    })
  }
  const igdbRoute = path.match(/^\/api\/roms\/by-igdb\/(\d+)$/)
  if (upper === 'GET' && igdbRoute) {
    return invocation('core_rom_by_igdb', { igdb: Number(igdbRoute[1] ?? '') })
  }
  const taskRoute = path.match(/^\/api\/tasks\/([\w-]+)$/)
  if (upper === 'GET' && taskRoute) {
    return invocation('core_task', { id: taskRoute[1] ?? '' })
  }
  if (upper === 'GET' && path === '/api/platforms/supported') {
    return invocation('core_supported_platforms', {})
  }
  if (path === '/api/platforms') {
    if (upper === 'GET') {
      const all = ['1', 'true', 'yes'].includes((url.searchParams.get('all') ?? '').toLowerCase())
      return invocation(all ? 'core_platforms_all' : 'core_platforms', {})
    }
    if (upper === 'POST') return invocation('core_platform_add', { body: body ?? {} })
  }
  const uploadCheckRoute = path.match(/^\/api\/platforms\/([^/]+)\/upload$/)
  if (upper === 'GET' && uploadCheckRoute) {
    return invocation('core_upload_check', {
      platform: decodeURIComponent(uploadCheckRoute[1] ?? ''),
      name: url.searchParams.get('name') ?? '',
      size: Number(url.searchParams.get('size')) || 0,
    })
  }
  if (path === '/api/library') {
    if (upper === 'GET') return invocation('core_library', {})
    if (upper === 'POST') return invocation('core_library_save', { body: body ?? {} })
  }
  const romRoute = path.match(/^\/api\/roms\/(\d+)$/)
  if (upper === 'GET' && romRoute) {
    return invocation('core_rom', { rom: Number(romRoute[1] ?? '') })
  }
  if (upper === 'GET' && path === '/api/installs') {
    return invocation('core_installs', {})
  }
  if (upper === 'POST' && path === '/api/installs/repair') {
    return invocation('core_installs_repair', {})
  }
  const playtimeRoute = path.match(/^\/api\/roms\/(\d+)\/playtime(\/reset)?$/)
  if (playtimeRoute) {
    const rom = Number(playtimeRoute[1] ?? '')
    if (playtimeRoute[2] && upper === 'POST') {
      return invocation('core_rom_playtime_reset', { rom })
    }
    if (!playtimeRoute[2] && upper === 'GET') {
      return invocation('core_rom_playtime', { rom })
    }
  }
  if (upper === 'GET' && path === '/api/roms') {
    return invocation('core_roms', { query: pairs(url) })
  }
  if (upper === 'GET' && path === '/api/genre-shelves') {
    return invocation('core_genre_shelves', { query: pairs(url) })
  }
  if (upper === 'GET' && path === '/api/library/read') {
    return invocation('core_library_read', {})
  }
  if (upper === 'GET' && path === '/api/library/progress') {
    return invocation('core_library_progress', {})
  }
  if (upper === 'POST' && path === '/api/library/refresh') {
    return invocation('core_library_refresh', {})
  }
  if (upper === 'GET' && path === '/api/genres') {
    return invocation('core_genres', { query: pairs(url) })
  }
  if (upper === 'GET' && path === '/api/history') {
    return invocation('core_history', {})
  }
  if (upper === 'GET' && path === '/api/achievements') {
    const fresh = ['1', 'true', 'yes'].includes((url.searchParams.get('fresh') ?? '').toLowerCase())
    return invocation('core_achievements', { fresh })
  }
  const notesRoute = path.match(/^\/api\/roms\/(\d+)\/notes(?:\/(\d+))?$/)
  if (notesRoute) {
    const rom = Number(notesRoute[1] ?? '')
    const hasNote = notesRoute[2] !== undefined
    const noteId = hasNote ? Number(notesRoute[2]) : 0
    if (!hasNote && upper === 'GET') {
      const fresh = ['1', 'true', 'yes'].includes((url.searchParams.get('fresh') ?? '').toLowerCase())
      return invocation('core_rom_notes', { rom, fresh })
    }
    if (!hasNote && upper === 'POST') {
      return invocation('core_rom_note_save', { rom, body: body ?? {} })
    }
    if (hasNote && upper === 'PUT') {
      return invocation('core_rom_note_save', { rom, note: noteId, body: body ?? {} })
    }
    if (hasNote && upper === 'DELETE') {
      return invocation('core_rom_note_delete', { rom, note: noteId })
    }
  }
  if (upper === 'GET' && path === '/api/emulation/launch-plan') {
    return invocation('core_emulation_launch_plan', {
      args: {
        platform: url.searchParams.get('platform') ?? '',
        rom_path: url.searchParams.get('rom_path') ?? '',
        emulator: url.searchParams.get('emulator') ?? '',
        core: url.searchParams.get('core') ?? '',
      },
    })
  }
  if (upper === 'GET' && path === '/api/emulation/emulators') {
    return invocation('core_emulation_emulators', {
      platform: url.searchParams.get('platform') ?? '',
    })
  }
  if (upper === 'GET' && path === '/api/emulation/input') {
    return invocation('core_emulation_input', {
      platform: url.searchParams.get('platform') ?? '',
    })
  }
  if (upper === 'POST' && path === '/api/emulation/input') {
    return invocation('core_emulation_prepare_input', { body: body ?? {} })
  }
  if (upper === 'GET' && path === '/api/emulation/bios') {
    return invocation('core_emulation_bios', {
      platform: url.searchParams.get('platform') ?? '',
      emulator: url.searchParams.get('emulator') ?? '',
    })
  }
  if (upper === 'GET' && path === '/api/emulation/saves') {
    const yes = (key: string) =>
      ['1', 'true', 'yes'].includes((url.searchParams.get(key) ?? '').toLowerCase())
    return invocation('core_emulation_saves', {
      platform: url.searchParams.get('platform') ?? '',
      emulator: url.searchParams.get('emulator') ?? '',
      checksum: yes('checksum'),
      include_missing: yes('include_missing'),
    })
  }
  if (upper === 'GET' && path === '/api/emulation/configs') {
    const args: Record<string, string> = {}
    for (const key of ['emulator', 'platform', 'device', 'q', 'limit']) {
      const value = url.searchParams.get(key)
      if (value !== null && value !== '') args[key] = value
    }
    return invocation('core_emulation_configs', { args })
  }
  const configRoute = path.match(/^\/api\/emulation\/configs\/([^/]+)$/)
  if (upper === 'GET' && configRoute) {
    return invocation('core_emulation_config', { slug: decodeURIComponent(configRoute[1] ?? '') })
  }
  const emulatorRoute = path.match(/^\/api\/emulation\/platform\/([^/]+)\/emulator$/)
  if (upper === 'POST' && emulatorRoute) {
    return invocation('core_emulation_choose_emulator', {
      platform: decodeURIComponent(emulatorRoute[1] ?? ''),
      body: body ?? {},
    })
  }
  const emulationPlatformRoute = path.match(/^\/api\/emulation\/platform\/([^/]+)$/)
  if (upper === 'GET' && emulationPlatformRoute) {
    return invocation('core_emulation_platform', {
      platform: decodeURIComponent(emulationPlatformRoute[1] ?? ''),
    })
  }
  if (upper === 'GET' && path === '/api/emulation/cores') {
    return invocation('core_emulation_cores', {
      platform: url.searchParams.get('platform') ?? '',
      emulator: url.searchParams.get('emulator') ?? '',
    })
  }
  if (upper === 'GET' && path === '/api/emulation/jobs') {
    return invocation('core_emulation_jobs', {
      limit: Number.parseInt(url.searchParams.get('limit') ?? '', 10) || 25,
    })
  }
  const jobRoute = path.match(/^\/api\/emulation\/jobs\/([A-Za-z0-9_-]+)$/)
  if (upper === 'GET' && jobRoute) {
    return invocation('core_emulation_job', { id: jobRoute[1] ?? '' })
  }
  if (upper === 'GET' && path === '/api/emulation/updates') {
    const force = (url.searchParams.get('force') ?? '').toLowerCase()
    return invocation('core_emulation_updates', { force: ['1', 'true', 'yes'].includes(force) })
  }
  if (upper === 'GET' && path === '/api/emulation/cheevos') {
    return invocation('core_emulation_cheevos', {})
  }
  if (upper === 'POST' && path === '/api/emulation/updates/check') {
    return invocation('core_emulation_updates_check', {})
  }
  const emulationWrite = upper === 'POST' ? EMULATION_WRITES[path] : undefined
  if (emulationWrite) return invocation(emulationWrite, { body: body ?? {} })
  return null
}

export interface RoutedResult {
  handled: boolean
  payload?: unknown
}

/** Invoke a mapped command, or report that HTTP should serve the request. */
export async function invokeRoute(
  method: string,
  pathWithQuery: string,
  body?: unknown,
): Promise<RoutedResult> {
  if (!isTauri()) return { handled: false }
  const route = routeToCommand(method, pathWithQuery, body)
  if (!route) return { handled: false }
  const { invoke } = await import('@tauri-apps/api/core')
  try {
    const payload = await machineRoute((command, args) => invoke<unknown>(command, args), route)
    return { handled: true, payload }
  } catch (error) {
    if (error && typeof error === 'object' && 'error' in error) {
      const raw = error as Record<string, unknown>
      const status = typeof raw.status === 'number' ? raw.status : 0
      throw new TransportError(String(raw.error || 'Request failed'), status, raw)
    }
    throw new TransportError(
      typeof error === 'string' ? error : 'The RomMArcade service did not answer.',
      0,
    )
  }
}
