// Fetch wrapper for the local RomMArcade API.

class ApiError extends Error {
  constructor(message, status = 0, payload = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.payload = payload || {};
  }
}

const LOADING_DELAY_MS = 220;
const LOADING_MIN_MS = 500;
let loadingCount = 0;
let loadingTimer = null;
let loadingShownAt = 0;
let loadingNode = null;
let hideTimer = null;

function loadingOverlay() {
  if (loadingNode) return loadingNode;
  if (!document.body) return null;
  loadingNode = document.createElement("div");
  loadingNode.className = "retro-loading";
  loadingNode.hidden = true;
  loadingNode.setAttribute("role", "status");
  loadingNode.setAttribute("aria-live", "polite");
  loadingNode.innerHTML = `
    <div class="retro-loading-card">
      <div class="retro-loading-brand">ROMM <span>ARCADE</span></div>
      <div class="retro-loading-title">LOADING FROM ROMM</div>
      <div class="retro-loading-bar" aria-hidden="true">${"<i></i>".repeat(8)}</div>
      <div class="retro-loading-note">READING THE LIBRARY · PLEASE STAND BY</div>
    </div>`;
  document.body.append(loadingNode);
  return loadingNode;
}

function showLoading() {
  const node = loadingOverlay();
  if (!node) return;
  node.hidden = false;
  loadingShownAt = Date.now();
  requestAnimationFrame(() => node.classList.add("on"));
}

function hideLoading() {
  if (!loadingNode) return;
  loadingNode.classList.remove("on");
  loadingNode.hidden = true;
}

function beginLoading() {
  loadingCount += 1;
  if (loadingCount > 1) return;
  clearTimeout(hideTimer);
  loadingTimer = setTimeout(showLoading, LOADING_DELAY_MS);
}

function endLoading() {
  loadingCount = Math.max(0, loadingCount - 1);
  if (loadingCount) return;
  clearTimeout(loadingTimer);
  loadingTimer = null;
  if (!loadingNode || loadingNode.hidden) return;
  const wait = Math.max(0, LOADING_MIN_MS - (Date.now() - loadingShownAt));
  clearTimeout(hideTimer);
  hideTimer = setTimeout(hideLoading, wait);
}

/**
 * The full-screen "reading the library" bar is opt-in and rare: a view that can
 * show a skeleton uses that instead, and a save, a note or a starred track shows
 * nothing at all. `loading: true` is for the few moments with nothing to show —
 * a whole-library reload, or a server switch. `quiet` is kept on the call sites
 * below because it reads as intent, but it no longer decides anything.
 */
async function request(path, { method = "GET", body = null, timeout = 30000, loading = false } = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeout);
  if (loading) beginLoading();
  try {
    const response = await fetch(path, {
      method,
      cache: "no-store",
      headers: body ? { "Content-Type": "application/json" } : {},
      body: body ? JSON.stringify(body) : undefined,
      signal: controller.signal,
    });
    const text = await response.text();
    let payload = null;
    if (text) {
      try { payload = JSON.parse(text); } catch { payload = { error: text }; }
    }
    if (!response.ok) {
      throw new ApiError(payload?.error || `Request failed (${response.status})`, response.status, payload);
    }
    return payload;
  } catch (error) {
    if (error.name === "AbortError") throw new ApiError("The RomMArcade service did not answer in time.", 0);
    throw error;
  } finally {
    clearTimeout(timer);
    if (loading) endLoading();
  }
}

/** Run a whole-screen load with the retro bar over it (reload, server switch). */
async function withLoadingBar(task) {
  beginLoading();
  try {
    return await task();
  } finally {
    endLoading();
  }
}

// The jukebox sends lists (`platform_ids`) as repeated parameters, which RomM
// reads as one group; everything else is a scalar.
function musicQuery(params = {}) {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params || {})) {
    if (value === null || value === undefined || value === "") continue;
    if (Array.isArray(value)) {
      for (const item of value) query.append(key, String(item));
    } else {
      query.set(key, String(value));
    }
  }
  return query.toString();
}

