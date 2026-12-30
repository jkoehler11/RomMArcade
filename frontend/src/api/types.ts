/**
 * The JSON shapes the RomMArcade service returns.
 *
 * They mirror `rommarcade/server.py`; every optional field here is optional
 * because an older RomM (or a service without a provider) may not send it.
 */

export type Tone = 'ok' | 'warn' | 'bad' | 'muted' | 'hot'

export interface RomMServerUser {
  id?: number
  username?: string
  role?: string
}

export interface ServerStatus {
  configured: boolean
  id?: string
  name?: string
  url?: string
  reachable?: boolean
  version?: string
  user?: RomMServerUser | null
  platforms?: number | null
  error?: string
  /** HTTP status when RomM answered with a refusal; 0 when nothing answered. */
  error_code?: number
  /** The failure vocabulary, computed by the server's own `cause_of`. */
  cause?: string
}

export interface PadStatus {
  /** Whether the page asks the app for presses: Linux, where the engine does
   *  not know every controller's d-pad (#370). */
  bridge?: boolean
  /** How many controllers the app can open, and what they are called. */
  pads?: number
  names?: string[]
  /** Set when the device named in the settings is not connected. */
  note?: string
}

export interface ControllerRow {
  name: string
  kind: string
  kind_label?: string
  path?: string
  source?: string
  guid?: string
  vendor?: string
  product?: string
  capabilities?: string[]
}

export interface ControllerMappingRow {
  action: string
  input: string
}

export interface ControllerLabels {
  move: string
  accept: string
  back: string
  prev?: string
  next?: string
  start: string
}

export interface ControllerStatus {
  /** Effective profile ('keyboard', 'xbox', 'playstation', 'nintendo', 'arcade', 'generic'). */
  profile: string
  profile_label?: string
  override?: string
  controllers: ControllerRow[]
  keyboard?: boolean
  labels: ControllerLabels
  mappings: ControllerMappingRow[]
  profiles: Array<{ id: string; label: string }>
  start_exits_game: boolean
}

export interface ControllerSummary extends Omit<ControllerStatus, 'controllers'> {
  controllers?: ControllerRow[]
}

export interface GameSession {
  active: boolean
  rom_id?: number
  name?: string
  platform?: string
  emulator?: string
  pid?: number | null
  started_at?: number
  ended_at?: number
  game_mode?: boolean
}

export interface WindowStatus {
  /** Whether the desktop shell created a frameless window and draws this bar. */
  frameless?: boolean
  /** Whether a press on the strip can actually move the window. */
  movable?: boolean
  /** Whether the window controls have a backend to act on. */
  controls?: boolean
  /** Whether the desktop window is maximized right now (label seed). */
  maximized?: boolean
  /** Whether the desktop window is fullscreen right now. */
  fullscreen?: boolean
}

export interface EmulationStatus {
  enabled: boolean
  provider: 'emulibrary' | 'off' | 'unavailable' | string
  reason?: string
  emulibrary?: EmulationHost | null
}

export interface EmulationHost {
  available?: boolean
  version?: string
  native_version?: string
  generated_at?: string
  os?: Record<string, unknown>
  device?: { id?: string; label?: string; os_family?: string; detected?: boolean }
  catalog?: {
    schema?: number
    updated?: string
    platforms?: number
    emulators?: number
    bios_groups?: number
    devices?: number
    os_families?: number
    builtin_configs?: number
  }
  emudeck?: { detected?: boolean; active_root?: string | null; warnings?: string[] }
  layout?: EmulationLayout
  warnings?: string[]
}

export interface SaveSyncStatus {
  enabled: boolean
  play_gate?: boolean
  conflicts?: string
  last?: Record<string, unknown>
  provider?: string
  supported?: boolean
}

export interface UpdateAsset {
  name?: string
  size?: number
  url?: string
}

export interface UpdateJob {
  id?: string
  status: string
  progress?: number
  received?: number
  total?: number
  message?: string
  error?: string
  phase?: string
  state?: string
  /** The file was replaced but this process cannot reopen itself. */
  restart_required?: boolean
}

export interface FailedUpdate {
  from: string
  to: string
  exit: number | null
  log: string
  log_exists: boolean
}

export interface UpdateInfo {
  current?: string
  /** Commit this copy was built from; empty in a checkout or a pre-0.19.1 bundle. */
  current_build?: string
  /** Commit the latest release says it was built from. */
  build?: string
  latest?: string
  available?: boolean
  /** Same version, different build — an update that means "reinstall this build". */
  rebuild?: boolean
  ahead?: boolean
  dismissed?: boolean
  checked_at?: string
  /** One sentence for the person; never a traceback or an errno. */
  error?: string
  /** The machine's own words, for the Details disclosure only. */
  error_detail?: string
  /** The last Windows in-app update's helper result, read once on boot (#398). */
  failed_update?: FailedUpdate | null
  url?: string
  published_at?: string
  notes?: string
  asset?: UpdateAsset | null
  install_kind?: string
  can_install?: boolean
  install_note?: string
  /** Explains the chip when it raises a question: a rebuild, or no build for
   *  this platform. Absent otherwise; `install_note` describes the button. */
  state_note?: string
  job?: UpdateJob | null
}

export interface EmulatorUpdateSummary {
  checked?: boolean
  count?: number
  checked_at?: string
  error?: string
}

