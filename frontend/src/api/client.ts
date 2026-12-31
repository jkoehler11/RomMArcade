import { endLoading, beginLoading } from '@/lib/loading'
import { invokeRoute, TransportError } from './transport'

export class ApiError extends Error {
  readonly status: number
  readonly payload: Record<string, unknown>
  readonly kiosk: boolean

  constructor(message: string, status = 0, payload: Record<string, unknown> = {}) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.payload = payload
    this.kiosk = Boolean(payload.kiosk)
  }

  /** A number this body may or may not carry, read once and typed. */
  private count(field: string): number | undefined {
    const value = this.payload?.[field]
    return typeof value === 'number' && Number.isFinite(value) ? value : undefined
  }

  /** Tries left after a wrong PIN; absent on the lockout body, by design. */
  get attemptsLeft(): number | undefined {
    return this.count('attempts_left')
  }

  /** Seconds until the field may be tried again; the only clock there is. */
  get retryAfter(): number | undefined {
    return this.count('retry_after')
  }
}

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'DELETE'
  body?: unknown
  timeout?: number
  /** Show the whole-screen loading curtain for this call. */
  loading?: boolean
  signal?: AbortSignal
  headers?: Record<string, string>
  /** Send `body` as-is (a File or Blob) instead of JSON: used for BIOS uploads. */
  binary?: boolean
}

/**
 * The one fetch wrapper for the local service.
 *
 * It always reads the body as text first so a service that answers an HTML
 * error page (or an empty 204) still produces a readable ApiError instead of
 * a JSON parse crash.  `cache: "no-store"` is deliberate: the local service
 * owns live filesystem state and a stale answer is a lie about this machine.
 */
export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), options.timeout ?? 30_000)
  if (options.loading) beginLoading()
  try {
    if (!options.binary) {
      try {
        const routed = await invokeRoute(options.method ?? 'GET', path, options.body)
        if (routed.handled) return routed.payload as T
      } catch (error) {
        if (error instanceof TransportError) throw new ApiError(error.message, error.status, error.payload)
        throw error
      }
    }
    const response = await fetch(path, {
      method: options.method ?? 'GET',
      cache: 'no-store',
      headers: {
        ...(options.body !== undefined && !options.binary ? { 'Content-Type': 'application/json' } : {}),
        ...options.headers,
      },
      body:
        options.body === undefined
          ? undefined
          : options.binary
            ? (options.body as BodyInit)
            : JSON.stringify(options.body),
      signal: options.signal ?? controller.signal,
    })
    const text = await response.text()
    let payload: unknown = null
    if (text) {
      try {
        payload = JSON.parse(text)
      } catch {
        payload = { error: text }
      }
    }
    if (!response.ok) {
      const body = (payload && typeof payload === 'object' ? payload : {}) as Record<string, unknown>
      throw new ApiError(String(body.error || `Request failed (${response.status})`), response.status, body)
    }
    return payload as T
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') {
      throw new ApiError('The RomMArcade service did not answer in time.', 0)
    }
    throw error
  } finally {
    clearTimeout(timer)
    if (options.loading) endLoading()
  }
}

/** Build a query string, dropping empty values and repeating arrays. */
export function queryString(params: Record<string, unknown> = {}): string {
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value === null || value === undefined || value === '') continue
    if (Array.isArray(value)) {
      for (const item of value) query.append(key, String(item))
    } else {
      query.set(key, String(value))
    }
  }
  return query.toString()
}

type Options = Omit<RequestOptions, 'body' | 'method'>