export const api = {
  status: () => request("/api/status", { quiet: true }),
  update: () => request("/api/update"),
  checkUpdate: (force = true) => request("/api/update/check", { method: "POST", body: { force: Boolean(force) }, timeout: 45000 }),
  installUpdate: () => request("/api/update/install", { method: "POST", body: {}, timeout: 30000 }),
  dismissUpdate: (version) => request("/api/update/dismiss", { method: "POST", body: { version } }),
  config: () => request("/api/config"),
  saveConfig: (body) => request("/api/config", { method: "PUT", body }),
  testServer: (body) => request("/api/config/test", { method: "POST", body, timeout: 40000 }),
  pairStart: (body) => request("/api/config/pair/start", { method: "POST", body, timeout: 40000 }),
  pairPoll: (body) => request("/api/config/pair/poll", { method: "POST", body, timeout: 40000 }),
  servers: () => request("/api/servers"),
  addServer: (body) => request("/api/servers", { method: "POST", body }),
  activateServer: (id) => request(`/api/servers/${encodeURIComponent(id)}/activate`, { method: "POST" }),
  removeServer: (id) => request(`/api/servers/${encodeURIComponent(id)}`, { method: "DELETE" }),
  platforms: (options = {}) => request("/api/platforms", { timeout: 60000, ...options }),
  // RomM's supported catalogue, already filtered to the platforms this library
  // does not have. Adding one creates its folder and scans it on the server.
  supportedPlatforms: (options = {}) => request("/api/platforms/supported", { timeout: 120000, ...options }),
  addPlatform: (body) => request("/api/platforms", { method: "POST", body, timeout: 180000 }),
  // The settings list: every platform, including the ones hidden on this
  // device.  Behind the operator PIN when kiosk mode is on.
  platformsAll: (options = {}) => request("/api/platforms?all=1", { timeout: 60000, ...options }),
  // The desktop window, not the document: F11 in an app window is a window
  // action, and only the shell can do it.
  windowFullscreen: (fullscreen = null) =>
    request("/api/window/fullscreen", { method: "POST", body: { fullscreen }, quiet: true }),
  kiosk: () => request("/api/kiosk", { quiet: true }),
  kioskUnlock: (pin) => request("/api/kiosk/unlock", { method: "POST", body: { pin }, quiet: true }),
  kioskLock: () => request("/api/kiosk/lock", { method: "POST", body: {}, quiet: true }),
  kioskEnable: (pin) => request("/api/kiosk/enable", { method: "POST", body: { pin } }),
  kioskDisable: (pin) => request("/api/kiosk/disable", { method: "POST", body: { pin } }),
  kioskSetPin: (current, pin) => request("/api/kiosk/pin", { method: "POST", body: { current, pin } }),

  roms: (params, options = {}) => {
    const query = new URLSearchParams();
    for (const [key, value] of Object.entries(params || {})) {
      if (value !== null && value !== undefined && value !== "") query.set(key, value);
    }
    if (options.fresh) query.set("fresh", "1");
    return request(`/api/roms?${query}`, { timeout: 60000, ...options });
  },
  rom: (id, options = {}) => request(`/api/roms/${Number(id)}`, { timeout: 60000, ...options }),
  collections: (fresh = false) => request(`/api/collections${fresh ? "?fresh=1" : ""}`),
  scanTask: (id) => request(`/api/tasks/${encodeURIComponent(id)}`),
  collectionRoms: (id, { sort = "name", smart = false } = {}) =>
    request(`/api/collections/${Number(id)}/roms?sort=${encodeURIComponent(sort)}${smart ? "&smart=1" : ""}`),
  // A virtual collection is named by RomM with an opaque id, so it travels in
  // the query string rather than a path segment.
  virtualCollections: (type = "collection") =>
    request(`/api/collections/virtual?type=${encodeURIComponent(type)}`),
  virtualCollectionRoms: (id, { sort = "name", type = "collection" } = {}) =>
    request(`/api/collections/virtual/roms?sort=${encodeURIComponent(sort)}`
      + `&type=${encodeURIComponent(type)}&id=${encodeURIComponent(id)}`),
  createCollection: (body) => request("/api/collections", { method: "POST", body }),
  updateCollection: (id, body) => request(`/api/collections/${Number(id)}`, { method: "PUT", body }),
  deleteCollection: (id) => request(`/api/collections/${Number(id)}`, { method: "DELETE" }),
  addToCollection: (id, romIds) =>
    request(`/api/collections/${Number(id)}/roms`, { method: "POST", body: { rom_ids: romIds.map(Number) } }),
  removeFromCollection: (id, romIds) =>
    request(`/api/collections/${Number(id)}/roms`, { method: "DELETE", body: { rom_ids: romIds.map(Number) } }),
  romMedia: (id, fresh = false) => request(`/api/roms/${Number(id)}/media${fresh ? "?fresh=1" : ""}`, { timeout: 60000 }),
  uploadRomDoc: (id, category, fileName, content) => request(`/api/roms/${Number(id)}/media/${category}/upload`, {
    method: "POST", body: { file_name: fileName, content }, timeout: 240000,
  }),
  addGamefaqs: (id, url) => request(`/api/roms/${Number(id)}/media/walkthrough/gamefaqs`, {
    method: "POST", body: { url }, timeout: 180000,
  }),
  deleteRomDoc: (id, category, fileId) => request(`/api/roms/${Number(id)}/media/doc/delete`, {
    method: "POST", body: { category, file_id: Number(fileId) },
  }),
  redownloadManual: (id) => request(`/api/roms/${Number(id)}/media/manual/redownload`, {
    method: "POST", body: {}, timeout: 180000,
  }),
  deleteManual: (id) => request(`/api/media/${Number(id)}/manual`, { method: "DELETE" }),
  uploadRomScreenshot: (id, fileName, content) => request(`/api/roms/${Number(id)}/media/screenshot/upload`, {
    method: "POST", body: { file_name: fileName, content }, timeout: 240000,
  }),
  deleteRomScreenshot: (id, screenshotId) => request(`/api/roms/${Number(id)}/media/screenshot/${Number(screenshotId)}`, {
    method: "DELETE",
  }),
  firmware: (platformId) => request(`/api/firmware/${Number(platformId)}`),
  uploadFirmware: (platformId, fileName, content) => request("/api/firmware/upload", {
    method: "POST",
    body: { platform_id: Number(platformId), file_name: fileName, content },
    timeout: 180000,
  }),
  deleteFirmware: (id) => request(`/api/firmware/${Number(id)}/delete`, { method: "POST", body: {} }),
  localBios: (platformId) => request(`/api/bios/local/${Number(platformId)}`),
  deleteLocalBios: (platformId, name) => request("/api/bios/local/delete", {
    method: "POST", body: { platform_id: Number(platformId), name },
  }),
  repairBios: (platformId) => request("/api/bios/repair", {
    method: "POST", body: { platform_id: Number(platformId) },
  }),
  downloadStorage: (platformId, kind = "hdd") => request("/api/storage/download", {
    method: "POST", body: { platform_id: Number(platformId), kind },
  }),
  emulation: () => request("/api/emulation", { timeout: 60000, quiet: true }),
  emulatorUpdates: (force = false) => request(`/api/emulation/updates${force ? "?force=1" : ""}`, { timeout: 120000, quiet: true }),
  checkEmulatorUpdates: () => request("/api/emulation/updates/check", { method: "POST", body: {}, timeout: 180000, quiet: true }),
  updateEmulator: (body) => request("/api/emulation/update", { method: "POST", body, timeout: 60000, quiet: true }),
  cheevos: () => request("/api/emulation/cheevos", { timeout: 60000 }),
  cheevosLogin: (body) => request("/api/emulation/cheevos/login", { method: "POST", body, timeout: 60000 }),
  cheevosLogout: (emulator, forget = false) => request("/api/emulation/cheevos/logout", {
    method: "POST", body: { emulator, forget }, timeout: 30000,
  }),
  emulationJob: (id) => request(`/api/emulation/jobs/${encodeURIComponent(id)}`, { timeout: 60000, quiet: true }),
  emulationEmulators: (platform = "") => request(`/api/emulation/emulators${platform ? `?platform=${encodeURIComponent(platform)}` : ""}`, { timeout: 60000, quiet: true }),
  emulationPlatform: (platform) => request(`/api/emulation/platform/${encodeURIComponent(platform)}`, { timeout: 60000, quiet: true }),
  emulationChooseEmulator: (platform, emulator) => request(`/api/emulation/platform/${encodeURIComponent(platform)}/emulator`, {
    method: "POST", body: { emulator }, timeout: 60000,
  }),
  emulationBios: (platform, emulator = "") => request(`/api/emulation/bios?platform=${encodeURIComponent(platform)}${emulator ? `&emulator=${encodeURIComponent(emulator)}` : ""}`, { timeout: 60000, quiet: true }),
  emulationSaves: (platform, emulator = "") => request(`/api/emulation/saves?platform=${encodeURIComponent(platform)}${emulator ? `&emulator=${encodeURIComponent(emulator)}` : ""}`, { timeout: 60000, quiet: true }),
  emulationInput: (platform) => request(`/api/emulation/input?platform=${encodeURIComponent(platform)}`, { timeout: 60000, quiet: true }),
  emulationPrepareInput: (platform) => request("/api/emulation/input", { method: "POST", body: { platform }, timeout: 60000, quiet: true }),
  emulationLayout: () => request("/api/emulation/layout", { timeout: 60000, quiet: true }),
  setEmulationLayout: (body) => request("/api/emulation/layout", { method: "PUT", body, timeout: 60000, quiet: true }),
  emulationLaunch: (params) => {
    const query = new URLSearchParams();
    for (const [key, value] of Object.entries(params || {})) {
      if (value !== null && value !== undefined && value !== "") query.set(key, value);
    }
    return request(`/api/emulation/launch-plan?${query}`, { timeout: 60000, quiet: true });
  },
  emulationConfigs: (params = {}) => {
    const query = new URLSearchParams();
    for (const [key, value] of Object.entries(params)) {
      if (value !== null && value !== undefined && value !== "") query.set(key, value);
    }
    return request(`/api/emulation/configs?${query}`, { timeout: 60000, quiet: true });
  },
  emulationConfig: (id) => request(`/api/emulation/configs/${encodeURIComponent(id)}`, { timeout: 60000, quiet: true }),
  emulationInstall: (body) => request("/api/emulation/install", { method: "POST", body, timeout: 60000, quiet: true }),
  emulationUninstall: (body) => request("/api/emulation/uninstall", { method: "POST", body, timeout: 300000, quiet: true }),
  emulationCores: (params = {}) => {
    const query = new URLSearchParams(Object.entries(params).filter(([, value]) => value !== undefined && value !== null && value !== ""));
    return request(`/api/emulation/cores?${query}`, { timeout: 60000, quiet: true });
  },
  emulationCoreInstall: (body) => request("/api/emulation/cores/install", { method: "POST", body, timeout: 180000, quiet: true }),
  emulationCoreUninstall: (body) => request("/api/emulation/cores/uninstall", { method: "POST", body, timeout: 60000, quiet: true }),
  emulationJob: (id) => request(`/api/emulation/jobs/${encodeURIComponent(id)}`, { timeout: 60000, quiet: true }),
  displays: () => request("/api/displays"),
  library: () => request("/api/library", { timeout: 60000 }),
  saveLibrary: (body) => request("/api/library", { method: "POST", body, timeout: 60000 }),
  installs: (options = {}) => request("/api/installs", options),
  uninstall: (romId, removeSaves = true) => request(`/api/installs/${Number(romId)}/uninstall`, { method: "POST", body: { remove_saves: Boolean(removeSaves) } }),
  repairInstalls: () => request("/api/installs/repair", { method: "POST" }),
  downloads: () => request("/api/downloads", { quiet: true }),
  pulse: () => request("/api/pulse", { quiet: true }),
  cancelDownload: (id) => request(`/api/downloads/${encodeURIComponent(id)}/cancel`, { method: "POST" }),
  install: (romId) => request("/api/install", { method: "POST", body: { rom_id: romId } }),
  bios: (platformId, firmwareId = null) => request("/api/bios", {
    method: "POST",
    body: { platform_id: platformId, ...(firmwareId ? { firmware_id: Number(firmwareId) } : {}) },
  }),
  play: (romId, dryRun = false, allowOutdated = false) => request("/api/play", {
    method: "POST", body: { rom_id: romId, dry_run: dryRun, allow_outdated: allowOutdated },
  }),
  deeplink: () => request("/api/deeplink", { quiet: true }),
  pushDeeplink: (url) => request("/api/deeplink", { method: "POST", body: { url } }),
  history: () => request("/api/history"),
  romSaves: (id, options = {}) => request(`/api/roms/${Number(id)}/saves`, { timeout: 60000, ...options }),
  romNotes: (id, options = {}) => request(`/api/roms/${Number(id)}/notes`, { timeout: 60000, ...options }),
  saveRomNote: (id, body) => request(`/api/roms/${Number(id)}/notes`, { method: "POST", body, timeout: 30000 }),
  updateRomNote: (id, noteId, body) => request(`/api/roms/${Number(id)}/notes/${Number(noteId)}`, { method: "PUT", body, timeout: 30000 }),
  deleteRomNote: (id, noteId) => request(`/api/roms/${Number(id)}/notes/${Number(noteId)}`, { method: "DELETE", timeout: 30000 }),
  romAchievements: (id, options = {}) => request(`/api/roms/${Number(id)}/achievements`, { timeout: 60000, ...options }),
  romSimilar: (id, fresh = false) => request(`/api/roms/${Number(id)}/similar${fresh ? "?fresh=1" : ""}`, { timeout: 60000 }),
  romByIgdb: (id) => request(`/api/roms/by-igdb/${Number(id)}`, { timeout: 30000 }),
  romPatch: (id, body) => request(`/api/roms/${Number(id)}/patch`, {
    method: "POST", body, timeout: 3600000,
  }),
  // -- jukebox ---------------------------------------------------------
  musicHome: (fresh = false) => request(`/api/music${fresh ? "?fresh=1" : ""}`, { timeout: 60000 }),
  musicTracks: (params = {}) => request(`/api/music/tracks?${musicQuery(params)}`, { timeout: 60000 }),
  musicFavorites: (params = {}) => request(`/api/music/favorites?${musicQuery(params)}`, { timeout: 60000 }),
  musicGames: (params = {}) => request(`/api/music/games?${musicQuery(params)}`, { timeout: 60000 }),
  musicFacet: (kind, params = {}) => request(`/api/music/facets/${encodeURIComponent(kind)}?${musicQuery(params)}`, { timeout: 60000 }),
  musicPlaylists: () => request("/api/music/playlists", { timeout: 60000 }),
  musicPlaylistTracks: (id, params = {}) => request(`/api/music/playlists/${Number(id)}/tracks?${musicQuery(params)}`, { timeout: 60000 }),
  favoriteTracks: (romFileIds, favorite = true) => request("/api/music/favorite", {
    method: "POST", body: { rom_file_ids: (romFileIds || []).map(Number), favorite: Boolean(favorite) },
  }),
  romSoundtracks: (id, fresh = false) => request(`/api/roms/${Number(id)}/soundtracks${fresh ? "?fresh=1" : ""}`, { timeout: 120000, quiet: true }),
  // Uploading and retagging show their own progress in the tab: the full-screen
  // "loading from RomM" curtain belongs to page loads, not to each file.
  inspectSoundtrack: (fileName, content) => request("/api/soundtracks/inspect", {
    method: "POST", body: { file_name: fileName, content }, timeout: 120000, quiet: true,
  }),
  uploadSoundtrack: (id, fileName, content, tags = null, rename = true) => request(`/api/roms/${Number(id)}/soundtracks`, {
    method: "POST",
    body: { file_name: fileName, content, tags: tags || undefined, rename: Boolean(rename) },
    timeout: 600000, quiet: true,
  }),
  deleteSoundtrack: (id, fileId) => request(`/api/roms/${Number(id)}/soundtracks/${Number(fileId)}`, {
    method: "DELETE", timeout: 60000, quiet: true,
  }),
  retagSoundtracks: (id, body) => request(`/api/roms/${Number(id)}/soundtracks/retag`, {
    method: "POST", body, timeout: 600000, quiet: true,
  }),
  rescanRom: (id) => request(`/api/roms/${Number(id)}/rescan`, { method: "POST", body: {}, timeout: 60000, quiet: true }),
  playerState: (state) => request("/api/player", { method: "POST", body: state, timeout: 8000, quiet: true }),
  playerCommand: () => request("/api/player/command", { timeout: 8000, quiet: true }),
  romStates: (id, options = {}) => request(
    `/api/roms/${Number(id)}/states${options.fresh ? "?fresh=1" : ""}`,
    { timeout: 60000, ...options },
  ),
  downloadState: (romId, stateId) => request(`/api/roms/${Number(romId)}/states/${Number(stateId)}/download`, { method: "POST", body: {}, timeout: 180000 }),
  useState: (romId, stateId) => request(`/api/roms/${Number(romId)}/states/${Number(stateId)}/download`, { method: "POST", body: {}, timeout: 180000 }),
  playState: (romId, stateId) => request(`/api/roms/${Number(romId)}/states/${Number(stateId)}/play`, { method: "POST", body: {}, timeout: 180000 }),
  clearStates: (romId) => request(`/api/roms/${Number(romId)}/states/clear`, { method: "POST", body: {}, timeout: 60000 }),
  uploadLocalState: (romId, name) => request(`/api/roms/${Number(romId)}/states/upload`, { method: "POST", body: { name }, timeout: 180000 }),
  restoreSave: (romId, saveId, play = false) => request(`/api/roms/${Number(romId)}/saves/restore`, { method: "POST", body: { save_id: Number(saveId), play: Boolean(play) }, timeout: 180000 }),
  uploadLocalSave: (romId, name) => request(`/api/roms/${Number(romId)}/saves/upload`, { method: "POST", body: { name }, timeout: 120000 }),
  bindSaves: (romId, artifacts) => request(`/api/roms/${Number(romId)}/saves/bind`, { method: "POST", body: { artifacts: (artifacts || []).map(String) }, timeout: 60000 }),
  setSaveSlot: (romId, slot) => request(`/api/roms/${Number(romId)}/saves/slot`, { method: "POST", body: { slot }, timeout: 60000 }),
  createSaveSlot: (romId, slot, seed = true) => request(`/api/roms/${Number(romId)}/saves/slots`, { method: "POST", body: { slot, seed: Boolean(seed) }, timeout: 120000 }),
  saveFavorite: (id, value) => request(`/api/saves/${Number(id)}/favorite`, { method: "POST", body: { is_favorite: Boolean(value) } }),
  saveVisibility: (id, value) => request(`/api/saves/${Number(id)}/visibility`, { method: "POST", body: { is_public: Boolean(value) } }),
  saveLabels: (id, labels) => request(`/api/saves/${Number(id)}/labels`, { method: "POST", body: { labels } }),
  renameSave: (id, name) => request(`/api/saves/${Number(id)}/rename`, { method: "POST", body: { file_name: name } }),
  deleteSave: (id) => request(`/api/saves/${Number(id)}/delete`, { method: "POST", body: {} }),
  deleteSaves: (ids) => request("/api/saves/delete", { method: "POST", body: { saves: ids } }),
  deleteStates: (ids) => request("/api/states/delete", { method: "POST", body: { states: ids } }),
  log: (lines = 200) => request(`/api/log?lines=${lines}`),
};

export { ApiError };

export { withLoadingBar };