export interface HardwareStatus {
  tier?: string
  detected?: string
  label?: string
}

/** Whether this window can play the Jukebox.  The Linux desktop shell asks
 *  before Play is offered because WebKitGTK plays through host GStreamer
 *  plugins and locks the window up when the audio sink is missing. */
export interface JukeboxStatus {
  ready: boolean
  /** Whether H.264 video plays here too. */
  video?: boolean
  /** GStreamer elements WebKitGTK could not resolve. */
  missing_elements?: string[]
  /** Packages that supply the missing pieces, named for this distribution. */
  missing_packages?: string[]
  /** One-line install command for this machine, empty when unknown. */
  install_command?: string
  /** The package manager the package names belong to (pacman, apt-get, …). */
  manager?: string
}

export interface KioskStatus {
  enabled: boolean
  forced?: boolean
  has_pin?: boolean
  locked_until?: number
  unlock_minutes?: number
  idle_seconds?: number
  platforms?: string[]
  authorized?: boolean
}

export interface DeeplinkStatus {
  /** Whether a `rommarcade://` handler is installed for this app. */
  registered: boolean
  /** Short cause-shaped reason when registration failed; null/absent if it did not. */
  error?: string | null
}

export interface Status {
  product: string
  version: string
  /** CI stamp of the packaged build (`abc1234`); absent or empty in a checkout. */
  build?: string
  /** `service` on the Python path; the Tauri shell reports `tauri` via `app_status`. */
  runtime?: string
  /** The real per-platform data directory the service uses (#472). */
  data_dir?: string
  /** Whether a `rommarcade://` handler is installed (#467). */
  deeplink?: DeeplinkStatus
  tagline?: string
  configured: boolean
  server: ServerStatus
  window?: WindowStatus
  /** Where the cabinet's pad edges come from (#366). */
  pad?: PadStatus
  /** Controller hardware profile and prompt labels for the cabinet. */
  controller?: ControllerSummary
  /** The game currently launched by this service. */
  game_session?: GameSession
  /** Whether the Jukebox can play through this shell's webview. */
  jukebox?: JukeboxStatus
  emulation?: EmulationStatus | null
  emulator_updates?: EmulatorUpdateSummary
  patcher?: { extensions?: string[] }
  web_port?: number
  device_identifier?: string
  save_sync?: SaveSyncStatus
  update?: UpdateInfo | null
  /** The operator lock. `kiosk` is the same object under its old name, kept
   *  for one release so a bundle in hand mid-update keeps its scope (#278). */
  lock?: KioskStatus
  kiosk?: KioskStatus
  /** The version this launch found on disk: "" on a fresh install. */
  previous_version?: string
  hardware?: HardwareStatus
  started?: number
  downloads?: number
}

export interface ServerAuth {
  mode: 'token' | 'password' | 'pair' | string
  token?: string
  username?: string
  password?: string
  has_secret?: boolean
}

export interface ServerProfile {
  id: string
  url: string
  name?: string
  auth?: ServerAuth
  added_at?: string
  /** Why the stored address can't be used, in a sentence. */
  problem?: string
  /** Signed in here, once there is more than one; never their secrets. */
  accounts?: ServerAccount[]
  /** The RomM user id of the one in use. */
  account?: number
}

export interface ServerAccount {
  id: number
  name: string
  /** Has folders of its own: every account but the first. */
  own?: boolean
}

export interface WindowConfig {
  width?: number
  height?: number
  x?: number
  y?: number
  maximized?: boolean
}

export interface KioskConfig {
  enabled: boolean
  has_pin?: boolean
  failed_attempts?: number
  locked_until?: number
  unlock_minutes?: number
  idle_seconds?: number
  platforms?: string[]
}

export interface AppConfig {
  version?: number
  active_server?: string
  servers?: ServerProfile[]
  web?: { port?: number; bind?: string; window?: WindowConfig }
  emulation?: { enabled?: boolean; platform_emulators?: Record<string, string> }
  library?: { mode?: string; root?: string; bios_root?: string }
  ui?: {
    theme?: string
    sort?: Record<string, string>
    view?: Record<string, string>
    perf?: string
    density?: string
    tray_notice_seen?: boolean
    /** Open in Big Picture when RomMArcade starts (#623). */
    start_big_picture?: boolean
    /** The main app's theme: a folder in the themes directory; empty is the built-in look. */
    app_theme?: string
    /** The same for Big Picture. */
    big_picture_theme?: string
    /** Play the highlighted game's video in Big Picture; on unless turned off. */
    big_picture_videos?: boolean
    big_picture_video_sound?: boolean
    big_picture_screensaver?: ScreensaverKind
    big_picture_screensaver_minutes?: number
  }
  /** How this machine is played, chosen on the first screen (#623). */
  setup?: { machine?: 'arcade' | 'desktop' | ''; finished?: boolean }
  launch?: { detach?: boolean; keep_open?: boolean; display?: string; fullscreen?: Record<string, boolean> }
  downloads?: {
    concurrency?: number
    /** Take games sent from RomM's own page; on unless it was turned off. */
    from_romm?: boolean
  }
  save_sync?: { enabled?: boolean; play_gate?: boolean; conflicts?: string; states_enabled?: boolean; devices?: Record<string, unknown> }
  highscores?: {
    enabled?: boolean
    /** Path to hi2txt.jar, an openhi2txt executable, or the folder holding either. */
    decoder?: string
    definitions?: string
    java?: string
    hiscore_dat?: string
  }
  lock?: KioskConfig
  /** The same section under its old name, until the mirror expires (#278). */
  kiosk?: KioskConfig
  platforms?: { hidden?: string[] }
  hardware?: { tier?: string }
  controller?: { profile?: string; start_exits_game?: boolean }
}