export const api = {
  // signal lets boot cancel a request it has stopped waiting for - a stale
  // answer arriving after the deadline must not hold a connection open.
  status: (options?: import('./client').RequestOptions, fresh = false) =>
    request<import('./types').Status>(`/api/status${fresh ? '?fresh=1' : ''}`, options),
  update: () => request<{ update: import('./types').UpdateInfo }>('/api/update'),
  checkUpdate: (force = true) =>
    request<{ update: import('./types').UpdateInfo }>('/api/update/check', {
      method: 'POST',
      body: { force: Boolean(force) },
      timeout: 45_000,
    }),
  installUpdate: () =>
    request<{ update: import('./types').UpdateInfo }>('/api/update/install', {
      method: 'POST',
      body: {},
      timeout: 30_000,
    }),
  dismissUpdate: (version: string) =>
    request<{ update: import('./types').UpdateInfo }>('/api/update/dismiss', {
      method: 'POST',
      body: { version },
    }),

  config: (options?: import('./client').RequestOptions) =>
    request<import('./types').ConfigResponse>('/api/config', options),
  saveConfig: (body: unknown) =>
    request<import('./types').ConfigSaveResponse>('/api/config', { method: 'PUT', body }),
  highscoreStatus: () =>
    request<import('./types').HighScoreStatus>('/api/highscores/status', { timeout: 30_000 }),
  testServer: (body: unknown) =>
    request<import('./types').ProbeResult>('/api/config/test', { method: 'POST', body, timeout: 40_000 }),
  pairStart: (body: unknown) =>
    request<import('./types').PairStart>('/api/config/pair/start', { method: 'POST', body, timeout: 40_000 }),
  pairPoll: (body: unknown) =>
    request<import('./types').PairPoll>('/api/config/pair/poll', { method: 'POST', body, timeout: 40_000 }),
  serverPermissions: () =>
    request<import('./types').ServerPermissions>('/api/server/permissions', { timeout: 40_000 }),
  arcades: () => request<import('./types').ArcadeList>('/api/arcades'),
  arcadeSend: (body: { url: string }) =>
    request<import('./types').ArcadeSent>('/api/arcades/send', { method: 'POST', body, timeout: 40_000 }),
  arcadePending: (body: Record<string, unknown>) =>
    request<import('./types').ArcadePending>('/api/arcades/pending', { method: 'POST', body, timeout: 40_000 }),
  arcadeApprove: (body: Record<string, unknown>) =>
    request<{ arcade: import('./types').LinkedArcade }>('/api/arcades/approve', { method: 'POST', body, timeout: 40_000 }),
  arcadeDeny: (body: Record<string, unknown>) =>
    request<{ ok: boolean }>('/api/arcades/deny', { method: 'POST', body, timeout: 40_000 }),
  arcadeSelect: (id: string) => request<import('./types').ArcadeList>('/api/arcades/select', { method: 'POST', body: { id } }),
  arcadeForget: (id: string) => request<import('./types').ArcadeList>('/api/arcades/forget', { method: 'POST', body: { id } }),
  /** Link this phone to a machine that is set up already. */
  arcadeLink: (body: { url: string; name: string }) =>
    request<{ arcade: import('./types').LinkedArcade }>('/api/arcades/link', { method: 'POST', body, timeout: 40_000 }),
  /** Ask a linked machine something; `phones.rs` has what it answers to. */
  machine: <T = unknown>(id: string, request_: Record<string, unknown>) =>
    request<T>('/api/arcades/manage', { method: 'POST', body: { id, request: request_ }, timeout: 75_000 }),
  /** Asks RomM now, so it can take as long as RomM does. */
  remoteInstalls: () =>
    request<import('./types').RemoteInstallStatus>('/api/requests', { timeout: 60_000 }),
  /** Asks RomM now, and RomM asks ScreenScraper. */
  screenscraper: () =>
    request<import('./types').ScreenScraperStatus>('/api/screenscraper', { timeout: 60_000 }),
  phones: () => request<{ phones: import('./types').LinkedPhone[] }>('/api/phones'),
  phoneForget: (id: string) =>
    request<{ phones: import('./types').LinkedPhone[] }>(`/api/phones/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  /** `manage` links a phone to this machine as it is, without setting it up. */
  linkOpen: (manage = false) =>
    request<import('./types').LinkOpen>('/api/link/open', { method: 'POST', body: { manage } }),
  linkStatus: () => request<import('./types').LinkStatus>('/api/link'),
  linkClose: () => request<{ ok: boolean }>('/api/link/close', { method: 'POST', body: {} }),
  servers: () => request<{ servers: import('./types').ServerProfile[] }>('/api/servers'),
  addServer: (body: unknown) => request<{ servers: import('./types').ServerProfile[] }>('/api/servers', { method: 'POST', body }),
  activateServer: (id: string) =>
    request<{ server: import('./types').ServerProfile; status?: import('./types').ServerStatus }>(
      `/api/servers/${encodeURIComponent(id)}/activate`,
      { method: 'POST' },
    ),
  addAccount: (auth: import('./types').ServerAuth) => request<unknown>('/api/accounts', { method: 'POST', body: { auth }, timeout: 40_000 }),
  useAccount: (id: number) => request<unknown>(`/api/accounts/${id}/use`, { method: 'POST', timeout: 40_000 }),
  removeAccount: (id: number) => request<unknown>(`/api/accounts/${id}`, { method: 'DELETE' }),
  removeServer: (id: string) =>
    request<{ servers: import('./types').ServerProfile[] }>(`/api/servers/${encodeURIComponent(id)}`, { method: 'DELETE' }),

  platforms: (options: Options & { all?: boolean } = {}) => {
    const suffix = options.all ? '?all=1' : ''
    return request<import('./types').PlatformList>(`/api/platforms${suffix}`, { timeout: 60_000, ...options })
  },
  supportedPlatforms: (options: Options = {}) =>
    request<{ platforms: import('./types').SupportedPlatform[] }>('/api/platforms/supported', {
      timeout: 120_000,
      ...options,
    }),
  addPlatform: (body: unknown) =>
    request<{ platform: import('./types').Platform }>('/api/platforms', { method: 'POST', body, timeout: 180_000 }),

  /**
   * Whether RomM already holds this file name, asked before the browser sends
   * a byte.  RomM refuses a duplicate at `upload/start`, and answering that
   * refusal in the middle of a body is what shows up as a dropped connection.
   */
  checkUpload: (platform: string, name: string, size: number) =>
    request<{
      file: string
      exists: boolean
      scanned?: boolean
      scan_error?: string
      scan_task?: string
    }>(
      `/api/platforms/${encodeURIComponent(platform)}/upload?${queryString({ name, size })}`,
      { timeout: 120_000 },
    ),

  /** Read the whole library from RomM now; a big one on a slow server takes minutes. */
  readLibrary: (options: Options = {}) =>
    request<{ games: number; platforms: number }>('/api/library/read', { timeout: 900_000, ...options }),
  libraryProgress: () =>
    request<{ reading: boolean; read: number; total: number }>('/api/library/progress'),
  roms: (params: Record<string, unknown>, options: Options & { fresh?: boolean } = {}) => {
    const query = queryString({ ...params, ...(options.fresh ? { fresh: 1 } : {}) })
    return request<import('./types').RomList>(`/api/roms?${query}`, { timeout: 60_000, ...options })
  },
  /**
   * Drop the server's library snapshot and rebuild it from RomM.  The header's
   * Refresh button needs this: invalidating the browser's queries alone re-read
   * the same ten-minute-old answer.
   */
  libraryRefresh: () =>
    request<{ ok: boolean; games: number }>('/api/library/refresh', { method: 'POST', timeout: 120_000 }),
  /** The genre labels in the library (optionally of some platforms) and their counts. */
  genres: (params: { platform?: string[] } = {}) =>
    request<import('./types').GenreFacet>(`/api/genres?${queryString(params)}`),
  /** Home rows of one genre each, ordered by what this machine plays. */
  genreShelves: (params: { limit?: number; per?: number } = {}) =>
    request<import('./types').GenreShelves>(`/api/genre-shelves?${queryString(params)}`),
  rom: (id: number, options: Options = {}) =>
    request<{ rom: import('./types').RomDetail }>(`/api/roms/${Number(id)}`, { timeout: 60_000, ...options }),
  romMedia: (id: number, fresh = false) =>
    request<import('./types').MediaResponse>(`/api/roms/${Number(id)}/media${fresh ? '?fresh=1' : ''}`, {
      timeout: 60_000,
    }),
  romSaves: (id: number, options: Options = {}) =>
    request<import('./types').SavesResponse>(`/api/roms/${Number(id)}/saves`, { timeout: 60_000, ...options }),
  romPlaytime: (id: number) =>
    request<{ playtime: import('./types').PlaytimeSummary }>(`/api/roms/${Number(id)}/playtime`),
  resetRomPlaytime: (id: number) =>
    request<{ playtime: import('./types').PlaytimeSummary }>(`/api/roms/${Number(id)}/playtime/reset`, {
      method: 'POST',
      body: {},
    }),
  romTroubleshoot: (id: number) =>
    request<import('./types').TroubleshootResponse>(`/api/roms/${Number(id)}/troubleshoot`, { timeout: 60_000 }),
  romStates: (id: number, options: Options & { fresh?: boolean } = {}) =>
    request<import('./types').StatesResponse>(
      `/api/roms/${Number(id)}/states${options.fresh ? '?fresh=1' : ''}`,
      { timeout: 60_000, ...options },
    ),
  romNotes: (id: number, options: Options = {}) =>
    request<import('./types').NotesResponse>(`/api/roms/${Number(id)}/notes`, { timeout: 60_000, ...options }),
  saveRomNote: (id: number, body: unknown) =>
    request<import('./types').NotesResponse>(`/api/roms/${Number(id)}/notes`, {
      method: 'POST',
      body,
      timeout: 30_000,
    }),
  updateRomNote: (id: number, noteId: number, body: unknown) =>
    request<import('./types').NotesResponse>(`/api/roms/${Number(id)}/notes/${Number(noteId)}`, {
      method: 'PUT',
      body,
      timeout: 30_000,
    }),
  deleteRomNote: (id: number, noteId: number) =>
    request<import('./types').NotesResponse>(`/api/roms/${Number(id)}/notes/${Number(noteId)}`, {
      method: 'DELETE',
      timeout: 30_000,
    }),
  achievements: (fresh = false) =>
    request<import('./types').AchievementsOverview>(
      `/api/achievements${fresh ? '?fresh=1' : ''}`,
      { timeout: 60_000 },
    ),
  romAchievements: (id: number, options: Options = {}) =>
    request<import('./types').AchievementsResponse>(`/api/roms/${Number(id)}/achievements`, {
      timeout: 60_000,
      ...options,
    }),
  romHighscores: (id: number, fresh = false) =>
    request<import('./types').HighScoresResponse>(
      `/api/roms/${Number(id)}/highscores${fresh ? '?fresh=1' : ''}`,
      { timeout: 60_000 },
    ),
  romSimilar: (id: number, fresh = false) =>
    request<import('./types').SimilarResponse>(`/api/roms/${Number(id)}/similar${fresh ? '?fresh=1' : ''}`, {
      timeout: 60_000,
    }),
  romByIgdb: (id: number) =>
    request<{ id: number; name: string } | null>(`/api/roms/by-igdb/${Number(id)}`, { timeout: 30_000 }),
  romSoundtracks: (id: number, fresh = false) =>
    request<import('./types').SoundtrackList>(`/api/roms/${Number(id)}/soundtracks${fresh ? '?fresh=1' : ''}`, {
      timeout: 120_000,
    }),
  rescanRom: (id: number) =>
    request<Record<string, unknown>>(`/api/roms/${Number(id)}/rescan`, { method: 'POST', body: {}, timeout: 60_000 }),

  scanTask: (id: string) => request<{ task: Record<string, unknown> }>(`/api/tasks/${encodeURIComponent(id)}`),

  collections: (fresh = false) =>
    request<import('./types').CollectionList>(`/api/collections${fresh ? '?fresh=1' : ''}`),
  favorites: (fresh = false) =>
    request<import('./types').Favorites>(`/api/favorites${fresh ? '?fresh=1' : ''}`),
  setFavorite: (id: number, favorite: boolean) =>
    request<{ rom_id: number; favorite: boolean; favorites: import('./types').Favorites }>(
      `/api/roms/${Number(id)}/favorite`,
      { method: 'POST', body: { favorite } },
    ),
  /** The Play Next queue: a RomM collection, created by the first queued game. */
  playNext: (fresh = false) =>
    request<import('./types').PlayNextQueue>(`/api/play-next${fresh ? '?fresh=1' : ''}`),
  setPlayNext: (id: number, queued: boolean) =>
    request<{
      rom_id: number
      queued: boolean
      created: boolean
      play_next: import('./types').PlayNextQueue
    }>(`/api/roms/${Number(id)}/play-next`, { method: 'POST', body: { queued } }),
  collectionRoms: (id: number, params: { sort?: string; smart?: boolean; genres?: string[] } = {}) =>
    request<import('./types').RomList>(
      `/api/collections/${Number(id)}/roms?${queryString({
        sort: params.sort || 'name',
        smart: params.smart ? 1 : '',
        genre: params.genres || [],
      })}`,
    ),
  virtualCollections: (type = 'collection') =>
    request<{ collections: import('./types').VirtualCollection[] }>(
      `/api/collections/virtual?type=${encodeURIComponent(type)}`,
    ),
  virtualCollectionRoms: (id: string, params: { sort?: string; type?: string; genres?: string[] } = {}) =>
    request<import('./types').RomList>(
      `/api/collections/virtual/roms?${queryString({
        sort: params.sort || 'name',
        type: params.type || 'collection',
        id,
        genre: params.genres || [],
      })}`,
    ),
  createCollection: (body: unknown) =>
    request<{ collection: import('./types').Collection }>('/api/collections', { method: 'POST', body }),
  updateCollection: (id: number, body: unknown) =>
    request<{ collection: import('./types').Collection }>(`/api/collections/${Number(id)}`, { method: 'PUT', body }),
  deleteCollection: (id: number) =>
    request<Record<string, unknown>>(`/api/collections/${Number(id)}`, { method: 'DELETE' }),
  addToCollection: (id: number, romIds: number[]) =>
    request<Record<string, unknown>>(`/api/collections/${Number(id)}/roms`, {
      method: 'POST',
      body: { rom_ids: romIds.map(Number) },
    }),
  removeFromCollection: (id: number, romIds: number[]) =>
    request<Record<string, unknown>>(`/api/collections/${Number(id)}/roms`, {
      method: 'DELETE',
      body: { rom_ids: romIds.map(Number) },
    }),

  themes: (options: Options = {}) => request<import('./types').ThemesResponse>('/api/themes', options),
  themeStore: () => request<{ themes: import('./types').StoreTheme[] }>('/api/theme-store', { timeout: 45_000 }),
  /** Get a theme from the store, or its newer version. */
  themeInstall: (id: string) => request<{ ok: boolean }>(`/api/theme-store/${encodeURIComponent(id)}`, { method: 'POST', timeout: 180_000 }),
  themeRemove: (id: string) => request<{ ok: boolean }>(`/api/theme-store/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  /** What the page keeps between starts; null forgets a key. */
  savePageSettings: (settings: Record<string, string | null>) =>
    request<{ ok: boolean }>('/api/page-settings', { method: 'POST', body: { settings } }),
  installs: (options: Options = {}) => request<import('./types').InstallsResponse>('/api/installs', options),
  install: (romId: number) =>
    request<{ download?: import('./types').InstallJob & { already?: boolean } }>('/api/install', {
      method: 'POST',
      body: { rom_id: romId },
    }),
  uninstall: (romId: number, removeSaves = true) =>
    request<Record<string, unknown>>(`/api/installs/${Number(romId)}/uninstall`, {
      method: 'POST',
      body: { remove_saves: Boolean(removeSaves) },
    }),
  repairInstalls: () => request<Record<string, unknown>>('/api/installs/repair', { method: 'POST' }),
  play: (romId: number, dryRun = false, allowOutdated = false, gameMode = false, signal?: AbortSignal, claimSaves = false) =>
    request<Record<string, unknown>>('/api/play', {
      method: 'POST',
      body: {
        rom_id: romId,
        dry_run: dryRun,
        allow_outdated: allowOutdated,
        ...(gameMode ? { game_mode: true } : {}),
        ...(claimSaves ? { claim_saves: true } : {}),
      },
      signal,
    }),
  controllers: (fresh = false) =>
    request<import('./types').ControllerStatus>(`/api/controllers${fresh ? '?fresh=1' : ''}`, {
      timeout: 15_000,
    }),
  gameSession: () => request<import('./types').GameSession>('/api/game-session'),
  stopGame: () => request<import('./types').GameSession & { stopped?: boolean }>('/api/play/stop', {
    method: 'POST',
    body: {},
  }),
  downloads: () => request<{ downloads: import('./types').InstallJob[] }>('/api/downloads'),
  pulse: () =>
    request<import('./types').Pulse>('/api/pulse'),
  cancelDownload: (id: string) =>
    request<Record<string, unknown>>(`/api/downloads/${encodeURIComponent(id)}/cancel`, { method: 'POST' }),
  clearDownloads: () =>
    request<{ downloads: import('./types').InstallJob[]; cleared?: number }>('/api/downloads/clear', {
      method: 'POST',
    }),

  bios: (platformId: number, firmwareId: number | null = null) =>
    request<Record<string, unknown>>('/api/bios', {
      method: 'POST',
      body: { platform_id: platformId, ...(firmwareId ? { firmware_id: Number(firmwareId) } : {}) },
    }),
  biosSet: (platformId: number, name: string) =>
    request<Record<string, unknown>>('/api/bios', {
      method: 'POST',
      body: { platform_id: platformId, bios_set: name },
    }),
  firmware: (platformId: number) => request<Record<string, unknown>>(`/api/firmware/${Number(platformId)}`),
  uploadFirmware: (platformId: number, fileName: string, content: string) =>
    request<Record<string, unknown>>('/api/firmware/upload', {
      method: 'POST',
      body: { platform_id: Number(platformId), file_name: fileName, content },
      timeout: 180_000,
    }),
  /**
   * Upload a picked BIOS file as raw bytes.
   *
   * A PS3 system update is 206 MB and a PS4 one ~460 MB; base64 in a JSON body
   * tripled that and hit the request bound, so the file is streamed instead.
   */
  uploadFirmwareFile: (platformId: number, file: File) => {
    const query = queryString({ platform_id: Number(platformId), name: file.name })
    return request<Record<string, unknown>>(`/api/firmware/upload-stream?${query}`, {
      method: 'POST',
      body: file,
      binary: true,
      timeout: 30 * 60_000,
    })
  },
  deleteFirmware: (id: number) =>
    request<Record<string, unknown>>(`/api/firmware/${Number(id)}/delete`, { method: 'POST', body: {} }),
  localBios: (platformId: number) => request<Record<string, unknown>>(`/api/bios/local/${Number(platformId)}`),
  uploadLocalFirmware: (platformId: number, name: string, path = '') =>
    request<Record<string, unknown>>('/api/bios/local/upload', {
      method: 'POST',
      body: { platform_id: Number(platformId), name, ...(path ? { path } : {}) },
      timeout: 180_000,
    }),
  deleteLocalBios: (platformId: number, name: string) =>
    request<Record<string, unknown>>('/api/bios/local/delete', {
      method: 'POST',
      body: { platform_id: Number(platformId), name },
    }),
  repairBios: (platformId: number) =>
    request<Record<string, unknown>>('/api/bios/repair', { method: 'POST', body: { platform_id: Number(platformId) } }),

  emulation: () => request<import('./types').EmulationStatus>('/api/emulation', { timeout: 60_000 }),
  emulationEmulators: (platform = '') =>
    request<import('./types').EmulationEmulators>(
      `/api/emulation/emulators${platform ? `?platform=${encodeURIComponent(platform)}` : ''}`,
      { timeout: 60_000 },
    ),
  emulationPlatform: (platform: string) =>
    request<import('./types').EmulationPlatform>(`/api/emulation/platform/${encodeURIComponent(platform)}`, {
      timeout: 60_000,
    }),
  /** With a `rom`, the choice is that game's alone. */
  emulationChooseEmulator: (platform: string, emulator: string, rom?: number) =>
    request<Record<string, unknown>>(`/api/emulation/platform/${encodeURIComponent(platform)}/emulator`, {
      method: 'POST',
      body: rom === undefined ? { emulator } : { emulator, rom },
      timeout: 60_000,
    }),
  emulationBios: (platform: string, emulator = '') =>
    request<import('./types').BiosSummary>(
      `/api/emulation/bios?platform=${encodeURIComponent(platform)}${emulator ? `&emulator=${encodeURIComponent(emulator)}` : ''}`,
      { timeout: 60_000 },
    ),
  emulationSaves: (platform: string, emulator = '') =>
    request<Record<string, unknown>>(
      `/api/emulation/saves?platform=${encodeURIComponent(platform)}${emulator ? `&emulator=${encodeURIComponent(emulator)}` : ''}`,
      { timeout: 60_000 },
    ),
  emulationInput: (platform: string) =>
    request<import('./types').InputStatus>(`/api/emulation/input?platform=${encodeURIComponent(platform)}`, {
      timeout: 60_000,
    }),
  emulationPrepareInput: (platform: string) =>
    request<import('./types').InputStatus>('/api/emulation/input', {
      method: 'POST',
      body: { platform },
      timeout: 60_000,
    }),
  emulationLayout: () => request<import('./types').EmulationLayout>('/api/emulation/layout', { timeout: 60_000 }),
  setEmulationLayout: (body: unknown) =>
    request<import('./types').EmulationLayout>('/api/emulation/layout', { method: 'PUT', body, timeout: 60_000 }),
  emulationLaunch: (params: Record<string, unknown>) =>
    request<Record<string, unknown>>(`/api/emulation/launch-plan?${queryString(params)}`, { timeout: 60_000 }),
  emulationConfigs: (params: Record<string, unknown> = {}) =>
    request<{ configs: import('./types').ConfigSummary[] }>(
      `/api/emulation/configs?${queryString(params)}`,
      { timeout: 60_000 },
    ),
  emulationConfig: (id: string) =>
    request<{ content?: string; name?: string }>(`/api/emulation/configs/${encodeURIComponent(id)}`, {
      timeout: 60_000,
    }),
  emulationInstall: (body: unknown) =>
    request<{ job: import('./types').EmulationJob }>('/api/emulation/install', {
      method: 'POST',
      body,
      timeout: 60_000,
    }),
  emulationUninstall: (body: unknown) =>
    request<{ job?: import('./types').EmulationJob }>('/api/emulation/uninstall', {
      method: 'POST',
      body,
      timeout: 300_000,
    }),
  emulationCores: (params: Record<string, unknown> = {}) =>
    request<import('./types').CoreList>(`/api/emulation/cores?${queryString(params)}`, { timeout: 60_000 }),
  emulationCoreInstall: (body: unknown) =>
    request<{ job?: import('./types').EmulationJob }>('/api/emulation/cores/install', {
      method: 'POST',
      body,
      timeout: 180_000,
    }),
  emulationCoreUninstall: (body: unknown) =>
    request<Record<string, unknown>>('/api/emulation/cores/uninstall', {
      method: 'POST',
      body,
      timeout: 60_000,
    }),
  emulationJob: (id: string) =>
    request<{ job: import('./types').EmulationJob }>(`/api/emulation/jobs/${encodeURIComponent(id)}`, {
      timeout: 60_000,
    }),
  emulatorUpdates: async (force = false) => {
    const payload = await request<{ updates: import('./types').EmulatorUpdates }>(
      `/api/emulation/updates${force ? '?force=1' : ''}`,
      { timeout: 120_000 },
    )
    // The service envelopes this one as {updates: {...}}; the rest of the app
    // works with the inner object (its own `updates` is the row list).
    return payload.updates
  },
  checkEmulatorUpdates: async () => {
    const payload = await request<{ updates: import('./types').EmulatorUpdates }>(
      '/api/emulation/updates/check',
      { method: 'POST', body: {}, timeout: 180_000 },
    )
    return payload.updates
  },
  updateEmulator: (body: unknown) =>
    request<{ job: import('./types').EmulationJob }>('/api/emulation/update', {
      method: 'POST',
      body,
      timeout: 60_000,
    }),
  cheevos: () => request<import('./types').Cheevos>('/api/emulation/cheevos', { timeout: 60_000 }),
  cheevosLogin: (body: unknown) =>
    request<import('./types').Cheevos>('/api/emulation/cheevos/login', {
      method: 'POST',
      body,
      timeout: 60_000,
    }),
  cheevosLogout: (emulator: string, forget = false) =>
    request<import('./types').Cheevos>('/api/emulation/cheevos/logout', {
      method: 'POST',
      body: { emulator, forget },
      timeout: 30_000,
    }),

  displays: () => request<{ displays: Array<Record<string, unknown>> }>('/api/displays'),
  library: () => request<Record<string, unknown>>('/api/library', { timeout: 60_000 }),
  saveLibrary: (body: unknown) =>
    request<Record<string, unknown>>('/api/library', { method: 'POST', body, timeout: 60_000 }),

  deeplink: () => request<{ target: import('./types').DeeplinkTarget | null }>('/api/deeplink'),
  pushDeeplink: (url: string) => request<Record<string, unknown>>('/api/deeplink', { method: 'POST', body: { url } }),
  history: () => request<{ history: import('./types').HistoryEntry[] }>('/api/history'),

  windowFullscreen: async (fullscreen: boolean | null = null) => {
    return request<{ supported?: boolean; fullscreen?: boolean }>('/api/window/fullscreen', {
      method: 'POST',
      body: { fullscreen },
    })
  },
  androidOpenUrl: async (url: string) => {
    const { invoke } = await import('@tauri-apps/api/core')
    return invoke<Record<string, unknown>>('core_android_open_url', { url })
  },
  androidAskStorage: async () => {
    const { invoke } = await import('@tauri-apps/api/core')
    return invoke<{ opened?: boolean; granted?: boolean; command?: string }>('core_android_ask_storage')
  },
  androidKeyboard: async () => {
    const { invoke } = await import('@tauri-apps/api/core')
    return invoke<Record<string, unknown>>('core_android_keyboard')
  },
  androidStorage: async () => {
    const { invoke } = await import('@tauri-apps/api/core')
    return invoke<{ granted?: boolean }>('core_android_storage')
  },
  windowAction: async (action: 'minimize' | 'maximize' | 'close' | 'drag', point?: { x: number; y: number }) => {
    return request<{ supported: boolean; maximized?: boolean | null }>(`/api/window/${action}`, { method: 'POST', body: point ?? {} })
  },
  kiosk: () => request<import('./types').KioskAnswer>('/api/kiosk'),
  kioskUnlock: (pin: string) =>
    // The route answers with the session it just granted, so the caller never
    // has to ask a cache whether the unlock took (#294).
    request<{ lock: import('./types').KioskStatus; kiosk: import('./types').KioskStatus; expires_in: number }>(
      '/api/kiosk/unlock',
      { method: 'POST', body: { pin } },
    ),
  kioskLock: () =>
    request<{ lock: import('./types').KioskStatus; kiosk: import('./types').KioskStatus }>(
      '/api/kiosk/lock',
      { method: 'POST', body: {} },
    ),
  kioskEnable: (pin: string) =>
    request<Record<string, unknown>>('/api/kiosk/enable', { method: 'POST', body: { pin } }),
  kioskDisable: (pin: string) =>
    request<Record<string, unknown>>('/api/kiosk/disable', { method: 'POST', body: { pin } }),
  kioskSetPin: (current: string, pin: string) =>
    request<Record<string, unknown>>('/api/kiosk/pin', { method: 'POST', body: { current, pin } }),

  uploadRomDoc: (id: number, category: string, fileName: string, content: string) =>
    request<Record<string, unknown>>(`/api/roms/${Number(id)}/media/${category}/upload`, {
      method: 'POST',
      body: { file_name: fileName, content },
      timeout: 240_000,
    }),
  addGamefaqs: (id: number, url: string) =>
    request<Record<string, unknown>>(`/api/roms/${Number(id)}/media/walkthrough/gamefaqs`, {
      method: 'POST',
      body: { url },
      timeout: 180_000,
    }),
  deleteRomDoc: (id: number, category: string, fileId: number) =>
    request<Record<string, unknown>>(`/api/roms/${Number(id)}/media/doc/delete`, {
      method: 'POST',
      body: { category, file_id: Number(fileId) },
    }),
  redownloadManual: (id: number) =>
    request<Record<string, unknown>>(`/api/roms/${Number(id)}/media/manual/redownload`, {
      method: 'POST',
      body: {},
      timeout: 180_000,
    }),
  deleteManual: (id: number) => request<Record<string, unknown>>(`/api/media/${Number(id)}/manual`, { method: 'DELETE' }),
  uploadRomScreenshot: (id: number, fileName: string, content: string) =>
    request<Record<string, unknown>>(`/api/roms/${Number(id)}/media/screenshot/upload`, {
      method: 'POST',
      body: { file_name: fileName, content },
      timeout: 240_000,
    }),
  deleteRomScreenshot: (id: number, screenshotId: number) =>
    request<Record<string, unknown>>(`/api/roms/${Number(id)}/media/screenshot/${Number(screenshotId)}`, {
      method: 'DELETE',
    }),
  // One ROM at a time; the answer says whether the game went with it.
  deleteRomFile: (id: number, fileId: number) =>
    request<import('./types').RomFileRemoval>(`/api/roms/${Number(id)}/files/${Number(fileId)}`, {
      method: 'DELETE',
      timeout: 120_000,
    }),

  romPatch: (id: number, body: unknown) =>
    request<import('./types').PatchResult>(`/api/roms/${Number(id)}/patch`, {
      method: 'POST',
      body,
      timeout: 3_600_000,
    }),

  restoreSave: (romId: number, saveId: number) =>
    request<Record<string, unknown>>(`/api/roms/${Number(romId)}/saves/restore`, {
      method: 'POST',
      body: { save_id: Number(saveId) },
      timeout: 180_000,
    }),
  uploadLocalSave: (romId: number, name: string) =>
    request<Record<string, unknown>>(`/api/roms/${Number(romId)}/saves/upload`, {
      method: 'POST',
      body: { name },
      timeout: 120_000,
    }),
  bindSaves: (romId: number, artifacts: string[]) =>
    request<Record<string, unknown>>(`/api/roms/${Number(romId)}/saves/bind`, {
      method: 'POST',
      body: { artifacts: artifacts.map(String) },
      timeout: 60_000,
    }),
  setSaveSlot: (romId: number, slot: string) =>
    request<Record<string, unknown>>(`/api/roms/${Number(romId)}/saves/slot`, {
      method: 'POST',
      body: { slot },
      timeout: 60_000,
    }),
  createSaveSlot: (romId: number, slot: string, seed = true) =>
    request<Record<string, unknown>>(`/api/roms/${Number(romId)}/saves/slots`, {
      method: 'POST',
      body: { slot, seed: Boolean(seed) },
      timeout: 120_000,
    }),
  romSaveChannels: (romId: number, channel = '', cursor = '') => {
    const query = new URLSearchParams()
    if (channel) query.set('channel', channel)
    if (cursor) query.set('cursor', String(cursor))
    const suffix = query.toString() ? `?${query}` : ''
    return request<import('./types').SaveChannelsResponse | import('./types').SnapshotHistoryResponse>(
      `/api/roms/${Number(romId)}/saves/channels${suffix}`,
    )
  },
  snapshotAction: (
    romId: number,
    body: { op: 'restore' | 'fork' | 'pin' | 'unpin'; channel_id: string; snapshot_id?: number; label?: string },
  ) =>
    request<{ ok?: boolean; channel?: import('./types').SaveChannel; snapshot?: import('./types').SaveSnapshot }>(
      `/api/roms/${Number(romId)}/saves/snapshots`,
      { method: 'POST', body, timeout: 60_000 },
    ),
  saveFavorite: (id: number, value: boolean) =>
    request<Record<string, unknown>>(`/api/saves/${Number(id)}/favorite`, {
      method: 'POST',
      body: { is_favorite: Boolean(value) },
    }),
  saveVisibility: (id: number, value: boolean) =>
    request<Record<string, unknown>>(`/api/saves/${Number(id)}/visibility`, {
      method: 'POST',
      body: { is_public: Boolean(value) },
    }),
  saveLabels: (id: number, labels: string[]) =>
    request<Record<string, unknown>>(`/api/saves/${Number(id)}/labels`, { method: 'POST', body: { labels } }),
  renameSave: (id: number, name: string) =>
    request<Record<string, unknown>>(`/api/saves/${Number(id)}/rename`, {
      method: 'POST',
      body: { file_name: name },
    }),
  deleteSave: (id: number) =>
    request<Record<string, unknown>>(`/api/saves/${Number(id)}/delete`, { method: 'POST', body: {} }),
  deleteSaves: (ids: number[]) =>
    request<Record<string, unknown>>('/api/saves/delete', { method: 'POST', body: { saves: ids } }),
  deleteStates: (ids: number[]) =>
    request<Record<string, unknown>>('/api/states/delete', { method: 'POST', body: { states: ids } }),

  downloadState: (romId: number, stateId: number) =>
    request<Record<string, unknown>>(`/api/roms/${Number(romId)}/states/${Number(stateId)}/download`, {
      method: 'POST',
      body: {},
      timeout: 180_000,
    }),
  useRomState: (romId: number, stateId: number) =>
    request<Record<string, unknown>>(`/api/roms/${Number(romId)}/states/${Number(stateId)}/download`, {
      method: 'POST',
      body: {},
      timeout: 180_000,
    }),
  playRomState: (romId: number, stateId: number) =>
    request<Record<string, unknown>>(`/api/roms/${Number(romId)}/states/${Number(stateId)}/play`, {
      method: 'POST',
      body: {},
      timeout: 180_000,
    }),
  clearStates: (romId: number) =>
    request<Record<string, unknown>>(`/api/roms/${Number(romId)}/states/clear`, { method: 'POST', body: {} }),
  uploadLocalState: (romId: number, name: string) =>
    request<Record<string, unknown>>(`/api/roms/${Number(romId)}/states/upload`, {
      method: 'POST',
      body: { name },
      timeout: 180_000,
    }),

  /* ------------------------------------------------------------- jukebox -- */
  musicHome: (fresh = false) =>
    request<import('./types').MusicHome>(`/api/music${fresh ? '?fresh=1' : ''}`, { timeout: 60_000 }),
  musicTracks: (params: Record<string, unknown> = {}) =>
    request<import('./types').TrackList>(`/api/music/tracks?${queryString(params)}`, { timeout: 60_000 }),
  musicFavorites: (params: Record<string, unknown> = {}) =>
    request<import('./types').TrackList>(`/api/music/favorites?${queryString(params)}`, { timeout: 60_000 }),
  musicGames: (params: Record<string, unknown> = {}) =>
    request<import('./types').TrackList & { items: import('./types').MusicGame[] }>(
      `/api/music/games?${queryString(params)}`,
      { timeout: 60_000 },
    ),
  musicFacet: (kind: string, params: Record<string, unknown> = {}) =>
    request<import('./types').FacetPage>(
      `/api/music/facets/${encodeURIComponent(kind)}?${queryString(params)}`,
      { timeout: 60_000 },
    ),
  musicPlaylists: () =>
    request<{ items: Array<{ id: number; name: string; tracks?: number }> }>('/api/music/playlists', {
      timeout: 60_000,
    }),
  musicPlaylistTracks: (id: number, params: Record<string, unknown> = {}) =>
    request<import('./types').TrackList>(`/api/music/playlists/${Number(id)}/tracks?${queryString(params)}`, {
      timeout: 60_000,
    }),
  favoriteTracks: (romFileIds: number[], favorite = true) =>
    request<Record<string, unknown>>('/api/music/favorite', {
      method: 'POST',
      body: { rom_file_ids: romFileIds.map(Number), favorite: Boolean(favorite) },
    }),
  inspectSoundtrack: (fileName: string, content: string) =>
    request<Record<string, unknown>>('/api/soundtracks/inspect', {
      method: 'POST',
      body: { file_name: fileName, content },
      timeout: 120_000,
    }),
  uploadSoundtrack: (id: number, fileName: string, content: string, tags: unknown = null, rename = true) =>
    request<Record<string, unknown>>(`/api/roms/${Number(id)}/soundtracks`, {
      method: 'POST',
      body: { file_name: fileName, content, tags: tags || undefined, rename: Boolean(rename) },
      timeout: 600_000,
    }),
  deleteSoundtrack: (id: number, fileId: number) =>
    request<Record<string, unknown>>(`/api/roms/${Number(id)}/soundtracks/${Number(fileId)}`, {
      method: 'DELETE',
      timeout: 60_000,
    }),
  retagSoundtracks: (id: number, body: unknown) =>
    request<Record<string, unknown>>(`/api/roms/${Number(id)}/soundtracks/retag`, {
      method: 'POST',
      body,
      timeout: 600_000,
    }),
  playerState: (state: unknown, options: Options = {}) =>
    request<Record<string, unknown>>('/api/player', { method: 'POST', body: state, timeout: 8_000, ...options }),
  playerCommand: () =>
    request<{ command?: string; state?: import('./types').PlayerSnapshot }>('/api/player/command', {
      timeout: 8_000,
    }),

  log: (lines = 200) => request<import('./types').LinesResponse>(`/api/log?lines=${lines}`),
}