export interface ConfigResponse {
  config: AppConfig
  status: ServerStatus
}

/**
 * `PUT /api/config` answers the lock state the write produced (#291): a
 * lowering `unlock_minutes` save revokes the caller's own token, so the card
 * paints `authorized: false` from this answer rather than a second read.
 */
export interface ConfigSaveResponse extends ConfigResponse {
  lock: KioskStatus
  kiosk: KioskStatus
}

/** `GET /api/kiosk`: the status under both names and the session fact at the top level. */
export interface KioskAnswer {
  lock: KioskStatus
  kiosk: KioskStatus
  authorized: boolean
}

/* --------------------------------------------------------------- library -- */

export interface EmulatorCandidate {
  id: string
  name: string
  installed?: boolean
  install_state?: string
  homepage?: string
  fullscreen_flag?: boolean
}

export interface BiosEntry {
  name: string
  status?: string
  path?: string
  hash_status?: string
  region?: string
}

export interface PlatformMapping {
  platform?: string
  enabled?: boolean
  dir?: string
  path?: string
  exists?: boolean
  launcher?: string
  launcher_name?: string
  launcher_path?: string
  launcher_ready?: boolean
  launcher_url?: string
  bios_required?: string[]
  bios_missing?: string[]
  bios_status?: BiosEntry[]
  bios_folder?: string
  storage_status?: Array<Record<string, unknown>>
  storage_missing?: string[]
  storage_folder?: string
  core?: string
  core_ready?: boolean
  core_missing?: string[]
  core_required?: boolean
  /** Android: what a person does once inside the emulator, in order. */
  setup?: string[]
  /** Android: installed, but as the build that has no core for this platform. */
  other_build?: boolean
  emulator_choice?: string
  /** Chosen for this game alone; `launcher` is then this one. */
  game_emulator?: string
  emulators?: EmulatorCandidate[]
  states_root?: string
  source?: string
  ready?: boolean
  installed_count?: number
  provider?: string
  launch_provider?: string
  fullscreen_flag?: boolean
}

export interface Platform {
  id: number
  name: string
  slug: string
  fs_slug?: string
  display_name?: string
  abbreviation?: string
  manufacturer?: string
  family_name?: string
  rom_count?: number
  game_count?: number
  is_game_platform?: boolean
  firmware_count?: number
  logo_url?: string
  url_logo?: string
  hidden?: boolean
  tier?: string
  too_heavy?: boolean
  supported?: boolean
  local?: PlatformMapping
}

export interface PlatformList {
  platforms: Platform[]
}

export interface RomFile {
  id: number | null
  file_name?: string
  size?: number
  is_top_level?: boolean
  category?: string
  missing_from_fs?: boolean
  archive_members?: string[]
  /** The digests RomM keeps for the file; only the ones it has. */
  hashes?: Record<string, string>
  /** Whether this row is the game itself, not a manual, track, patch or cheat. */
  is_rom?: boolean
  /** RomM matched this file against a ROM database (Hasheous, or RA's list). */
  verified?: boolean
  /** The databases that matched: No-Intro, Redump, MAME, TOSEC, … */
  verified_by?: string[]
  /** Removing this file removes the game: it is the game's only ROM. */
  last_rom?: boolean
}

/** What removing one file did: the file went, or the whole game with it. */
export interface RomFileRemoval {
  ok: boolean
  removed: { file_id: number; file_name: string; category: string }
  game_removed: boolean
  files_left: number
}

export interface InstalledRom {
  rom_id: number
  name: string
  platform: string
  /** RomM's own slug, where the emulator's folder has another name. */
  platform_slug?: string
  /** Platform display name from the library index (added to the installs payload, #267). */
  platform_name?: string
  size?: number
  cover?: string | boolean
  path?: string
  installed_at?: string
  /** RomM's genre labels, resolved server-side from the library index. */
  genres?: string[]
  [key: string]: unknown
}

export interface HistoryEntry {
  rom_id: number
  played_at: string
  playtime?: number
  [key: string]: unknown
}

/** One game's play time on this computer: totals plus the recent sessions for the chart. */
export interface PlaytimeSummary {
  rom_id: number
  played_secs: number
  /** Unix seconds of the last finished session; 0 when never played. */
  last_played: number
  /** How many sessions of 10 seconds or more were kept. */
  sessions: number
  longest: number
  week_secs: number
  month_secs: number
  /** [started, seconds] pairs from the last 31 days, oldest first. */
  recent: Array<[number, number]>
}

/** One line in the Troubleshoot modal. */
export interface TroubleshootCheck {
  level: 'ok' | 'warn' | 'bad' | 'info'
  title: string
  detail?: string
  /** A button the modal can press to take the person to the fix. */
  fix?: { label: string; to: string } | null
  /** True for the captured emulator output, drawn as a monospace block. */
  log?: boolean
}

export interface TroubleshootResponse {
  checks: TroubleshootCheck[]
}

/** One folder in the themes directory (`GET /api/themes`). */
export interface ThemeEntry {
  id: string
  manifest: Record<string, unknown>
  /** The pictures, fonts and style sheets in it, as paths inside the folder. */
  files: string[]
  /** Why `theme.json` can't be used; empty when it can. */
  error: string
  /** It came from the theme store. */
  store?: boolean
}

/** One theme of the store (`GET /api/theme-store`). */
export interface StoreTheme {
  id: string
  name: string
  author: string
  description: string
  colors: Record<string, unknown>
  /** The theme's `app` section, for the main app. */
  app?: Record<string, unknown>
  preview: boolean
  size: number
  /** `taken`: the person has a folder of their own with this name. */
  state: '' | 'installed' | 'update' | 'taken'
}

export interface ThemesResponse {
  folder: string
  themes: ThemeEntry[]
}

export interface InstallsResponse {
  installs: InstalledRom[]
  history: HistoryEntry[]
}

export interface Rom {
  id: number
  name: string
  platform_id?: number
  platform_slug?: string
  platform_fs_slug?: string
  platform_name?: string
  /** The platform's company, the first crumb above the game. */
  platform_company?: string
  size?: number
  has_multiple_files?: boolean
  cover?: string | boolean | null
  cover_small?: string | boolean | null
  file_name?: string
  /** The file or folder name RomM listed; the list table's subtitle. */
  fs_name?: string
  /** When RomM added the game to its library. */
  created_at?: string
  /** RomM's merged metadata columns, flattened for the list table. */
  first_release_date?: number | null
  average_rating?: number | null
  hltb_main_story?: number | null
  languages?: string[]
  regions?: string[]
  target?: string
  installed?: boolean | InstalledRom | null
  installing?: boolean
  install_job?: InstallJob | null
  mapping?: PlatformMapping | null
  version_count?: number
  versions?: Array<Record<string, unknown>>
  hidden_sibling?: boolean
  version_of?: number
  /** Membership of the RomM favorites collection, not a rom column. */
  favorite?: boolean
  /** Whether the game is in this account's Play Next queue (a RomM collection). */
  play_next?: boolean
  /** Whether this machine has recorded play time for the game. */
  has_playtime?: boolean
  /** RomM 5.5's parsed version from the file name, when there is one. */
  version?: string
  /** RomM's release type for the game file: `hack`, `translation`, `prototype`… */
  release_type?: string
  /** Steam's app id for a Steam-matched game; `steam://rungameid/<id>` opens it. */
  steam_id?: number | null
  /** RomM's genre labels: the filter pills and the home rows are built on these. */
  genres?: string[]
}

/** The Play Next queue: a plain RomM collection the game page's button writes. */
export interface PlayNextQueue {
  id: number
  name: string
  count: number
  ids: number[]
  can_write: boolean
}

/** One genre label with how many games in the library carry it. */
export interface GenreCount {
  name: string
  count: number
}

export interface GenreFacet {
  genres: GenreCount[]
  total: number
}

/** One home row of games that share a genre. */
export interface GenreShelf {
  genre: string
  title: string
  plays: number
  total: number
  items: Rom[]
}

export interface GenreShelves {
  rows: GenreShelf[]
  /** `plays` when the rows follow this machine's history, `library` otherwise. */
  basis: 'plays' | 'library'
  played: number
}

export interface RomList {
  items: Rom[]
  total: number
  limit: number
  offset: number
  collection?: Collection
  name?: string
  /** These rows are the last copy RomM sent; its rom list could not be re-read. */
  stale?: boolean
}

export interface RomDetail extends Rom {
  summary?: string
  genres?: string[]
  players?: string
  release_year?: string
  companies?: string[]
  developers?: string[]
  publishers?: string[]
  franchises?: string[]
  meta_collections?: string[]
  game_modes?: string[]
  age_ratings?: Array<{ category?: string; label?: string; rating?: string }>
  hltb?: Record<string, number | string | undefined>
  similar_igdb?: IgdbCard[]
  patch_folder?: string
  screenshots?: string[]
  /** Local proxy URL for the game's wide banner art (fanart or a screenshot). */
  hero?: string
  /** What `hero` resolved to: `hero`, `fanart`, `screenshot`, or `cover`. */
  hero_source?: string
  /** Local proxy URL for the gameplay video RomM keeps, when there is one. */
  video?: string
  files?: RomFile[]
  target_name?: string
  media?: Media
  has_notes?: boolean
  has_soundtrack?: boolean
  soundtrack_count?: number
  notes_count?: number
  ra_id?: number
  achievement_count?: number
  /** hi2txt has a description for this machine, so its scores can be read. */
  highscore_supported?: boolean
  highscore_game?: string
}

/** What Big Picture's screensaver shows. */
export type ScreensaverKind = 'off' | 'art' | 'videos'

/** One table a hi2txt description extracted: the header and its rows. */
export interface HiScoreTable {
  id: string
  columns: string[]
  rows: string[][]
}

export interface HiScoreField {
  id: string
  value: string
}

export interface HighScoresResponse {
  rom_id: number
  /** The MAME machine name the score file is named after. */
  game: string
  enabled: boolean
  supported: boolean
  /**
   * `ok` when tables came back.  Otherwise why not: no decoder installed, no
   * file saved yet by MAME, a file hi2txt could not read, or unsupported.
   */
  state: 'ok' | 'no-decoder' | 'no-file' | 'unreadable' | 'unsupported'
  reason: string
  decoder: { installed: boolean; label?: string; kind?: string; definitions?: string }
  source: { name?: string; path?: string; folder?: string; size?: number; modified?: string }
  tables: HiScoreTable[]
  fields: HiScoreField[]
}

export interface HighScoreStatus {
  enabled: boolean
  decoder: { installed: boolean; label?: string; kind?: string; definitions?: string }
  command: string[]
  definitions_count: number
  known_games: number
  java: string
}

export interface IgdbCard {
  igdb_id?: number
  id?: number
  name: string
  slug?: string
  cover?: string
  cover_url?: string
  url?: string
  platform?: string
  year?: string | number
}

export interface Favorites {
  id: number
  name: string
  count: number
  ids: number[]
  can_write: boolean
}

export interface InstallJob {
  id: string
  rom_id: number
  name?: string
  kind?: 'rom' | 'bios' | string
  status: 'queued' | 'downloading' | 'verifying' | 'extracting' | 'done' | 'error' | 'canceled' | string
  progress?: number
  received?: number
  total?: number
  speed?: number
  message?: string
  error?: string
  platform?: string
  dest?: string
  started_at?: number
  finished_at?: number | null
  created_at?: string
}

export interface UploadJob {
  id: string
  name: string
  state: 'queued' | 'uploading' | 'scanning' | 'done' | 'error' | 'canceled' | string
  progress?: number
  received?: number
  total?: number
  speed?: number
  platform?: string
  error?: string
}

export interface Pulse {
  downloads?: InstallJob[]
  uploads?: UploadJob[]
  deeplink?: DeeplinkTarget | null
  installs?: InstalledRom[]
  /** What linked phones did on this machine since the last pulse. */
  phones?: PhoneNotice[]
  /** Games RomM sent to this machine since the last pulse. */
  requests?: RequestNotice[]
}

export interface RequestNotice {
  action: 'install' | 'refused'
  game?: string
  /** Why it can't be installed here. */
  reason?: string
}

/** `GET /api/requests`: whether RomM can send games to this machine. */
export interface RemoteInstallStatus {
  enabled: boolean
  state: 'unknown' | 'off' | 'on' | 'pair' | 'old' | 'disabled' | 'offline' | 'storage'
  /** What RomM calls this machine. */
  device?: string | null
}

/** `GET /api/screenscraper`: what keeps RomM from ScreenScraper; empty when RomM doesn't say. */
export interface ScreenScraperStatus {
  state: '' | 'ok' | 'off' | 'credentials' | 'unreachable'
}

export interface PhoneNotice {
  action: 'uninstall' | 'unlink'
  phone: string
  game?: string
}

export interface DeeplinkTarget {
  rom?: number
  platform?: string
  name?: string
  play?: boolean
  server?: string
  at?: string
  /** An arcade's setup code (`rommarcade://link?…`, #626). */
  link?: string
}

/* ----------------------------------------------------------- collections -- */

export interface Collection {
  id: number | string
  name: string
  description?: string
  rom_count?: number
  count?: number
  is_favorite?: boolean
  is_smart?: boolean
  is_virtual?: boolean
  /** This row is the Play Next queue, so it reads in the order games were added. */
  is_play_next?: boolean
  is_private?: boolean
  is_public?: boolean
  cover?: string | null
  cover_url?: string | null
  covers?: string[]
  rom_ids?: number[]
  owner?: string
  type?: string
  [key: string]: unknown
}

export interface CollectionList {
  collections: Collection[]
  can_write?: boolean
  reason?: string
}

export interface VirtualCollection {
  id: string
  name: string
  type?: string
  count?: number
  cover?: string
  is_virtual?: boolean
  is_favorite?: boolean
  is_smart?: boolean
  is_public?: boolean
  covers?: string[]
  rom_ids?: number[]
  description?: string
  [key: string]: unknown
}

/* ------------------------------------------------------------- game tabs -- */

export interface Note {
  id: number
  title: string
  content: string
  is_public: boolean
  tags: string[]
  created_at: string
  updated_at: string
  username: string
  user_id: number
  mine: boolean
}

export interface NotesResponse {
  rom_id: number
  count: number
  notes: Note[]
  user: { id: number; username: string }
  can_write?: boolean | null
  reason?: string
}

export interface Achievement {
  ra_id: number
  title: string
  description: string
  points: number
  rarity: number
  rarity_hardcore: number
  badge: string
  badge_lock: string
  type: string
  earned: string
  earned_hardcore: string
}

export interface AchievementsResponse {
  rom_id: number
  ra_id: number
  ra_username: string
  linked: boolean
  count: number
  earned: number
  hardcore: number
  points: number
  points_earned: number
  locked: number
  types: Record<'progression' | 'missable' | 'win_condition' | string, number>
  achievements: Achievement[]
}

export interface AchievementGameProgress {
  id: number
  name: string
  platform_name?: string
  platform_fs_slug?: string
  cover?: boolean
  ra_id: number
  earned: number
  total: number
  hardcore: number
  points: number
  points_earned: number
  percent: number
  completed: boolean
  last_awarded?: string
}

export interface AchievementTotals {
  games: number
  played: number
  completed: number
  earned: number
  total: number
  hardcore: number
  points: number
  points_earned: number
  percent: number
  points_percent: number
}

export interface AchievementsOverview {
  ra_username: string
  linked: boolean
  totals: AchievementTotals
  games: AchievementGameProgress[]
}

export interface SaveRow {
  id: number
  rom_id: number
  file_name: string
  slot: string | null
  emulator: string
  size: number
  updated_at: string
  created_at: string
  content_hash: string
  favorite: boolean
  labels: string[]
  public: boolean
  missing: boolean
  current?: boolean
  matches_local?: boolean
}

export interface LocalSave {
  name: string
  slot?: string
  size: number
  mtime: string
  hash: string
  dir: boolean
  main: boolean
  path: string
  title?: string
}

export interface SaveSlot {
  slot: string | null
  count: number
  latest: number | null
}

export interface SaveSnapshot {
  id: number
  kind: 'current' | 'branch' | 'archival' | string
  channel_id: string
  parent_snapshot_id: number | null
  created_at: string
  emulator: string
  device: string
  is_own_device: boolean
  is_hardcore: boolean
  is_pinned: boolean
  pin_count: number
  is_public: boolean
  save_id: number
  file_name: string
  size: number
  content_hash: string
  save_emulator: string
  save_core: string
  state_slots: number
  thumbnail: boolean
}

export interface SaveChannel {
  id: string
  label: string
  is_own: boolean
  owner: string
  is_public: boolean
  is_hardcore: boolean
  current_snapshot_id: number | null
  snapshot_count: number
  rom_file_id?: number | null
  created_at: string
  updated_at: string
  current: SaveSnapshot | null
}

export interface SaveLimits {
  retention?: number
  branch_days?: number
}

export interface SaveChannelsResponse {
  channels: SaveChannel[]
  channels_supported: boolean
  rom_file_id?: number
  limits?: SaveLimits
}

export interface SnapshotHistoryResponse {
  channel: SaveChannel
  snapshots: SaveSnapshot[]
  cursor: number | null
  more: boolean
  limits?: SaveLimits
}

export interface SavesResponse {
  rom_id: number
  slot: string
  provider: string
  binding: string[]
  bindable: Array<{
    id: string
    name?: string
    emulator?: string
    size?: number
    mtime?: string
    path?: string
    title?: string
    title_id?: string
  }>
  supported: boolean
  sync: SaveSyncStatus
  server: SaveRow[]
  slots: SaveSlot[]
  local: LocalSave[]
  playing: string
  playing_at?: string
  root: string
  title_id: string
  claimed: Array<Record<string, unknown>>
  synced?: boolean
  reason?: string
  device?: string
  /** RomM 5.5 save channels on this game's ROM file. */
  channels?: SaveChannel[]
  channels_supported?: boolean
  limits?: SaveLimits
  /** The emulator and libretro core this machine reads the save with. */
  emulator?: string
  core?: string
}

export interface LocalState {
  name: string
  path?: string
  size?: number
  mtime?: string
  core?: string
}

export interface ServerState {
  id: number
  file_name: string
  size?: number
  updated_at?: string
  emulator?: string
  core?: string
  here?: boolean
}

export interface StatesResponse {
  rom_id: number
  root: string
  launcher: string
  launcher_name: string
  supported: boolean
  local: LocalState[]
  server: ServerState[]
  reason?: string
  error?: string
}

export interface MediaItem {
  id: string | number
  file_id?: number | null
  file_name: string
  path?: string
  label: string
  kind: string
  size: number
  scraped: boolean
  source?: string
  title?: string
  author?: string
  source_url?: string
  url: string
}

export interface Media {
  supported: boolean
  manual: { items: MediaItem[]; can_redownload?: boolean; scrape_url?: string }
  walkthroughs: MediaItem[]
  screenshots: {
    scraped: Array<{ path: string; url: string }>
    files: MediaItem[]
    user: Array<{ id: number; file_name: string; size: number; url: string; username?: string }>
  }
}

export interface MediaResponse {
  media: Media
}

export interface SimilarGame {
  id: number
  name: string
  platform_name: string
  platform_slug: string
  cover: boolean
  score: number
  reasons: Array<{ facet: string; value: string }>
}

export interface SimilarResponse {
  rom_id: number
  items: SimilarGame[]
  unsupported: boolean
}

export interface PatcherCapabilities {
  extensions: string[]
}

export interface PatchResult {
  file?: string
  path?: string
  folder?: string
  bytes?: number
  validated?: boolean
  patch?: string
  uploaded?: boolean
  scan_task?: string
  romm?: Record<string, unknown>
  [key: string]: unknown
}

/* -------------------------------------------------------------- emulators -- */

export interface InstallMethod {
  id: string
  type: string
  app_id?: string | null
  remote?: string | null
  scope?: string | null
  package?: string | null
  manager?: string | null
  url?: string | null
  requires_root?: boolean
  applicable?: boolean
  available?: boolean
  reason?: string | null
  /** Android: the emulator's own build for this processor, which the app can install. */
  apk?: { package?: string; version?: string } | null
  /** Android TV: the page needs a web browser, which a TV has not. */
  needs_browser?: boolean
  /** What the install adds to the system first: `flatpak`, or `libraries` for an AppImage. */
  setup?: string
  /** The desktop asks for an administrator's password before it starts. */
  needs_admin?: boolean
  /** The install page for a manual method (Play Store or the emulator's downloads). */
  source?: string | null
  notes?: string[]
}

export interface EmulatorInstall {
  variant?: string
  kind?: string
  app_id?: string | null
  version?: string | null
  branch?: string | null
  scope?: string | null
  path?: string | null
  evidence?: string
  /** A Mac app in the user's own Applications folder, which EmuLibrary may remove. */
  removable?: boolean
  /** What removes it, where that is another program: winget on Windows. */
  manager?: string
}

export interface Emulator {
  id: string
  name: string
  platforms?: string[]
  homepage?: string
  capabilities?: Record<string, boolean>
  launcher_ids?: string[]
  installed?: boolean
  install_state?: string
  preferred_variant?: string
  installs?: EmulatorInstall[]
  install_methods?: InstallMethod[]
  core?: string
  binaries?: string[]
  setup?: string[]
  other_build?: boolean
}

export interface EmulationEmulators {
  emulators: Emulator[]
  reason?: string
}

export interface EmulationPlatform {
  platform: string
  known: boolean
  emulator?: Emulator
  emulators?: Emulator[]
  choice?: string
  bios?: BiosSummary | null
  saves?: unknown
  core?: string
  cores?: CoreList
  input?: InputStatus
  configs?: ConfigSummary[]
  [key: string]: unknown
}

export interface BiosFile {
  name: string
  status?: string
  target?: string
  installed?: boolean
  required?: boolean
  [key: string]: unknown
}

export interface BiosSummary {
  platform?: string
  emulator?: string
  groups?: Array<{ name: string; files?: BiosFile[] }>
  files?: BiosFile[]
  search_paths?: string[]
  missing?: string[]
  complete?: boolean
  [key: string]: unknown
}

export interface Core {
  name: string
  installed?: boolean
  preferred?: boolean
  display_name?: string
  file?: string
  url?: string
  [key: string]: unknown
}

export interface CoreList {
  platform?: string
  directory?: string
  cores?: Core[]
  installed?: Core[]
  preferred?: string[]
  missing?: string[]
  platform_core?: string
  can_install?: boolean
  install_note?: string
  reason?: string
  [key: string]: unknown
}

export interface InputStatus {
  platform?: string
  emulator?: string
  pads?: Array<{ name: string; guid?: string; connected?: boolean }>
  profile?: string
  profiles?: string[]
  settings_file?: string
  supported?: boolean
  reason?: string
  [key: string]: unknown
}

export interface ConfigSummary {
  id?: string
  name?: string
  emulator?: string
  [key: string]: unknown
}

export interface EmulationLayout {
  requested_preset?: string
  preset?: string
  root?: string
  roms_root?: string
  bios_root?: string
  saves_root?: string
  states_root?: string
  tools_root?: string
  naming?: string
  configured?: boolean
  detected?: boolean
  exists?: boolean
  warnings?: string[]
  created?: string[]
  presets?: Array<{ id: string; label: string; description: string; naming?: string; available?: boolean }>
  platforms?: Array<{ id: string; name: string; folder: string }>
}

export interface CheevosEmulator {
  emulator: string
  name?: string
  installed?: boolean
  supported?: boolean
  username?: string
  token_set?: boolean
  enabled?: boolean
  reason?: string
  platforms?: string[]
}

export interface CheevosPlatformSupport {
  supported?: boolean
  reason?: string
  cores?: string[]
  hardcore?: boolean
}

export interface CheevosAccountRow {
  emulator: string
  name?: string
  installed?: boolean
  supported?: boolean
  signed_in?: boolean
  username?: string
  token_set?: boolean
  hardcore?: boolean
  reason?: string
  platforms?: Record<string, CheevosPlatformSupport>
}

export interface Cheevos {
  username?: string
  token_set?: boolean
  saved?: boolean
  legacy?: boolean
  account?: { username?: string; token_set?: boolean; legacy?: boolean; saved?: boolean }
  accounts?: CheevosAccountRow[]
  unsupported?: Array<{ emulator: string; name?: string; reason?: string }>
  emulators?: CheevosEmulator[]
  core_support?: Record<string, unknown>
  error?: string
  [key: string]: unknown
}

export interface EmulationJob {
  id: string
  state: 'queued' | 'running' | 'succeeded' | 'failed' | 'canceled' | string
  phase?: string
  progress?: number
  message?: string
  error?: string | { code?: string; message?: string; remediation?: string | null }
  [key: string]: unknown
}

export interface EmulatorUpdateRow {
  emulator: string
  name?: string
  kind?: string
  scope?: string
  app_id?: string | null
  path?: string | null
  current_version?: string
  latest_version?: string
  published_at?: string
  asset?: string
  /** Cause code for a release-feed read failure; the page owns the sentence. */
  reason_code?: string
  /** Machine text for the Details disclosure; never the sentence. */
  detail?: string
  /** Why this build is listed without an update button (manual / system rows). */
  reason?: string
  [key: string]: unknown
}

export interface EmulatorUpdates {
  updates: EmulatorUpdateRow[]
  manual: EmulatorUpdateRow[]
  system: EmulatorUpdateRow[]
  /** Release feeds that could not be read: a failed check, not an owner. */
  failed?: EmulatorUpdateRow[]
  checked_at?: string
  /** How many updates the last check found; the server sends it with the lists. */
  count?: number
  error?: string
}

/* --------------------------------------------------------------- jukebox -- */

export interface Track {
  id: number
  rom_id?: number
  rom_file_id?: number
  file_id?: number
  file_name?: string
  title?: string
  artist?: string
  album?: string
  group?: string
  genre?: string
  year?: string | number | null
  track?: number | string | null
  disc?: number | string | null
  duration?: number
  favorite?: boolean
  cover?: string
  has_cover?: boolean
  game?: string
  platform?: string
  platform_slug?: string
  url?: string
  stream?: string
  path?: string
  size?: number
  playable?: boolean
  tagged?: boolean
  labels?: string[]
  [key: string]: unknown
}

export interface MusicGame {
  rom_id: number
  name: string
  platform?: string
  platform_slug?: string
  platform_id?: number
  cover?: string
  count?: number
  tracks?: number
  duration?: number
  [key: string]: unknown
}

export interface MusicHome {
  tracks: number
  duration: number
  games: MusicGame[]
  games_total: number
  playlists: Array<{ id: number; name: string; tracks?: number; description?: string; public?: boolean; owner?: string }>
  error?: string
}

export interface TrackList {
  items: Track[]
  total?: number
  offset?: number
  limit?: number
}

export interface SoundtrackList {
  rom_id: number
  count: number
  files: Track[]
  bytes: number
  folder: string
  can_write?: boolean | null
  reason?: string
}

export interface FacetRow {
  value?: string
  count?: number
  id?: number
  slug?: string
  name?: string
  [key: string]: unknown
}

export interface FacetPage {
  items: FacetRow[]
  total?: number
  offset?: number
  limit?: number
}

export interface PlayerSnapshot {
  track?: Track | null
  playing?: boolean
  position?: number
  volume?: number
  queue?: Track[]
  index?: number
  repeat?: 'off' | 'all' | 'one'
  shuffle?: boolean
  [key: string]: unknown
}

/* --------------------------------------------------------------- server -- */

export interface ProbeResult {
  ok: boolean
  server?: {
    version?: string
    /** Only with a sign-in: an address alone answers without one. */
    user?: RomMServerUser | null
    platforms?: number | null
  }
}

export interface PairStart {
  user_code?: string
  verification_url?: string
  device_code?: string
  interval?: number
  expires_in?: number
  [key: string]: unknown
}

/** One thing RomMArcade asks RomM to let it do. */
export interface ServerPermission {
  scope: string
  words: string
  granted: boolean
  /** False when the RomM account lacks it, so pairing again can't bring it. */
  account_has: boolean
}

export interface ServerPermissions {
  /** False when RomM doesn't say which scopes the token in use has. */
  known: boolean
  permissions: ServerPermission[]
}

/** An arcade this phone linked (#626): an entry of the machine picker. */
export interface LinkedArcade {
  id: string
  name: string
  device_id?: string | null
  server: string
  host: string
  linked_at: string
  /** Linked since phones can manage machines (#627). */
  can_manage?: boolean
}

/** A phone that may manage this machine. */
export interface LinkedPhone {
  id: string
  name: string
  linked_at: string
}

/** What a linked machine answers about itself (#627). */
export interface MachineState {
  name: string
  version: string
  server?: string | null
  installs: InstalledRom[]
  downloads: InstallJob[]
}

export interface ArcadeList {
  arcades: LinkedArcade[]
  /** "" for this phone, else the chosen arcade's id. */
  selected: string
}

export interface ArcadeSent {
  /** The machine is set up already: there is nothing for RomM to approve. */
  manage_only?: boolean
  user_code?: string
  server: string
  target: { host: string; name: string; id: string; manage_host?: string }
}

export interface ArcadeScope {
  scope: string
  words: string
}

/** The waiting arcade as RomM shows it to the approving user. */
export interface ArcadePending {
  server: string
  user: string
  name?: string | null
  platform?: string | null
  requested: ArcadeScope[]
  allowed: ArcadeScope[]
  missing: ArcadeScope[]
}

/** Where the phone-link screen stands (#624). */
export interface LinkStatus {
  phase: 'waiting' | 'pairing' | 'linked' | 'denied' | 'expired' | 'failed' | 'closed'
  server?: string | null
  user_code?: string | null
  user?: string | null
  /** The phone that scanned the code. */
  phone?: string | null
  error?: string | null
  expires_in?: number
}

/** The phone-link screen's QR code and the address it points at (#624). */
export interface LinkOpen {
  url: string
  qr_svg: string
  address: string
  port: number
  name: string
  expires_in: number
  state: LinkStatus
}

export interface PairPoll {
  status?: 'approved' | 'denied' | 'expired' | 'pending' | string
  user?: { username?: string; [key: string]: unknown }
  error?: string
  [key: string]: unknown
}

export interface SupportedPlatform {
  id?: number
  slug: string
  fs_slug?: string
  name: string
  display_name?: string
  manufacturer?: string
  family_name?: string
  game_count?: number
}

export interface LinesResponse {
  lines: string[]
}

export interface ServerMessage {
  error?: string
  [key: string]: unknown
}
