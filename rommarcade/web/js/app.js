// RomMArcade web client: hash routing, library views, installs, deep links.
import { api, withLoadingBar } from "./api.js";
import { openPinDialog } from "./pin.js";
import { jukeboxPage, soundtrackSection, mountPlayer } from "./jukebox.js";
import {
  h, icon, toast, openModal, closeModal, emptyState, coverImage, gameCard, gameRow,
  platformCard, platformArt, skeletonGrid, pageSkeleton, fmtBytes, fmtSpeed, timeAgo, shortDate, debounce, initials,
  installLabel,
} from "./ui.js";

const state = {
  status: null,
  config: null,
  platforms: null,
  installs: null,
  emulation: null,
  emulatorUpdates: null,
  emulationPlatform: "",
  collections: null,
  routeName: "",
  emulationJob: null,
  emulationJobPoll: null,
  downloads: [],
  uploads: [],
  history: null,
  renderToken: 0,
  seenDone: new Set(),
  seenErrors: new Set(),
  downloadsPrimed: false,
  sessionStart: Date.now() / 1000,
  installRenderJobs: new Set(),
  pendingPlay: new Map(),
  pendingSave: null,
  autoPlay: null,
  // The last launch that failed, kept so the game page can show why until the
  // game is played again (or the window is reloaded).
  playError: null,
  trayHidden: 0,
  biosTimer: null,
  biosBatch: null,
  timer: null,
  updateTimer: null,
  updateAnnounced: "",
  updateChecking: false,
  updateStartupCheck: false,
  updateError: "",
  restarting: false,
  setup: null,
  setupReturn: null,
  sort: {},
  view: {},
  // The Platforms page starts on the systems that have games; the other side
  // of the filter is where a platform waiting for its first ROM lives.
  platformFilter: "games",
  mediaPane: {},
  pollTick: 0,
  cache: { library: null, games: new Map(), romLists: new Map() },
};

const viewEl = document.getElementById("view");
const topbar = document.getElementById("topbar");
const searchEl = document.getElementById("search");
const trayEl = document.getElementById("downloadTray");

// ---------------------------------------------------------------- boot ----
async function boot() {
  // The player bar lives on <body> so the music keeps playing across routes.
  mountPlayer();
  let status = null;
  try {
    status = await api.status();
  } catch (error) {
    showFatal(error.message);
    return;
  }
  state.status = status;
  try {
    const cfg = await api.config();
    state.config = cfg.config;
  } catch { state.config = null; }
  applyDisplayMode();
  finishBoot();
  paintUpdatePill();
  announceUpdate();
  // Look for a new release once per launch. The server keeps its own cache, so
  // this is a cheap no-op when something checked ten minutes ago.
  if (!state.updateStartupCheck) {
    state.updateStartupCheck = true;
    setTimeout(() => checkForUpdates({ force: false, quiet: true }), 1200);
    // EmuLibrary's inventory is only asked once per launch: the flatpak check
    // costs a remote round trip, and the pill reads the cached answer.
    setTimeout(() => { void loadEmulatorUpdates(false); }, 3200);
  }
  if (!status.configured) {
    if (location.hash !== "#/setup") location.hash = "#/setup";
  }
  if (kioskCabinet() && status.configured) {
    // A cabinet boots onto its own page, whatever bookmark it was given. The
    // operator's unlock (a cookie) is what keeps the app reachable at all.
    toCabinet();
    return;
  }
  history.scrollRestoration = "manual";
  window.addEventListener("hashchange", route);
  window.addEventListener("popstate", rememberScroll);
  window.addEventListener("resize", debounce(renderTray, 150));
  document.addEventListener("keydown", onKey);
  document.addEventListener("click", onDocumentClick);
  window.addEventListener("rommarcade:play", (event) => playRom(event.detail.romId));
  window.addEventListener("rommarcade:install", (event) => installRom(event.detail.romId, { play: event.detail.play }));
  searchEl.addEventListener("input", debounce(onSearch, 320));
  await route();
  startTimers();
}

function finishBoot() {
  document.getElementById("boot")?.classList.add("done");
  topbar.hidden = false;
  viewEl.hidden = false;
  paintServerPill();
}

// ------------------------------------------------------------ display ----
// Two settings that only exist because the same page has to be usable on a
// 5900X and on a Pi: how much paint to spend, and how big the content is.
function lowEndHardware() {
  const cores = Number(navigator.hardwareConcurrency || 8);
  return cores <= 4 || /arm|aarch64|raspberry/i.test(navigator.userAgent || "");
}

function applyDisplayMode() {
  const ui = (state.config || {}).ui || {};
  const perf = ui.perf === "low" || ui.perf === "high" ? ui.perf : (lowEndHardware() ? "low" : "high");
  document.documentElement.dataset.perf = perf;
  if (ui.density === "ten-foot") document.documentElement.dataset.density = "ten-foot";
  else delete document.documentElement.dataset.density;
}

// F11 is a window action, and in the desktop app the window is the webview, not
// the document. Ask the shell; fall back to the DOM where the shell has no
// window (a browser tab), and stay quiet there: F11 is the browser's own key.
async function toggleFullscreen() {
  try {
    const result = await api.windowFullscreen();
    if (result && result.supported === false) await domFullscreen();
  } catch (error) {
    if (error.status === 409) return;
    toast(error.message, "bad");
  }
}

async function domFullscreen() {
  try {
    if (document.fullscreenElement) await document.exitFullscreen();
    else await document.documentElement.requestFullscreen();
  } catch (error) {
    toast(error.message, "bad");
  }
}

function kioskOn() {
  return Boolean(state.status?.kiosk?.enabled);
}

// Kiosk mode is its own page (kiosk.html). The app only has to know when to
// send a player there, and when an operator has unlocked it.
function kioskCabinet() {
  return Boolean(state.status?.kiosk?.enabled) && !state.status?.kiosk?.authorized;
}

function toCabinet(target = "") {
  location.replace(`/kiosk${target}`);
}

function showFatal(message) {
  document.getElementById("boot")?.classList.add("done");
  topbar.hidden = false;
  viewEl.hidden = false;
  viewEl.replaceChildren(emptyState({
    glyph: "alert",
    title: "RomMArcade cannot reach its own service",
    body: message,
    action: h("button", { class: "btn primary", onClick: () => location.reload() }, "Try again"),
  }));
}

function startTimers() {
  clearTimeout(state.timer);
  const tick = async () => {
    clearTimeout(state.timer);
    await pollPulse();
    state.timer = setTimeout(tick, pollDelay());
  };
  state.timer = setTimeout(tick, POLL_BUSY_MS);
}

// One request per tick instead of two, slower when nothing is happening, and no
// polling at all while the window is hidden.
const POLL_BUSY_MS = 1200;
const POLL_IDLE_MS = 5000;

function pollDelay() {
  const busy = (state.downloads || []).some((job) =>
    ["queued", "downloading", "extracting"].includes(job.status))
    || (state.uploads || []).some((job) =>
      ["queued", "uploading", "scanning"].includes(job.state));
  return busy || state.pendingPlay.size || state.pendingSave || state.autoPlay
    ? POLL_BUSY_MS
    : POLL_IDLE_MS;
}

async function pollPulse() {
  if (document.hidden) return;
  let data = null;
  try {
    data = await api.pulse();
  } catch {
    return;
  }
  state.pollTick += 1;
  if (data.deeplink) handleDeepLink(data.deeplink);
  applyDownloads(data.downloads || []);
  if (state.pollTick % 6 === 0) refreshStatus();
}

document.addEventListener("visibilitychange", () => {
  if (!document.hidden) pollPulse();
});

// The emulator writes its save and its save states while RomMArcade sits behind
// it. Coming back to this window is the moment to re-read the panels that show
// them, or a state made a minute ago is still missing from the page.
window.addEventListener("focus", () => {
  if (parseRoute().name !== "game") return;
  refreshSavesViews();
});

async function refreshStatus() {
  try {
    state.status = await api.status();
    paintServerPill();
    paintUpdatePill();
    announceUpdate();
  } catch { /* service restarting */ }
}

function paintServerPill() {
  const pill = document.getElementById("serverPill");
  if (!pill) return;
  const server = state.status?.server || {};
  pill.classList.remove("ok", "bad");
  if (!server.configured) {
    pill.querySelector("span").textContent = "No server";
    pill.classList.add("bad");
  } else if (server.reachable) {
    pill.querySelector("span").textContent = server.name || hostOf(server.url);
    pill.classList.add("ok");
  } else {
    pill.querySelector("span").textContent = "Offline";
    pill.classList.add("bad");
  }
  pill.title = server.configured
    ? `${server.url}${server.reachable ? "" : " — " + (server.error || "unreachable")}`
    : "Connect a RomM server";
}

// -------------------------------------------------------------- updates ---
const UPDATE_ACTIVE = ["downloading", "installing", "restarting"];
const UPDATE_RESTARTS = ["appimage", "bundle", "windows"];

function updateInfo() {
  return state.status?.update || null;
}

function updateJobActive(job) {
  return Boolean(job && UPDATE_ACTIVE.includes(job.status));
}

/**
 * The top-right update button. It is always on screen: "Up to date" when this
 * copy is the newest release, the release number when there is one to install,
 * a spinner while it is asking GitHub, and the job's progress while it installs.
 */
function paintUpdatePill() {
  const info = updateInfo();
  const job = info?.job || null;
  const working = updateJobActive(job);
  const checking = Boolean(state.updateChecking);
  let pill = document.getElementById("updatePill");
  if (!pill) {
    pill = h("button", {
      class: "update-pill quiet", id: "updatePill", type: "button", "data-action": "update",
    });
    if (topbar) topbar.insertBefore(pill, document.getElementById("serverPill"));
  }
  const classes = ["update-pill"];
  let label = "Check for updates";
  let title = "Ask GitHub for the newest release";
  let glyph = "refresh";
  let disabled = false;

  if (working) {
    classes.push("busy");
    glyph = "";
    label = job.status === "downloading"
      ? `Updating ${Math.max(1, Math.round(Number(job.progress) || 0))}%`
      : job.status === "installing" ? "Installing…" : "Restarting…";
    title = job.message || "An update is being installed.";
  } else if (checking) {
    classes.push("busy");
    glyph = "";
    label = "Checking…";
    title = "Asking GitHub for the newest release…";
    disabled = true;
  } else if (info?.available && !info.dismissed) {
    classes.push("hot");
    glyph = "download";
    const emulators = emulatorUpdateCount();
    label = emulators ? `Updates · ${emulators + 1}` : `Update ${info.latest}`;
    title = `RomMArcade ${info.latest} is available`
      + (emulators ? `, and ${emulators} emulator update${emulators === 1 ? "" : "s"}` : "")
      + " — click to review them";
  } else if (emulatorUpdateCount()) {
    const count = emulatorUpdateCount();
    classes.push("hot");
    glyph = "download";
    label = `${count} emulator update${count === 1 ? "" : "s"}`;
    title = "An emulator EmuLibrary installed has a newer release — click to review it";
  } else if (info?.error || state.updateError) {
    classes.push("warn");
    glyph = "alert";
    label = "Check failed";
    title = `${info?.error || state.updateError} — click to try again`;
  } else if (info?.checked_at) {
    classes.push("current");
    glyph = "check";
    label = "Up to date";
    title = `RomMArcade ${info.current || ""} is the newest release — checked ${sinceLabel(info.checked_at)}. Click to check again.`;
  }
  pill.className = classes.join(" ");
  pill.disabled = disabled;
  mount(pill,
    glyph ? icon(glyph) : h("span", { class: "spinner" }),
    h("span", null, label));
  pill.title = title.trim();
}

/** "2 minutes ago" for the pill's tooltip. */
function sinceLabel(iso) {
  const when = Date.parse(iso || "");
  if (!Number.isFinite(when)) return "recently";
  const seconds = Math.max(0, Math.round((Date.now() - when) / 1000));
  if (seconds < 90) return "just now";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} minute${minutes === 1 ? "" : "s"} ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} hour${hours === 1 ? "" : "s"} ago`;
  const days = Math.round(hours / 24);
  return `${days} day${days === 1 ? "" : "s"} ago`;
}

/** Ask GitHub now; `force` skips the server's cache, as a click should. */
async function checkForUpdates({ force = true, quiet = false } = {}) {
  if (state.updateChecking) return;
  state.updateChecking = true;
  paintUpdatePill();
  try {
    const result = await api.checkUpdate(force);
    if (state.status && result?.update) state.status.update = result.update;
    state.updateError = "";
    const info = updateInfo();
    if (info?.available && !info.dismissed) {
      announceUpdate();
    } else if (!quiet) {
      toast(info?.error ? `Update check failed: ${info.error}` : "RomMArcade is up to date",
        info?.error ? "bad" : "good", 5000);
    }
  } catch (error) {
    // Keep the failure on the button until something answers: a silent revert to
    // "Up to date" would read as if the check had succeeded.
    state.updateError = error.message;
    if (!quiet) toast(`Update check failed: ${error.message}`, "bad", 6000);
  } finally {
    state.updateChecking = false;
    paintUpdatePill();
  }
}

function announceUpdate() {
  const info = updateInfo();
  if (!info?.available || info.dismissed || state.updateAnnounced === info.latest) return;
  state.updateAnnounced = info.latest;
  toast(`RomMArcade ${info.latest} is available — Settings, About installs it`, "info", 9000);
}

async function probeStatus() {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 1500);
  try {
    const response = await fetch("/api/status", { cache: "no-store", signal: controller.signal });
    return response.ok ? await response.json() : null;
  } catch { return null; }
  finally { clearTimeout(timer); }
}

async function waitForRestart(startedBefore) {
  if (state.restarting) return;
  state.restarting = true;
  const began = Date.now();
  let wentDown = false;
  try {
    while (Date.now() - began < 120000) {
      await new Promise((resolve) => setTimeout(resolve, 800));
      const status = await probeStatus();
      if (!status) { wentDown = true; continue; }
      if (wentDown || (startedBefore && status.started && status.started !== startedBefore)) {
        location.reload();
        return;
      }
      if (Date.now() - began > 15000) break;
    }
  } finally {
    state.restarting = false;
  }
}

function updateActionLabel(info) {
  if (info?.install_kind === "macos") return "Download installer";
  if (info?.install_kind === "windows") return "Run installer";
  return "Install update";
}

function releaseLink(info, cls = "btn small ghost") {
  return h("a", {
    class: cls,
    href: info?.url || "https://github.com/jkoehler11/RomMArcade/releases",
    target: "_blank",
    rel: "noopener noreferrer",
  }, "Release notes", icon("external"));
}

function updateCard() {
  const card = h("div", { class: "card update-card", id: "updateCard" });

  const stopPoll = () => {
    if (!state.updateTimer) return;
    clearInterval(state.updateTimer);
    state.updateTimer = null;
  };

  const paint = (info) => {
    const job = info?.job || null;
    const status = job?.status || "";
    const available = Boolean(info?.available);
    const chip = available
      ? h("span", { class: "chip warn" }, "Update available")
      : info?.ahead
        ? h("span", { class: "chip" }, "Ahead of GitHub")
        : info?.latest
          ? h("span", { class: "chip ok" }, "Up to date")
          : h("span", { class: "chip" }, "Not checked yet");
    const parts = [
      h("div", { class: "card-head" },
        h("div", { class: "grow" },
          h("h3", null, "Updates"),
          h("p", { class: "sub" }, `RomMArcade ${info?.current || state.status?.version || "—"} on this machine${info?.latest ? ` · latest release ${info.latest}` : ""}.`),
        ),
        chip,
      ),
    ];

    if (updateJobActive(job)) {
      const pct = Math.max(0, Math.min(100, Math.round(Number(job.progress || 0) * 100)));
      parts.push(
        h("p", { class: "update-state" }, job.message || "Working…"),
        h("div", { class: "update-progress" }, h("i", { style: { width: `${status === "downloading" ? Math.max(4, pct) : 100}%` } })),
        h("p", { class: "hint" },
          status === "restarting" ? "The window reopens by itself once the new copy starts. This page reloads when it does."
            : status === "downloading" ? `${pct}%${job.total ? ` · ${fmtBytes(job.received)} of ${fmtBytes(job.total)}` : ""}`
              : "Replacing the files…"),
      );
    } else if (status === "done") {
      parts.push(
        h("p", { class: "update-state good" }, job.message || "The update is installed."),
        h("div", { class: "row", style: { marginTop: "12px" } },
          releaseLink(info, "btn small"),
          h("button", { class: "btn small", onClick: () => location.reload() }, icon("refresh"), "Reload")),
      );
    } else if (status === "error") {
      parts.push(
        h("p", { class: "update-state bad" }, job.error || "The update failed."),
        h("div", { class: "row", style: { marginTop: "12px" } },
          h("button", { class: "btn small", onClick: (event) => installNow(event.currentTarget) }, icon("download"), "Try again"),
          releaseLink(info)),
      );
    } else if (available) {
      parts.push(h("pre", { class: "update-notes" }, info.notes || "This release has no notes."));
      parts.push(h("div", { class: "row", style: { marginTop: "14px" } },
        h("button", { class: "btn primary", disabled: !info.can_install, onClick: (event) => installNow(event.currentTarget) }, icon("download"), updateActionLabel(info)),
        releaseLink(info),
        h("button", { class: "btn small ghost", onClick: () => setDismissed(!info.dismissed) }, info.dismissed ? "Show the notice again" : "Remind me later"),
      ));
      if (info.asset) {
        parts.push(h("p", { class: "hint" }, `${info.asset.name}${info.asset.size ? ` · ${fmtBytes(info.asset.size)}` : ""}`));
      }
    } else {
      parts.push(h("p", { class: "sub", style: { marginTop: "4px", lineHeight: "1.6" } },
        info?.error ? info.error
          : info?.ahead ? `This copy is newer than the latest published release${info?.published_at ? ` (${shortDate(info.published_at)})` : ""}, so there is nothing to install.`
            : "RomMArcade looks at GitHub once every few hours and says so when a newer release appears."));
      parts.push(h("div", { class: "row", style: { marginTop: "14px" } },
        h("button", { class: "btn small", onClick: (event) => checkNow(event.currentTarget) }, icon("refresh"), "Check now"),
        releaseLink(info)));
    }
    if (info?.install_note) parts.push(h("p", { class: "hint" }, info.install_note));
    if (info?.checked_at) parts.push(h("p", { class: "hint" }, `Last checked ${timeAgo(info.checked_at)}.`));
    card.replaceChildren(...parts);
  };

  const apply = (info) => {
    if (state.status) state.status.update = info;
    paint(info);
    paintUpdatePill();
  };

  const refresh = async () => {
    let data = null;
    try {
      data = (await api.update()).update;
    } catch {   /* the service is restarting; the waiter below owns the reload */
      return;
    }
    apply(data);
    if (!updateJobActive(data.job)) stopPoll();
    if (data.job && UPDATE_RESTARTS.includes(data.install_kind)
      && ["restarting", "done"].includes(data.job.status)) {
      await waitForRestart(state.updateStartedAt);
    }
  };

  const installNow = async (button) => {
    if (button) button.disabled = true;
    state.updateStartedAt = state.status?.started || null;
    try {
      const data = await api.installUpdate();
      apply(data.update);
      stopPoll();
      state.updateTimer = setInterval(refresh, 900);
    } catch (error) {
      if (button) button.disabled = false;
      toast(error.message, "bad");
    }
  };

  const checkNow = async (button) => {
    if (button) button.disabled = true;
    try {
      const data = await api.checkUpdate();
      apply(data.update);
      const info = data.update || {};
      if (info.error) toast(info.error, "bad");
      else if (info.available) toast(`RomMArcade ${info.latest} is available`, "good");
      else toast("RomMArcade is on the latest release", "good");
    } catch (error) {
      toast(error.message, "bad");
    } finally {
      if (button && button.isConnected) button.disabled = false;
    }
  };

  const setDismissed = async (dismissed) => {
    const info = updateInfo() || {};
    try {
      const data = await api.dismissUpdate(dismissed ? info.latest : "");
      apply(data.update);
    } catch (error) {
      toast(error.message, "bad");
    }
  };

  paint(updateInfo());
  refresh();
  return card;
}

// ------------------------------------------------- updates: the dropdown ---
// The Update button is one entry point for two questions the operator has at
// the same time: is RomMArcade current, and is an emulator EmuLibrary installed
// behind its upstream release?  The modal answers both and acts on either.

function emulatorUpdateCount() {
  const summary = state.status?.emulator_updates || {};
  return Number(summary.count) || 0;
}

async function loadEmulatorUpdates(force = false) {
  try {
    const data = await api.emulatorUpdates(force);
    state.emulatorUpdates = data.updates || { updates: [], manual: [], system: [] };
  } catch (error) {
    state.emulatorUpdates = { updates: [], manual: [], system: [], error: error.message };
  }
  if (state.status) {
    const list = state.emulatorUpdates?.updates || [];
    state.status.emulator_updates = {
      checked: true,
      count: list.length,
      checked_at: state.emulatorUpdates?.checked_at || "",
      error: state.emulatorUpdates?.error || "",
    };
  }
  paintUpdatePill();
  return state.emulatorUpdates;
}

function emulatorUpdateRows(sheet) {
  const data = state.emulatorUpdates || {};
  const rows = data.updates || [];
  const manual = data.manual || [];
  if (data.error && !rows.length) {
    return [h("p", { class: "update-state bad" }, data.error)];
  }
  if (!rows.length) {
    return [h("p", { class: "sub" }, manual.length
      ? "Nothing here can be updated from RomMArcade; the builds named below are its own business."
      : "Every emulator EmuLibrary installed is on its latest release.")];
  }
  return rows.map((row) => {
    const job = sheet.jobs?.[row.emulator];
    const working = job && !isEmulationJobTerminal(job);
    const done = job && job.state === "succeeded";
    const failed = job && job.state === "failed";
    const pct = Math.round(Number(job?.progress || 0));
    const kind = row.kind === "appimage" ? "AppImage" : row.kind;
    const versionLine = row.current_version && row.latest_version
      ? `${row.current_version} → ${row.latest_version}`
      : row.latest_version
        ? `installed build → ${row.latest_version}`
        : "a newer release is published";
    return h("div", { class: "update-row" },
      h("div", { class: "grow" },
        h("div", { class: "t" }, row.name || row.emulator),
        h("div", { class: "s" },
          `${kind}${row.scope && row.kind === "flatpak" ? ` · ${row.scope}` : ""} · ${versionLine}`
          + (row.asset ? ` · ${row.asset}` : "")),
        row.published_at
          ? h("div", { class: "s" }, `Released ${timeAgo(row.published_at)}`)
          : null,
        working
          ? h("div", { class: "update-progress" }, h("i", { style: { width: `${Math.max(4, pct)}%` } }))
          : null,
        failed
          ? h("div", { class: "update-state bad" }, job.error?.message || job.error || "The update failed.")
          : null,
      ),
      done
        ? h("span", { class: "chip ok" }, icon("check"), "Updated")
        : working
          ? h("span", { class: "chip" }, job.phase || `${pct}%`)
          : h("button", {
              class: "btn small primary",
              disabled: Boolean(sheet.busy),
              onClick: (event) => startEmulatorUpdate(sheet, row, event.currentTarget),
            }, icon("download"), "Update"),
    );
  });
}

async function startEmulatorUpdate(sheet, row, button) {
  if (button) button.disabled = true;
  sheet.busy = row.emulator;
  try {
    const result = await api.updateEmulator({ emulator: row.emulator, app_id: row.app_id || row.path || "" });
    sheet.jobs[row.emulator] = result.job;
    paintUpdatesSheet(sheet);
    const job = await watchEmulationJob(result.job.id, (tick) => {
      sheet.jobs[row.emulator] = tick;
      paintUpdatesSheet(sheet);
    });
    if (job?.state === "succeeded") {
      toast(`${row.name || row.emulator} updated`, "good");
      state.emulation = null;
      state.platforms = null;
      state.status = await api.status();
      await loadEmulatorUpdates(true);
    } else if (job?.state === "failed") {
      toast(`${row.name || row.emulator} update failed`, "bad");
    }
  } catch (error) {
    toast(error.message, "bad");
  } finally {
    sheet.busy = "";
    paintUpdatesSheet(sheet);
  }
}

async function watchEmulationJob(jobId, onTick) {
  for (;;) {
    let job = null;
    try {
      ({ job } = await api.emulationJob(jobId));
    } catch { /* the service may be restarting */ }
    if (job) onTick(job);
    if (job && isEmulationJobTerminal(job)) return job;
    await new Promise((resolve) => setTimeout(resolve, 1200));
  }
}

function paintUpdatesSheet(sheet) {
  const body = sheet.node;
  const info = updateInfo();
  const appJob = info?.job || null;
  const appWorking = updateJobActive(appJob);
  const emuData = state.emulatorUpdates || {};
  const emuRows = emuData.updates || [];
  const pending = emuRows.length + (info?.available && !info.dismissed ? 1 : 0);
  const pct = Math.max(0, Math.min(100, Math.round(Number(appJob?.progress || 0) * 100)));

  const appChip = appWorking
    ? h("span", { class: "chip warn" }, appJob.message || "Working…")
    : info?.available
      ? h("span", { class: "chip warn" }, "Update available")
      : info?.error
        ? h("span", { class: "chip warn" }, "Check failed")
        : info?.latest
          ? h("span", { class: "chip ok" }, "Up to date")
          : h("span", { class: "chip" }, "Not checked");

  const appCard = h("div", { class: "update-group" },
    h("div", { class: "update-group-head" },
      h("div", { class: "grow" },
        h("div", { class: "t" }, "RomMArcade"),
        h("div", { class: "s" }, `${info?.current || state.status?.version || "—"}`
          + (info?.latest ? ` · latest ${info.latest}` : "")),
      ),
      appChip,
    ),
    appWorking
      ? h("div", { class: "update-progress" }, h("i", { style: { width: `${Math.max(4, pct)}%` } }))
      : info?.available
        ? h("div", { class: "row", style: { marginTop: "10px" } },
            h("button", {
              class: "btn small primary",
              disabled: !info.can_install,
              onClick: (event) => startAppUpdate(sheet, event.currentTarget),
            }, icon("download"), updateActionLabel(info)),
            releaseLink(info, "btn small ghost"))
        : h("div", { class: "row", style: { marginTop: "10px" } },
            h("button", {
              class: "btn small ghost",
              onClick: async (event) => { event.currentTarget.disabled = true; await checkForUpdates(); paintUpdatesSheet(sheet); },
            }, icon("refresh"), "Check again"),
            releaseLink(info, "btn small ghost")),
    info?.install_note ? h("p", { class: "hint" }, info.install_note) : null,
  );

  const manual = emuData.manual || [];
  const system = emuData.system || [];
  const emuCard = h("div", { class: "update-group" },
    h("div", { class: "update-group-head" },
      h("div", { class: "grow" },
        h("div", { class: "t" }, "Emulators"),
        h("div", { class: "s" }, "EmuLibrary's inventory; each update comes from the emulator's own channel."),
      ),
      emuRows.length
        ? h("span", { class: "chip warn" }, `${emuRows.length} available`)
        : manual.length
          ? h("span", { class: "chip" }, `${manual.length} unchecked`)
          : h("span", { class: "chip ok" }, "Current"),
      h("button", {
        class: "btn small ghost",
        onClick: async (event) => { event.currentTarget.disabled = true; await loadEmulatorUpdates(true); paintUpdatesSheet(sheet); },
      }, icon("refresh"), "Check"),
    ),
    h("div", { class: "update-list" }, ...emulatorUpdateRows(sheet)),
    manual.length
      ? h("p", { class: "hint" }, `${manual.length} build${manual.length === 1 ? "" : "s"} cannot be checked or updated from here: `
          + manual.map((row) => `${row.name}${row.reason ? ` (${row.reason})` : ""}`).join("; "))
      : null,
    system.length
      ? h("p", { class: "hint" }, `${system.length} install${system.length === 1 ? " is" : "s are"} owned by the system package manager.`)
      : null,
    emuData.checked_at ? h("p", { class: "hint" }, `Emulators checked ${timeAgo(emuData.checked_at)}.`) : null,
  );

  body.replaceChildren(
    h("div", { class: "update-sheet-head" },
      h("div", { class: "grow" },
        h("h2", null, "Updates"),
        h("p", { class: "sub" }, pending
          ? `${pending} update${pending === 1 ? "" : "s"} ready to install.`
          : "Everything this app can update is current."),
      ),
      h("button", { class: "icon-btn", onClick: closeModal, "aria-label": "Close" }, icon("close")),
    ),
    appCard,
    emuCard,
  );
}

async function startAppUpdate(sheet, button) {
  if (button) button.disabled = true;
  state.updateStartedAt = state.status?.started || null;
  try {
    const data = await api.installUpdate();
    if (state.status) state.status.update = data.update;
    paintUpdatePill();
    paintUpdatesSheet(sheet);
    const timer = setInterval(async () => {
      try {
        const fresh = (await api.update()).update;
        if (state.status) state.status.update = fresh;
        paintUpdatePill();
        paintUpdatesSheet(sheet);
        if (!updateJobActive(fresh.job)) {
          clearInterval(timer);
          if (fresh.job && UPDATE_RESTARTS.includes(fresh.install_kind)
            && ["restarting", "done"].includes(fresh.job.status)) {
            await waitForRestart(state.updateStartedAt);
          }
        }
      } catch {
        clearInterval(timer);
      }
    }, 900);
  } catch (error) {
    if (button) button.disabled = false;
    toast(error.message, "bad");
  }
}

async function openUpdatesModal({ force = false } = {}) {
  const sheet = { node: h("div", { class: "sheet update-sheet" }), jobs: {}, busy: "" };
  paintUpdatesSheet(sheet);
  openModal(sheet.node);
  if (force) state.emulatorUpdates = null;
  await Promise.all([
    checkForUpdates({ force, quiet: true }),
    loadEmulatorUpdates(force),
  ]);
  paintUpdatesSheet(sheet);
}

function rommUrl(path) {
  const base = String(state.status?.server?.url || "").replace(/\/+$/, "");
  return base ? `${base}${path}` : "";
}

function openInRomm(path, cls = "btn ghost", label = "Open in RomM") {
  const href = rommUrl(path);
  if (!href) return null;
  return h("a", {
    class: cls,
    href,
    target: "_blank",
    rel: "noopener noreferrer",
    title: label,
  }, icon("external"), label);
}

// ---------------------------------------------------------------- route ---
// EmuLibrary is the emulator manager; the status says whether it is usable.
function emulationReady() {
  const provider = state.status?.emulation?.provider;
  if (provider) return provider !== "off" && provider !== "unavailable";
  return Boolean(state.status?.emulation?.enabled);
}

function emulationHref() {
  return "#/emulators";
}

function parseRoute() {
  const raw = location.hash.replace(/^#\/?/, "");
  const [name, ...rest] = raw.split("/");
  return { name: name || "library", args: rest.map((part) => decodeURIComponent(part)) };
}

// Where each route was last left.  A refresh of the page you are already on
// must not move you to the top: that was the "it reloads and I lose my place"
// report, and it fired from every settings save.
const scrollMemo = new Map();
let lastRouteKey = "";

function routeKey(route) {
  return `${route.name}/${route.args.join("/")}`;
}

function rememberScroll() {
  if (lastRouteKey) scrollMemo.set(lastRouteKey, window.scrollY);
}

function setRoute(name, ...args) {
  const suffix = args.length ? "/" + args.map((a) => encodeURIComponent(a)).join("/") : "";
  rememberScroll();
  location.hash = `#/${name}${suffix}`;
}

async function route() {
  let current = parseRoute();
  if (kioskCabinet() && current.name !== "setup") {
    // A locked cabinet has no routes: the page it belongs on is kiosk.html.
    toCabinet();
    return;
  }
  const key = routeKey(current);
  state.routeName = current.name;
  const sameRoute = key === lastRouteKey;
  if (current.name !== "setup") state.setupReturn = null;
  setActiveNav(current);
  clearInterval(state.updateTimer);
  state.updateTimer = null;
  const token = ++state.renderToken;
  // Read the position before the DOM changes: swapping in shorter content
  // (or clearing the view) clamps the page to the top and the browser will not
  // put it back.  A refresh of this route restores where it was; a new route
  // restores its own memo, or starts at the top.
  const restoreY = sameRoute ? window.scrollY : (scrollMemo.get(key) ?? 0);
  // A refresh keeps the old DOM until the new one is ready: blanking first is
  // what made a save look like a reload.
  if (!sameRoute) viewEl.replaceChildren();
  try {
    if (current.name === "setup") await renderSetup();
    else if (current.name === "platform") await renderPlatform(current.args[0] || "", token);
    else if (current.name === "game") await renderGame(current.args[0] || "", token, current.args[1] || "", current.args[2] || "");
    else if (current.name === "platforms") await renderAll("platforms", token);
    else if (current.name === "installed") await renderInstalled(token);
    else if (current.name === "collections") await renderCollections(token);
    else if (current.name === "collection") await renderCollection(current.args[0] || "", token);
    else if (current.name === "jukebox") renderJukebox();
    else if (current.name === "all") await renderAll(current.args[0] || "recent", token);
    else if (current.name === "emulators") await renderEmulators(token);
    else if (current.name === "settings") await renderSettings(current.args[0] || "server", token);
    else if (current.name === "search") await renderSearch(current.args.join("/"), token);
    else await renderLibrary(token);
    capRailRows();
    window.scrollTo({ top: restoreY, behavior: "instant" });
    lastRouteKey = key;
  } catch (error) {
    if (token !== state.renderToken) return;
    viewEl.replaceChildren(emptyState({
      glyph: "alert",
      title: "That view could not load",
      body: error.message || String(error),
      action: h("button", { class: "btn", onClick: () => route() }, icon("refresh"), "Retry"),
    }));
  }
}

function setActiveNav(current) {
  document.querySelectorAll("[data-nav]").forEach((el) => {
    const key = el.dataset.nav;
    const on = (key === "library" && ["library", "platform", "game", "search", "all"].includes(current.name))
      || (key === "platforms" && current.name === "platforms")
      || (key === "installed" && current.name === "installed")
      || (key === "collections" && ["collections", "collection"].includes(current.name))
      || (key === "jukebox" && current.name === "jukebox")
      || (key === "emulators" && current.name === "emulators");
    el.classList.toggle("active", on);
  });
  if (current.name === "setup") searchEl.value = "";
}

// ---------------------------------------------------------------- data ----
async function getPlatforms(force = false, options = {}) {
  if (!state.platforms || force) {
    const data = await api.platforms(options);
    state.platforms = data.platforms || [];
  }
  return state.platforms;
}

async function getInstalls(force = false) {
  if (!state.installs || force) {
    const data = await api.installs();
    state.installs = data.installs || [];
    state.history = data.history || [];
  }
  return state.installs;
}

function forgetInstallState(romId = null) {
  state.installs = null;
  state.platforms = null;
  state.cache.library = null;
  state.cache.romLists.clear();
  if (romId === null) state.cache.games.clear();
  else state.cache.games.delete(String(romId));
}

function platformFor(slug) {
  return (state.platforms || []).find((p) => (p.fs_slug || p.slug) === slug || p.slug === slug);
}

function pseudoRomFromInstall(entry) {
  return {
    id: entry.rom_id,
    name: entry.name,
    platform_name: platformFor(entry.platform)?.display_name || entry.platform || "",
    platform_fs_slug: entry.platform,
    size: entry.size,
    cover: entry.cover || true,
    installed: entry,
    mapping: platformFor(entry.platform)?.local || {},
  };
}

function mount(el, ...children) {
  el.replaceChildren(...children.flat(Infinity).filter((child) => child !== null && child !== undefined && child !== false));
}

// -------------------------------------------------------------- library ---
async function renderLibrary(token) {
  const cached = state.cache.library;
  const age = cached ? Date.now() - cached.at : Infinity;
  if (cached) {
    // Paint what we already have; the spinner only belongs on a first visit.
    paintLibrary(cached.platforms, cached.installs, cached.recent);
    if (age < 30000) return;
    refreshLibraryCache();
    return;
  }
  viewEl.replaceChildren(h("div", { class: "grid" }, Array.from({ length: 10 }, () => h("div", { class: "skel card" }))));
  const [platforms, installs, recent] = await Promise.all([
    getPlatforms(),
    getInstalls(),
    api.roms({ limit: 24, sort: "newest" }),
  ]);
  if (token !== state.renderToken) return;
  state.cache.library = { platforms, installs, recent, at: Date.now() };
  paintLibrary(platforms, installs, recent);
}

// Quiet revalidation: fills the cache for the next visit without touching the
// screen the person is already looking at.
async function refreshLibraryCache() {
  if (state.refreshingLibrary) return;
  state.refreshingLibrary = true;
  try {
    const [platforms, installs, recent] = await Promise.all([
      api.platforms({ quiet: true }),
      api.installs({ quiet: true }),
      api.roms({ limit: 24, sort: "newest", quiet: true }),
    ]);
    state.platforms = platforms.platforms || state.platforms;
    state.installs = installs.installs || state.installs;
    state.history = installs.history || state.history;
    state.cache.library = { platforms: state.platforms || [], installs: state.installs || [], recent, at: Date.now() };
  } catch { /* keep the old snapshot */ }
  finally { state.refreshingLibrary = false; }
}

function paintLibrary(platforms, installs, recent) {
  const roms = recent.items || [];
  const withGames = platforms.filter((p) => p.is_game_platform !== false && Number(p.game_count ?? p.rom_count) > 0);
  const playable = emulationReady();
  const featured = roms.find((r) => r.installed) || roms[0] || installs[0];

  const frag = document.createDocumentFragment();
  frag.append(heroBlock(featured, installs.length));
  const installsByRom = new Map(installs.map((entry) => [Number(entry.rom_id), entry]));
  const continueEntries = (state.history || [])
    .map((entry) => ({ entry, install: installsByRom.get(Number(entry.rom_id)) }))
    .filter((item) => item.install);
  if (continueEntries.length) {
    frag.append(rail("Continue playing", `${continueEntries.length} recent`, continueEntries.map(({ entry, install }) =>
      gameCard(withInstallJob(pseudoRomFromInstall(install)), {
        showPlay: playable,
        eager: true,
        playedAt: entry.played_at,
      })), null, { allHref: "#/all/continue" }));
  }
  frag.append(platformRail(withGames, ""));
  if (roms.length) frag.append(rail("Recently added", `${recent.total} in library`, roms.map((r) => gameCard(withInstallJob(r), { showPlay: playable })), null, { allHref: "#/all/recent" }));
  if (installs.length) {
    frag.append(rail("Ready to play", `${installs.length} local`, installs.map((entry) => gameCard(withInstallJob(pseudoRomFromInstall(entry)), { showPlay: playable, eager: true })), null, { allHref: "#/installed" }));
  }
  if (!roms.length && !installs.length) {
    frag.append(emptyState({
      glyph: "cart",
      title: "This library is empty",
      body: "RomM has no games on this server yet, or the account cannot see any. Add games to RomM and refresh.",
      action: h("button", { class: "btn", onClick: () => reloadLibrary() }, icon("refresh"), "Refresh"),
    }));
  }
  viewEl.replaceChildren(frag);
}

function heroBlock(rom, localCount) {
  if (!rom) {
    return h("section", { class: "hero" },
      h("div", { class: "hero-empty" },
        h("p", { class: "eyebrow", style: { justifyContent: "center" } }, "No games yet"),
        h("h1", { class: "page-title" }, "Your arcade is waiting"),
        h("p", { class: "page-sub" }, "Connect RomMArcade to a RomM server with games in it, then install one and play it through your emulation provider."),
        h("div", { class: "row", style: { justifyContent: "center" } },
          h("a", { class: "btn primary", href: "#/settings/server" }, icon("server"), "Server settings"),
        ),
      ),
    );
  }
  const installed = Boolean(rom.installed);
  const playable = emulationReady();
  const canPlay = Boolean(rom.mapping?.launcher && rom.mapping?.launcher_ready !== false);
  const installJob = activeInstallJob(rom.id);
  return h("section", { class: "hero", dataset: { rom: rom.id } },
    h("div", { class: "hero-art" },
      rom.cover ? h("img", { src: `/api/cover/${rom.id}?size=large`, alt: "", loading: "eager" }) : null,
    ),
    h("div", { class: "hero-body" },
      h("div", { class: "hero-kicker" }, h("span", { class: "pulse" }), installed ? "Ready on this machine" : "Fresh from the library"),
      h("h1", { class: "hero-title" }, rom.name),
      h("div", { class: "hero-meta" },
        h("span", null, rom.platform_name || rom.platform_fs_slug || "RomM"),
        rom.size ? h("span", null, fmtBytes(rom.size)) : null,
        localCount ? h("span", null, h("b", null, String(localCount)), ` game${localCount === 1 ? "" : "s"} ready on this PC`) : null,
      ),
      h("div", { class: "hero-actions" },
        playable
          ? (installJob
            ? installProgressButton(installJob)
            : (installed
              ? h("button", { class: "btn primary", disabled: !canPlay, title: canPlay ? "" : "No launcher is mapped for this platform", onClick: () => playRom(rom.id) }, icon("play"), "Play now")
              : h("button", { class: "btn primary", onClick: () => installRom(rom.id, { play: canPlay }) }, icon("download"), canPlay ? "Install & play" : "Install game")))
          : h("a", { class: "btn primary", href: emulationHref() }, icon("settings"), "Turn on emulation"),
        h("a", { class: "btn ghost", href: `#/game/${rom.id}` }, "Details", icon("arrow")),
      ),
    ),
  );
}

function platformRail(platforms, activeSlug) {
  if (!platforms.length) return document.createDocumentFragment();
  return h("section", { class: "rail" },
    h("div", { class: "rail-head" },
      h("h2", null, "Platforms"),
      h("span", { class: "count" }, `${platforms.length}`),
      h("div", { class: "more" },
        h("a", { class: "btn small ghost", href: "#/emulators" }, icon("settings"), "Emulators"),
        h("a", { class: "btn small ghost", href: "#/all/platforms", dataset: { railAll: "1" } }, icon("grid"), "See all"),
      ),
    ),
    h("div", { class: "rail-track", dataset: { railRows: String(RAIL_ROWS) } },
      platforms.map((p) => platformCard(p, (p.fs_slug || p.slug) === activeSlug))),
  );
}

function rail(title, subtitle, cards, extra = null, options = {}) {
  const grid = h("div", {
    class: options.track ? "rail-track" : "grid",
    dataset: { railRows: String(options.rows || RAIL_ROWS) },
  }, cards);
  const controls = extra || options.allHref
    ? h("div", { class: "more" },
        extra || null,
        options.allHref
          ? h("a", { class: "btn small ghost", href: options.allHref, dataset: { railAll: "1" } }, icon("grid"), options.allLabel || "See all")
          : null)
    : null;
  return h("section", { class: "rail" },
    h("div", { class: "rail-head" },
      h("h2", null, title),
      subtitle ? h("span", { class: "count" }, subtitle) : null,
      controls,
    ),
    grid,
  );
}

const RAIL_ROWS = 2;

// Clip every rail to its first N rows (default 2) at the current column count,
// and hide a "See all" control when the rail already fits. Measurement is
// synchronous, so this runs before the first paint and does not flash.
function capRailRows() {
  document.querySelectorAll("[data-rail-rows]").forEach((grid) => {
    const rows = Math.max(1, Number(grid.dataset.railRows) || RAIL_ROWS);
    const columns = getComputedStyle(grid).gridTemplateColumns
      .split(/\s+/)
      .filter((value) => value && value !== "none").length || 1;
    const limit = columns * rows;
    Array.from(grid.children).forEach((child, index) => { child.hidden = index >= limit; });
    const section = grid.closest(".rail");
    const seeAll = section ? section.querySelector("[data-rail-all]") : null;
    if (seeAll) seeAll.hidden = grid.children.length <= limit;
  });
}

let railResizeTimer = 0;
window.addEventListener("resize", () => {
  clearTimeout(railResizeTimer);
  railResizeTimer = setTimeout(capRailRows, 120);
});

// --------------------------------------------------------------- layout ---
// A grid/list switch for full-page game listings (See all, platform, search,
// installed). Session memory only, like the per-platform sort.
function layoutFor(key) {
  return state.view[key] === "list" ? "list" : "grid";
}

async function setLayout(key, mode) {
  if (layoutFor(key) === mode) return;
  state.view[key] = mode;
  const y = window.scrollY;
  await route();
  window.scrollTo({ top: y, behavior: "auto" });
}

function layoutToggle(key) {
  const mode = layoutFor(key);
  return h("div", { class: "view-toggle", role: "group", "aria-label": "Layout" },
    [["grid", "grid", "Grid"], ["list", "list", "List"]].map(([value, glyph, label]) =>
      h("button", {
        class: `view-toggle-btn${mode === value ? " on" : ""}`,
        type: "button",
        title: `${label} view`,
        "aria-label": `${label} view`,
        "aria-pressed": mode === value ? "true" : "false",
        onClick: () => setLayout(key, value),
      }, icon(glyph))),
  );
}

// items: [{ rom, playedAt? }] — the one place that picks card vs row markup.
function romCollection(items, { mode = "grid", showPlay = true, eager = false } = {}) {
  if (mode === "list") {
    return h("div", { class: "game-list" }, items.map(({ rom, playedAt }) =>
      gameRow(rom, { showPlay, playedAt: playedAt || "" })));
  }
  return h("div", { class: "grid" }, items.map(({ rom, playedAt }) =>
    gameCard(rom, { showPlay, eager, playedAt: playedAt || "" })));
}

// Asking for the whole library again is the one in-app moment the retro bar is
// right for: every view above is a skeleton, but this throws even the shape away.
async function reloadLibrary() {
  state.platforms = null;
  state.installs = null;
  state.cache.library = null;
  state.cache.romLists.clear();
  await withLoadingBar(() => route());
}

// A different server, or a different library, invalidates everything the page
// remembers: platform list, installs and every cached view.
function clearClientCaches() {
  state.platforms = null;
  state.installs = null;
  state.cache.library = null;
  state.cache.games.clear();
  state.cache.romLists.clear();
}

// ---------------------------------------------------------- collections ---
// RomM keeps three kinds of list: the user's own collections, smart collections
// whose members RomM derives from filters, and virtual ones built from metadata.
// They read the same here, with the kind shown as a badge.
function collectionCard(item) {
  const collage = (item.covers || []).slice(0, 4);
  const art = item.cover
    ? h("img", { class: "collection-art", src: item.cover, alt: "", loading: "lazy" })
    : collage.length
      ? h("div", { class: `collection-collage n${collage.length}` },
          collage.map((src) => h("img", { src, alt: "", loading: "lazy" })))
      : h("div", { class: "collection-art empty" }, icon("grid"));
  const badges = [];
  if (item.is_favorite) badges.push(h("span", { class: "chip ok" }, icon("star"), "Favourite"));
  if (item.is_smart) badges.push(h("span", { class: "chip type" }, "Smart"));
  if (item.is_virtual) badges.push(h("span", { class: "chip type" }, "Virtual"));
  // Virtual collections belong to nobody, so "private" would be noise on them.
  if (!item.is_virtual && !item.is_public) badges.push(h("span", { class: "chip" }, "Private"));
  const href = item.is_virtual
    ? `#/collection/${encodeURIComponent(item.id)}?virtual=1`
      + `&type=${encodeURIComponent(item.type || "collection")}`
    : `#/collection/${item.id}${item.is_smart ? "?smart=1" : ""}`;
  return h("a", {
    class: "collection-card", href,
    title: item.description || item.name,
  },
    h("div", { class: "collection-art-wrap" }, art,
      h("span", { class: "collection-count" }, `${item.count} ${item.count === 1 ? "game" : "games"}`)),
    h("div", { class: "collection-meta" },
      h("div", { class: "collection-name" },
        item.name || (item.is_favorite ? "Favourites" : "Untitled collection")),
      badges.length ? h("div", { class: "collection-badges" }, badges) : null,
    ),
  );
}

async function renderCollections(token) {
  viewEl.replaceChildren(pageSkeleton({ cards: 8 }));
  const data = await api.collections();
  if (token !== state.renderToken) return;
  const all = (data.collections || []).slice();
  const own = all.filter((item) => !item.is_virtual).sort((a, b) => {
    if (a.is_favorite !== b.is_favorite) return a.is_favorite ? -1 : 1;
    return String(a.name).localeCompare(String(b.name));
  });
  const head = h("div", { class: "page-head" },
    h("div", { class: "grow" },
      h("p", { class: "eyebrow" }, "Browse"),
      h("h1", { class: "page-title" }, "Collections"),
      h("p", { class: "page-sub" }, own.length
        ? `${own.length} collection${own.length === 1 ? "" : "s"} on this RomM account`
        : "Collections group games however you like them"),
    ),
    h("div", { class: "page-actions" },
      data.can_write ? h("button", { class: "btn ghost", onClick: () => newCollectionDialog(null) },
        icon("plus"), "New collection") : null,
    ),
  );
  const sections = [];
  if (own.length) {
    sections.push(h("div", { class: "collection-grid" }, own.map(collectionCard)));
  } else {
    sections.push(emptyState({
      glyph: "grid", title: "No collections of your own yet",
      body: "Make one from a game page — open a game and use “Add to collection” — or create an empty one here.",
      action: data.can_write ? h("button", { class: "btn primary", onClick: () => newCollectionDialog(null) },
        icon("plus"), "New collection") : null,
    }));
  }
  const virtualHost = h("div", { class: "virtual-collections" });
  sections.push(virtualHost);
  mount(viewEl, head,
    data.can_write ? null : h("div", { class: "bios-banner" }, icon("info"),
      h("div", { class: "txt" }, data.reason)),
    sections);
  await paintVirtualCollections(virtualHost, token);
}

// ------------------------------------------------- metadata collections ---
// RomM derives a collection for every distinct genre, developer, publisher and
// so on, so the count follows the library and one kind is shown at a time: the
// same axis RomM's own screen offers as a setting.
const VIRTUAL_KINDS = [
  ["collection", "Series"],
  ["franchise", "Franchises"],
  ["genre", "Genres"],
  ["mode", "Modes"],
  ["company", "Companies"],
  ["publisher", "Publishers"],
  ["developer", "Developers"],
  ["all", "All"],
];
const VIRTUAL_KIND_KEY = "rommarcade.virtualKind";

function savedVirtualKind() {
  try {
    const value = localStorage.getItem(VIRTUAL_KIND_KEY);
    return VIRTUAL_KINDS.some(([kind]) => kind === value) ? value : "collection";
  } catch {
    return "collection";
  }
}

async function paintVirtualCollections(host, token) {
  let kind = savedVirtualKind();
  const draw = async () => {
    const grid = h("div", { class: "collection-grid" },
      h("div", { class: "skel card" }), h("div", { class: "skel card" }), h("div", { class: "skel card" }));
    const chips = h("div", { class: "chip-row" },
      VIRTUAL_KINDS.map(([value, label]) => h("button", {
        class: `chip-btn${value === kind ? " active" : ""}`,
        onClick: () => {
          kind = value;
          try { localStorage.setItem(VIRTUAL_KIND_KEY, value); } catch { /* private mode */ }
          draw();
        },
      }, label)));
    host.replaceChildren(
      h("div", { class: "section-title" }, "Generated by RomM"),
      h("p", { class: "note" }, "Built from the library's own metadata, so these follow the library. Read-only."),
      chips,
      grid,
    );
    let data;
    try {
      data = await api.virtualCollections(kind);
    } catch (error) {
      if (token !== state.renderToken) return;
      grid.replaceChildren(h("p", { class: "note" }, error.message || "RomM would not list them."));
      return;
    }
    if (token !== state.renderToken) return;
    const items = (data.collections || []).slice()
      .sort((a, b) => String(a.name).localeCompare(String(b.name)));
    if (!items.length) {
      grid.replaceChildren(h("p", { class: "note" },
        "RomM has no groupings of this kind in the library yet."));
      return;
    }
    grid.replaceChildren(...items.map(collectionCard));
  };
  await draw();
}

async function renderCollection(rawId, token) {
  viewEl.replaceChildren(pageSkeleton({ cards: 10 }));
  // The kind of collection rides in the hash query (?smart=1 / ?virtual=1) and
  // the router hands it back glued to the id, so split it off first: an id of
  // "4?smart=1" becomes Number -> NaN and every smart page 404s.
  const [id, ...flags] = String(rawId || "").split("?");
  const flagsQuery = flags.join("?");
  const virtual = /(^|&)virtual=1/.test(flagsQuery);
  const smart = !virtual && /(^|&)smart=1/.test(flagsQuery);
  const [snapshot, roms] = await Promise.all([
    api.collections(),
    virtual ? api.virtualCollectionRoms(id) : api.collectionRoms(id, { smart }),
  ]);
  if (token !== state.renderToken) return;
  const item = (snapshot.collections || []).find((entry) => (virtual
      ? entry.is_virtual && String(entry.id) === String(id)
      : entry.id === Number(id)))
    || roms.collection || {};
  const head = h("div", { class: "page-head" },
    h("div", { class: "grow" },
      h("p", { class: "eyebrow" }, virtual ? "Generated by RomM"
        : smart ? "Smart collection" : "Collection"),
      h("h1", { class: "page-title" },
        item.name || roms.name || (item.is_favorite ? "Favourites" : "Collection")),
      h("p", { class: "page-sub" }, [
        `${roms.total} game${roms.total === 1 ? "" : "s"}`,
        item.description || "",
        item.owner && item.owner !== "james" ? `by ${item.owner}` : "",
        virtual ? "" : (item.is_public ? "public" : "private"),
      ].filter(Boolean).join(" · ")),
    ),
    h("div", { class: "page-actions" },
      item.is_smart || item.is_virtual || !snapshot.can_write ? null : h("button", {
        class: "btn ghost",
        onClick: () => editCollectionDialog(item, () => route()),
      }, icon("pencil"), "Rename"),
      layoutToggle("collection"),
      h("a", { class: "btn ghost", href: "#/collections" }, "All collections"),
    ),
  );
  const body = roms.items?.length
    ? romCollection(roms.items.map((rom) => ({ rom: withInstallJob(rom) })),
        { mode: layoutFor("collection"), showPlay: emulationReady() })
    : emptyState({
        glyph: "grid",
        title: virtual ? "Nothing in this grouping" : "Nothing in here yet",
        body: virtual
          ? "RomM builds these from a game's metadata, so this one fills in as metadata arrives."
          : "Open a game and use “Add to collection” to put it in this collection.",
      });
  mount(viewEl, head, body);
}

/** A game's collections, with the picker that changes them. */
function collectionsSection(rom) {
  const host = h("div", { class: "collections-block" });
  const draw = () => {
    const snapshot = state.collections;
    if (!snapshot) {
      mount(host, h("div", { class: "collection-chips" },
        h("span", { class: "skel line", style: { width: "180px", height: "24px" } })));
      return;
    }
    const mine = (snapshot.collections || []).filter((item) => !item.is_smart && !item.is_virtual);
    const holding = mine.filter((item) => (item.rom_ids || []).includes(Number(rom.id)));
    mount(host,
      h("div", { class: "collection-head" }, "Your collections"),
      h("div", { class: "collection-chips" },
        holding.map((item) => h("a", {
          class: "chip link", href: `#/collection/${item.id}`, title: item.description || "",
        }, icon(item.is_favorite ? "star" : "grid"),
          item.name || (item.is_favorite ? "Favourites" : "Untitled"))),
        snapshot.can_write
          ? h("button", { class: "chip add", onClick: () => collectionPicker(rom) },
              icon("plus"), holding.length ? "Edit collections" : "Add to collection")
          : null,
        !snapshot.can_write && !holding.length
          ? h("span", { class: "note inline" }, "Pair RomMArcade again to use collections.")
          : null,
      ),
    );
  };
  draw();
  loadCollections().then(() => { if (host.isConnected) draw(); }).catch(() => {
    mount(host, h("p", { class: "note" }, "Collections could not be read from RomM."));
  });
  return host;
}

async function loadCollections(force = false) {
  if (state.collections && !force) return state.collections;
  const data = await api.collections(force);
  state.collections = data;
  return data;
}

// ------------------------------------------------------------- overview ---

function playerLabel(value) {
  const text = String(value || "").trim();
  if (!text) return "";
  const numbers = text.match(/\d+/g) || [];
  const most = numbers.length ? Math.max(...numbers.map(Number)) : null;
  if (most === 1) return "Single player";
  if (most && most > 1) return `${text} players`;
  return text;
}

function infoRow(label, value) {
  return h("div", { class: "info-row" },
    h("span", { class: "k" }, label),
    Array.isArray(value)
      ? h("span", { class: "chips" }, value.map((item) => h("span", { class: "info-chip" }, String(item))))
      : h("span", { class: "v" }, String(value)),
  );
}

/** RomM's Overview info grid: quick facts first, then the metadata blocks. */
function infoBlock(rom) {
  const sections = [
    ["Genres", rom.genres || []],
    ["Developers", rom.developers || []],
    ["Publishers", rom.publishers || []],
    ["Companies", rom.companies || []],
    ["Franchises", rom.franchises || []],
    ["Collections", rom.meta_collections || []],
  ].map(([label, values]) => [label, values.filter(Boolean)]);
  // RomM merged companies only when the split developer/publisher lists are empty.
  if (sections[1][1].length || sections[2][1].length) sections.splice(3, 1);

  const rows = [];
  if (rom.players) rows.push(["Players", playerLabel(rom.players)]);
  const ratings = (rom.age_ratings || []).map((row) => row.label).filter(Boolean);
  if (ratings.length) rows.push(["Age rating", ratings]);

  const present = sections.filter(([, values]) => values.length);
  const children = [];
  if (rows.length) children.push(h("div", { class: "info-rows" }, rows.map(([label, value]) => infoRow(label, value))));
  if (present.length) {
    children.push(h("div", { class: "info-grid" }, present.map(([label, values]) =>
      h("div", { class: "info-section" },
        h("div", { class: "k" }, label),
        h("span", { class: "chips" },
          values.map((value) => h("span", { class: "info-chip" }, String(value))))))));
  }
  return children.length ? h("section", { class: "game-info" }, children) : null;
}

function fmtPlaytime(seconds) {
  const value = Number(seconds) || 0;
  if (value <= 0) return "";
  if (value < 3600) return `${Math.max(1, Math.round(value / 60))}m`;
  const hours = Math.round((value / 3600) * 2) / 2;
  return `${Number.isInteger(hours) ? hours.toFixed(0) : hours.toFixed(1)}h`;
}

function hltbStrip(rom) {
  const hltb = rom.hltb || {};
  const columns = [
    ["Main story", hltb.main_story, hltb.main_story_count],
    ["Main + extra", hltb.main_plus_extra, hltb.main_plus_extra_count],
    ["Completionist", hltb.completionist, hltb.completionist_count],
    ["All styles", hltb.all_styles, hltb.all_styles_count],
  ].filter(([, value]) => Number(value) > 0);
  if (!columns.length) return null;
  return h("section", { class: "hltb-block" },
    h("h2", { class: "section-title" }, icon("clock"), "How long to beat"),
    h("div", { class: "hltb" }, columns.map(([label, value, count]) =>
      h("div", { class: "hltb-item" },
        h("div", { class: "k" }, label),
        h("div", { class: "v" }, fmtPlaytime(value)),
        count ? h("div", { class: "sub" }, `${Number(count).toLocaleString()} players`) : null))),
  );
}

// ---------------------------------------------------------- similar games ---

const SIMILAR_SOURCE_KEY = "rommarcade.similar.source";

function similarSource() {
  try {
    return localStorage.getItem(SIMILAR_SOURCE_KEY) === "igdb" ? "igdb" : "romm";
  } catch {
    return "romm";
  }
}

function rememberSimilarSource(value) {
  try {
    localStorage.setItem(SIMILAR_SOURCE_KEY, value);
  } catch {
    /* private mode */
  }
}

function reasonText(reason) {
  if (!reason) return "";
  if (reason.facet === "igdb") return "Similar on IGDB";
  if (reason.facet === "decade") return `${reason.value}s`;
  if (reason.facet === "top_rated") return "Highly rated";
  return reason.value || "";
}

function similarCard(item, { igdb = false } = {}) {
  const reason = igdb ? "" : reasonText((item.reasons || [])[0]);
  const image = (igdb ? item.cover_url : item.cover)
    ? h("img", {
        src: igdb ? item.cover_url : `/api/cover/${item.id}?size=small`,
        alt: "",
        loading: "lazy",
      })
    : null;
  if (image) {
    image.addEventListener("error", () => {
      image.replaceWith(h("div", { class: "cover-fallback" },
        h("span", { class: "glyph" }, icon("cart"))));
    }, { once: true });
  }
  return h("a", {
    class: "similar-card",
    href: igdb ? "#" : `#/game/${item.id}`,
    onClick: igdb ? (event) => { event.preventDefault(); openIgdbGame(item); } : null,
  },
    h("div", { class: "similar-cover" }, image || h("div", { class: "cover-fallback" },
      h("span", { class: "glyph" }, icon("cart")))),
    h("div", { class: "similar-name", title: item.name || "" }, item.name || "Untitled"),
    h("div", { class: "similar-sub" }, item.platform_name || ""),
    reason ? h("div", { class: "similar-reason" }, reason) : null,
  );
}

async function openIgdbGame(item) {
  try {
    const found = await api.romByIgdb(item.igdb_id);
    if (found && found.id) {
      location.hash = `#/game/${found.id}`;
      return;
    }
  } catch {
    /* not in this library */
  }
  const slug = String(item.slug || "").trim();
  if (slug) window.open(`https://www.igdb.com/games/${encodeURIComponent(slug)}`, "_blank", "noopener");
}

/** Similar games: RomM's library index by default, IGDB's list as the alternative. */
function similarSection(rom) {
  const host = h("section", { class: "similar-block", hidden: true });
  let source = similarSource();
  let remote = null;
  let loading = true;
  let failed = "";

  const draw = () => {
    const rommItems = remote?.items || [];
    const igdbItems = rom.similar_igdb || [];
    if (!loading && !rommItems.length && !igdbItems.length) {
      host.hidden = true;
      host.replaceChildren();
      return;
    }
    // Without an IGDB list there may be nothing to show; wait for RomM's answer
    // instead of flashing a skeleton on every game that has no recommendations.
    if (loading && !igdbItems.length) {
      host.hidden = true;
      return;
    }
    host.hidden = false;
    const items = source === "igdb" ? igdbItems : rommItems;
    mount(host,
      h("div", { class: "similar-head" },
        h("h2", { class: "section-title" }, icon("star"), "Similar games"),
        h("div", { class: "similar-tabs" },
          [["romm", "RomM"], ["igdb", "IGDB"]].map(([id, label]) => h("button", {
            class: `chip-btn${source === id ? " active" : ""}`,
            onClick: () => { source = id; rememberSimilarSource(id); draw(); },
          }, label))),
      ),
      loading
        ? h("div", { class: "similar-grid" },
            Array.from({ length: 3 }, () => h("div", { class: "skel card similar-skel" })))
        : items.length
          ? h("div", { class: "similar-grid" },
              items.map((item) => similarCard(item, { igdb: source === "igdb" })))
          : h("p", { class: "note" }, failed || (source === "igdb"
              ? "IGDB lists no similar games for this title."
              : "RomM has no recommendations for this title yet.")),
    );
  };

  draw();
  api.romSimilar(rom.id)
    .then((data) => {
      remote = data;
      loading = false;
      if (host.isConnected) draw();
    })
    .catch((error) => {
      loading = false;
      failed = `RomM's recommendations could not be read: ${error.message}`;
      if (host.isConnected) draw();
    });
  return host;
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(String(text || ""));
    toast("Path copied", "good");
  } catch {
    toast("Could not copy the path", "bad");
  }
}

function collectionPicker(rom) {
  const list = h("div", { class: "collection-picker-list" });
  const chosen = new Set();
  const snapshot = state.collections || { collections: [] };
  const mine = (snapshot.collections || []).filter((item) => !item.is_smart && !item.is_virtual);
  for (const item of mine) {
    if ((item.rom_ids || []).includes(Number(rom.id))) chosen.add(item.id);
  }
  const rows = mine.map((item) => {
    const box = h("input", { type: "checkbox", checked: chosen.has(item.id) });
    box.addEventListener("change", () => {
      if (box.checked) chosen.add(item.id); else chosen.delete(item.id);
    });
    return h("label", { class: "collection-pick" },
      box,
      h("span", { class: "grow" }, item.name),
      h("span", { class: "count" }, String(item.count)),
    );
  });
  list.append(...rows);
  if (!rows.length) list.append(h("p", { class: "note" }, "You have no collections yet — name one below."));

  const nameField = h("input", { class: "input", placeholder: "New collection name", maxlength: "80" });
  const save = h("button", { class: "btn primary", onClick: async () => {
    save.disabled = true;
    try {
      const before = new Set(mine.filter((item) => (item.rom_ids || []).includes(Number(rom.id))).map((i) => i.id));
      for (const item of mine) {
        const member = before.has(item.id);
        const wanted = chosen.has(item.id);
        if (member === wanted) continue;
        if (wanted) await api.addToCollection(item.id, [rom.id]);
        else await api.removeFromCollection(item.id, [rom.id]);
      }
      const fresh = nameField.value.trim();
      if (fresh) await api.createCollection({ name: fresh, rom_ids: [rom.id] });
      await loadCollections(true);
      if (state.routeName === "game") {
        const block = document.querySelector(".collections-block");
        if (block) block.replaceWith(collectionsSection({ id: rom.id }));
      }
      closeModal();
      toast("Collections updated", "good", 3500);
    } catch (error) {
      toast(`Collections could not be saved: ${error.message}`, "bad", 6000);
    } finally {
      save.disabled = false;
    }
  } }, icon("check"), "Save");

  openModal(h("div", { class: "sheet" },
    h("h2", null, "Collections"),
    h("p", { class: "note" }, `Which collections should hold ${rom.name}?`),
    list,
    h("div", { class: "row", style: { marginTop: "14px" } }, nameField),
    h("div", { class: "row end", style: { marginTop: "16px" } },
      h("button", { class: "btn ghost", onClick: closeModal }, "Cancel"),
      save,
    ),
  ));
}

function newCollectionDialog(then) {
  const nameField = h("input", { class: "input", placeholder: "Collection name", maxlength: "80" });
  const descField = h("input", { class: "input", placeholder: "Description (optional)", maxlength: "200" });
  const make = h("button", { class: "btn primary", onClick: async () => {
    const name = nameField.value.trim();
    if (!name) { nameField.focus(); return; }
    make.disabled = true;
    try {
      await api.createCollection({ name, description: descField.value.trim() });
      await loadCollections(true);
      closeModal();
      toast(`“${name}” created`, "good", 3500);
      if (then) then();
    } catch (error) {
      toast(`That collection could not be created: ${error.message}`, "bad", 6000);
    } finally { make.disabled = false; }
  } }, icon("plus"), "Create");
  openModal(h("div", { class: "sheet" },
    h("h2", null, "New collection"),
    h("div", { class: "field" }, h("label", null, "Name"), nameField),
    h("div", { class: "field" }, h("label", null, "Description"), descField),
    h("div", { class: "row end", style: { marginTop: "16px" } },
      h("button", { class: "btn ghost", onClick: closeModal }, "Cancel"), make),
  ));
}

function editCollectionDialog(item, done) {
  const nameField = h("input", { class: "input", value: item.name || "", maxlength: "80" });
  const descField = h("input", { class: "input", value: item.description || "", maxlength: "200" });
  const save = h("button", { class: "btn primary", onClick: async () => {
    save.disabled = true;
    try {
      await api.updateCollection(item.id, { name: nameField.value.trim(), description: descField.value.trim() });
      await loadCollections(true);
      closeModal();
      toast("Collection saved", "good", 3500);
      if (done) done();
    } catch (error) {
      toast(`That collection could not be saved: ${error.message}`, "bad", 6000);
    } finally { save.disabled = false; }
  } }, icon("check"), "Save");
  openModal(h("div", { class: "sheet" },
    h("h2", null, "Rename collection"),
    h("div", { class: "field" }, h("label", null, "Name"), nameField),
    h("div", { class: "field" }, h("label", null, "Description"), descField),
    h("div", { class: "row between", style: { marginTop: "16px" } },
      h("button", { class: "btn danger", onClick: async () => {
        if (!confirm(`Delete “${item.name}”? The games stay in your library.`)) return;
        try {
          await api.deleteCollection(item.id);
          await loadCollections(true);
          closeModal();
          toast("Collection deleted", "good", 3500);
          setRoute("collections");
        } catch (error) { toast(`That collection could not be deleted: ${error.message}`, "bad", 6000); }
      } }, icon("trash"), "Delete"),
      h("div", { class: "row" },
        h("button", { class: "btn ghost", onClick: closeModal }, "Cancel"), save),
    ),
  ));
}

// ------------------------------------------------------------- platform ---
/**
 * Upload game files into a platform's folder on RomM.
 *
 * Files go one at a time, straight through this service into RomM's chunked upload,
 * so nothing is buffered whole and a multi-gigabyte disc is fine. RomM writes the
 * file but does not create the game row, so the scan after each file is what makes
 * it appear — and the page keeps watching for that rather than pretending it is done.
 */
function uploadGamesDialog(platform, done) {
  const label = platform.display_name || platform.name || platform.fs_slug || "this platform";
  const slug = platform.fs_slug || platform.slug;
  const queue = [];
  const list = h("div", { class: "upload-queue" });
  const picker = h("input", {
    type: "file", multiple: true, class: "upload-input",
    accept: ".zip,.7z,.iso,.chd,.cue,.bin,.img,.gdi,.cdi,.rvz,.wbfs,.wia,.nsp,.xci,.3ds,.cia,.gba,.gbc,.gb,.nes,.sfc,.smc,.z64,.n64,.v64,.md,.gen,.sms,.gg,.pce,.ngp,.ws,.lnx,.a26,.a52,.a78,.j64,.jag,.32x,.vb,.vb,.rom,.dsk,.tap,.tzx,.adf,.st,.stx,.ipf,.hdv,.dol,.elf,.gcm,.wad,.xiso,.pbp,.cso,.mds,.mdf,.toc,.ccd,.sub,.dat",
  });
  let sheetOpen = true;
  let running = false;
  let closeSheet = null;

  // The queue lives outside the sheet's DOM: closing the sheet must leave the
  // transfer going and hand its rows to the download tray, not abort them.
  const paint = () => {
    if (list.isConnected) rowsFor();
    renderTray();
  };

  const rowsFor = () => {
    list.replaceChildren(...queue.map((item) => h("div", { class: "upload-row", "data-state": item.state },
      h("div", { class: "upload-name", title: item.name }, item.name),
      h("div", { class: "upload-size" }, fmtBytes(item.size)),
      h("div", { class: "upload-bar" }, h("i", { style: { width: `${item.percent || 0}%` } })),
      h("div", { class: "upload-status" },
        item.state === "done" ? "Uploaded"
          : item.state === "error" ? "Failed"
          : item.state === "canceled" ? "Canceled"
          : item.state === "uploading" ? `${Math.round(item.percent || 0)}%`
          : item.state === "scanning" ? "Scanning"
          : "Queued"),
      // A queued file can be taken back out; a started one cannot.
      item.state === "queued"
        ? h("button", {
            class: "upload-remove", type: "button", title: "Remove from the queue",
            onClick: () => {
              const at = queue.indexOf(item);
              if (at >= 0) queue.splice(at, 1);
              if (running) {
                item.state = "canceled";
                item.finishedAt = Date.now();
              }
              state.uploads = state.uploads.filter((job) => job !== item);
              paint();
              start.disabled = running || !queue.length;
            },
          }, icon("close"))
        : h("span", { class: "upload-remove" }),
    )));
    start.disabled = running || !queue.length;
  };

  const add = (files) => {
    for (const file of files) {
      if (queue.some((item) => item.name === file.name && item.size === file.size)) continue;
      queue.push({
        file, name: file.name, size: file.size, percent: 0, sent: 0, speed: 0,
        state: "queued", platformLabel: label, startedAt: 0, finishedAt: 0,
      });
    }
    rowsFor();
    start.disabled = running || !queue.length;
  };

  picker.addEventListener("change", () => {
    add([...(picker.files || [])]);
    picker.value = "";
  });

  const zone = h("label", { class: "upload-drop" },
    icon("upload"),
    h("span", null, `Choose files, or drop them here — they go into RomM's ${label} folder.`),
    picker,
  );
  zone.addEventListener("dragover", (event) => { event.preventDefault(); zone.classList.add("over"); });
  zone.addEventListener("dragleave", () => zone.classList.remove("over"));
  zone.addEventListener("drop", (event) => {
    event.preventDefault();
    zone.classList.remove("over");
    if (event.dataTransfer?.files?.length) add([...event.dataTransfer.files]);
  });

  function send(item) {
    return new Promise((resolve, reject) => {
      const request = new XMLHttpRequest();
      item.request = request;
      item.cancel = () => {
        if (!["queued", "uploading"].includes(item.state)) return;
        item.state = "canceled";
        item.finishedAt = Date.now();
        try { request.abort(); } catch { /* the request may have finished */ }
        paint();
      };
      request.open("POST", `/api/platforms/${encodeURIComponent(slug)}/upload?name=${encodeURIComponent(item.name)}`);
      request.setRequestHeader("Content-Type", "application/octet-stream");
      request.upload.addEventListener("progress", (event) => {
        if (!event.lengthComputable || item.state === "canceled") return;
        item.percent = Math.min(99, (event.loaded / event.total) * 100);
        item.sent = event.loaded;
        item.size = event.total || item.size;
        const now = Date.now();
        if (item.lastAt && now > item.lastAt) {
          item.speed = Math.max(0, (event.loaded - item.lastLoaded) * 1000 / (now - item.lastAt));
        }
        item.lastAt = now;
        item.lastLoaded = event.loaded;
        paint();
      });
      request.addEventListener("load", () => {
        item.request = null;
        if (request.status >= 200 && request.status < 300) {
          let payload = {};
          try { payload = JSON.parse(request.responseText || "{}"); } catch { payload = {}; }
          resolve(payload);
        } else {
          let message = `Upload failed (${request.status})`;
          try { message = JSON.parse(request.responseText).error || message; } catch { /* keep the status */ }
          reject(new Error(message));
        }
      });
      request.addEventListener("error", () => {
        item.request = null;
        reject(new Error("The upload connection dropped."));
      });
      request.addEventListener("abort", () => {
        item.request = null;
        reject(new Error("Cancelled."));
      });
      request.send(item.file);
    });
  }

  const progressText = h("p", { class: "note" }, "");
  const start = h("button", {
    class: "btn primary", disabled: true, onClick: async () => {
      if (running) return;
      running = true;
      start.disabled = true;
      // An upload is a transfer the tray should show straight away, even if
      // the person hid a finished download a moment ago.
      state.trayHidden = 0;
      for (const item of queue) {
        if (item.state === "done") continue;
        item.state = "queued";
        item.percent = 0;
        item.sent = 0;
        item.speed = 0;
        item.startedAt = 0;
        item.finishedAt = 0;
        if (!state.uploads.includes(item)) state.uploads.push(item);
      }
      renderTray();
      let uploaded = 0;
      let failed = 0;
      let skipped = 0;
      const scanTasks = [];
      let scanError = "";
      for (const item of [...queue]) {
        if (item.state === "done") { uploaded += 1; continue; }
        if (item.state === "canceled") { skipped += 1; continue; }
        item.state = "uploading";
        item.percent = 0;
        item.sent = 0;
        item.speed = 0;
        item.lastAt = 0;
        item.lastLoaded = 0;
        item.startedAt = Date.now();
        paint();
        try {
          const answer = await send(item);
          item.state = "scanning";
          item.percent = 100;
          item.sent = item.size;
          if (answer?.scan_task) scanTasks.push(answer.scan_task);
          if (answer?.scan_error) scanError = answer.scan_error;
          uploaded += 1;
        } catch (error) {
          if (item.state === "canceled") {
            skipped += 1;
          } else {
            item.state = "error";
            item.message = error.message;
            failed += 1;
          }
        }
        paint();
        if (list.isConnected) {
          progressText.textContent = `${uploaded} of ${queue.length} uploaded${failed ? `, ${failed} failed` : ""}`;
        }
      }
      running = false;
      if (uploaded) {
        if (list.isConnected) progressText.textContent = `${uploaded} uploaded — RomM is scanning ${label}.`;
        toast(`${uploaded} file${uploaded === 1 ? "" : "s"} uploaded. RomM is scanning ${label}.`, "good", 6000);
        if (sheetOpen) {
          sheetOpen = false;
          closeSheet?.();
        }
        const current = parseRoute();
        if (done && current.name === "platform" && String(current.args[0] || "") === String(slug)) done();
        await waitForScan(platform, scanTasks, scanError);
        for (const item of queue) {
          if (item.state === "scanning") {
            item.state = "done";
            item.finishedAt = Date.now();
          }
        }
        paint();
      } else {
        if (list.isConnected) {
          start.disabled = false;
          const first = queue.find((item) => item.state === "error");
          progressText.textContent = first?.message || (skipped ? "Upload canceled." : "Nothing was uploaded.");
        }
        if ((failed || skipped) && !sheetOpen) {
          const first = queue.find((item) => item.state === "error");
          toast(failed
            ? `${failed} upload${failed === 1 ? "" : "s"} failed${first?.message ? ` — ${first.message}` : ""}`
            : "Upload canceled.", failed ? "bad" : "info", 9000);
        }
      }
    },
  }, icon("upload"), "Upload");

  const cancel = h("button", {
    class: "btn ghost",
    title: "Close; uploads keep running in Downloads",
    onClick: () => {
      sheetOpen = false;
      closeSheet?.();
    },
  }, "Close");

  closeSheet = openModal(h("div", { class: "sheet upload-sheet" },
    h("h2", null, `Upload to ${label}`),
    h("p", { class: "note" },
      "The file lands in RomM's folder for this platform and RomM scans it straight away. " +
      "A .zip stays a single game: RomM reads inside it, and it is unpacked when you install. " +
      "Close this sheet and the transfer keeps going in Downloads."),
    zone,
    list,
    progressText,
    h("div", { class: "row end", style: { marginTop: "16px" } }, cancel, start),
  ), { onClose: () => { sheetOpen = false; } });
  rowsFor();
}

/**
 * Wait for the scan RomM queued for the upload, then read the library fresh.
 *
 * Polling the app's own game list would be lying: it caches the library, and the
 * cache that was built before the scan ran does not contain the new game.
 */
// RQ's job states, plus the surrounding words RomM's task API uses.
const SCAN_DONE = ["finished", "complete", "completed", "success", "succeeded"];
const SCAN_FAILED = ["failed", "error", "stopped", "canceled", "cancelled"];

async function waitForScan(platform, tasks = [], scanError = "") {
  const slug = platform.fs_slug || platform.slug;
  const finish = async (message, tone = "good") => {
    // RomM registered the file while its scan ran; every list this app holds
    // was built before that, and the server keeps its copy for ten minutes.
    // One fresh read rebuilds the library (and the platform counts) behind this
    // page, so the new game is there without waiting for the cache to expire.
    await api.roms({ platform: slug, limit: 1 }, { fresh: true }).catch(() => {});
    state.platforms = null;
    state.cache.romLists.clear();
    await route();
    toast(message, tone, 6000);
  };
  if (!tasks.length) {
    await finish(scanError
      ? `Uploaded, but RomM was not asked to scan (${scanError}). Run a scan in RomM to see the game.`
      : "Uploaded. RomM will list the game once its scan finishes.", scanError ? "info" : "good");
    return;
  }
  const deadline = Date.now() + 120000;
  let moved = false;
  let unreadable = 0;
  while (Date.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, 1500));
    try {
      const answers = await Promise.all(tasks.map((id) => api.scanTask(id).catch(() => null)));
      if (answers.every((answer) => !answer)) {
        // The task cannot be read at all (a token without the tasks scope, or a
        // RomM that moved the route). Six seconds of refusals is enough: say the
        // scan is still running rather than claim it finished.
        if (++unreadable >= 4) break;
        continue;
      }
      unreadable = 0;
      const states = answers.map((answer) => String(answer?.task?.status || "").toLowerCase());
      // Only a status this app recognises as terminal ends the wait: an unknown
      // word must not be read as "done", or the page repaints a shelf that
      // cannot contain the game yet. The server drops its own cache when the
      // scan ends, so an early return here is recoverable either way.
      const running = states.some((state) => !SCAN_DONE.includes(state) && !SCAN_FAILED.includes(state));
      const failed = states.some((state) => SCAN_FAILED.includes(state));
      if (running) continue;
      moved = true;
      if (failed) {
        await finish("Uploaded, but RomM's scan reported an error. The game may still appear after the next scan.", "info");
      } else {
        await finish("Uploaded — RomM has scanned the platform.");
      }
      return;
    } catch { /* keep waiting until the deadline */ }
  }
  if (!moved) {
    await finish("Uploaded. RomM is still scanning — the game appears once it finishes.", "info");
  }
}

/**
 * Add a platform RomM does not have yet.
 *
 * RomM's own catalogue is the safe list: a supported slug gets metadata and
 * emulator support, while a custom folder is recognised but has neither. The
 * service removes the platforms this library already uses, so the picker only
 * offers what would actually be new; the custom field validates the folder
 * rules before asking RomM to create it.
 */
function addPlatformDialog(done) {
  const SLUG_RE = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;
  let mode = "supported";
  let choices = [];
  let loading = true;
  let busy = false;

  const supportedPane = h("div", { class: "platform-pane" });
  const customPane = h("div", { class: "platform-pane", hidden: true });

  const modeButtons = [["supported", "Supported platform"], ["custom", "Custom platform"]]
    .map(([value, label]) => {
      const button = h("button", {
        class: "chip-btn",
        type: "button",
        "aria-pressed": "false",
        onClick: () => setMode(value),
      }, label);
      button.dataset.mode = value;
      return button;
    });

  const search = h("input", {
    class: "input", id: "addPlatformSearch", type: "search",
    placeholder: "Type to narrow the list", autocomplete: "off",
    onInput: () => paintChoices(),
  });
  const select = h("select", {
    class: "select", id: "addPlatformSelect", "aria-label": "Supported platform",
    onChange: () => paintSubmit(),
  });
  const listHint = h("p", { class: "hint" }, "Reading RomM's platform list…");

  const slugField = h("input", {
    class: "input", id: "addPlatformSlug", placeholder: "my-homebrew-console",
    maxlength: "100", autocapitalize: "off", autocomplete: "off", spellcheck: "false",
    onInput: () => paintSubmit(),
  });
  const nameField = h("input", {
    class: "input", id: "addPlatformName", placeholder: "My Homebrew Console",
    maxlength: "400", autocomplete: "off",
    onInput: () => paintSubmit(),
  });
  const customHint = h("p", { class: "hint" },
    "Lowercase letters, numbers and dashes. RomM has no metadata or emulator support for a custom platform.");
  const formError = h("p", { class: "hint bad", hidden: true });

  const addButton = h("button", {
    class: "btn primary", disabled: true,
    onClick: async () => {
      if (busy) return;
      const payload = mode === "supported"
        ? { fs_slug: select.value }
        : { fs_slug: slugField.value.trim(), custom_name: nameField.value.trim() || undefined };
      if (!payload.fs_slug) return;
      busy = true;
      formError.hidden = true;
      addButton.disabled = true;
      addButton.replaceChildren(icon("plus"), "Adding…");
      let result;
      try {
        result = await api.addPlatform(payload);
      } catch (error) {
        formError.textContent = error.message || "That platform could not be added.";
        formError.hidden = false;
        addButton.replaceChildren(icon("plus"), "Add platform");
        addButton.disabled = false;
        busy = false;
        return;
      }
      busy = false;
      const platform = result.platform || {};
      const label = platform.display_name || platform.name || payload.fs_slug;
      closeModal();
      if (result.warning) toast(result.warning, "info", 8000);
      else toast(`${label} added — upload its first game`, "good", 5000);
      if (done) await done(platform);
    },
  }, icon("plus"), "Add platform");

  function setMode(next) {
    mode = next;
    for (const button of modeButtons) {
      const active = button.dataset.mode === mode;
      button.classList.toggle("active", active);
      button.setAttribute("aria-pressed", String(active));
    }
    supportedPane.hidden = mode !== "supported";
    customPane.hidden = mode !== "custom";
    paintSubmit();
  }

  function paintChoices() {
    const query = search.value.trim().toLowerCase();
    const matches = choices.filter((platform) => !query
      || `${platform.display_name} ${platform.name} ${platform.fs_slug} ${platform.family_name}`
        .toLowerCase().includes(query));
    const previous = select.value;
    const groups = new Map();
    for (const platform of matches) {
      const family = platform.family_name || "Other";
      if (!groups.has(family)) groups.set(family, []);
      groups.get(family).push(platform);
    }
    select.replaceChildren(h("option", { value: "" },
      loading ? "Reading platforms…" : (matches.length ? "Choose a platform…" : "No platforms match")));
    for (const family of [...groups.keys()].sort((a, b) => a.localeCompare(b))) {
      const group = h("optgroup", { label: family });
      for (const platform of groups.get(family)) {
        group.append(h("option", { value: platform.fs_slug }, platform.display_name));
      }
      select.append(group);
    }
    select.disabled = loading || matches.length === 0;
    if (previous && matches.some((platform) => platform.fs_slug === previous)) {
      select.value = previous;
    }
    listHint.className = "hint";
    if (loading) {
      listHint.textContent = "Reading RomM's platform list…";
    } else if (!choices.length) {
      listHint.textContent = "RomM has no supported platforms left to add. Use Custom platform for a folder it does not know.";
    } else if (!matches.length) {
      listHint.textContent = `No platform matches “${search.value.trim()}”.`;
    } else {
      listHint.textContent = `${matches.length} of ${choices.length} supported platform${choices.length === 1 ? "" : "s"} available.`;
    }
    paintSubmit();
  }

  function customCheck() {
    const slug = slugField.value.trim();
    const duplicate = Boolean(slug) && (state.platforms || []).some((platform) =>
      [platform.fs_slug, platform.slug].some((key) =>
        String(key || "").toLowerCase() === slug.toLowerCase()));
    return { slug, duplicate, valid: Boolean(slug) && SLUG_RE.test(slug) };
  }

  function paintSubmit() {
    if (mode === "custom") {
      const check = customCheck();
      const shown = nameField.value.trim() || platformTitleFromSlug(check.slug);
      if (!check.slug) {
        customHint.className = "hint";
        customHint.textContent = "Lowercase letters, numbers and dashes. RomM has no metadata or emulator support for a custom platform.";
      } else if (check.duplicate) {
        customHint.className = "hint bad";
        customHint.textContent = "RomM already has a platform with that folder name. Pick another.";
      } else if (!check.valid) {
        customHint.className = "hint bad";
        customHint.textContent = "Use lowercase letters, numbers and dashes, like my-homebrew-console.";
      } else {
        customHint.className = "hint good";
        customHint.textContent = `RomM will show it as “${shown}”. A custom platform has no metadata or emulator support.`;
      }
      addButton.disabled = !check.valid || check.duplicate;
      return;
    }
    addButton.disabled = loading || !select.value;
  }

  function loadChoices() {
    loading = true;
    paintChoices();
    api.supportedPlatforms({ quiet: true })
      .then((payload) => {
        const rows = Array.isArray(payload.platforms) ? payload.platforms : [];
        choices = rows.filter((platform) => platform && platform.fs_slug);
        loading = false;
        paintChoices();
      })
      .catch((error) => {
        loading = false;
        choices = [];
        listHint.className = "hint bad";
        listHint.textContent = error.status === 403
          ? "This client token needs platforms.read to list RomM's platforms."
          : (error.message || "The platform list could not be read.");
        select.disabled = true;
        paintSubmit();
      });
  }

  supportedPane.append(
    h("div", { class: "field" },
      h("label", { for: "addPlatformSearch" }, "Find a platform"),
      search),
    h("div", { class: "field" },
      h("label", { for: "addPlatformSelect" }, "Platform"),
      select,
      listHint),
  );
  customPane.append(
    h("div", { class: "field" },
      h("label", { for: "addPlatformSlug" }, "Folder name"),
      slugField,
      customHint),
    h("div", { class: "field" },
      h("label", { for: "addPlatformName" }, "Display name (optional)"),
      nameField,
      h("p", { class: "hint" }, "Leave it blank to use the folder name as the title.")),
  );

  openModal(h("div", { class: "sheet add-platform-sheet" },
    h("h2", null, "Add platform"),
    h("p", { class: "note" },
      "RomM can create a folder for a system your library does not have yet. "
      + "A supported platform gets metadata and emulator support; a custom folder "
      + "is recognised but has neither."),
    h("div", { class: "chip-row platform-source", role: "group", "aria-label": "Platform source" },
      modeButtons),
    supportedPane,
    customPane,
    formError,
    h("div", { class: "row end", style: { marginTop: "16px" } },
      h("button", { class: "btn ghost", onClick: closeModal }, "Cancel"),
      addButton),
  ));
  setMode("supported");
  loadChoices();
  search.focus();
}

function platformTitleFromSlug(slug) {
  return String(slug || "").split("-").filter(Boolean)
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(" ");
}

async function renderPlatform(slug, token) {
  viewEl.replaceChildren(pageSkeleton({ cards: 12 }));
  const platforms = await getPlatforms();
  const platform = platforms.find((p) => (p.fs_slug || p.slug) === slug || p.slug === slug);
  if (!platform) {
    throw new Error(`No platform called ${slug} in this library.`);
  }
  const sort = state.sort[slug] || "name";
  const data = await api.roms({ platform: platform.fs_slug || platform.slug, limit: 150, sort });
  if (token !== state.renderToken) return;
  const layoutKey = `platform:${platform.fs_slug || platform.slug}`;
  const mode = layoutFor(layoutKey);

  const local = platform.local || {};
  const enabled = local.enabled !== false;
  const biosAvailable = needsBios(platform, local);
  const gameCount = Number(data.total ?? platform.game_count ?? platform.rom_count) || 0;
  const mapped = Boolean(enabled && local.path && local.launcher);
  const head = h("div", { class: "page-head" },
    h("div", { class: "grow" },
      h("p", { class: "eyebrow" }, "Platform"),
      h("h1", { class: "page-title" }, platform.display_name || platform.name || slug),
      h("p", { class: "page-sub" },
        `${gameCount} game${gameCount === 1 ? "" : "s"} in the library`,
        local.installed_count ? ` · ${local.installed_count} installed here` : "",
        mapped ? ` · ${local.launcher_name}${local.core ? " / " + local.core : ""}` : "",
      ),
    ),
    h("div", { class: "page-actions" },
      h("button", { class: "btn", onClick: () => uploadGamesDialog(platform, () => {
        state.platforms = null;
        state.cache.romLists.clear();
        renderPlatform(slug, ++state.renderToken);
      }) }, icon("upload"), "Upload game"),
      platform.id != null
        ? openInRomm(`/platform/${encodeURIComponent(String(platform.id))}`, "btn", "Open in RomM")
        : null,
      h("button", {
        class: "btn",
        title: "Manage this platform's emulator: install, update, controller, cores, BIOS and configs",
        onClick: () => openPlatformEmulators(platform),
      }, icon("cart"), "Emulator"),
      enabled && biosAvailable
        ? h("button", { class: "btn", onClick: () => openBiosManager(platform) }, icon("download"), "BIOS files")
        : null,
      layoutToggle(layoutKey),
      h("select", {
        class: "select",
        style: { width: "160px" },
        "aria-label": "Sort games",
        onChange: (event) => { state.sort[slug] = event.target.value; renderPlatform(slug, ++state.renderToken); },
      },
        ["name", "newest", "size"].map((value) => h("option", { value, selected: value === sort }, { name: "Name A–Z", newest: "Newest first", size: "Largest first" }[value])),
      ),
    ),
  );

  const body = [head];
  if (!enabled) {
    body.push(banner({
      tone: "warn",
      title: "Emulation is off",
      text: "Games are still browsable. Turn EmuLibrary back on to install and launch them.",
      action: h("a", { class: "btn small", href: emulationHref() }, "Open emulator settings"),
    }));
  } else if (!local.path) {
    body.push(banner({
      tone: "warn",
      title: "No folder for this platform",
      text: `EmuLibrary's catalogue does not map ${platform.fs_slug} to a folder, so this system cannot be installed here.`,
      action: h("a", { class: "btn small", href: emulationHref() }, "Emulator settings"),
    }));
  } else if (!local.exists) {
    body.push(banner({
      tone: "warn",
      title: "The game folder is created on first install",
      text: `${local.path} is not there yet. RomMArcade creates it when you install a game for ${platform.display_name || platform.fs_slug}.`,
      action: h("a", { class: "btn small", href: emulationHref() }, "Change folder"),
    }));
  } else if (!local.launcher) {
    body.push(banner({
      tone: "warn",
      title: "No emulator for this platform",
      text: "The game folder exists, but no installed emulator serves this system. Install one from the Emulators page.",
      action: h("a", { class: "btn small", href: emulationHref() }, "Install an emulator"),
    }));
  }
  body.push(data.items?.length
    ? romCollection(data.items.map((rom) => ({ rom: withInstallJob(rom) })), { mode, showPlay: enabled })
    : emptyState({ glyph: "cart", title: "No games here yet", body: "This platform exists in RomM but has no visible games on this server." }));
  if (data.total > (data.items?.length || 0)) {
    body.push(h("div", { class: "row", style: { justifyContent: "center", marginTop: "26px" } },
      h("button", { class: "btn", onClick: (event) => loadMorePlatform(platform, data, event.currentTarget) }, "Load more", icon("arrow")),
    ));
  }
  viewEl.replaceChildren(...body);
}

async function loadMorePlatform(platform, data, button) {
  button.disabled = true;
  try {
    const more = await api.roms({ platform: platform.fs_slug || platform.slug, limit: 150, offset: data.items.length, sort: state.sort[platform.fs_slug] || "name" });
    const mode = layoutFor(`platform:${platform.fs_slug || platform.slug}`);
    const track = viewEl.querySelector(mode === "list" ? ".game-list" : ".grid");
    const playable = emulationReady();
    (more.items || []).forEach((rom) => {
      const item = withInstallJob(rom);
      track?.append(mode === "list"
        ? gameRow(item, { showPlay: playable })
        : gameCard(item, { showPlay: playable }));
    });
    data.items.push(...(more.items || []));
    if (data.items.length >= data.total) button.parentElement.remove();
  } catch (error) { toast(error.message, "bad"); }
  finally { button.disabled = false; }
}

function banner({ tone = "warn", title, text, action }) {
  return h("div", { class: `bios-banner ${tone === "warn" ? "" : tone}` },
    icon("alert"),
    h("div", { class: "txt" }, h("b", null, title), h("div", null, text)),
    action || null,
  );
}

// ----------------------------------------------------------------- game ---
/** What the panel says when a save was claimed by the game name it carries. */
function claimedNote(rom, claimed) {
  const entries = Array.isArray(claimed) ? claimed : [];
  if (!entries.length) return [];
  const here = entries.filter((entry) => entry.this_game);
  const other = entries.filter((entry) => !entry.this_game);
  const parts = [];
  if (here.length) {
    const names = here.flatMap((entry) => entry.names || []).filter(Boolean);
    parts.push(`${names.length === 1 ? "A save" : `${names.length} saves`} on this computer `
      + `named ${names.map((name) => `“${name}”`).join(", ")} `
      + `${names.length === 1 ? "is" : "are"} this game's, so ${names.length === 1 ? "it was" : "they were"} claimed.`);
  }
  if (other.length) {
    const names = other.flatMap((entry) => entry.names || []).filter(Boolean);
    parts.push(`${names.length === 1 ? "1 save" : `${names.length} saves`} belonged to another game `
      + `(${names.map((name) => `“${name}”`).join(", ")}) and ${names.length === 1 ? "was" : "were"} claimed for it.`);
  }
  return parts.length ? [h("p", { class: "note" }, parts.join(" "))] : [];
}

/** The game's notes, as RomM keeps them: read always, written when the token may. */
function notesSection(rom) {
  const host = h("div", { class: "notes-pane" });
  let editing = null;      // the note being changed, or null for a new one
  let data = null;

  const editor = () => {
    const title = h("input", {
      class: "input", type: "text", maxlength: "200",
      placeholder: "What is this note about?",
      value: editing ? editing.title : "",
    });
    const body = h("textarea", {
      class: "input note-body", rows: "6",
      placeholder: "Anything worth remembering about this game.",
    });
    body.value = editing ? editing.content : "";
    const share = h("input", { type: "checkbox" });
    share.checked = Boolean(editing && editing.is_public);
    const save = h("button", { class: "btn primary" }, icon("check"), editing ? "Save changes" : "Save note");
    save.addEventListener("click", async () => {
      const payload = {
        title: title.value.trim(),
        content: body.value,
        is_public: share.checked,
      };
      if (!payload.title) {
        toast("Give the note a title.", "bad");
        title.focus();
        return;
      }
      save.disabled = true;
      save.textContent = "Saving…";
      try {
        data = editing
          ? await api.updateRomNote(rom.id, editing.id, payload)
          : await api.saveRomNote(rom.id, payload);
        editing = null;
        toast("Note saved to RomM", "good");
        draw();
      } catch (error) {
        save.disabled = false;
        save.replaceChildren(icon("check"), "Save note");
        toast(error.message, "bad");
      }
    });
    const cancel = editing
      ? h("button", { class: "btn ghost", onClick: () => { editing = null; draw(); } }, "Cancel")
      : null;
    return h("div", { class: "note-editor" },
      h("div", { class: "section-title small" }, editing ? "Edit note" : "Write a note"),
      title,
      body,
      h("label", { class: "switch" }, share, h("span", null, "Share with everyone on RomM")),
      h("div", { class: "row end" }, cancel, save),
    );
  };

  const noteCard = (note) => {
    const remove = h("button", {
      class: "btn ghost danger small", title: "Delete this note",
      onClick: () => {
        const confirm = h("button", { class: "btn danger" }, icon("trash"), "Delete note");
        confirm.addEventListener("click", async () => {
          confirm.disabled = true;
          confirm.textContent = "Deleting…";
          try {
            data = await api.deleteRomNote(rom.id, note.id);
            closeModal();
            toast("Note deleted", "good");
            draw();
          } catch (error) {
            confirm.disabled = false;
            confirm.replaceChildren(icon("trash"), "Delete note");
            toast(error.message, "bad");
          }
        });
        openModal(h("div", { class: "sheet" },
          h("h2", null, `Delete “${note.title}”?`),
          h("p", null, "The note is removed from RomM for everyone who can see it. This cannot be undone."),
          h("div", { class: "row end" },
            h("button", { class: "btn ghost", onClick: closeModal }, "Cancel"),
            confirm,
          ),
        ));
      },
    }, icon("trash"));
    const edit = note.mine
      ? h("button", {
        class: "btn ghost small", title: "Edit this note",
        onClick: () => { editing = note; draw(); },
      }, icon("pencil"), "Edit")
      : null;
    const stamps = [
      note.username ? `by ${note.username}` : "",
      note.updated_at ? `updated ${shortDate(note.updated_at)}` : "",
    ].filter(Boolean).join(" · ");
    return h("article", { class: `note-card${note.mine ? " mine" : ""}` },
      h("header", null,
        h("h3", null, note.title || "Untitled note"),
        h("div", { class: "note-meta" },
          note.is_public ? h("span", { class: "chip ok" }, icon("globe"), "Shared") : h("span", { class: "chip" }, "Private"),
          note.tags.map((tag) => h("span", { class: "chip" }, tag)),
        ),
      ),
      note.content
        ? h("div", { class: "note-content" }, String(note.content).split(/\n{2,}/).map((para) => h("p", null, para)))
        : h("p", { class: "note empty" }, "No text in this note."),
      h("footer", null, h("span", { class: "note-stamp" }, stamps), edit, note.mine ? remove : null),
    );
  };

  const draw = () => {
    if (!data) {
      host.replaceChildren(h("p", { class: "note" }, "Reading notes from RomM…"));
      return;
    }
    const children = [];
    if (data.can_write === false) {
      children.push(h("div", { class: "bios-banner" }, icon("info"),
        h("div", { class: "txt" }, data.reason || "This pairing cannot write notes to RomM.")));
    } else {
      children.push(editor());
    }
    if (!data.notes.length) {
      children.push(emptyState({
        glyph: "pencil", title: "No notes on this game yet",
        body: data.can_write === false
          ? "Notes written in RomM show up here."
          : "Write one here and RomM keeps it with the game: what to remember, where you left off, which save slot is the good one.",
      }));
    } else {
      children.push(h("div", { class: "note-list" }, data.notes.map(noteCard)));
    }
    host.replaceChildren(...children);
  };

  draw();
  api.romNotes(rom.id)
    .then((payload) => { data = payload; draw(); })
    .catch((error) => {
      host.replaceChildren(h("p", { class: "note" }, `Notes could not be read from RomM: ${error.message}`));
    });
  return host;
}

/** RetroAchievements for one game, with what this account has earned. */
// ------------------------------------------------- achievements: the account ---
// RomM knows the achievement list; the emulator is what reports progress, and it
// only reports when this machine's emulator is signed in and achievements are
// enabled inside it.  Both facts are checked next to the list they affect, so a
// session that would earn nothing says so before it starts instead of after.

function launcherForRom(rom) {
  const mapping = rom.mapping || {};
  if (mapping.launcher) {
    return { id: String(mapping.launcher), name: mapping.launcher_name || mapping.launcher };
  }
  const platforms = state.platforms || [];
  const platform = platforms.find((p) => p.fs_slug === rom.platform_fs_slug || p.slug === rom.platform_slug)
    || platforms.find((p) => p.id === rom.platform_id);
  const local = platform?.local || {};
  return local.launcher
    ? { id: String(local.launcher), name: local.launcher_name || local.launcher }
    : null;
}

/**
 * Which emulator plays this platform, when EmuLibrary offers more than one.
 *
 * The service owns the answer: picking here saves it per platform, so the
 * launcher, core, BIOS list, save-state folder and the RetroAchievements
 * account all move together on the next render. "Automatic" clears the choice
 * and lets EmuLibrary prefer an installed build again.
 */
function emulatorChoiceSelect(rom, mapping) {
  const rows = Array.isArray(mapping.emulators) ? mapping.emulators : [];
  if (!emulationReady() || rows.length < 2) return null;
  const known = rows.some((row) => String(row.id) === String(mapping.emulator_choice || ""));
  const current = known ? String(mapping.emulator_choice) : "";
  const platform = mapping.platform || rom.platform_fs_slug || rom.platform_slug || "";
  const select = h("select", {
    class: "select emulator-choice",
    "aria-label": "Emulator",
    title: "Which emulator plays this platform on this machine. RomMArcade remembers the choice.",
  },
    h("option", { value: "", selected: !current },
      current ? "Automatic" : `Automatic · ${mapping.launcher_name || mapping.launcher || "EmuLibrary"}`),
    rows.map((row) => h("option", {
      value: String(row.id),
      selected: current === String(row.id),
    }, `${row.name || row.id}${row.installed === false ? " (not installed)" : ""}`)),
  );
  select.addEventListener("change", async () => {
    const previous = current;
    select.disabled = true;
    try {
      const result = await api.emulationChooseEmulator(platform, select.value);
      forgetInstallState(rom.id);
      state.emulation = null;
      const name = result.emulator_name || result.emulator || "the emulator";
      toast(select.value
        ? `${name} will play ${rom.platform_name || "this platform"}`
        : `Automatic: EmuLibrary picks the emulator for ${rom.platform_name || "this platform"} (now ${name})`,
        "good");
      renderGame(rom.id, ++state.renderToken, state.gameTab || "overview");
    } catch (error) {
      select.value = previous;
      select.disabled = false;
      toast(error.message, "bad", 7000);
    }
  });
  return select;
}

async function buildCheevosGate(rom, repaint) {
  if (!emulationReady()) return null;
  const launcher = launcherForRom(rom);
  if (!launcher) return null;
  let data;
  try { data = await api.cheevos(); } catch { return null; }
  const row = (data.accounts || []).find((item) => item.emulator === launcher.id);
  const name = row?.name || launcher.name;
  const stored = Boolean(data.account?.token_set);
  const legacy = Boolean(data.account?.legacy);

  if (!row) {
    const unsupported = (data.unsupported || []).find((item) => item.emulator === launcher.id);
    if (!unsupported) return null;
    return h("div", { class: "ach-gate" }, icon("trophy"),
      h("div", { class: "txt" },
        h("b", null, `${name} cannot report RetroAchievements.`),
        h("div", null, unsupported.reason
          || "EmuLibrary signs in only the emulators whose settings it can verify, so this game's progress will not be tracked.")));
  }
  // RetroArch is one emulator with a core per platform, and achievements only
  // work in the cores RetroAchievements supports: a signed-in account in a core
  // that cannot see the game's memory earns nothing, so say that here.
  const platform = String(rom.mapping?.platform || rom.platform_fs_slug || rom.platform_slug || "");
  const core = String(rom.mapping?.core || "");
  const support = (row.platforms || {})[platform];
  const coreSensitive = Boolean(support && Array.isArray(support.cores) && support.cores.length);
  const coreMismatch = Boolean(coreSensitive && core && !support.cores.includes(core));
  if (support && (!support.supported || coreMismatch)) {
    const cores = Array.isArray(support.cores) ? support.cores : [];
    const detail = coreMismatch
      ? `RetroArch's ${core} core is not a RetroAchievements-supported core for ${rom.platform_name || "this platform"}.`
      : (support.reason || "This emulator has no RetroAchievements support for this platform.");
    return h("div", { class: "ach-gate" }, icon("alert"),
      h("div", { class: "txt" },
        h("b", null, `${name} cannot track achievements for ${rom.platform_name || "this platform"}.`),
        h("div", null, detail),
        cores.length
          ? h("div", { class: "hint" }, `Cores that report achievements: ${cores.join(", ")}.`)
          : null));
  }
  if (row.signed_in && !legacy) {
    return h("div", { class: "ach-gate ok" }, icon("check"),
      h("div", { class: "txt" },
        h("b", null, `Signed in as ${row.username}`),
        h("div", null, `RetroAchievements is on in ${name}${coreSensitive && core ? `'s ${core} core` : ""}${row.hardcore ? ", in hardcore mode" : ""}. Progress from this machine counts.`)));
  }
  // A username and token in the file with the enable flag off is one click away;
  // nothing at all needs the password, which only the Emulators page can take.
  if (row.username && row.token_set && stored) {
    const turnOn = h("button", { class: "btn small primary" }, icon("check"), "Turn it on");
    turnOn.addEventListener("click", async () => {
      turnOn.disabled = true;
      turnOn.replaceChildren(h("span", { class: "spinner" }), h("span", null, "Turning on…"));
      try {
        await api.cheevosLogin({ emulator: launcher.id });
        toast(`RetroAchievements turned on in ${name}`, "good");
        await repaint();
      } catch (error) {
        turnOn.disabled = false;
        turnOn.replaceChildren(icon("check"), "Turn it on");
        toast(error.message, "bad", 7000);
      }
    });
    return h("div", { class: "ach-gate" }, icon("alert"),
      h("div", { class: "txt" },
        h("b", null, `Achievements are off in ${name}`),
        h("div", null, `The account is saved as ${row.username}, but ${name} is not reporting progress.`)),
      turnOn);
  }
  if (row.username && row.token_set) {
    // The emulator holds an account the app did not save (signed in by hand or
    // by another tool): turning it on needs the password again, so point there.
    return h("div", { class: "ach-gate" }, icon("alert"),
      h("div", { class: "txt" },
        h("b", null, `Achievements are off in ${name}`),
        h("div", null, `${name} has an account saved as ${row.username}, but it is not reporting progress. Sign in again to turn it on.`)),
      h("a", { class: "btn small", href: "#/emulators" }, "Open Emulators"));
  }
  return h("div", { class: "ach-gate" }, icon("alert"),
    h("div", { class: "txt" },
      h("b", null, "RetroAchievements is not signed in on this machine"),
      h("div", null, `${name} reports no achievements until it is signed in. The list below comes from RomM; a session played now earns nothing.`)),
    h("a", { class: "btn small", href: "#/emulators" }, "Sign in"));
}

function cheevosGateCard(rom) {
  const slot = h("div", { class: "ach-gate-slot" });
  const paint = async () => {
    const node = await buildCheevosGate(rom, paint);
    slot.replaceChildren(...(node ? [node] : []));
  };
  void paint();
  return slot;
}

function achievementsSection(rom) {
  const host = h("div", { class: "achievements-pane" });
  const body = h("div");
  host.append(cheevosGateCard(rom), body);
  const numeral = (value) => Number(value || 0).toLocaleString();
  const TYPES = [
    { id: "all", label: "All" },
    { id: "progression", label: "Progression" },
    { id: "missable", label: "Missable" },
    { id: "win_condition", label: "Win Condition" },
  ];
  const TYPE_LABEL = { progression: "Progression", missable: "Missable", win_condition: "Win Condition" };
  const filters = { type: "all", status: "all" };
  let loaded = null;

  const visible = () => {
    const rows = loaded ? loaded.achievements : [];
    return rows.filter((item) => {
      if (filters.type !== "all" && item.type !== filters.type) return false;
      if (filters.status === "earned" && !item.earned) return false;
      if (filters.status === "locked" && item.earned) return false;
      return true;
    });
  };

  const row = (item) => {
    const earned = Boolean(item.earned);
    // RomM's own list shows the locked artwork while an achievement is unearned.
    const source = earned ? item.badge : (item.badge_lock || item.badge);
    const badge = source
      ? h("img", { class: "ach-badge", src: source, alt: "", loading: "lazy" })
      : h("div", { class: "ach-badge empty" }, icon("trophy"));
    const points = Number(item.points) || 0;
    const when = earned
      ? (item.earned_hardcore ? `Hardcore ${shortDate(item.earned_hardcore)}` : `Earned ${shortDate(item.earned)}`)
      : "Locked";
    return h("div", { class: `ach-row${earned ? " earned" : " locked"}` },
      badge,
      h("div", { class: "ach-main" },
        h("div", { class: "ach-title" },
          h("span", null, item.title || "Untitled achievement"),
          item.type ? h("span", { class: `chip type ${item.type}` }, TYPE_LABEL[item.type] || item.type) : null,
        ),
        item.description ? h("p", { class: "ach-desc" }, item.description) : null,
        item.rarity ? h("div", { class: "ach-meta" }, `${numeral(item.rarity)} players earned it`) : null,
      ),
      h("div", { class: "ach-points" },
        h("span", { class: "n" }, numeral(points)),
        h("span", { class: "u" }, points === 1 ? "point" : "points"),
        h("span", { class: `ach-state ${earned ? "earned" : "locked"}` },
          earned ? icon("check") : null, when),
      ),
    );
  };

  const filterBar = () => {
    const typeChip = (entry) => h("button", {
      class: `ach-filter${filters.type === entry.id ? " active" : ""}`,
      title: entry.id === "all" ? "Every achievement"
        : `${loaded.types?.[entry.id] || 0} of ${loaded.count}`,
      onClick: () => { filters.type = entry.id; redraw(); },
    }, entry.label);
    // RomM's status chips toggle: clicking the active one clears the filter.
    const statusChip = (id, label, glyph) => h("button", {
      class: `ach-filter status ${id}${filters.status === id ? " active" : ""}`,
      onClick: () => {
        filters.status = filters.status === id ? "all" : id;
        redraw();
      },
    }, h("span", { class: "glyph" }, glyph), label);
    return h("div", { class: "ach-filters", role: "tablist" },
      TYPES.map(typeChip),
      h("span", { class: "ach-filter-sep" }),
      statusChip("earned", "Earned", "\u2713"),
      statusChip("locked", "Locked", "\u2298"),
    );
  };

  const summary = (data) => {
    // Two different numbers: the bar sits under the achievements count, so it has
    // to measure achievements, not points (2 of 82 is 2%, not the 1% of 6 of 1,045).
    const percent = data.count ? Math.round((data.earned / data.count) * 100) : 0;
    const pointsPercent = data.points ? Math.round((data.points_earned / data.points) * 100) : 0;
    const stats = [
      { value: `${data.earned} / ${data.count}`, label: `achievements · ${percent}%`, bar: true,
        hint: `${percent}% of the points, ${data.earned} of ${data.count} achievements` },
      { value: `${numeral(data.points_earned)} / ${numeral(data.points)}`, label: `points · ${pointsPercent}%`,
        hint: `${pointsPercent}% of the points; ${data.locked || 0} achievements still locked` },
      { value: numeral(data.hardcore), label: "hardcore",
        hint: "Achievements earned in RetroAchievements hardcore mode" },
    ];
    if (data.types?.progression) {
      stats.push({ value: numeral(data.types.progression), label: "progression",
        hint: "Achievements RetroAchievements marks as progression — worth doing first" });
    }
    if (data.types?.missable) {
      stats.push({ value: numeral(data.types.missable), label: "missable", warn: true,
        hint: "Achievements that can be missed for good — do not save these for later" });
    }
    return h("div", { class: "ach-summary" },
      h("div", { class: "ach-stats" },
        stats.map((entry) => h("div", { class: `ach-score${entry.bar ? " with-bar" : ""}`, title: entry.hint || "" },
          h("div", { class: `ach-total${entry.warn ? " warn" : ""}` }, entry.value),
          h("div", { class: "ach-label" }, entry.label),
          entry.bar
            ? h("div", { class: "ach-bar", title: `${data.earned} of ${data.count} achievements earned` },
                h("i", { style: { width: `${Math.max(percent, 2)}%` } }))
            : null,
        )),
      ),
    );
  };

  const redraw = () => {
    if (!loaded) return;
    const rows = visible();
    mount(body,
      summary(loaded),
      loaded.linked ? null : h("div", { class: "bios-banner" }, icon("info"),
        h("div", { class: "txt" }, loaded.ra_username
          ? `Syncing with RetroAchievements as ${loaded.ra_username}.`
          : "RetroAchievements is not linked to this RomM account, so nothing is marked earned. Link it in RomM to see your progress here.")),
      filterBar(),
      rows.length
        ? h("div", { class: "ach-list" }, rows.map(row))
        : h("p", { class: "note" }, "No achievement matches these filters."),
    );
  };

  body.append(h("p", { class: "note" }, "Reading achievements from RomM…"));
  api.romAchievements(rom.id)
    .then((data) => {
      if (!data.count) {
        mount(body, emptyState({
          glyph: "trophy", title: "No achievements for this game",
          body: "RomM lists RetroAchievements for games it has matched. This one has none: either the game is not on RetroAchievements, or RomM has not matched its file yet.",
        }));
        return;
      }
      loaded = data;
      redraw();
    })
    .catch((error) => {
      body.replaceChildren(h("p", { class: "note" }, `Achievements could not be read from RomM: ${error.message}`));
    });
  return host;
}

function playSaveNote(saves, installed) {
  if (!installed || !saves) return null;
  if (saves.supported === false) return { text: saves.reason || "Save sync unavailable — this machine's save is used" };
  if (saves.sync?.enabled === false) return { text: "Save sync is off — this machine's save is used" };
  const slot = saves.slot || "default";
  const serverRows = (saves.server || []).filter((row) => (row.slot || null) === slot);
  const current = serverRows.find((row) => row.current) || serverRows[0];
  const localRows = saves.local || [];
  const localMain = localRows.find((row) => row.main) || localRows.find((row) => (row.slot || null) === slot);
  if (!current && !localMain) return { text: `Save · no “${slot}” save yet — the game starts fresh` };
  const pick = current || localMain;
  const synced = Boolean(current && localMain && current.matches_local);
  const where = current && localMain
    ? (synced ? "here and in RomM" : "here and in RomM, synced on play")
    : current ? "in RomM" : "on this machine";
  const stamp = pick.updated_at || pick.mtime || "";
  let when = "";
  if (stamp) {
    const date = new Date(stamp);
    if (!Number.isNaN(date.getTime())) {
      when = " · " + date.toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
    }
  }
  return {
    text: `Save · ${slot} · ${fmtBytes(Number(pick.size) || 0)}${when} · ${where}`,
    title: pick.file_name || pick.name || "",
    synced,
  };
}

async function renderGame(id, token, tab = "", sub = "") {
  const cacheKey = String(id);
  const cached = state.cache.games.get(cacheKey);
  const fresh = Boolean(cached) && Date.now() - cached.at < 60000;
  if (!cached) viewEl.replaceChildren(h("div", { class: "skel card", style: { height: "360px" } }));
  const statesEnabled = state.config?.save_sync?.states_enabled !== false;
  let detail, installs, platforms, saves, states;
  if (cached) {
    ({ detail, installs, platforms, saves, states } = cached);
    if (!fresh && token === state.renderToken) refreshGameCache(id);
  } else {
    [detail, installs, platforms, saves, states] = await Promise.all([
      api.rom(id), getInstalls(), getPlatforms(),
      api.romSaves(id).catch(() => null),
      statesEnabled
        ? api.romStates(id).catch((error) => ({ error: error.message, server: [], local: [] }))
        : Promise.resolve(null),
    ]);
    if (token !== state.renderToken) return;
    state.cache.games.set(cacheKey, { detail, installs, platforms, saves, states, at: Date.now() });
  }
  const rom = detail.rom;
  const platform = platforms.find((p) => p.id === rom.platform_id);
  const installed = rom.installed;
  const mapping = rom.mapping || {};
  let firmware = [];
  if (platform && Number(platform.firmware_count) > 0) {
    try { firmware = (await api.firmware(platform.id)).firmware || []; } catch { firmware = []; }
  }
  if (token !== state.renderToken) return;
  const missingBios = firmware.filter((f) => !f.installed);

  const art = h("div", { class: "art" }, rom.cover
    ? h("img", { src: `/api/cover/${rom.id}?size=large`, alt: "", loading: "eager" })
    : null);
  if (!rom.cover) art.append(h("div", { class: "cover-fallback" }, icon("cart"), h("div", { class: "name" }, rom.name)));

  const actions = [];
  const emuOn = mapping.enabled !== false;
  const canPlay = Boolean(mapping.launcher && mapping.launcher_ready !== false);
  const missingEmulator = emuOn && Boolean(mapping.launcher) && mapping.launcher_ready === false;
  const missingEmuBios = !missingEmulator && emuOn ? (mapping.bios_missing || []) : [];
  const biosAvailable = needsBios(platform, mapping);
  const launcherName = mapping.launcher_name || mapping.launcher || "Emulator";
  const installJob = activeInstallJob(rom.id);
  if (!emuOn) {
    actions.push(h("a", { class: "btn", href: "#/emulators" }, icon("settings"), "Turn on emulation"));
    if (installed) {
      actions.push(h("button", { class: "btn danger", onClick: () => openUninstall(rom) }, icon("trash"), "Uninstall"));
    }
  } else if (installJob) {
    actions.push(installProgressButton(installJob));
  } else if (installed) {
    actions.push(h("button", {
      class: "btn primary",
      disabled: !canPlay,
      title: !canPlay ? (mapping.launcher ? `Install ${launcherName} first` : "No emulator is mapped for this platform") : "",
      dataset: { playRom: String(rom.id) },
      onClick: () => playRom(rom.id),
    }, icon("play"), "Play"));
    actions.push(h("button", { class: "btn danger", onClick: () => openUninstall(rom) }, icon("trash"), "Uninstall"));
  } else if (mapping.path && mapping.launcher) {
    if (missingEmulator) {
      actions.push(h("button", { class: "btn primary", onClick: () => installRom(rom.id) }, icon("download"), "Install game"));
    } else {
      actions.push(h("button", { class: "btn primary", onClick: () => installRom(rom.id, { play: true }) }, icon("download"), "Install & play"));
      actions.push(h("button", { class: "btn", onClick: () => installRom(rom.id) }, "Install only"));
    }
  } else if (mapping.path) {
    actions.push(h("button", { class: "btn primary", onClick: () => installRom(rom.id) }, icon("download"), "Install game"));
  } else {
    actions.push(h("a", { class: "btn", href: emulationHref() }, icon("settings"), "Emulator settings"));
  }
  const rommLink = openInRomm(`/rom/${encodeURIComponent(String(rom.id))}`, "btn ghost", "Open in RomM");
  if (rommLink) actions.push(rommLink);

  const facts = h("div", { class: "facts" },
    fact("Platform", rom.platform_name || rom.platform_fs_slug),
    fact("Size", rom.size ? fmtBytes(rom.size) : "Unknown"),
    fact("Game folder", mapping.dir ? `${mapping.dir}${mapping.exists ? "" : " · created on install"}` : "Unmapped", mapping.path ? "" : "bad"),
    fact("Launcher", mapping.launcher_name || mapping.launcher || "Not set", mapping.launcher ? "" : "bad"),
    fact("Core", mapping.core || (mapping.launcher === "retroarch" ? "Auto" : "—")),
    fact("File", rom.target_name || rom.file_name || "—", "", true),
    fact("Install path", rom.target || "—", "", true, true),
    fact("Files", String((rom.files || []).length)),
  );

  const saveNoteChildren = (note) => [
    icon("clock"),
    h("span", null, note.text),
    note.synced ? h("span", { class: "chip ok" }, icon("check"), "Synced") : null,
  ];
  let saveNote = playSaveNote(saves, installed);
  let saveNoteEl = saveNote
    ? h("div", { class: "play-save", title: saveNote.title || "" }, ...saveNoteChildren(saveNote))
    : null;
  const updateSaveNote = (nextSaves) => {
    saveNote = playSaveNote(nextSaves, installed);
    if (!saveNoteEl) return;
    if (!saveNote) {
      saveNoteEl.remove();
      saveNoteEl = null;
      return;
    }
    saveNoteEl.title = saveNote.title || "";
    saveNoteEl.replaceChildren(...saveNoteChildren(saveNote));
  };
  const versions = rom.versions || [];

  const overviewPanel = h("div", null,
    rom.summary ? h("p", { class: "game-summary" }, rom.summary) : null,
    infoBlock(rom),
    hltbStrip(rom),
    similarSection(rom),
    facts,
    collectionsSection(rom),
  );
  const savePanel = savesSection(rom, saves, updateSaveNote);
  // Save states belong to the emulator that wrote them: EmuLibrary says where
  // its folder is, so the panel reads the mapped emulator's own directory.
  const stateTabText = (count) => (count ? `States · ${count}` : "States");
  const stateCount = (states?.server?.length || 0) + (states?.local?.length || 0);
  const statePanel = statesEnabled ? statesSection(rom, states, (count) => {
    // A refresh can find a state the emulator just wrote; the tab's count is
    // part of the page, so it moves with the list instead of lying.
    const button = document.querySelector('.game-tabs [data-tab="states"]');
    if (button) button.textContent = stateTabText(count);
  }) : null;
  const filePanel = (rom.files || []).length
    ? fileListSection(rom.files)
    : h("p", { class: "note" }, "RomM did not list individual files for this game.");
  const biosPanel = biosAvailable ? biosManagerBody(platform) : null;
  const mediaHost = h("div", { class: "media-host" });
  let mediaBuilt = false;
  const ensureMedia = () => {
    if (mediaBuilt) return;
    mediaBuilt = true;
    mediaHost.append(mediaSection(rom, rom.media || {}, sub));
  };
  // Notes and achievements come from RomM on first open, not with the page: a
  // game with 82 achievements should not slow down the tab nobody asked for.
  const notesHost = h("div");
  let notesBuilt = false;
  const ensureNotes = () => {
    if (notesBuilt) return;
    notesBuilt = true;
    notesHost.append(notesSection(rom));
  };
  const achievementsHost = h("div");
  let achievementsBuilt = false;
  const ensureAchievements = () => {
    if (achievementsBuilt) return;
    achievementsBuilt = true;
    achievementsHost.append(achievementsSection(rom));
  };
  const soundtrackHost = h("div");
  let soundtrackBuilt = false;
  const ensureSoundtrack = () => {
    if (soundtrackBuilt) return;
    soundtrackBuilt = true;
    soundtrackHost.append(soundtrackSection(rom));
  };
  const patcherHost = h("div");
  let patcherBuilt = false;
  const ensurePatcher = () => {
    if (patcherBuilt) return;
    patcherBuilt = true;
    patcherHost.append(patcherSection(rom));
  };
  const soundtrackCount = Number(rom.soundtrack_count || 0);
  const noteCount = Number(rom.notes_count || 0);
  const achievementCount = Number(rom.achievement_count || 0);
  // The platform's own emulator, managed from here: one builder serves this tab
  // and the Platform page's Emulator button.
  const emuSlug = rom.platform_fs_slug || platform?.fs_slug || platform?.slug || "";
  const emulatorHost = h("div");
  let emulatorBuilt = false;
  const ensureEmulator = () => {
    if (emulatorBuilt || !emuSlug) return;
    emulatorBuilt = true;
    emulatorHost.append(emulatorManager(emuSlug, { token }).node);
  };
  const tabDefs = [
    { id: "overview", label: "Overview", node: overviewPanel },
    { id: "saves", label: "Saves", node: savePanel },
    ...(statePanel ? [{ id: "states", label: stateTabText(stateCount), node: statePanel }] : []),
    { id: "notes", label: noteCount ? `Notes · ${noteCount}` : "Notes", node: notesHost, onShow: ensureNotes },
    ...(achievementCount ? [{ id: "achievements", label: `Achievements · ${achievementCount}`, node: achievementsHost, onShow: ensureAchievements }] : []),
    { id: "soundtrack", label: soundtrackCount ? `Soundtrack · ${soundtrackCount}` : "Soundtrack", node: soundtrackHost, onShow: ensureSoundtrack },
    { id: "files", label: `Files · ${(rom.files || []).length}`, node: filePanel },
    { id: "media", label: "Media", node: mediaHost, onShow: ensureMedia },
    { id: "patcher", label: "Patcher", node: patcherHost, onShow: ensurePatcher },
    ...(biosPanel ? [{ id: "bios", label: "BIOS", node: biosPanel.node }] : []),
    ...(emuSlug ? [{ id: "emulator", label: "Emulator", node: emulatorHost, onShow: ensureEmulator }] : []),
  ];
  const wantedTab = tab && tabDefs.some((entry) => entry.id === tab) ? tab : "";
  if (wantedTab) { state.gameTabRom = rom.id; state.gameTab = wantedTab; }
  else if (state.gameTabRom !== rom.id) { state.gameTabRom = rom.id; state.gameTab = "overview"; }
  let activeTab = state.gameTab || "overview";
  if (!tabDefs.some((tab) => tab.id === activeTab)) activeTab = "overview";
  if (activeTab === "media") ensureMedia();
  if (activeTab === "notes") ensureNotes();
  if (activeTab === "achievements") ensureAchievements();
  if (activeTab === "soundtrack") ensureSoundtrack();
  if (activeTab === "patcher") ensurePatcher();
  if (activeTab === "emulator") ensureEmulator();
  const panelWrap = h("div");
  const tabBar = h("div", { class: "game-tabs" });
  const activate = (id) => {
    state.gameTab = id;
    const suffix = id === "media" && state.mediaPane?.[rom.id] ? `/${state.mediaPane[rom.id]}` : "";
    history.replaceState(null, "", `#/game/${rom.id}/${id}${suffix}`);
    tabBar.querySelectorAll(".game-tab").forEach((el) => el.classList.toggle("active", el.dataset.tab === id));
    panelWrap.querySelectorAll(".game-panel").forEach((el) => el.classList.toggle("active", el.dataset.tab === id));
    tabDefs.find((entry) => entry.id === id)?.onShow?.();
  };
  for (const def of tabDefs) {
    tabBar.append(h("button", {
      class: `game-tab${def.id === activeTab ? " active" : ""}`,
      dataset: { tab: def.id },
      onClick: () => activate(def.id),
    }, def.label));
    panelWrap.append(h("div", {
      class: `game-panel${def.id === activeTab ? " active" : ""}`,
      dataset: { tab: def.id },
    }, def.node));
  }
  const messages = [
      state.playError && Number(state.playError.romId) === Number(rom.id)
        ? playErrorBanner(state.playError)
        : null,
      missingEmulator
        ? h("div", { class: "bios-banner" },
            icon("alert"),
            h("div", { class: "txt" },
              h("b", null, `${launcherName} is not installed`),
              h("div", null, "Install it from the Emulators page, then rescan this game.")),
            h("div", { class: "row" },
              h("a", { class: "btn small", href: "#/emulators" }, icon("settings"), "Install an emulator"),
              h("button", { class: "btn small ghost", onClick: (event) => rescanEmulator(event.currentTarget) }, icon("refresh"), "Rescan"),
            ),
          )
        : null,
      missingEmuBios.length
        ? h("div", { class: "bios-banner" },
            icon("alert"),
            h("div", { class: "txt" },
              h("b", null, `${launcherName} needs BIOS files`),
              h("div", null, `Missing ${missingEmuBios.join(" and ")} in ${mapping.bios_folder || "the provider BIOS folder"}. The emulator opens but cannot boot a game until these are present.`)),
            h("div", { class: "row" },
              h("button", { class: "btn small ghost", onClick: () => renderGame(id, state.renderToken) }, icon("refresh"), "Recheck"),
              platform ? h("button", { class: "btn small", onClick: () => openBiosManager(platform) }, icon("download"), "BIOS files") : null,
            ),
          )
        : null,
      emuOn && missingBios.length
        ? h("div", { class: "bios-banner" },
            icon("alert"),
            h("div", { class: "txt" }, h("b", null, `${missingBios.length} BIOS file${missingBios.length === 1 ? "" : "s"} missing`),
              h("div", null, `${rom.platform_name || "This platform"} needs firmware in this machine's BIOS folder before some games will boot.`)),
            h("button", { class: "btn small", onClick: (event) => downloadBios(platform.id, event.currentTarget) }, icon("download"), "Download BIOS"),
          )
        : null,
  ].filter(Boolean);

  const platformSlug = rom.platform_fs_slug || platform?.fs_slug || platform?.slug || "";
  const breadcrumbs = h("nav", { class: "breadcrumbs", "aria-label": "Breadcrumb" },
    h("a", { href: "#/library" }, "Library"),
    h("span", { class: "sep", "aria-hidden": "true" }, "/"),
    platformSlug
      ? h("a", { href: `#/platform/${encodeURIComponent(platformSlug)}` }, rom.platform_name || platformSlug)
      : h("span", null, rom.platform_name || "Platform"),
    h("span", { class: "sep", "aria-hidden": "true" }, "/"),
    h("span", { "aria-current": "page" }, rom.name),
  );

  const body = h("div", null,
    breadcrumbs,
    h("div", { class: "game-hero" },
      art,
      h("div", null,

      h("p", { class: "eyebrow" }, rom.platform_name || "Game"),
      h("h1", { class: "game-title" }, rom.name),
      versions.length > 1
        ? h("div", { class: "version-pick" },
            h("span", null, "Version"),
            h("select", {
              class: "select",
              onChange: (event) => { location.hash = `#/game/${event.target.value}/${state.gameTab || "overview"}`; },
            }, versions.map((version) => h("option", {
              value: version.id,
              selected: Number(version.id) === Number(rom.id),
            }, version.file_name || version.name || String(version.id)))),
          )
        : null,
      h("div", { class: "game-meta" },
        rom.size ? h("span", { class: "chip" }, fmtBytes(rom.size)) : null,
        rom.has_multiple_files ? h("span", { class: "chip" }, "Multi-file") : null,
        versions.length > 1 ? h("span", { class: "chip" }, `${versions.length} versions`) : null,
        installed ? h("span", { class: "chip ok" }, icon("check"), "On this machine") : h("span", { class: "chip" }, "Cloud"),
        rom.release_year ? h("span", { class: "chip" }, String(rom.release_year)) : null,
      ),
      h("div", { class: "game-actions" }, actions),
      saveNoteEl,
      h("div", { class: "play-via" }, icon("cart"),
        !emuOn
          ? "Emulator management is off — browsing only"
          : mapping.launcher
            ? h("span", { class: "play-via-line" },
                "Launches through EmuLibrary · ",
                emulatorChoiceSelect(rom, mapping) || h("b", null, launcherName),
                mapping.core ? ` · ${mapping.core}` : "")
            : "EmuLibrary picks the emulator when you play"),
      ),
    ),
    messages.length ? h("div", { class: "game-messages" }, ...messages) : null,
    tabBar,
    panelWrap,
  );
  mount(viewEl, body);
  if (biosPanel) biosPanel.reload();
  if (state.autoPlay && Number(state.autoPlay.romId) === Number(rom.id)) {
    const request = state.autoPlay;
    state.autoPlay = null;
    if (request.play) {
      if (missingEmulator) {
        // The game is usable, but the launcher needs an emulator first.
      } else if (installed) playRom(rom.id);
      else if (mapping.exists) installRom(rom.id, { play: canPlay });
    }
  }
}

// Quiet revalidation of one game page: the cache is ready for the next visit
// without a spinner or a redraw under the reader's hands.
async function refreshGameCache(id) {
  const key = String(id);
  if (!state.refreshingGames) state.refreshingGames = new Set();
  if (state.refreshingGames.has(key)) return;
  state.refreshingGames.add(key);
  try {
    const statesEnabled = state.config?.save_sync?.states_enabled !== false;
    const [detail, installs, platforms, saves, states] = await Promise.all([
      api.rom(id, { quiet: true }),
      api.installs({ quiet: true }),
      api.platforms({ quiet: true }),
      api.romSaves(id, { quiet: true }).catch(() => null),
      statesEnabled ? api.romStates(id, { quiet: true }).catch(() => null) : Promise.resolve(null),
    ]);
    state.cache.games.set(key, { detail, installs, platforms, saves, states, at: Date.now() });
  } catch { /* keep the cached copy */ }
  finally { state.refreshingGames.delete(key); }
}

function needsBios(platform, mapping = {}) {
  return Boolean(platform && (
    (mapping.bios_required || platform.local?.bios_required || []).length
    || Number(platform.firmware_count) > 0
  ));
}

function fact(key, value, tone = "", mono = false, wide = false) {
  return h("div", { class: `fact ${wide ? "wide" : ""}` },
    h("div", { class: "k" }, key),
    h("div", { class: `v ${mono ? "mono" : ""} ${tone}` }, value || "—"),
  );
}

const FILE_PREVIEW = 6;

// --------------------------------------------------------------- saves ---
const SAVE_PREVIEW = 8;

function refreshSavesViews() {
  document.querySelectorAll("[data-saves]").forEach((node) => node.__refresh?.());
  // A state written by the emulator counts too: same window, same reason.
  document.querySelectorAll("[data-states]").forEach((node) => node.__refresh?.());
}

function savesSection(rom, initial, onSavesChanged = () => {}) {
  const wrap = h("div", { class: "saves-section", "data-saves": String(rom.id) });
  let data = initial;
  let expanded = false;
  const selected = new Set();

  const refresh = async () => {
    try {
      data = await api.romSaves(rom.id);
      onSavesChanged(data);
      draw();
    } catch (error) {
      toast(error.message, "bad");
    }
  };
  wrap.__refresh = refresh;

  const act = async (button, run, message) => {
    if (button) {
      button.disabled = true;
      button.classList.add("busy");
    }
    try {
      await run();
      if (message) toast(message, "good");
      await refresh();
    } catch (error) {
      toast(error.message, "bad");
    } finally {
      if (button) {
        button.disabled = false;
        button.classList.remove("busy");
      }
    }
  };

  function openRename(save) {
    const input = h("input", { class: "input", type: "text", value: save.file_name, maxlength: "450" });
    const saveButton = h("button", { class: "btn primary" }, "Rename");
    saveButton.addEventListener("click", async () => {
      const name = input.value.trim();
      if (!name) return;
      saveButton.disabled = true;
      try {
        await api.renameSave(save.id, name);
        closeModal();
        toast("Save renamed", "good");
        await refresh();
      } catch (error) {
        saveButton.disabled = false;
        toast(error.message, "bad");
      }
    });
    openModal(h("div", { class: "sheet" },
      h("h2", null, "Rename this save"),
      h("p", null, "Only the name RomM stores changes; the save itself stays as it is."),
      input,
      h("div", { class: "row end" },
        h("button", { class: "btn ghost", onClick: closeModal }, "Cancel"),
        saveButton,
      ),
    ));
    input.focus();
    input.select();
  }

  function openLabels(save) {
    const input = h("input", { class: "input", type: "text", value: (save.labels || []).join(", "), placeholder: "before-boss, ending" });
    const saveButton = h("button", { class: "btn primary" }, "Save labels");
    saveButton.addEventListener("click", async () => {
      saveButton.disabled = true;
      try {
        const labels = input.value.split(",").map((label) => label.trim()).filter(Boolean);
        await api.saveLabels(save.id, labels);
        closeModal();
        await refresh();
      } catch (error) {
        saveButton.disabled = false;
        toast(error.message, "bad");
      }
    });
    openModal(h("div", { class: "sheet" },
      h("h2", null, "Labels for this save"),
      h("p", null, "Comma-separated, so a save can say what it is for."),
      input,
      h("div", { class: "row end" },
        h("button", { class: "btn ghost", onClick: closeModal }, "Cancel"),
        saveButton,
      ),
    ));
    input.focus();
  }

  function openDelete(save) {
    const confirm = h("button", { class: "btn danger" }, icon("trash"), "Delete save");
    confirm.addEventListener("click", async () => {
      confirm.disabled = true;
      try {
        await api.deleteSave(save.id);
        closeModal();
        toast("Save deleted from RomM", "good");
        await refresh();
      } catch (error) {
        confirm.disabled = false;
        toast(error.message, "bad");
      }
    });
    openModal(h("div", { class: "sheet" },
      h("h2", null, "Delete this save?"),
      h("p", null, `${save.file_name} is removed from RomM. Other versions in the slot stay, and the save on this machine is not touched.`),
      h("div", { class: "row end" },
        h("button", { class: "btn ghost", onClick: closeModal }, "Cancel"),
        confirm,
      ),
    ));
  }

  function serverRow(save) {
    const pick = h("input", {
      type: "checkbox",
      class: "pick",
      checked: selected.has(Number(save.id)),
      "aria-label": `Select ${save.file_name || "save"}`,
      onChange: (event) => {
        if (event.currentTarget.checked) selected.add(Number(save.id));
        else selected.delete(Number(save.id));
        draw();
      },
    });
    const chips = h("span", { class: "chips" },
      h("span", { class: "chip" }, save.slot || "archive"),
      save.current ? h("span", { class: "chip ok" }, "current") : null,
      save.current && save.matches_local && (save.slot || null) === (data.slot || null)
        ? h("span", { class: "chip ok" }, icon("check"), "Synced")
        : save.matches_local ? h("span", { class: "chip" }, "here") : null,
      save.public ? h("span", { class: "chip" }, "public") : null,
      ...(save.labels || []).map((label) => h("span", { class: "chip" }, label)),
    );
    const actions = h("span", { class: "acts" });
    actions.append(h("button", {
      class: "btn small primary",
      title: rom.installed
        ? "Restore this save here, make it the synced save, and launch the game"
        : "Install the game, restore this save and launch it",
      onClick: (event) => {
        if (!rom.installed) {
          // One button for the whole job: install, then restore this save,
          // then start the game.  Polling below picks it up when the file lands.
          state.pendingSave = { romId: Number(rom.id), saveId: Number(save.id), file: save.file_name };
          installRom(rom.id);
          toast(`Installing ${rom.name} — it will start with ${save.file_name}`, "info");
          return;
        }
        act(event.currentTarget, () => api.restoreSave(rom.id, save.id, true), `Playing with ${save.file_name}`);
      },
    }, icon("play"), "Use & play"));
    actions.append(
      h("button", {
        class: "btn small",
        title: "Restore this save here and sync from it, without launching",
        onClick: (event) => act(event.currentTarget, () => api.restoreSave(rom.id, save.id, false), `This machine now uses ${save.file_name}`),
      }, icon("download"), "Use"),
      h("a", { class: "icon-btn", href: `/api/saves/${save.id}/download`, title: "Download to this computer" }, icon("download")),
      h("button", {
        class: `icon-btn star ${save.favorite ? "on" : ""}`,
        title: save.favorite ? "Remove from favourites" : "Add to favourites",
        onClick: (event) => act(event.currentTarget, () => api.saveFavorite(save.id, !save.favorite), save.favorite ? "Removed from favourites" : "Added to favourites"),
      }, icon("star")),
      h("button", { class: "icon-btn", title: "Rename", onClick: () => openRename(save) }, icon("pencil")),
      h("button", { class: "icon-btn", title: "Labels", onClick: () => openLabels(save) }, icon("server")),
      h("button", {
        class: "icon-btn",
        title: save.public ? "Make private" : "Make public",
        onClick: (event) => act(event.currentTarget, () => api.saveVisibility(save.id, !save.public), save.public ? "Save is private" : "Save is public"),
      }, icon("external")),
      h("button", { class: "icon-btn danger", title: "Delete from RomM", onClick: () => openDelete(save) }, icon("trash")),
    );
    return h("div", { class: `save-row ${save.favorite ? "fav" : ""} ${save.current ? "current" : ""}` },
      pick,
      h("div", { class: "save-main" },
        h("div", { class: "save-title" },
          h("span", { class: "n mono", title: save.file_name }, save.file_name),
          chips,
        ),
        h("div", { class: "save-meta" },
          h("span", null, save.emulator || "unknown emulator"),
          h("span", null, fmtBytes(save.size)),
          h("span", { title: save.updated_at || "" }, save.updated_at ? timeAgo(save.updated_at) : ""),
        ),
      ),
      actions,
    );
  }

  function openNewSlot() {
    const input = h("input", { class: "input", type: "text", placeholder: "before-boss", maxlength: "64" });
    const seed = h("input", { type: "checkbox", checked: true });
    const create = h("button", { class: "btn primary" }, "Create slot");
    create.addEventListener("click", async () => {
      const name = input.value.trim();
      if (!name) {
        input.focus();
        return;
      }
      create.disabled = true;
      try {
        data = await api.createSaveSlot(rom.id, name, seed.checked);
        closeModal();
        const created = data.created || {};
        toast(created.seeded
          ? `Slot ${created.slot} now holds this machine's save`
          : `Slot ${created.slot} is ready for the next save`, "good");
        draw();
      } catch (error) {
        create.disabled = false;
        toast(error.message, "bad");
      }
    });
    openModal(h("div", { class: "sheet" },
      h("h2", null, "New sync slot"),
      h("p", null, "A named history of this game's saves. This machine switches to it, so saves go there instead of the old slot."),
      input,
      h("label", { class: "switch", style: { margin: "14px 0" } },
        seed,
        h("span", null, "Copy the save on this machine into it"),
      ),
      h("div", { class: "row end" },
        h("button", { class: "btn ghost", onClick: closeModal }, "Cancel"),
        create,
      ),
    ));
    input.focus();
  }

  function openBulkDelete() {
    const chosenRows = [...selected]
      .map((id) => (data?.server || []).find((save) => Number(save.id) === Number(id)))
      .filter(Boolean);
    const chosen = chosenRows.map((save) => Number(save.id));
    if (!chosen.length) return;
    const names = chosenRows.map((save) => save.file_name || "save");
    const shownNames = names.slice(0, 8);
    const noun = chosen.length === 1 ? "save" : "saves";
    const confirm = h("button", { class: "btn danger" }, icon("trash"), `Delete ${chosen.length}`);
    confirm.addEventListener("click", async () => {
      confirm.disabled = true;
      try {
        await api.deleteSaves(chosen);
        closeModal();
        chosen.forEach((id) => selected.delete(id));
        toast(`Deleted ${chosen.length} ${noun} from RomM`, "good");
        await refresh();
      } catch (error) {
        confirm.disabled = false;
        toast(error.message, "bad");
      }
    });
    openModal(h("div", { class: "sheet" },
      h("h2", null, `Delete ${chosen.length} ${noun}?`),
      h("p", null, `The selected ${noun} ${chosen.length === 1 ? "is" : "are"} removed from RomM. The save on this machine is not touched.`),
      h("ul", { class: "delete-list" }, shownNames.map((name) => h("li", null, name))),
      names.length > shownNames.length ? h("p", { class: "note" }, `and ${names.length - shownNames.length} more`) : null,
      h("div", { class: "row end" },
        h("button", { class: "btn ghost", onClick: closeModal }, "Cancel"),
        confirm,
      ),
    ));
  }

  function draw() {
    if (!data) {
      mount(wrap,
        h("div", { class: "section-title" }, "Saves"),
        h("p", { class: "note" }, "Saves could not be loaded from RomM."));
      return;
    }
    const header = h("div", { class: "saves-head" },
      h("div", { class: "section-title" }, "Saves"),
      data.supported === false
        ? h("span", { class: "chip" }, "Sync off")
        : data.sync?.enabled === false
          ? h("span", { class: "chip" }, "Sync off")
          : h("span", { class: "chip ok" }, icon("check"), data.synced ? "Synced" : "Sync on"),
    );
    if (data.supported === false) {
      mount(wrap, header,
        h("p", { class: "note" }, data.reason || "This RomM server does not offer save sync."));
      return;
    }
    const slots = new Set(["autosave", data.slot, ...(data.slots || []).map((entry) => entry.slot).filter(Boolean)]);
    const slotSelect = h("select", { class: "select save-slot", title: "The slot this game syncs on this machine" },
      [...slots].sort().map((slot) => h("option", { value: slot, selected: slot === data.slot }, slot)),
    );
    slotSelect.addEventListener("change", async () => {
      slotSelect.disabled = true;
      try {
        data = await api.setSaveSlot(rom.id, slotSelect.value);
        onSavesChanged(data);
        toast(`Now syncing slot ${slotSelect.value}`, "good");
        draw();
      } catch (error) {
        toast(error.message, "bad");
      } finally {
        slotSelect.disabled = false;
      }
    });
    const local = data.local || [];
    const localBlock = local.length
      ? h("div", { class: "save-list" }, local.map((save) => h("div", { class: "save-row local" },
          h("div", { class: "save-main" },
            h("div", { class: "save-title" },
              h("span", { class: "n mono", title: save.path }, save.name),
              save.title ? h("span", { class: "save-inner" }, `says “${save.title}”`) : null,
              h("span", { class: "chips" },
                save.main ? h("span", { class: "chip ok" }, "playing") : h("span", { class: "chip" }, save.slot),
                save.dir ? h("span", { class: "chip" }, "folder") : null,
              ),
            ),
            h("div", { class: "save-meta" },
              h("span", null, fmtBytes(save.size)),
              h("span", { title: save.mtime || "" }, save.mtime ? shortDate(save.mtime) : ""),
            ),
          ),
          h("span", { class: "acts" },
            h("button", {
              class: "btn small",
              title: "Upload this file to RomM and sync from it",
              onClick: (event) => act(event.currentTarget, () => api.uploadLocalSave(rom.id, save.name), `Uploaded ${save.name}`),
            }, icon("upload"), "Upload"),
          ),
        )))
      : h("p", { class: "note" }, "No save for this game on this machine yet.");
    const rows = data.server || [];
    for (const id of [...selected]) {
      if (!rows.some((row) => Number(row.id) === Number(id))) selected.delete(id);
    }
    const shown = expanded ? rows : rows.slice(0, SAVE_PREVIEW);
    const selectedCount = selected.size;
    const allSelected = rows.length > 0 && selectedCount === rows.length;
    const bulk = rows.length
      ? h("div", { class: "bulk-bar" },
          h("span", { class: "note" }, selectedCount ? `${selectedCount} selected` : "Select saves to delete"),
          h("button", {
            class: "btn small ghost",
            onClick: () => {
              if (allSelected) selected.clear();
              else {
                rows.forEach((row) => selected.add(Number(row.id)));
                expanded = true;
              }
              draw();
            },
          }, allSelected ? "Clear selection" : "Select all"),
          selectedCount
            ? h("button", { class: "btn small danger", onClick: openBulkDelete },
                icon("trash"), `Delete selected · ${selectedCount}`)
            : null,
        )
      : null;
    // A RetroArch save is named after the ROM, so it is matched by name. A VMU is
    // named after a product code and a PSP save after a disc id: whose they are is
    // only known once RomM holds one for this game or the emulator has written one
    // for it. Unclaimed saves stay behind a picker — listing another game's save in
    // this one's panel is worse than showing none at all.
    const bindable = data.bindable || [];
    function openBindPicker() {
      openModal(h("div", { class: "sheet" },
        h("h2", null, "Saves on this computer with no game"),
        h("p", null, "These are this platform's saves that no game has claimed yet. "
          + `Pick the one that is ${rom.name}'s; the others stay where they are.`),
        h("div", { class: "save-list" }, bindable.map((item) => h("div", { class: "save-row bind" },
          h("div", { class: "save-main" },
            h("div", { class: "save-title" },
              h("span", { class: "n mono", title: item.path }, item.name),
              h("span", { class: "chips" }, h("span", { class: "chip" }, item.emulator || item.format || "save")),
            ),
            item.title
              ? h("div", { class: "save-inner" }, `says “${item.title}”`,
                  item.files && item.files.length ? h("span", { class: "note" }, ` · ${item.files.join(", ")}`) : null)
              : item.format === "vmu"
                ? h("div", { class: "save-inner note" },
                    item.files && item.files.length
                      ? "the card holds a save but writes no game name"
                      : "the card is empty — nothing has been saved on it yet")
                : null,
            h("div", { class: "save-meta" },
              h("span", { title: item.mtime || "" }, item.mtime ? `modified ${shortDate(item.mtime)}` : "never written"),
              h("span", null, fmtBytes(item.size || 0)),
              item.title_id ? h("span", { class: "mono" }, item.title_id) : null,
            ),
          ),
          h("span", { class: "acts" },
            h("button", {
              class: "btn small",
              title: `Sync this save as ${rom.name}'s`,
              onClick: (event) => act(event.currentTarget,
                () => api.bindSaves(rom.id, [...(data.binding || []), item.id]),
                `Now syncing ${item.name}`),
            }, icon("check"), "This one"),
          ),
        ))),
        h("div", { class: "row end" },
          h("button", { class: "btn ghost", onClick: closeModal }, "Cancel"),
        ),
      ));
    }
    const bindBlock = bindable.length
      ? h("p", { class: "note" },
          h("button", {
            class: "btn small ghost",
            title: "Saves of this platform that no game has claimed yet",
            onClick: openBindPicker,
          }, icon("search"), bindable.length === 1
            ? "Use a save already on this computer"
            : `Use one of ${bindable.length} unclaimed saves on this computer`))
      : null;
    const serverBlock = rows.length
      ? h("div", { class: "save-list" }, shown.map(serverRow))
      : h("p", { class: "note" }, "No saves for this game on RomM yet. Play it, or upload the save from this machine.");
    mount(wrap,
      header,
      h("p", { class: "note" }, "Saves are pulled before the game starts and pushed when the emulator closes. Pick any version to make it the one this machine plays and syncs."),
      h("div", { class: "save-slot-row" },
        h("span", { class: "k" }, "Sync slot"),
        slotSelect,
        h("button", { class: "btn small", title: "Create a new sync slot for this game", onClick: openNewSlot }, icon("plus"), "New slot"),
        h("span", { class: "note" }, data.device && data.device !== "token" ? `device ${String(data.device).slice(0, 8)}` : "this machine's token device"),
      ),
      h("div", { class: "section-title small" }, "On this machine"),
      localBlock,
      ...claimedNote(rom, data.claimed),
      bindBlock,
      h("div", { class: "section-title small" }, "On RomM"),
      bulk,
      serverBlock,
      rows.length > SAVE_PREVIEW
        ? h("button", { class: "btn small ghost file-more", onClick: () => { expanded = !expanded; draw(); } },
            expanded ? `Show first ${SAVE_PREVIEW}` : `Show all ${rows.length} saves`)
        : null,
    );
  }

  draw();
  return wrap;
}

function statesSection(rom, initial, onCount = null) {
  const wrap = h("div", { class: "saves-section states-section", "data-states": String(rom.id) });
  let data = initial || { server: [], local: [] };
  let expanded = false;
  const selected = new Set();

  const refresh = async () => {
    try {
      data = await api.romStates(rom.id, { fresh: true });
      draw();
      if (onCount) onCount((data.local || []).length + (data.server || []).length);
    } catch (error) {
      toast(error.message, "bad");
    }
  };
  wrap.__refresh = refresh;

  const act = async (button, run, message, after = null) => {
    if (button) {
      button.disabled = true;
      button.classList.add("busy");
    }
    try {
      const result = await run();
      if (message) toast(message, "good");
      await refresh();
      if (after) after(result);
      return result;
    } catch (error) {
      toast(error.message, "bad");
      return null;
    } finally {
      if (button) {
        button.disabled = false;
        button.classList.remove("busy");
      }
    }
  };

  function localRow(state) {
    return h("div", { class: "save-row local" },
      h("div", { class: "save-main" },
        h("div", { class: "save-title" },
          h("span", { class: "n mono", title: state.path || state.name }, state.name),
          h("span", { class: "chips" }, h("span", { class: "chip" }, "local")),
        ),
        h("div", { class: "save-meta" },
          h("span", null, fmtBytes(state.size)),
          h("span", { title: state.mtime || "" }, state.mtime ? timeAgo(state.mtime) : ""),
        ),
      ),
      h("span", { class: "acts" },
        h("button", {
          class: "btn small",
          title: "Upload this save state to RomM",
          onClick: (event) => act(event.currentTarget,
            () => api.uploadLocalState(rom.id, state.name),
            `Uploaded ${state.name}`),
        }, icon("upload"), "Upload"),
      ),
    );
  }

  function serverRow(state) {
    const pick = h("input", {
      type: "checkbox",
      class: "pick",
      checked: selected.has(Number(state.id)),
      "aria-label": `Select ${state.file_name || "state"}`,
      onChange: (event) => {
        if (event.currentTarget.checked) selected.add(Number(state.id));
        else selected.delete(Number(state.id));
        draw();
      },
    });
    const shot = state.screenshot;
    const shotTime = shot?.updated_at ? timeAgo(shot.updated_at) : "";
    const shotUrl = shot
      ? `/api/state-screenshot/${Number(shot.id)}?v=${encodeURIComponent(shot.updated_at || "")}`
      : "";
    const thumb = shot
      ? h("button", {
          class: "shot-btn",
          type: "button",
          title: shotTime ? `Open screenshot from ${shotTime}` : "Open screenshot",
          "aria-label": `Open screenshot of ${state.file_name || "this save state"}`,
          onClick: () => openShot(state, shotUrl),
        }, h("img", {
          class: "state-shot",
          src: shotUrl,
          alt: `Screenshot of ${state.file_name || "this save state"}`,
          loading: "lazy",
          decoding: "async",
        }))
      : h("div", {
          class: "state-shot empty",
          title: "RomM has no screenshot for this save state",
          "aria-hidden": "true",
        }, "—");
    const chips = h("span", { class: "chips" },
      state.emulator ? h("span", { class: "chip" }, state.emulator) : null,
      state.core ? h("span", { class: "chip" }, state.core) : null,
      state.here ? h("span", { class: "chip ok" }, icon("check"), "here") : null,
      ...(state.labels || []).map((label) => h("span", { class: "chip" }, label)),
    );
    return h("div", { class: "save-row" },
      pick,
      thumb,
      h("div", { class: "save-main" },
        h("div", { class: "save-title" },
          h("span", { class: "n mono", title: state.file_name }, state.file_name || "state"),
          chips,
        ),
        h("div", { class: "save-meta" },
          h("span", null, state.emulator || "unknown emulator"),
          h("span", null, fmtBytes(state.size)),
          h("span", { title: state.updated_at || "" }, state.updated_at ? timeAgo(state.updated_at) : ""),
        ),
      ),
      h("span", { class: "acts" },
        h("button", {
          class: "btn small primary",
          disabled: !rom.installed,
          title: rom.installed
            ? `Play this game from ${state.file_name || "this state"}`
            : "Install the game first",
          onClick: (event) => act(event.currentTarget,
            () => api.playState(rom.id, state.id),
            `Launching ${rom.name || "the game"} from ${state.file_name || "this state"}`,
            () => rememberPlayed(rom.id)),
        }, icon("play"), "Play"),
        h("button", {
          class: "icon-btn danger",
          title: "Delete this save state from RomM",
          "aria-label": `Delete ${state.file_name || "save state"} from RomM`,
          onClick: () => openDelete(state),
        }, icon("trash")),
      ),
    );
  }

  function openShot(state, url) {
    openModal(h("div", { class: "sheet shot-sheet" },
      h("h2", null, "Save-state screenshot"),
      h("img", {
        class: "state-shot-full",
        src: url,
        alt: `Screenshot of ${state.file_name || "this save state"}`,
      }),
      h("p", { class: "note mono" }, state.file_name || ""),
      h("div", { class: "row end" },
        h("button", { class: "btn ghost", onClick: closeModal }, "Close"),
      ),
    ));
  }

  function openDelete(state) {
    const stateId = Number(state.id);
    const name = state.file_name || "save state";
    const confirm = h("button", { class: "btn danger" }, icon("trash"), "Delete");
    confirm.addEventListener("click", async () => {
      confirm.disabled = true;
      try {
        await api.deleteStates([stateId]);
        closeModal();
        selected.delete(stateId);
        toast("Deleted save state from RomM", "good");
        await refresh();
      } catch (error) {
        confirm.disabled = false;
        toast(error.message, "bad");
      }
    });
    openModal(h("div", { class: "sheet" },
      h("h2", null, "Delete this save state?"),
      h("p", null, "It is removed from RomM. The local state file and backups are not touched."),
      h("ul", { class: "delete-list" }, h("li", null, name)),
      h("div", { class: "row end" },
        h("button", { class: "btn ghost", onClick: closeModal }, "Cancel"),
        confirm,
      ),
    ));
  }

  function openBulkDelete() {
    const chosenRows = [...selected]
      .map((id) => (data?.server || []).find((state) => Number(state.id) === Number(id)))
      .filter(Boolean);
    const chosen = chosenRows.map((state) => Number(state.id));
    if (!chosen.length) return;
    const names = chosenRows.map((state) => state.file_name || "state");
    const shownNames = names.slice(0, 8);
    const noun = chosen.length === 1 ? "save state" : "save states";
    const confirm = h("button", { class: "btn danger" }, icon("trash"), `Delete ${chosen.length}`);
    confirm.addEventListener("click", async () => {
      confirm.disabled = true;
      try {
        await api.deleteStates(chosen);
        closeModal();
        chosen.forEach((id) => selected.delete(id));
        toast(`Deleted ${chosen.length} ${noun} from RomM`, "good");
        await refresh();
      } catch (error) {
        confirm.disabled = false;
        toast(error.message, "bad");
      }
    });
    openModal(h("div", { class: "sheet" },
      h("h2", null, `Delete ${chosen.length} ${noun}?`),
      h("p", null, `The selected ${noun} ${chosen.length === 1 ? "is" : "are"} removed from RomM. Local state files and backups are not touched.`),
      h("ul", { class: "delete-list" }, shownNames.map((name) => h("li", null, name))),
      names.length > shownNames.length ? h("p", { class: "note" }, `and ${names.length - shownNames.length} more`) : null,
      h("div", { class: "row end" },
        h("button", { class: "btn ghost", onClick: closeModal }, "Cancel"),
        confirm,
      ),
    ));
  }

  function draw() {
    if (!data) {
      mount(wrap,
        h("div", { class: "section-title" }, "Save states"),
        h("p", { class: "note" }, "Save states could not be loaded from RomM."));
      return;
    }
    const local = data.local || [];
    const rows = data.server || [];
    for (const id of [...selected]) {
      if (!rows.some((row) => Number(row.id) === Number(id))) selected.delete(id);
    }
    const shown = expanded ? rows : rows.slice(0, SAVE_PREVIEW);
    const selectedCount = selected.size;
    const allSelected = rows.length > 0 && selectedCount === rows.length;
    const bulk = rows.length
      ? h("div", { class: "bulk-bar" },
          h("span", { class: "note" }, selectedCount ? `${selectedCount} selected` : "Select states to delete"),
          h("button", {
            class: "btn small ghost",
            onClick: () => {
              if (allSelected) selected.clear();
              else {
                rows.forEach((row) => selected.add(Number(row.id)));
                expanded = true;
              }
              draw();
            },
          }, allSelected ? "Clear selection" : "Select all"),
          selectedCount
            ? h("button", { class: "btn small danger", onClick: openBulkDelete },
                icon("trash"), `Delete selected · ${selectedCount}`)
            : null,
        )
      : null;
    const localBlock = local.length
      ? h("div", { class: "save-list" }, local.map(localRow))
      : h("p", { class: "note" }, "No save state for this game on this machine yet.");
    let serverBlock;
    if (data.error) {
      serverBlock = h("p", { class: "note" }, `Could not read save states from RomM: ${data.error}`);
    } else if (!rows.length) {
      serverBlock = h("p", { class: "note" }, "No save states for this game on RomM yet. Upload one from this machine, or save one in the emulator and refresh.");
    } else {
      serverBlock = h("div", { class: "save-list" }, shown.map(serverRow));
    }
    const header = h("div", { class: "saves-head" },
      h("div", { class: "section-title" }, "Save states"),
      h("div", { class: "row" },
        local.length
          ? h("button", {
              class: "btn small",
              title: "Move this game's local state files into RomMArcade's backup folder so the emulator starts without one",
              onClick: (event) => act(event.currentTarget,
                () => api.clearStates(rom.id),
                "Save state cleared; this game will start without it"),
            }, icon("trash"), "Don't use a state")
          : null,
        h("span", { class: "chip" }, "manual"),
      ),
    );
    mount(wrap,
      header,
      h("p", { class: "note" },
        data.root
          ? `Save states are emulator snapshots, so they are not synced automatically. Play copies one into ${data.root} under this game's state name, then launches the game with that state. The previous state is backed up. Don't use a state moves the local files into that backup folder, so the emulator starts without one.`
          : "Save states are emulator snapshots, so they are not synced automatically."),
      data.supported === false ? h("p", { class: "note" }, data.reason || "No save-state folder is known for this platform.") : null,
      h("div", { class: "section-title small" }, "On this machine"),
      localBlock,
      h("div", { class: "section-title small" }, "On RomM"),
      bulk,
      serverBlock,
      rows.length > SAVE_PREVIEW
        ? h("button", { class: "btn small ghost file-more", onClick: () => { expanded = !expanded; draw(); } },
            expanded ? `Show first ${SAVE_PREVIEW}` : `Show all ${rows.length} save states`)
        : null,
    );
  }

  draw();
  return wrap;
}

// ---------------------------------------------------------------- media ---
const MEDIA_PANES = [
  { id: "manual", label: "Manual" },
  { id: "walkthrough", label: "Walkthrough" },
  { id: "screenshots", label: "Screenshots" },
];

let pdfjsLoader = null;
function loadPdfJs() {
  if (window.pdfjsLib) return Promise.resolve(window.pdfjsLib);
  if (!pdfjsLoader) {
    pdfjsLoader = new Promise((resolve, reject) => {
      const script = h("script", { src: "/vendor/pdfjs/pdf.min.js" });
      script.addEventListener("load", () => {
        if (!window.pdfjsLib) { reject(new Error("the viewer did not load")); return; }
        window.pdfjsLib.GlobalWorkerOptions.workerSrc = "/vendor/pdfjs/pdf.worker.min.js";
        resolve(window.pdfjsLib);
      });
      script.addEventListener("error", () => reject(new Error("the viewer did not load")));
      document.head.append(script);
    });
    pdfjsLoader.catch(() => { pdfjsLoader = null; });
  }
  return pdfjsLoader;
}

function busyButton(button, label) {
  if (!button) return () => {};
  const kids = [...button.childNodes];
  button.disabled = true;
  button.classList.add("busy");
  button.replaceChildren(h("span", { class: "spinner", "aria-hidden": "true" }), label);
  return () => {
    button.disabled = false;
    button.classList.remove("busy");
    button.replaceChildren(...kids);
  };
}

function fileBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.addEventListener("load", () => {
      const result = String(reader.result || "");
      const comma = result.indexOf(",");
      if (comma < 0) { reject(new Error(`Could not read ${file.name}.`)); return; }
      resolve(result.slice(comma + 1));
    });
    reader.addEventListener("error", () => reject(new Error(`Could not read ${file.name}.`)));
    reader.readAsDataURL(file);
  });
}

function filePickerButton(label, accept, onFiles) {
  const input = h("input", { type: "file", accept, multiple: true, class: "hidden-file", "aria-hidden": "true", tabindex: "-1" });
  input.addEventListener("change", () => {
    const files = [...(input.files || [])];
    input.value = "";
    if (files.length) onFiles(files);
  });
  const button = h("button", { class: "btn small", type: "button", onClick: () => input.click() }, icon("upload"), label);
  return { input, button };
}

function mediaDocKind(item) {
  if (!item) return "";
  if (item.kind === "pdf") return "PDF";
  if (item.kind === "md") return "Markdown";
  if (item.kind === "text") return "Text";
  if (item.kind === "image") return "Image";
  return "File";
}

function pdfViewer(url, title) {
  const root = h("div", { class: "pdf-viewer" });
  const canvas = h("canvas", { class: "pdf-canvas" });
  const stage = h("div", { class: "pdf-stage" },
    h("div", { class: "doc-status" }, h("span", { class: "spinner", "aria-hidden": "true" }), "Loading the document…"));
  const pageLabel = h("span", { class: "pdf-count" }, "Page 1");
  const zoomLabel = h("span", { class: "pdf-zoom" }, "100%");
  let doc = null;
  let pageNo = 1;
  let zoom = 1;
  let dead = false;
  let renderTask = null;
  let resizeTimer = null;

  function go(delta) {
    if (!doc) return;
    const next = Math.max(1, Math.min(doc.numPages, pageNo + delta));
    if (next === pageNo) return;
    pageNo = next;
    render();
  }

  function setZoom(next) {
    zoom = Math.max(0.5, Math.min(3, next));
    zoomLabel.textContent = `${Math.round(zoom * 100)}%`;
    render();
  }

  async function render() {
    if (!doc || dead) return;
    try { renderTask?.cancel?.(); } catch { /* a cancelled page is expected */ }
    try {
      const page = await doc.getPage(pageNo);
      if (dead) return;
      const dpr = Math.min(2, window.devicePixelRatio || 1);
      const base = page.getViewport({ scale: 1 });
      const available = Math.max(240, (stage.clientWidth || root.clientWidth || 640) - 6);
      const viewport = page.getViewport({ scale: (available / base.width) * zoom * dpr });
      canvas.width = Math.max(1, Math.floor(viewport.width));
      canvas.height = Math.max(1, Math.floor(viewport.height));
      canvas.style.width = `${Math.floor(viewport.width / dpr)}px`;
      canvas.style.height = `${Math.floor(viewport.height / dpr)}px`;
      const context = canvas.getContext("2d");
      context.clearRect(0, 0, canvas.width, canvas.height);
      // pdf.js paints display-intent pages on requestAnimationFrame, which a
      // hidden document never fires (headless Chrome, a backgrounded window).
      // Print intent renders the same page through microtasks instead.
      const intent = document.hidden ? "print" : "display";
      renderTask = page.render({ canvasContext: context, viewport, intent });
      await renderTask.promise;
      if (dead) return;
      stage.replaceChildren(canvas);
      pageLabel.textContent = `Page ${pageNo} of ${doc.numPages}`;
      prev.disabled = pageNo <= 1;
      next.disabled = pageNo >= doc.numPages;
    } catch (error) {
      if (dead || error?.name === "RenderingCancelledException") return;
      stage.replaceChildren(h("p", { class: "note" }, `Page ${pageNo} could not be drawn.`));
    }
  }

  const prev = h("button", { class: "btn small ghost", type: "button", onClick: () => go(-1) }, "Prev");
  const next = h("button", { class: "btn small ghost", type: "button", onClick: () => go(1) }, "Next");
  const out = h("button", { class: "icon-btn", type: "button", title: "Zoom out", "aria-label": "Zoom out", onClick: () => setZoom(zoom - 0.15) }, h("span", { class: "zoom-glyph" }, "−"));
  const into = h("button", { class: "icon-btn", type: "button", title: "Zoom in", "aria-label": "Zoom in", onClick: () => setZoom(zoom + 0.15) }, h("span", { class: "zoom-glyph" }, "+"));
  const fit = h("button", { class: "btn small ghost", type: "button", title: "Fit the page to the panel", onClick: () => setZoom(1) }, "Fit");
  const bar = h("div", { class: "pdf-bar" },
    h("div", { class: "pdf-nav" }, prev, pageLabel, next),
    h("div", { class: "pdf-zoom-row" }, out, zoomLabel, into, fit),
    h("a", { class: "btn small ghost", href: url, download: title || "manual", title: "Download this file" }, icon("download"), "Download"),
  );
  prev.disabled = true;
  next.disabled = true;
  root.append(bar, stage);

  (async () => {
    try {
      const pdfjs = await loadPdfJs();
      if (dead) return;
      doc = await pdfjs.getDocument({
        url,
        disableRange: true,
        disableStream: true,
        isEvalSupported: false,
        cMapUrl: "/vendor/pdfjs/cmaps/",
        cMapPacked: true,
        standardFontDataUrl: "/vendor/pdfjs/standard_fonts/",
      }).promise;
      if (dead) { doc.destroy(); return; }
      pageLabel.textContent = `Page 1 of ${doc.numPages}`;
      next.disabled = doc.numPages <= 1;
      await render();
    } catch (error) {
      if (dead) return;
      stage.replaceChildren(h("div", { class: "doc-fail" },
        icon("alert"),
        h("p", null, `This PDF could not be shown here (${error.message}).`),
        h("a", { class: "btn small", href: url, target: "_blank", rel: "noopener" }, icon("external"), "Open the file"),
      ));
    }
  })();

  const observer = typeof ResizeObserver === "function"
    ? new ResizeObserver(() => {
        clearTimeout(resizeTimer);
        resizeTimer = setTimeout(() => render(), 200);
      })
    : null;
  observer?.observe(stage);
  root.__cleanup = () => {
    dead = true;
    clearTimeout(resizeTimer);
    observer?.disconnect();
    try { renderTask?.cancel?.(); } catch { /* nothing to cancel */ }
    try { doc?.destroy(); } catch { /* already gone */ }
  };
  return root;
}

function textViewer(url) {
  const pre = h("pre", { class: "doc-text" }, "Loading…");
  const root = h("div", { class: "doc-text-wrap" }, pre);
  fetch(url, { cache: "no-store" })
    .then((response) => {
      if (!response.ok) throw new Error(`the file answered ${response.status}`);
      return response.text();
    })
    .then((text) => {
      if (!text.trim()) { pre.textContent = "This file is empty."; return; }
      pre.textContent = text.length > 900000
        ? `${text.slice(0, 900000)}\n\n… truncated here — download the file to read the rest.`
        : text;
    })
    .catch((error) => {
      pre.replaceChildren(h("span", { class: "bad" }, `Could not load this document (${error.message}).`));
    });
  root.__cleanup = () => { pre.textContent = ""; };
  return root;
}

function docViewer(item) {
  if (!item) return null;
  if (item.kind === "pdf") return pdfViewer(item.url, item.file_name || item.label);
  if (item.kind === "md" || item.kind === "text") return textViewer(item.url);
  if (item.kind === "image") {
    return h("div", { class: "doc-image" }, h("img", { src: item.url, alt: item.label || "Document", loading: "lazy" }));
  }
  return h("div", { class: "doc-fail" },
    icon("alert"),
    h("p", null, "This file type cannot be shown inside RomMArcade."),
    h("a", { class: "btn small", href: item.url, target: "_blank", rel: "noopener" }, icon("download"), "Open the file"),
  );
}

function mediaSection(rom, initial, initialPane = "") {
  const wrap = h("div", { class: "media-section", "data-media": String(rom.id) });
  let data = initial || {};
  let pane = MEDIA_PANES.some((entry) => entry.id === initialPane)
    ? initialPane
    : (MEDIA_PANES.some((entry) => entry.id === state.mediaPane?.[rom.id]) ? state.mediaPane[rom.id] : "manual");
  let manualPick = "";
  let walkPick = "";
  let cleanup = null;

  const manual = () => data.manual || { items: [] };
  const docItems = () => manual().items || [];
  const walkthroughs = () => data.walkthroughs || [];
  const shots = () => data.screenshots || { scraped: [], files: [], user: [] };

  function refresh(next) {
    if (next && typeof next === "object") data = next;
    draw();
  }

  async function reload() {
    try { const result = await api.romMedia(rom.id, true); refresh(result.media); }
    catch (error) { toast(error.message, "bad"); }
  }

  function selectPane(next) {
    pane = next;
    state.mediaPane = state.mediaPane || {};
    state.mediaPane[rom.id] = next;
    try { history.replaceState(null, "", `#/game/${rom.id}/media/${next}`); } catch { /* keep the pane */ }
    draw();
  }

  function header(actions) {
    return h("div", { class: "media-bar" }, h("div", { class: "media-bar-actions" }, actions));
  }

  function chip(text, tone = "") {
    return h("span", { class: `chip${tone ? " " + tone : ""}` }, text);
  }

  async function uploadDocs(button, category, files) {
    const noun = category === "manual" ? "manual" : "walkthrough";
    const done = busyButton(button, `Uploading ${files.length === 1 ? files[0].name : `${files.length} files`}…`);
    const failures = [];
    let last = null;
    for (const file of files) {
      try {
        const content = await fileBase64(file);
        last = await api.uploadRomDoc(rom.id, category, file.name, content);
      } catch (error) {
        failures.push(`${file.name}: ${error.message}`);
      }
    }
    done();
    if (last && !failures.length) {
      toast(`${files.length} ${noun}${files.length === 1 ? "" : "s"} added to RomM`, "good");
      const list = category === "manual" ? (last.media?.manual?.items || []) : (last.media?.walkthroughs || []);
      const newest = [...list].reverse().find((item) => item.file_name === files[files.length - 1].name);
      if (category === "manual") manualPick = newest?.id || "";
      else walkPick = newest?.id || "";
      refresh(last.media);
    } else if (last) {
      toast(`${files.length - failures.length} uploaded, ${failures.length} failed — ${failures[0]}`, "bad", 9000);
      refresh(last.media);
    } else {
      toast(failures[0] || `The ${noun} upload failed.`, "bad", 9000);
    }
  }

  async function uploadScreenshots(button, files) {
    const done = busyButton(button, `Uploading ${files.length === 1 ? files[0].name : `${files.length} files`}…`);
    const failures = [];
    let last = null;
    for (const file of files) {
      try {
        const content = await fileBase64(file);
        last = await api.uploadRomScreenshot(rom.id, file.name, content);
      } catch (error) {
        failures.push(`${file.name}: ${error.message}`);
      }
    }
    done();
    if (last && !failures.length) toast(`${files.length} screenshot${files.length === 1 ? "" : "s"} added to RomM`, "good");
    else if (last) toast(`${files.length - failures.length} uploaded, ${failures.length} failed — ${failures[0]}`, "bad", 9000);
    else toast(failures[0] || "The screenshot upload failed.", "bad", 9000);
    if (last) refresh(last.media);
  }

  function openShot(row, group) {
    openModal(h("div", { class: "sheet shot-sheet" },
      h("h2", null, group || "Screenshot"),
      h("img", { class: "state-shot-full", src: row.url, alt: row.label || "Screenshot" }),
      h("p", { class: "note mono" }, row.label || ""),
      h("div", { class: "row end" },
        h("a", { class: "btn ghost", href: row.url, target: "_blank", rel: "noopener" }, icon("external"), "Open full size"),
        h("button", { class: "btn ghost", onClick: closeModal }, "Close"),
      ),
    ));
  }

  function confirmDeleteScreenshot(row) {
    const confirm = h("button", { class: "btn danger" }, icon("trash"), "Delete");
    confirm.addEventListener("click", async () => {
      confirm.disabled = true;
      try {
        const result = await api.deleteRomScreenshot(rom.id, row.screenshotId);
        closeModal();
        toast("Screenshot deleted from RomM", "good");
        refresh(result.media);
      } catch (error) {
        confirm.disabled = false;
        toast(error.message, "bad");
      }
    });
    openModal(h("div", { class: "sheet" },
      h("h2", null, "Delete this screenshot?"),
      h("p", null, "It is removed from your RomM gallery. The game and its other media are not touched."),
      h("ul", { class: "delete-list" }, h("li", null, row.label || "screenshot")),
      h("div", { class: "row end" },
        h("button", { class: "btn ghost", onClick: closeModal }, "Cancel"),
        confirm,
      ),
    ));
  }

  function confirmDeleteDoc(item, category) {
    const name = item.file_name || item.label || "document";
    const confirm = h("button", { class: "btn danger" }, icon("trash"), "Delete");
    confirm.addEventListener("click", async () => {
      confirm.disabled = true;
      try {
        const result = await api.deleteRomDoc(rom.id, category, item.file_id);
        closeModal();
        toast(`${category === "manual" ? "Manual" : "Walkthrough"} deleted from RomM`, "good");
        if (category === "manual") manualPick = "";
        else walkPick = "";
        refresh(result.media);
      } catch (error) {
        confirm.disabled = false;
        toast(error.message, "bad");
      }
    });
    openModal(h("div", { class: "sheet" },
      h("h2", null, `Delete this ${category}?`),
      h("p", null, `${name} is removed from RomM. The game itself is not touched.`),
      h("div", { class: "row end" },
        h("button", { class: "btn ghost", onClick: closeModal }, "Cancel"),
        confirm,
      ),
    ));
  }

  function confirmDeleteScrapedManual() {
    const confirm = h("button", { class: "btn danger" }, icon("trash"), "Delete");
    confirm.addEventListener("click", async () => {
      confirm.disabled = true;
      try {
        const result = await api.deleteManual(rom.id);
        closeModal();
        toast("Scraped manual deleted from RomM", "good");
        manualPick = "";
        refresh(result.media);
      } catch (error) {
        confirm.disabled = false;
        toast(error.message, "bad");
      }
    });
    openModal(h("div", { class: "sheet" },
      h("h2", null, "Delete the scraped manual?"),
      h("p", null, "RomM removes the downloaded manual file. You can fetch it again with Redownload while the scraper still knows the source."),
      h("div", { class: "row end" },
        h("button", { class: "btn ghost", onClick: closeModal }, "Cancel"),
        confirm,
      ),
    ));
  }

  function docToolbar(category, items, pick) {
    const noun = category === "manual" ? "manual" : "walkthrough";
    const accept = ".pdf,.md,.markdown,.txt";
    const picker = filePickerButton(`Upload ${noun}`, accept, (files) => uploadDocs(picker.button, category, files));
    const actions = [picker.input, picker.button];
    if (pick?.file_id) {
      actions.push(h("button", {
        class: "icon-btn danger",
        type: "button",
        title: `Delete ${pick.file_name || noun} from RomM`,
        "aria-label": `Delete ${pick.file_name || noun}`,
        onClick: () => confirmDeleteDoc(pick, category),
      }, icon("trash")));
    }
    if (pick?.scraped) {
      actions.push(h("button", {
        class: "icon-btn danger",
        type: "button",
        title: "Delete the scraped manual from RomM",
        "aria-label": "Delete the scraped manual",
        onClick: confirmDeleteScrapedManual,
      }, icon("trash")));
    }
    if (category === "manual" && manual().can_redownload) {
      const button = h("button", { class: "btn small ghost", type: "button", title: "Fetch the manual again from RomM's scraper" }, icon("refresh"), "Redownload");
      button.addEventListener("click", async () => {
        const done = busyButton(button, "Downloading…");
        try {
          const result = await api.redownloadManual(rom.id);
          toast("Manual downloaded again", "good");
          manualPick = "scraped";
          refresh(result.media);
        } catch (error) {
          toast(error.message, "bad", 8000);
        } finally { done(); }
      });
      actions.push(button);
    }
    if (pick) {
      actions.push(h("a", { class: "btn small ghost", href: pick.url, download: pick.file_name || noun, title: "Download this file" }, icon("download"), "Download"));
    }
    return { node: header(actions), picker };
  }

  function docTabs(items, pick, category, setPick) {
    if (!items.length) return null;
    return h("div", { class: "doc-tabs", role: "tablist" },
      items.map((item) => h("button", {
        class: `doc-tab${pick && item.id === pick.id ? " active" : ""}${item.scraped ? " scraped" : ""}`,
        type: "button",
        role: "tab",
        "aria-selected": pick && item.id === pick.id ? "true" : "false",
        title: [item.file_name, item.source ? `from ${item.source}` : ""].filter(Boolean).join(" · "),
        onClick: () => { setPick(item.id); draw(); },
      },
        h("span", { class: "doc-name" }, item.label || item.file_name || "document"),
        item.scraped ? h("span", { class: "chip ok" }, "scraped") : null,
        item.kind ? h("span", { class: "chip" }, mediaDocKind(item)) : null,
      )),
    );
  }

  function docMeta(item) {
    if (!item) return null;
    return h("div", { class: "doc-meta" },
      h("div", { class: "doc-title" }, item.label || item.file_name || "Document"),
      h("div", { class: "chips" },
        item.kind ? chip(mediaDocKind(item)) : null,
        item.size ? chip(fmtBytes(item.size)) : null,
        item.source ? chip(item.source === "scraper" ? "RomM scraper" : item.source) : null,
        item.author ? chip(item.author) : null,
        item.source_url ? h("a", { class: "chip link-chip", href: item.source_url, target: "_blank", rel: "noopener noreferrer" }, icon("external"), "source") : null,
      ),
    );
  }

  function manualPane() {
    const items = docItems();
    const pick = items.find((item) => item.id === manualPick) || items[0] || null;
    if (pick) manualPick = pick.id;
    const toolbar = docToolbar("manual", items, pick);
    const tabs = docTabs(items, pick, "manual", (id) => { manualPick = id; });
    const body = items.length
      ? h("div", null, docMeta(pick), docViewer(pick))
      : emptyState({
          glyph: "cart",
          title: "No manual for this game",
          body: "RomM has no manual stored here yet. Upload a PDF, Markdown or text file, or use Redownload when RomM's scraper already knows a source.",
        });
    return h("div", { class: "media-pane", "data-pane": "manual" }, toolbar.node, tabs, body);
  }

  function walkthroughPane() {
    const items = walkthroughs();
    const pick = items.find((item) => item.id === walkPick) || items[0] || null;
    if (pick) walkPick = pick.id;
    const toolbar = docToolbar("walkthrough", items, pick);
    const tabs = docTabs(items, pick, "walkthrough", (id) => { walkPick = id; });
    const input = h("input", {
      class: "input",
      type: "url",
      inputmode: "url",
      spellcheck: "false",
      placeholder: "https://gamefaqs.gamespot.com/…",
      "aria-label": "GameFAQs guide URL",
    });
    const add = h("button", { class: "btn small", type: "button" }, icon("plus"), "Add from GameFAQs");
    add.addEventListener("click", async () => {
      const url = input.value.trim();
      if (!url) { input.focus(); return; }
      const done = busyButton(add, "Fetching guide…");
      try {
        const result = await api.addGamefaqs(rom.id, url);
        toast("Walkthrough added from GameFAQs", "good");
        input.value = "";
        const added = [...(result.media?.walkthroughs || [])].reverse()
          .find((item) => item.source_url === url) || (result.media?.walkthroughs || []).at(-1) || null;
        walkPick = added?.id || "";
        refresh(result.media);
      } catch (error) {
        toast(error.message, "bad", 9000);
      } finally { done(); }
    });
    const gamefaqs = h("div", { class: "gamefaqs-row" },
      h("div", { class: "gamefaqs-label" }, icon("server"), "From GameFAQs"),
      input,
      add,
    );
    const body = items.length
      ? h("div", null, docMeta(pick), docViewer(pick))
      : emptyState({
          glyph: "cart",
          title: "No walkthrough yet",
          body: "Paste a GameFAQs guide URL and RomM fetches it as plain text, or upload a PDF, Markdown or text file.",
        });
    return h("div", { class: "media-pane", "data-pane": "walkthrough" }, toolbar.node, gamefaqs, tabs, body);
  }

  function screenshotTile(group, row) {
    const img = h("img", { src: row.url, alt: row.label || "Screenshot", loading: "lazy", decoding: "async" });
    return h("figure", { class: "shot-tile" },
      h("button", {
        class: "shot-open",
        type: "button",
        title: "Open this screenshot",
        "aria-label": `Open ${row.label || "screenshot"}`,
        onClick: () => openShot(row, group.title),
      }, img),
      row.screenshotId != null
        ? h("button", {
            class: "icon-btn danger shot-del",
            type: "button",
            title: "Delete this screenshot from RomM",
            "aria-label": `Delete ${row.label || "screenshot"}`,
            onClick: () => confirmDeleteScreenshot(row),
          }, icon("trash"))
        : null,
      h("figcaption", { title: row.label || "" }, row.label || "Screenshot"),
      row.public ? h("span", { class: "chip shot-public" }, "public") : null,
    );
  }

  function screenshotsPane() {
    const groups = [
      {
        title: "Scraped screenshots",
        rows: (shots().scraped || []).map((shot, index) => ({
          key: shot.url,
          url: shot.url,
          label: `Screenshot ${index + 1}`,
        })),
      },
      {
        title: "In the game folder",
        rows: (shots().files || []).map((item) => ({
          key: item.url,
          url: item.url,
          label: item.file_name || "ROM screenshot",
        })),
      },
      {
        title: "Uploaded to RomM",
        rows: (shots().user || []).map((shot) => ({
          key: shot.url,
          url: shot.url,
          label: shot.file_name || "Screenshot",
          screenshotId: shot.id,
          public: shot.is_public,
        })),
      },
    ];
    const total = groups.reduce((sum, group) => sum + group.rows.length, 0);
    const picker = filePickerButton("Upload screenshots", "image/*", (files) => uploadScreenshots(picker.button, files));
    const body = h("div", { class: "shot-groups" });
    if (total) {
      for (const group of groups) {
        if (!group.rows.length) continue;
        body.append(
          h("div", { class: "section-title small" }, `${group.title} · ${group.rows.length}`),
          h("div", { class: "shot-grid" }, group.rows.map((row) => screenshotTile(group, row))),
        );
      }
    } else {
      body.append(emptyState({
        glyph: "cart",
        title: "No screenshots for this game",
        body: "RomM has no scraped screenshots, the game folder has none, and nothing has been uploaded yet.",
      }));
    }
    return h("div", { class: "media-pane", "data-pane": "screenshots" },
      header([picker.input, picker.button,
        h("span", { class: "hint" }, "Scraped shots come from RomM's metadata; uploads go to your RomM gallery.")]),
      body,
    );
  }

  function draw() {
    cleanup?.();
    cleanup = null;
    const counts = {
      manual: docItems().length,
      walkthrough: walkthroughs().length,
      screenshots: (shots().scraped?.length || 0) + (shots().files?.length || 0) + (shots().user?.length || 0),
    };
    const tabs = h("div", { class: "media-subtabs", role: "tablist", "aria-label": "Media" },
      MEDIA_PANES.map((entry) => h("button", {
        class: `media-subtab${pane === entry.id ? " active" : ""}`,
        type: "button",
        role: "tab",
        "aria-selected": pane === entry.id ? "true" : "false",
        onClick: () => selectPane(entry.id),
      },
        entry.label,
        counts[entry.id] ? h("span", { class: "media-count" }, String(counts[entry.id])) : null,
      )),
    );
    let paneNode;
    if (pane === "manual") paneNode = manualPane();
    else if (pane === "walkthrough") paneNode = walkthroughPane();
    else paneNode = screenshotsPane();
    if (pane === "manual") cleanup = paneNode.querySelector(".pdf-viewer")?.__cleanup || null;
    if (pane === "walkthrough") cleanup = paneNode.querySelector(".pdf-viewer")?.__cleanup || null;
    mount(wrap, tabs, paneNode);
  }

  if (!data || typeof data !== "object") data = {};
  draw();
  return wrap;
}

function fileListSection(files) {
  const wrap = h("div");
  let expanded = false;
  const draw = () => {
    const shown = expanded ? files : files.slice(0, FILE_PREVIEW);
    mount(wrap,
      h("div", { class: "section-title" }, `Files · ${files.length}`),
      h("div", { class: `file-list ${expanded ? "scrollable" : ""}` }, shown.map((file) => h("div", { class: "file-row" },
        icon("folder"),
        h("span", { class: "n", title: file.file_path || file.file_name || "" }, file.file_name || "file"),
        h("span", null, file.size ? fmtBytes(file.size) : "")))),
      files.length > FILE_PREVIEW
        ? h("button", {
            class: "btn small ghost file-more",
            onClick: () => { expanded = !expanded; draw(); },
          }, expanded ? `Show first ${FILE_PREVIEW}` : `Show all ${files.length} files`)
        : null,
    );
  };
  draw();
  return wrap;
}

// ---------------------------------------------------------------- patcher ---
function patcherSection(rom) {
  const files = rom.files || [];
  const baseFiles = files.filter((row) => (row.category || "game") === "game");
  const patchFiles = files.filter((row) => (row.category || "") === "patch");
  if (!baseFiles.length) {
    return h("p", { class: "note" },
      "RomM did not list a game file for this title, so there is nothing to patch.");
  }
  const extensions = (state.status?.patcher?.extensions || []).filter(Boolean);
  const gameFolder = String(rom.patch_folder || "");
  const folderHint = gameFolder
    ? `The patched file is saved in ${gameFolder}.`
    : "The patched file is saved in your Downloads folder.";

  const baseSelect = h("select", { class: "select" },
    baseFiles.map((row) => h("option", { value: row.id },
      `${row.file_name || "game"}${row.size ? ` · ${fmtBytes(row.size)}` : ""}`)));
  const memberSelect = h("select", { class: "select" });
  const memberField = h("label", { class: "field", hidden: true },
    h("span", null, "File inside the archive"), memberSelect);
  const patchSelect = h("select", { class: "select" },
    h("option", { value: "" }, patchFiles.length ? "Choose a patch file…" : "No patch files in this game"),
    patchFiles.map((row) => h("option", { value: row.id },
      `${row.file_name || "patch"}${row.size ? ` · ${fmtBytes(row.size)}` : ""}`)));
  const fileInput = h("input", { type: "file", class: "input" });
  if (extensions.length) fileInput.accept = extensions.join(",");
  const nameInput = h("input", { class: "input", type: "text", spellcheck: "false" });
  const addToggle = h("input", { type: "checkbox" });
  const apply = h("button", { class: "btn primary", disabled: true }, icon("pencil"), "Apply patch");
  const result = h("div", { class: "patch-result" });

  const chosenBase = () => baseFiles.find((row) => String(row.id) === baseSelect.value) || baseFiles[0];
  const chosenPatch = () => patchFiles.find((row) => String(row.id) === patchSelect.value) || null;
  const hasPatch = () => Boolean(chosenPatch()) || Boolean(fileInput.files?.[0]);
  const members = () => chosenBase()?.archive_members || [];
  const ready = () => Boolean(chosenBase()) && hasPatch()
    && (members().length <= 1 || Boolean(memberSelect.value));

  const syncName = () => {
    const base = chosenBase();
    const patch = chosenPatch() || (fileInput.files?.[0] ? { file_name: fileInput.files[0].name } : null);
    const stem = String(base?.file_name || "").replace(/\.[^.]+$/, "");
    const patchStem = String(patch?.file_name || "").replace(/\.[^.]+$/, "");
    nameInput.placeholder = stem && patchStem ? `${stem} (patched-${patchStem})` : "";
  };
  const syncMembers = () => {
    const names = members();
    memberField.hidden = names.length <= 1;
    mount(memberSelect, names.map((name) => h("option", { value: name }, name)));
    if (names.length) memberSelect.value = names[0];
    syncName();
    syncReady();
  };
  const syncReady = () => { apply.disabled = !ready(); };

  baseSelect.addEventListener("change", syncMembers);
  patchSelect.addEventListener("change", () => {
    if (patchSelect.value) fileInput.value = "";
    syncName();
    syncReady();
  });
  fileInput.addEventListener("change", () => {
    if (fileInput.files?.length) patchSelect.value = "";
    syncName();
    syncReady();
  });
  memberSelect.addEventListener("change", syncReady);
  syncMembers();

  apply.addEventListener("click", async () => {
    const base = chosenBase();
    if (!base) return;
    const body = { file_id: Number(base.id) };
    if (fileInput.files?.[0]) {
      body.patch = { file_name: fileInput.files[0].name, content: await fileBase64(fileInput.files[0]) };
    } else {
      body.patch_file_id = Number(patchSelect.value);
    }
    if (nameInput.value.trim()) body.output_name = nameInput.value.trim();
    if (!memberField.hidden && memberSelect.value) body.archive_member = memberSelect.value;
    if (addToggle.checked) body.add_to_romm = true;

    apply.disabled = true;
    mount(apply, icon("clock"), "Applying on RomM…");
    mount(result, h("p", { class: "note" },
      "RomM is applying the patch; a large disc can take a minute. Keep this page open."));
    try {
      const data = await api.romPatch(rom.id, body);
      const children = [
        h("div", { class: `patch-done${data.validated ? "" : " warn"}` },
          icon(data.validated ? "check" : "alert"),
          h("div", { class: "txt" },
            h("div", { class: "t" },
              data.validated ? "Patch applied" : "Patch applied — the patch checksum did not match"),
            h("div", { class: "p mono" }, data.file),
            h("div", { class: "sub" }, `${fmtBytes(data.bytes)} · ${data.patch || "patch"}`))),
        h("button", { class: "btn small", onClick: () => copyText(data.file) }, "Copy path"),
      ];
      if (data.romm) {
        children.push(h("p", { class: "hint good" },
          `Added to RomM as ${data.romm.file}; the platform scan is queued.`));
      }
      mount(result, ...children);
      toast(data.validated ? "Patch applied" : "Patch applied, but the checksum did not match",
        data.validated ? "good" : "bad");
    } catch (error) {
      mount(result, h("p", { class: "hint bad" }, error.message));
    } finally {
      mount(apply, icon("pencil"), "Apply patch");
      syncReady();
    }
  });

  return h("div", { class: "patch-form" },
    h("div", { class: "patch-grid" },
      h("label", { class: "field" }, h("span", null, "Game file"), baseSelect),
      h("label", { class: "field" }, h("span", null, "Patch file"), patchSelect),
      h("label", { class: "field" }, h("span", null, "Upload a patch"), fileInput),
      h("label", { class: "field" }, h("span", null, "Output name (optional)"), nameInput),
      memberField,
    ),
    h("label", { class: "switch patch-add" }, addToggle,
      h("span", null, "Add the patched game to RomM too")),
    h("p", { class: "hint" },
      `${folderHint} Adding to RomM needs roms.write and starts a platform scan.`),
    apply,
    result,
  );
}

// ------------------------------------------------------------ installed ---
function renderJukebox() {
  viewEl.replaceChildren(jukeboxPage());
}

async function renderInstalled(token) {
  viewEl.replaceChildren(pageSkeleton({ cards: 10 }));
  const [installs, history] = await Promise.all([
    getInstalls(true),
    api.history().then((data) => data.history || []).catch(() => []),
  ]);
  try { await getPlatforms(); } catch { /* mapping stays empty */ }
  if (token !== state.renderToken) return;
  const playable = emulationReady();
  const head = h("div", { class: "page-head" },
    h("div", { class: "grow" },
      h("p", { class: "eyebrow" }, "On this machine"),
      h("h1", { class: "page-title" }, "Installed"),
      h("p", { class: "page-sub" }, installs.length
        ? `${installs.length} game${installs.length === 1 ? "" : "s"} ready to play${!playable ? " (emulation off)" : ""}`
        : "Nothing installed by RomMArcade yet"),
    ),
    h("div", { class: "page-actions" },
      installs.length ? layoutToggle("installed") : null,
      h("button", { class: "btn", onClick: (event) => repairInstalls(event.currentTarget) }, icon("refresh"), "Check files"),
    ),
  );
  const body = [head];
  if (installs.length) {
    body.push(romCollection(
      installs.map((entry) => ({ rom: withInstallJob(pseudoRomFromInstall(entry)) })),
      { mode: layoutFor("installed"), showPlay: playable, eager: true },
    ));
  } else {
    body.push(emptyState({
      glyph: "download",
      title: "No installs yet",
      body: "Open any game and press Install. RomMArcade puts it in the right game folder and remembers it here.",
      action: h("a", { class: "btn primary", href: "#/library" }, "Browse the library"),
    }));
  }
  if (history.length) {
    body.push(h("div", { class: "section-title" }, "Recently played"));
    body.push(h("div", { class: "file-list" }, history.slice(0, 12).map((entry) => h("div", { class: "file-row" },
      icon("clock"),
      h("span", { class: "n" }, entry.name),
      h("span", null, entry.platform || ""),
      h("span", null, timeAgo(entry.played_at)),
    ))));
  }
  viewEl.replaceChildren(...body);
}

async function repairInstalls(button = null) {
  // Verifying every install touches the disk once per file, so the control that
  // started it has to say it is working: a spinner on the button, not a toast
  // that appears seconds later with no sign anything happened.
  if (button) {
    button.disabled = true;
    button.replaceChildren(h("span", { class: "spinner" }), h("span", null, "Checking…"));
  }
  try {
    const result = await api.repairInstalls();
    // A repaired (removed) install changes every cached view too, not just
    // this page's list.
    forgetInstallState();
    toast(result.removed ? `Removed ${result.removed} missing install${result.removed === 1 ? "" : "s"}` : "Every install still exists on disk", "good");
    renderInstalled(++state.renderToken);
  } catch (error) {
    toast(error.message, "bad");
  } finally {
    if (button?.isConnected) {
      button.disabled = false;
      button.replaceChildren(icon("refresh"), "Check files");
    }
  }
}

// ------------------------------------------------------------------ all ---
// The Platforms page is the one listing with a filter of its own: RomM's
// platform rows include systems with no games (a folder whose ROMs were all
// deleted, or one made to receive a first upload).  Those stay behind a
// filter so the library's real systems are not buried, but they must be
// reachable — the platform page is where Upload game lives.
function drawPlatforms(platforms) {
  const gameCount = (platform) => Number(platform.game_count ?? platform.rom_count) || 0;
  const systems = platforms.filter((p) => p.is_game_platform !== false);
  // A new platform has no games, so it lands in the "Without games" filter
  // rather than the list that was open. Refresh the cache, then open it when
  // this device can see it — that is where Upload game is.
  const afterAdd = async (created) => {
    state.platforms = null;
    state.cache.library = null;
    state.cache.romLists.clear();
    state.platformFilter = "empty";
    const slug = created.fs_slug || created.slug;
    let fresh = null;
    try { fresh = await getPlatforms(true); } catch { fresh = null; }
    if (slug && (fresh || []).some((p) => (p.fs_slug || p.slug) === slug || p.slug === slug)) {
      setRoute("platform", slug);
    } else {
      await route();
    }
  };
  const addButton = () => h("button", {
    class: "btn primary",
    onClick: () => addPlatformDialog(afterAdd),
  }, icon("plus"), "Add platform");
  // RomM can carry more than one row for the same platform: a `dc` folder
  // beside `dreamcast`, `3ds` beside `n3ds`, `ngc` beside `gc`.  Emptiness is
  // a property of the platform, not one of its folders, so a zero-game row is
  // only offered when no row with the same slug has games.  Otherwise Dreamcast
  // shows up in both lists — and the second one opens a page with 23 games.
  const family = (platform) => String(platform.slug || platform.fs_slug || "").toLowerCase();
  const familyGames = new Map();
  for (const platform of systems) {
    familyGames.set(family(platform), (familyGames.get(family(platform)) || 0) + gameCount(platform));
  }
  const withGames = systems.filter((p) => gameCount(p) > 0);
  const withoutGames = systems.filter((p) => gameCount(p) === 0 && !familyGames.get(family(p)));
  const view = state.platformFilter === "empty" ? "empty" : "games";
  const shown = view === "empty" ? withoutGames : withGames;
  const total = shown.length;
  const sub = view === "empty"
    ? `${total} system${total === 1 ? "" : "s"} with no games yet`
    : `${total} system${total === 1 ? "" : "s"} in this library`;

  const filters = h("div", { class: "chip-row platform-filter", role: "group", "aria-label": "Filter platforms" },
    [["games", "With games", withGames.length], ["empty", "Without games", withoutGames.length]].map(([value, label, count]) =>
      h("button", {
        class: `chip-btn${view === value ? " active" : ""}`,
        type: "button",
        "aria-pressed": String(view === value),
        onClick: () => {
          state.platformFilter = value;
          drawPlatforms(platforms);
        },
      }, `${label} · ${count}`)));

  const none = view === "empty"
    ? emptyState({
        glyph: "grid",
        title: "No empty platforms",
        body: "Every platform RomM reports already has games on this server.",
        action: addButton(),
      })
    : emptyState({
        glyph: "grid",
        title: "No platforms with games",
        body: withoutGames.length
          ? `RomM knows ${withoutGames.length} platform${withoutGames.length === 1 ? "" : "s"} without games. Switch to Without games to reach one and upload its first ROM.`
          : "RomM has not reported any platforms with games on this server. Add one to start a shelf.",
        action: addButton(),
      });

  mount(
    viewEl,
    h("div", { class: "page-head" },
      h("div", { class: "grow" },
        h("p", { class: "eyebrow" }, "Browse"),
        h("h1", { class: "page-title" }, "Platforms"),
        h("p", { class: "page-sub" }, sub),
      ),
      h("div", { class: "page-actions" },
        addButton(),
        h("a", { class: "btn ghost", href: "#/library" }, "Back to library")),
    ),
    filters,
    view === "empty"
      ? h("p", { class: "note platform-filter-note" },
          "RomM lists these platforms without games. Open one and use Upload game to put the first ROM in it.")
      : null,
    shown.length
      ? h("div", { class: "rail-track" }, shown.map((p) => platformCard(p, false)))
      : none,
  );
}

// Full listing behind each homepage rail's "See all" control.
async function renderAll(kind, token) {
  viewEl.replaceChildren(pageSkeleton({ cards: 12 }));
  const playable = emulationReady();
  const back = h("a", { class: "btn ghost", href: "#/library" }, "Back to library");
  const head = (title, sub, actions = null) => h("div", { class: "page-head" },
    h("div", { class: "grow" },
      h("p", { class: "eyebrow" }, "Library"),
      h("h1", { class: "page-title" }, title),
      h("p", { class: "page-sub" }, sub),
    ),
    h("div", { class: "page-actions" }, actions, back),
  );

  if (kind === "platforms") {
    const platforms = await getPlatforms();
    if (token !== state.renderToken) return;
    drawPlatforms(platforms);
    return;
  }

  const installs = await getInstalls();
  if (token !== state.renderToken) return;

  if (kind === "continue") {
    const installsByRom = new Map(installs.map((entry) => [Number(entry.rom_id), entry]));
    const entries = (state.history || [])
      .map((entry) => ({ entry, install: installsByRom.get(Number(entry.rom_id)) }))
      .filter((item) => item.install);
    viewEl.replaceChildren(
      head("Continue playing", `${entries.length} game${entries.length === 1 ? "" : "s"} played from this machine`, layoutToggle("all:continue")),
      entries.length
        ? romCollection(entries.map(({ entry, install }) => ({
            rom: withInstallJob(pseudoRomFromInstall(install)),
            playedAt: entry.played_at,
          })), { mode: layoutFor("all:continue"), showPlay: playable, eager: true })
        : emptyState({ glyph: "clock", title: "Nothing played yet", body: "Games you launch from RomMArcade show up here.", action: h("a", { class: "btn primary", href: "#/library" }, "Browse the library") }),
    );
    return;
  }

  const data = await api.roms({ limit: 300, sort: "newest" });
  if (token !== state.renderToken) return;
  viewEl.replaceChildren(
    head("Recently added", `${data.total} game${data.total === 1 ? "" : "s"} in this RomM library`, layoutToggle("all:recent")),
    data.items?.length
      ? romCollection(data.items.map((rom) => ({ rom: withInstallJob(rom) })), { mode: layoutFor("all:recent"), showPlay: playable })
      : emptyState({ glyph: "cart", title: "This library is empty", body: "RomM has no games on this server yet." }),
  );
}

// --------------------------------------------------------------- search ---
async function renderSearch(query, token) {
  const q = (query || "").trim();
  if (!q) { location.hash = "#/library"; return; }
  viewEl.replaceChildren(pageSkeleton({ cards: 8 }));
  const data = await api.roms({ search: q, limit: 150, sort: "name" });
  if (token !== state.renderToken) return;
  const head = h("div", { class: "page-head" },
    h("div", { class: "grow" },
      h("p", { class: "eyebrow" }, "Search"),
      h("h1", { class: "page-title" }, `“${q}”`),
      h("p", { class: "page-sub" }, `${data.total} match${data.total === 1 ? "" : "es"} in this RomM library`),
    ),
    h("div", { class: "page-actions" }, layoutToggle("search")),
  );
  viewEl.replaceChildren(head, data.items?.length
    ? romCollection(data.items.map((rom) => ({ rom: withInstallJob(rom) })), { mode: layoutFor("search"), showPlay: emulationReady() })
    : emptyState({ glyph: "search", title: "Nothing matched", body: "Try a shorter title, or search for the platform name." }));
}

async function onSearch(event) {
  const value = event.target.value.trim();
  const current = parseRoute();
  if (!value) {
    if (current.name === "search") location.hash = "#/library";
    return;
  }
  if (current.name === "search" && current.args.join("/") === value) return;
  setRoute("search", value);
}

// -------------------------------------------------------------- actions ---
function openUninstall(rom) {
  const removeSaves = h("input", { type: "checkbox", checked: true });
  const confirm = h("button", { class: "btn danger" }, icon("trash"), "Uninstall");
  confirm.addEventListener("click", async () => {
    confirm.disabled = true;
    confirm.textContent = "Removing…";
    try {
      const result = await api.uninstall(rom.id, removeSaves.checked);
      closeModal();
      // The game page kept its own snapshot of the rom, installed flag and
      // all: dropping only the install list re-paints the cached page and it
      // still reads "installed" until the window is reloaded.
      forgetInstallState(rom.id);
      const saveNote = result.saves_removed
        ? ` and removed ${result.saves_removed} save${result.saves_removed === 1 ? "" : "s"}`
        : "";
      toast(`Uninstalled ${rom.name}${saveNote}`, "good");
      await route();
    } catch (error) {
      confirm.disabled = false;
      confirm.replaceChildren(icon("trash"), "Uninstall");
      toast(error.message, "bad");
    }
  });
  openModal(h("div", { class: "sheet" },
    h("h2", null, `Uninstall ${rom.name}?`),
    h("p", null, "This removes the installed game from this machine's game folder. It cannot be undone from RomMArcade."),
    h("label", { class: "switch", style: { margin: "18px 0" } },
      removeSaves,
      h("span", null, "Also remove saves and save states"),
    ),
    h("div", { class: "row end" },
      h("button", { class: "btn ghost", onClick: closeModal }, "Cancel"),
      confirm,
    ),
  ));
}

async function installRom(romId, { play = false } = {}) {
  try {
    const result = await api.install(romId);
    if (result.download?.already) {
      toast(`${result.download.name} is already installed`, "good");
      if (play) playRom(romId);
      return;
    }
    state.pendingPlay.set(Number(romId), play);
    toast(`Installing ${result.download?.name || "game"}`, "info");
    state.trayHidden = 0;
    if (result.download?.id) {
      state.downloads = [result.download, ...state.downloads.filter((job) => job.id !== result.download.id)];
      applyInstallToView(Number(romId), result.download);
    }
    await pollDownloads();
  } catch (error) {
    toast(error.message, "bad");
  }
}

// After an install that came from a save's "Use & play": restore that save
// and launch, instead of a plain play that would sync the slot's old head.
function pendingSaveFor(romId) {
  return state.pendingSave && Number(state.pendingSave.romId) === Number(romId)
    ? state.pendingSave : null;
}

function restoreAndPlay(romId, request) {
  return api.restoreSave(romId, request.saveId, true)
    .then(() => { refreshSavesViews(); })
    .catch((error) => {
      if (error.payload?.save_conflict || error.payload?.save_sync) openSyncProblem(romId, error);
      else toast(error.message, "bad");
    });
}

function setPlayBusy(romId, busy) {
  document.querySelectorAll(`[data-play-rom="${Number(romId)}"]`).forEach((el) => {
    if (busy) {
      if (!el.dataset.idleHtml) el.dataset.idleHtml = el.innerHTML;
      el.dataset.idleTitle = el.title;
      el.disabled = true;
      el.classList.add("syncing");
      el.title = "Syncing saves…";
      const spinner = h("span", { class: "spinner", "aria-hidden": "true" });
      if (el.classList.contains("card-play")) el.replaceChildren(spinner);
      else el.replaceChildren(spinner, "Syncing saves…");
    } else {
      el.disabled = false;
      el.classList.remove("syncing");
      if (el.dataset.idleHtml) {
        el.innerHTML = el.dataset.idleHtml;
        delete el.dataset.idleHtml;
      }
      if (el.dataset.idleTitle !== undefined) {
        el.title = el.dataset.idleTitle;
        delete el.dataset.idleTitle;
      }
    }
  });
}

function openSyncProblem(romId, error) {
  const summary = error.payload?.save_sync || {};
  const conflict = Boolean(error.payload?.save_conflict);
  const serverUrl = state.status?.server?.url || "";
  const close = h("button", { class: "btn primary", onClick: closeModal }, "Close");
  const actions = [close];
  if (serverUrl) {
    actions.unshift(h("a", {
      class: "btn",
      href: `${serverUrl}/saves`,
      target: "_blank",
      rel: "noreferrer",
    }, "Open RomM saves"));
  }
  openModal(h("div", { class: "sheet" },
    h("h2", null, conflict ? "Saves changed in both places" : "Saves did not sync"),
    h("p", null, error.message),
    h("p", { class: "note" },
      conflict
        ? "Nothing was overwritten and the emulator was not started. RomM keeps each version of a save, so you can pick the copy to keep there."
        : "The emulator was not started, so the game cannot open on an older save than RomM holds."),
    summary.reason ? h("p", { class: "note" }, summary.reason) : null,
    h("div", { class: "row end" }, actions),
  ));
}

// A launch failure is the one error the person has to read and act on, and a
// toast is gone in seconds. The reason stays on the game page until the game is
// played again or the window is reloaded.
function playErrorBanner(entry) {
  return h("div", { class: "bios-banner bad play-error", "data-play-error": String(entry.romId) },
    icon("alert"),
    h("div", { class: "txt" },
      h("b", null, "The game did not start"),
      h("div", null, entry.message)),
  );
}

function showPlayError() {
  const entry = state.playError;
  if (!entry) return;
  const current = parseRoute();
  if (current.name !== "game" || Number(current.args[0]) !== Number(entry.romId)) return;
  const hero = document.querySelector(".game-hero");
  if (!hero) return;
  let host = document.querySelector(".game-messages");
  if (!host) {
    host = h("div", { class: "game-messages" });
    hero.after(host);
  }
  host.querySelector(".play-error")?.remove();
  host.prepend(playErrorBanner(entry));
}

function clearPlayError() {
  state.playError = null;
  document.querySelector(".play-error")?.remove();
}

async function playRom(romId, { allowOutdated = false } = {}) {
  setPlayBusy(romId, true);
  try {
    const result = await api.play(romId, false, allowOutdated);
    const sync = result.saves || {};
    const pulled = Number(sync.downloaded) || 0;
    const pushed = Number(sync.uploaded) || 0;
    const note = pulled
      ? ` · ${pulled} save${pulled === 1 ? "" : "s"} synced`
      : pushed ? ` · ${pushed} save${pushed === 1 ? "" : "s"} uploaded` : "";
    toast(`Launching ${result.launcher || "the emulator"}${result.core ? " (" + result.core + ")" : ""}${note}`, "good");
    clearPlayError();
    rememberPlayed(romId);
    refreshSavesViews();
  } catch (error) {
    if (error.payload?.save_conflict || error.payload?.save_sync) {
      openSyncProblem(romId, error);
    } else if (error.payload?.needs_emulator_update) {
      openEmulatorUpdatePrompt(romId, error.payload.needs_emulator_update);
    } else if (error.payload?.needs_install) {
      openModal(h("div", { class: "sheet" },
        h("h2", null, "Not installed yet"),
        h("p", null, error.message),
        h("div", { class: "row end" },
          h("button", { class: "btn ghost", onClick: closeModal }, "Cancel"),
          h("button", { class: "btn primary", onClick: () => { closeModal(); installRom(romId, { play: true }); } }, icon("download"), "Install & play"),
        ),
      ));
    } else {
      state.playError = {
        romId: Number(romId),
        message: error.message || String(error),
        at: Date.now(),
      };
      toast(error.message, "bad");
      showPlayError();
    }
  } finally {
    setPlayBusy(romId, false);
  }
}

function openEmulatorUpdatePrompt(romId, pending) {
  const name = pending.name || pending.emulator || "The emulator";
  const from = pending.current_version || "its current version";
  const to = pending.latest_version || "a newer release";
  const update = h("button", { class: "btn primary" }, icon("download"), `Update to ${to} and play`);
  update.addEventListener("click", async () => {
    update.disabled = true;
    update.replaceChildren(h("span", { class: "spinner" }), h("span", null, "Updating…"));
    try {
      const result = await api.updateEmulator({ emulator: pending.emulator, app_id: pending.app_id });
      const job = await watchEmulationJob(result.job.id, () => {});
      if (job?.state === "succeeded") {
        state.emulation = null;
        state.platforms = null;
        state.status = await api.status();
        await loadEmulatorUpdates(true);
        closeModal();
        toast(`${name} updated`, "good");
        playRom(romId);
      } else {
        update.disabled = false;
        update.replaceChildren(icon("download"), `Update to ${to} and play`);
        toast(`${name} could not be updated${job?.error?.message ? `: ${job.error.message}` : "."}`, "bad", 7000);
      }
    } catch (error) {
      update.disabled = false;
      update.replaceChildren(icon("download"), `Update to ${to} and play`);
      toast(error.message, "bad");
    }
  });
  openModal(h("div", { class: "sheet" },
    h("h2", null, `${name} can be updated`),
    h("p", null, `This machine has ${name} ${from}, and ${to} is available. `
      + "Updating first means the game runs on the build you expect."),
    h("p", { class: "hint" }, pending.kind === "flatpak"
      ? "The update replaces the user Flatpak app; saves and configuration stay where they are."
      : "The update comes from the emulator's own release channel."),
    h("div", { class: "row end", style: { marginTop: "18px" } },
      h("button", { class: "btn ghost", onClick: closeModal }, "Cancel"),
      h("button", {
        class: "btn ghost",
        onClick: () => { closeModal(); playRom(romId, { allowOutdated: true }); },
      }, "Play without updating"),
      update,
    ),
  ));
}

function rememberPlayed(romId) {
  const install = (state.installs || []).find((entry) => Number(entry.rom_id) === Number(romId));
  if (!install) return;
  state.history = [
    {
      rom_id: install.rom_id,
      name: install.name,
      platform: install.platform,
      played_at: new Date().toISOString(),
    },
    ...(state.history || []).filter((entry) => Number(entry.rom_id) !== Number(romId)),
  ];
  if (parseRoute().name === "library") renderLibrary(++state.renderToken);
}

function biosManagerBody(platform) {
  const platformId = Number(platform.id);
  let local = platform.local || {};
  let statuses = local.bios_status || (local.bios_required || []).map((name) => ({
    name,
    status: (local.bios_missing || []).includes(name) ? "missing" : "present",
  }));
  let biosFolder = local.bios_folder || "";
  const statusLabel = {
    present: "Present", invalid: "Wrong size", alias: "Wrong name",
    misplaced: "Wrong folder", missing: "Missing",
  };
  const rommTitle = h("div", { class: "section-title" }, "In RomM");
  const rommList = h("div");
  const missingTitle = h("div", { class: "section-title", style: { marginTop: "18px" } },
    "Required but not in RomM");
  const missingList = h("div");
  const localTitle = h("div", { class: "section-title", style: { marginTop: "18px" } },
    "On this machine only");
  const localList = h("div");
  const LIMIT = 6;
  let rommFiles = [];
  let localFiles = [];
  let localFolder = "";
  let query = "";
  let showAllRomm = false;
  let showAllLocal = false;

  const matches = (name) => !query || String(name || "").toLowerCase().includes(query);
  const row = (name, note, actions) => h("div", {
    class: "row",
    style: { justifyContent: "space-between", alignItems: "center", gap: "12px", padding: "9px 0", borderTop: "1px solid rgba(255,255,255,.08)" },
  },
    h("div", { style: { minWidth: "0" } },
      h("div", { style: { fontWeight: "600", overflowWrap: "anywhere" } }, name),
      h("div", { class: "note" }, note),
    ),
    h("div", { class: "row", style: { flexShrink: "0" } }, actions),
  );

  const drawRomm = () => {
    const filtered = rommFiles.filter((file) => matches(file.file_name));
    rommTitle.textContent = `In RomM · ${filtered.length}${filtered.length !== rommFiles.length ? ` of ${rommFiles.length}` : ""}`;
    if (!filtered.length) {
      rommList.replaceChildren(h("p", { class: "note" },
        rommFiles.length ? "No BIOS file matches that filter." : "RomM has no BIOS files for this platform yet."));
      return;
    }
    const shown = showAllRomm ? filtered : filtered.slice(0, LIMIT);
    const children = shown.map((file) => {
        const del = h("button", { class: "btn small danger" }, icon("trash"), "Delete");
        del.addEventListener("click", async () => {
          if (!window.confirm(`Delete ${file.file_name} from RomM? This removes it from the server's BIOS folder.`)) return;
          del.disabled = true;
          try {
            await api.deleteFirmware(file.id);
            toast(`${file.file_name} deleted from RomM`, "good");
            await reload();
          } catch (error) { del.disabled = false; toast(error.message, "bad"); }
        });
        let localAction;
        if (file.installed) {
          const remove = h("button", { class: "btn small ghost" }, "Remove local");
          remove.addEventListener("click", async () => {
            if (!window.confirm(`Delete ${file.file_name} from this machine's BIOS folder? It stays in RomM.`)) return;
            remove.disabled = true;
            try {
              await api.deleteLocalBios(platformId, file.file_name);
              toast(`${file.file_name} removed from this machine`, "good");
              await reload();
            } catch (error) { remove.disabled = false; toast(error.message, "bad"); }
          });
          localAction = h("span", { class: "row", style: { gap: "6px" } },
            h("span", { class: "chip ok" }, icon("check"), "On this machine"),
            remove,
          );
        } else {
          localAction = h("button", { class: "btn small" }, icon("download"), "Download");
          localAction.addEventListener("click", () => {
            localAction.disabled = true;
            localAction.replaceChildren("Downloading…");
            downloadBios(platformId, null, file.id);
          });
        }
        return row(file.file_name, `${fmtBytes(Number(file.file_size_bytes) || 0)} · RomM`, [localAction, del]);
    });
    if (filtered.length > LIMIT) {
      children.push(h("button", {
        class: "btn small ghost",
        style: { marginTop: "8px" },
        onClick: () => { showAllRomm = !showAllRomm; drawRomm(); },
      }, showAllRomm ? "Show fewer" : `Show all ${filtered.length}`));
    }
    rommList.replaceChildren(...children);
  };

  const drawMissing = () => {
    if (!statuses.length) return;
    const rommNames = new Set(rommFiles.map((file) => String(file.file_name || "").toLowerCase()));
    const inRomm = (entry) => [entry.name, ...(entry.aliases || [])]
      .some((name) => rommNames.has(String(name || "").toLowerCase()));
    const absent = statuses.filter((entry) => !inRomm(entry));
    missingTitle.textContent = `Required but not in RomM · ${absent.length}`;
    if (!absent.length) {
      missingList.replaceChildren(h("p", { class: "note" }, "Every required BIOS file is in RomM."));
      return;
    }
    missingList.replaceChildren(...absent.map((entry) => {
      const here = ["present", "alias", "misplaced"].includes(entry.status);
      return row(entry.name, here
        ? "On this machine — upload it so RomM has a copy."
        : `Missing here too — expected at ${entry.path || "the emulator's BIOS folder"}.`, []);
    }));
  };

  const drawLocal = () => {
    const rommNames = new Set(rommFiles.map((file) => String(file.file_name || "").toLowerCase()));
    const extras = localFiles.filter((file) => !rommNames.has(String(file.name || "").toLowerCase()));
    const filtered = extras.filter((file) => matches(file.name));
    localTitle.textContent = `On this machine only · ${filtered.length}${filtered.length !== extras.length ? ` of ${extras.length}` : ""}`;
    if (!filtered.length) {
      localList.replaceChildren(h("p", { class: "note" },
        extras.length ? "No BIOS file matches that filter."
          : `Every BIOS file here is also in RomM${localFolder ? ` in ${localFolder}` : ""}.`));
      return;
    }
    const shown = showAllLocal ? filtered : filtered.slice(0, LIMIT);
    const children = shown.map((file) => {
        const del = h("button", { class: "btn small danger" }, icon("trash"), "Delete");
        del.addEventListener("click", async () => {
          if (!window.confirm(`Delete ${file.name} from this machine's BIOS folder?`)) return;
          del.disabled = true;
          try {
            await api.deleteLocalBios(platformId, file.name);
            toast(`${file.name} deleted from this machine`, "good");
            await reload();
          } catch (error) { del.disabled = false; toast(error.message, "bad"); }
        });
        return row(file.name, `${fmtBytes(Number(file.size) || 0)} · this machine`, [del]);
    });
    if (filtered.length > LIMIT) {
      children.push(h("button", {
        class: "btn small ghost",
        style: { marginTop: "8px" },
        onClick: () => { showAllLocal = !showAllLocal; drawLocal(); },
      }, showAllLocal ? "Show fewer" : `Show all ${filtered.length}`));
    }
    localList.replaceChildren(...children);
  };

  const reload = async () => {
    rommList.replaceChildren(h("p", { class: "note" }, "Reading RomM…"));
    localList.replaceChildren(h("p", { class: "note" }, "Reading the BIOS folder…"));
    const [romm, localData, platforms] = await Promise.all([
      api.firmware(platformId).then((data) => data.firmware || []).catch((error) => error),
      api.localBios(platformId).catch((error) => error),
      getPlatforms(true).catch(() => null),
    ]);
    if (platforms) {
      const fresh = platforms.find((item) => item.id === platformId);
      if (fresh) {
        local = fresh.local || {};
        statuses = local.bios_status || (local.bios_required || []).map((name) => ({
          name, status: (local.bios_missing || []).includes(name) ? "missing" : "present",
        }));
        biosFolder = local.bios_folder || "";
        drawRequired();
      }
    }
    if (!Array.isArray(romm)) {
      rommFiles = [];
      rommTitle.textContent = "In RomM";
      rommList.replaceChildren(h("p", { class: "note" }, romm.message));
      if (statuses.length) {
        missingTitle.textContent = "Required but not in RomM";
        missingList.replaceChildren(h("p", { class: "note" }, "Could not read the RomM firmware list."));
      }
    } else {
      rommFiles = romm;
      drawRomm();
      drawMissing();
    }
    if (!localData || !Array.isArray(localData.files)) {
      localFiles = [];
      localFolder = "";
      localTitle.textContent = "On this machine only";
      localList.replaceChildren(h("p", { class: "note" }, localData?.message || "Could not read the BIOS folder."));
    } else {
      localFiles = localData.files;
      localFolder = localData.folder || "";
      if (Array.isArray(localData.bios_status)) statuses = localData.bios_status;
      biosFolder = localData.bios_folder || biosFolder;
      drawRequired();
      drawMissing();
      drawLocal();
    }
  };

  const search = h("input", {
    class: "input",
    type: "search",
    placeholder: "Filter BIOS files…",
    style: { marginBottom: "12px" },
    onInput: (event) => {
      query = event.target.value.trim().toLowerCase();
      showAllRomm = false;
      showAllLocal = false;
      drawRomm();
      drawLocal();
    },
  });

  const upload = h("button", { class: "btn primary", disabled: true }, icon("upload"), "Upload to RomM");
  const choose = h("button", { class: "btn" }, icon("folder"), "Choose files");
  const input = h("input", {
    type: "file",
    multiple: true,
    style: { display: "none" },
    onChange: (event) => {
      const count = event.target.files?.length || 0;
      choose.replaceChildren(icon("folder"), count ? `${count} file${count === 1 ? "" : "s"} chosen` : "Choose files");
      upload.disabled = count === 0;
    },
  });
  choose.addEventListener("click", () => input.click());
  upload.addEventListener("click", async () => {
    const files = Array.from(input.files || []);
    if (!files.length) { toast("Choose a BIOS file first", "info"); return; }
    upload.disabled = true;
    try {
      for (const file of files) {
        const bytes = new Uint8Array(await file.arrayBuffer());
        let binary = "";
        for (let offset = 0; offset < bytes.length; offset += 0x8000) {
          binary += String.fromCharCode(...bytes.subarray(offset, offset + 0x8000));
        }
        await api.uploadFirmware(platformId, file.name, btoa(binary));
      }
      toast(`Uploaded ${files.length} BIOS file${files.length === 1 ? "" : "s"} to RomM`, "good");
      input.value = "";
      choose.replaceChildren(icon("folder"), "Choose files");
      await reload();
    } catch (error) { toast(error.message, "bad"); }
    finally { upload.disabled = !(input.files?.length); }
  });

  const requiredHost = h("div");
  const drawRequired = () => {
    if (!statuses.length) {
      requiredHost.replaceChildren();
      return;
    }
    const repair = async (button) => {
      button.disabled = true;
      try {
        const result = await api.repairBios(platformId);
        const copied = result.copied?.length || 0;
        const failed = result.failed || [];
        if (copied) toast(`${copied} BIOS file${copied === 1 ? "" : "s"} put in place`, "good");
        for (const item of failed) toast(`${item.name}: ${item.reason}`, "bad");
        if (!copied && !failed.length) toast("Nothing to fix", "info");
        await reload();
      } catch (error) { toast(error.message, "bad"); button.disabled = false; }
    };
    const canRepair = statuses.some((entry) => entry.can_repair);
    requiredHost.replaceChildren(
      h("div", { style: { marginBottom: "16px" } },
        h("div", { class: "section-title" }, "Required BIOS"),
        ...statuses.map((entry) => {
          const note = entry.status === "invalid"
            ? `${entry.actual_size || 0} bytes — expected ${entry.size || 0}`
            : (entry.status === "alias" || entry.status === "misplaced") && entry.found
              ? `Found ${entry.found}`
              : "";
          return h("div", {
            class: "row",
            style: { justifyContent: "space-between", alignItems: "center", padding: "6px 0" },
          },
            h("div", { style: { minWidth: "0" } },
              h("div", { style: { fontWeight: "600", overflowWrap: "anywhere" } }, entry.name),
              note ? h("div", { class: "note" }, note) : null,
            ),
            h("span", { class: `chip ${entry.status === "present" ? "ok" : ""}` },
              statusLabel[entry.status] || entry.status),
          );
        }),
        canRepair
          ? h("button", {
              class: "btn small",
              style: { marginTop: "8px" },
              onClick: (event) => repair(event.currentTarget),
            }, icon("refresh"), "Fix placement")
          : null,
        biosFolder ? h("p", { class: "note" }, `Folder: ${biosFolder}`) : null,
      ),
    );
  };

  const node = h("div", null,
    requiredHost,
    search,
    statuses.length ? missingTitle : null,
    statuses.length ? missingList : null,
    rommTitle,
    rommList,
    localTitle,
    localList,
    h("div", { class: "row", style: { marginTop: "12px", gap: "10px" } }, choose, upload, input),
    h("p", { class: "note" },
      "Download copies a RomM file here; delete removes it from the machine or from RomM. Upload and delete need the firmware.write scope on your RomM client token."),
  );
  drawRequired();
  return { node, reload };
}

function openBiosManager(platform) {
  const title = platform.display_name || platform.name || platform.fs_slug || "this platform";
  const manager = biosManagerBody(platform);
  openModal(h("div", { class: "sheet" },
    h("h2", null, `BIOS files · ${title}`),
    manager.node,
    h("div", { class: "row end", style: { marginTop: "16px" } },
      h("button", { class: "btn ghost", onClick: closeModal }, "Close"),
    ),
  ));
  manager.reload();
}

async function downloadBios(platformId, button, firmwareId = null) {
  if (button) button.disabled = true;
  try {
    const result = await api.bios(platformId, firmwareId);
    const jobs = result.downloads || [];
    if (!jobs.length) toast(`BIOS already present (${result.skipped} file${result.skipped === 1 ? "" : "s"})`, "good");
    else {
      const batch = state.biosBatch || { ids: new Set(), done: 0, failed: 0, total: 0 };
      for (const job of jobs) {
        batch.ids.add(job.id);
        batch.total += 1;
      }
      state.biosBatch = batch;
      state.trayHidden = 0;
      await pollDownloads();
    }
  } catch (error) { toast(error.message, "bad"); }
  finally { if (button) button.disabled = false; }
}

function onDocumentClick(event) {
  const stop = event.target.closest("[data-stop]");
  if (stop) event.stopPropagation();
  const serverPill = event.target.closest('[data-action="server-status"]');
  if (serverPill) showServerStatus();
  const action = event.target.closest("[data-action]");
  if (action) {
    const name = action.dataset.action;
    if (name === "install" && action.dataset.rom) installRom(Number(action.dataset.rom), { play: action.dataset.play === "1" });
    if (name === "play" && action.dataset.rom) playRom(Number(action.dataset.rom));
    if (name === "update") openUpdatesModal({ force: true });
    if (name === "refresh") { action.classList.add("spin"); reloadLibrary().finally(() => action.classList.remove("spin")); }
  }
}

async function showServerStatus() {
  let status = state.status?.server || {};
  try { status = (await api.config()).status || status; } catch { /* keep cached */ }
  const rows = [
    ["Server", status.url || "Not configured"],
    ["State", status.reachable ? "Reachable" : (status.error || "Unreachable")],
    ["Version", status.version || "—"],
    ["User", status.user ? `${status.user.username} (${status.user.role})` : "—"],
    ["Library", status.platforms != null ? `${status.platforms} platforms` : "—"],
  ];
  openModal(h("div", { class: "sheet" },
    h("h2", null, "Server status"),
    h("div", { class: "file-list", style: { margin: "16px 0 20px" } }, rows.map(([k, v]) => h("div", { class: "file-row" },
      h("span", { style: { width: "88px", color: "var(--muted-2)" } }, k),
      h("span", { class: "n" }, String(v)),
    ))),
    h("div", { class: "row end" },
      h("a", { class: "btn ghost", href: "#/settings/server", onClick: closeModal }, icon("settings"), "Server settings"),
      h("button", { class: "btn primary", onClick: closeModal }, "Done"),
    ),
  ));
}

function onKey(event) {
  if (event.key === "F11") {
    event.preventDefault();
    void toggleFullscreen();
    return;
  }
  if (kioskOn()) return;
  const tag = (event.target?.tagName || "").toLowerCase();
  const typing = tag === "input" || tag === "textarea" || tag === "select" || event.target?.isContentEditable;
  if (event.key === "/" && !typing) {
    event.preventDefault();
    searchEl.focus();
    searchEl.select();
  }
  if (event.key === "Escape" && document.activeElement === searchEl) {
    searchEl.value = "";
    searchEl.blur();
    if (parseRoute().name === "search") location.hash = "#/library";
  }
}

// ------------------------------------------------------------ downloads ---
function activeInstallJob(romId) {
  return state.downloads.find((job) => Number(job.rom_id) === Number(romId)
    && ["queued", "downloading", "extracting"].includes(job.status));
}

function withInstallJob(rom) {
  const job = activeInstallJob(rom.id);
  return job ? { ...rom, installing: true, install_job: job } : rom;
}

function installProgressButton(job) {
  const label = installLabel(job);
  return h("button", {
    class: "btn primary installing",
    disabled: true,
    "data-install-progress": job.rom_id,
    title: label,
  },
    h("span", { class: "spinner", "aria-hidden": "true" }),
    h("span", { "data-install-label": "", role: "status", "aria-live": "polite" }, label),
  );
}

function playButtonFor(romId, label = "Play", { enabled = true, title = "" } = {}) {
  return h("button", {
    class: "btn primary",
    disabled: !enabled,
    title: title || (enabled ? "" : "No emulator is mapped for this platform"),
    dataset: { playRom: String(romId) },
    onClick: () => playRom(romId),
  }, icon("play"), label);
}

function platformCanPlay(slug) {
  const platform = platformFor(slug);
  // The platform list is dropped the moment an install finishes; an empty
  // cache is not evidence that no launcher exists.  Let the button stay
  // usable and let /api/play answer with the real mapping.
  if (!platform) return true;
  const mapping = platform.local || {};
  return Boolean(mapping.launcher && mapping.launcher_ready !== false);
}

function cardPlayButtonFor(romId, name = "") {
  return h("button", {
    class: "card-play",
    "data-stop": "",
    dataset: { playRom: String(romId) },
    title: "Play",
    "aria-label": `Play ${name}`,
    onClick: (event) => {
      event.stopPropagation();
      playRom(romId);
    },
  }, icon("play"));
}

function markInstalledInView(romId, name = "", platform = "") {
  const canPlay = platform ? platformCanPlay(platform) : true;
  const current = parseRoute();
  if (current.name === "game" && Number(current.args[0]) === Number(romId)) {
    const actions = document.querySelector(".game-actions");
    if (actions) {
      const back = [...actions.querySelectorAll("a")].find((link) => (link.getAttribute("href") || "").startsWith("#/platform/"));
      actions.replaceChildren(
        playButtonFor(romId, "Play", { enabled: canPlay }),
        h("span", { class: "chip ok" }, icon("check"), "Installed"),
        h("button", { class: "btn danger", onClick: () => openUninstall({ id: romId, name }) }, icon("trash"), "Uninstall"),
      );
      if (back) actions.append(back);
    }
  }
  const heroActions = document.querySelector(`.hero[data-rom="${romId}"] .hero-actions`);
  const heroPrimary = heroActions?.querySelector(".btn.primary");
  if (heroPrimary) heroPrimary.replaceWith(playButtonFor(romId, "Play now", { enabled: canPlay }));
  const folderFact = [...document.querySelectorAll(".facts .fact")]
    .find((row) => row.querySelector(".k")?.textContent.trim() === "Game folder");
  const folderValue = folderFact?.querySelector(".v");
  if (folderValue && folderValue.textContent.includes(" · created on install")) {
    folderValue.textContent = folderValue.textContent.replace(" · created on install", "");
  }
  document.querySelectorAll(`.game-card[data-rom="${romId}"]`).forEach((card) => {
    card.classList.remove("installing");
    const button = card.querySelector(".card-play.installing");
    if (button) {
      if (canPlay) button.replaceWith(cardPlayButtonFor(romId, card.getAttribute("aria-label") || ""));
      else button.remove();
    }
    card.querySelector("[data-install-badge]")?.remove();
    if (!card.querySelector(".badge.local")) {
      card.querySelector(".badges")?.prepend(h("span", { class: "badge local" }, "Local"));
    }
  });
}

function applyInstallToView(romId, job) {
  if (!job) return;
  const card = document.querySelector(`.game-card[data-rom="${romId}"]`);
  if (card) {
    card.classList.add("installing");
    const play = card.querySelector(".card-play");
    if (play && !play.classList.contains("installing")) {
      play.replaceWith(h("button", {
        class: "card-play installing",
        disabled: true,
        "data-install-rom": romId,
        title: installLabel(job),
        "aria-label": `${installLabel(job)}: ${card.getAttribute("aria-label") || ""}`,
      }, h("span", { class: "spinner", "aria-hidden": "true" })));
    }
    const badges = card.querySelector(".badges");
    if (badges && !badges.querySelector(".badge.cloud")) {
      badges.append(h("span", { class: "badge cloud", "data-install-badge": romId }, installLabel(job)));
    }
  }
  const current = parseRoute();
  if (current.name === "game" && Number(current.args[0]) === Number(romId)) {
    const actions = document.querySelector(".game-actions");
    if (actions) {
      const back = [...actions.querySelectorAll("a")].find((link) => (link.getAttribute("href") || "").startsWith("#/platform/"));
      actions.replaceChildren(installProgressButton(job));
      if (back) actions.append(back);
    }
  }
  const heroActions = document.querySelector(`.hero[data-rom="${romId}"] .hero-actions`);
  const primary = heroActions?.querySelector(".btn.primary");
  if (primary) primary.replaceWith(installProgressButton(job));
}

function syncInstallState() {
  document.querySelectorAll("[data-install-progress]").forEach((el) => {
    const job = activeInstallJob(el.dataset.installProgress);
    if (!job) return;
    const label = installLabel(job);
    el.title = label;
    const text = el.querySelector("[data-install-label]");
    if (text) text.textContent = label;
  });
  document.querySelectorAll("[data-install-rom]").forEach((el) => {
    const job = activeInstallJob(el.dataset.installRom);
    if (job) el.title = installLabel(job);
  });
  document.querySelectorAll("[data-install-badge]").forEach((el) => {
    const job = activeInstallJob(el.dataset.installBadge);
    if (job) el.textContent = installLabel(job);
  });
  const current = parseRoute();
  if (current.name !== "game") return;
  const job = activeInstallJob(current.args[0]);
  const hasProgress = document.querySelector("[data-install-progress]");
  if (!job && hasProgress) {
    const doneJob = state.downloads.find((entry) => Number(entry.rom_id) === Number(current.args[0])
      && entry.status === "done");
    if (doneJob) markInstalledInView(current.args[0], doneJob.name, doneJob.platform);
    else route();
    return;
  }
  if (job && !hasProgress && !state.installRenderJobs.has(job.id)) {
    state.installRenderJobs.add(job.id);
    route();
  }
}

async function pollDownloads() {
  try {
    const data = await api.downloads();
    applyDownloads(data.downloads || []);
  } catch { /* service busy */ }
}

function applyDownloads(jobs) {
  state.downloads = jobs || [];
  if (!state.downloadsPrimed) {
    // The server keeps completed jobs around for the tray.  On the first poll
    // mark old terminal jobs as already seen so they do not replay toasts or
    // force a route while a fresh install is on screen.
    state.downloadsPrimed = true;
    for (const job of state.downloads) {
      if (["done", "error", "canceled"].includes(job.status)
        && Number(job.started_at || 0) < state.sessionStart) {
        state.seenDone.add(job.id);
        state.seenErrors.add(job.id);
      }
    }
  }
  for (const job of state.downloads) {
    if (job.kind === "bios" && job.status === "done") noteBiosFinished(job);
    if (job.status === "done" && !state.seenDone.has(job.id)) {
      state.seenDone.add(job.id);
      if (job.kind === "rom") {
        toast(`${job.name} installed`, "good");
        forgetInstallState(job.rom_id);
        const current = parseRoute();
        const wantsPlay = state.pendingPlay.get(Number(job.rom_id));
        state.pendingPlay.delete(Number(job.rom_id));
        const pendingSave = pendingSaveFor(job.rom_id);
        if (pendingSave) state.pendingSave = null;
        markInstalledInView(job.rom_id, job.name, job.platform);
        if (pendingSave) {
          restoreAndPlay(job.rom_id, pendingSave);
        } else if (wantsPlay) {
          playRom(job.rom_id);
        }
        // The platform list was dropped above, so the in-place swap cannot
        // know whether the launcher is mapped; redraw the page from the
        // server.  Without this a game page keeps Play disabled until the app
        // is restarted.
        if (current.name !== "settings") route();
      }
    }
    if (job.status === "error" && !state.seenErrors.has(job.id)) {
      state.seenErrors.add(job.id);
      toast(`${job.name}: ${job.error || "download failed"}`, "bad");
      state.pendingPlay.delete(Number(job.rom_id));
      if (pendingSaveFor(job.rom_id)) state.pendingSave = null;
      if (job.kind === "bios" && state.biosBatch?.ids.has(job.id)) {
        state.biosBatch.ids.delete(job.id);
        state.biosBatch.failed += 1;
        if (!state.biosBatch.ids.size) finishBiosBatch();
      }
      if (parseRoute().name === "game" && Number(parseRoute().args[0]) === Number(job.rom_id)) route();
    }
    if (job.status === "canceled" && !state.seenErrors.has(job.id)) {
      state.seenErrors.add(job.id);
      toast(`${job.name}: install canceled`, "info");
      state.pendingPlay.delete(Number(job.rom_id));
      if (pendingSaveFor(job.rom_id)) state.pendingSave = null;
      if (job.kind === "bios" && state.biosBatch?.ids.has(job.id)) {
        state.biosBatch.ids.delete(job.id);
        state.biosBatch.failed += 1;
        if (!state.biosBatch.ids.size) finishBiosBatch();
      }
      if (parseRoute().name === "game" && Number(parseRoute().args[0]) === Number(job.rom_id)) route();
    }
  }
  syncInstallState();
  renderTray();
}

function scheduleBiosRefresh() {
  clearTimeout(state.biosTimer);
  state.biosTimer = setTimeout(() => {
    const current = parseRoute();
    if (current.name === "game" || current.name === "platform") route();
  }, 600);
}

function noteBiosFinished(job) {
  const batch = state.biosBatch;
  if (!batch || !batch.ids.has(job.id)) return;
  batch.ids.delete(job.id);
  batch.done += 1;
  if (!batch.ids.size) finishBiosBatch();
}

function finishBiosBatch() {
  const batch = state.biosBatch;
  if (!batch) return;
  state.biosBatch = null;
  const saved = batch.done;
  const failed = batch.failed;
  if (saved && !failed) {
    toast(`${saved} BIOS file${saved === 1 ? "" : "s"} saved`, "good");
  } else if (saved) {
    toast(`${saved} BIOS file${saved === 1 ? "" : "s"} saved, ${failed} failed`, "info");
  } else if (failed) {
    toast(`${failed} BIOS file${failed === 1 ? "" : "s"} failed`, "bad");
  }
  scheduleBiosRefresh();
}

function uploadNote(job) {
  const where = job.platformLabel || "RomM";
  if (job.state === "error") return job.message || "Upload failed";
  if (job.state === "canceled") return "Canceled";
  if (job.state === "done") return `Uploaded to ${where}`;
  if (job.state === "scanning") return `Scanning ${where} in RomM`;
  if (job.state === "queued") return `Queued for ${where}`;
  const speed = job.speed ? ` · ${fmtSpeed(job.speed)}` : "";
  return `${fmtBytes(job.sent || 0)} of ${fmtBytes(job.size)}${speed} · ${where}`;
}

function cancelUpload(job) {
  if (job.state === "queued") {
    job.state = "canceled";
    job.finishedAt = Date.now();
    renderTray();
    return;
  }
  job.cancel?.();
}

function dismissUpload(job) {
  state.uploads = state.uploads.filter((entry) => entry !== job);
  renderTray();
}

function uploadJobRow(job) {
  const pct = job.state === "queued" ? 0 : Math.round(job.percent || 0);
  const canCancel = ["queued", "uploading"].includes(job.state);
  const canDismiss = ["done", "error", "canceled"].includes(job.state);
  return h("div", { class: `job ${job.state}` },
    h("div", { class: "job-top" },
      h("span", { class: "job-name", title: job.name }, job.name),
      h("span", { class: "job-pct" },
        job.state === "scanning" ? "SCAN" : `${pct}%`),
      canCancel
        ? h("button", {
            class: "x", title: "Cancel upload", "aria-label": `Cancel ${job.name}`,
            onClick: () => cancelUpload(job),
          }, icon("close", "icon"))
        : canDismiss
          ? h("button", {
              class: "x", title: "Dismiss", "aria-label": `Dismiss ${job.name}`,
              onClick: () => dismissUpload(job),
            }, icon("close", "icon"))
          : null,
    ),
    h("div", { class: "bar" }, h("i", { style: { width: `${pct}%` } })),
    h("div", { class: "note" }, uploadNote(job)),
  );
}

function renderTray() {
  const now = Date.now();
  // Finished and canceled uploads linger like a finished download, then leave
  // the tray. Errors stay until the person dismisses them.
  state.uploads = state.uploads.filter((job) =>
    ["queued", "uploading", "scanning", "error"].includes(job.state)
    || (["done", "canceled"].includes(job.state) && now - (job.finishedAt || 0) < 20000));
  const uploads = state.uploads;
  const jobs = state.downloads.filter((job) => ["queued", "downloading", "extracting", "error"].includes(job.status)
    || (job.status === "done" && now - (job.finished_at || 0) * 1000 < 20000));
  if ((!uploads.length && !jobs.length) || now < state.trayHidden) {
    trayEl.hidden = true;
    return;
  }
  trayEl.hidden = false;
  const activeUploads = uploads.filter((job) => ["queued", "uploading", "scanning"].includes(job.state)).length;
  const activeDownloads = jobs.filter((job) => ["queued", "downloading", "extracting"].includes(job.status)).length;
  const title = activeUploads && activeDownloads ? "Transferring"
    : activeUploads ? "Uploading"
    : activeDownloads ? "Downloading"
    : uploads.length && jobs.length ? "Transfers"
    : uploads.length ? "Uploads" : "Downloads";
  trayEl.replaceChildren(
    h("div", { class: "tray-head" },
      icon(activeUploads && !activeDownloads ? "upload" : "download"),
      h("span", null, title),
      h("span", { class: "count" }, String(uploads.length + jobs.length)),
      h("button", {
        class: "icon-btn small",
        title: "Hide until the next transfer",
        "aria-label": "Hide transfers",
        onClick: () => { state.trayHidden = Date.now() + 60000; renderTray(); },
      }, icon("close")),
    ),
    h("div", { class: "jobs" },
      ...uploads.map(uploadJobRow),
      ...jobs.map((job) => {
        const pct = job.status === "done" ? 100 : Math.round((job.progress || 0) * 100);
        const note = job.status === "error" ? job.error
          : job.status === "extracting" ? "Extracting archive"
          : job.status === "queued" ? "Queued"
          : job.status === "done" ? "Installed"
          : `${fmtBytes(job.received)} of ${job.total ? fmtBytes(job.total) : "?"}${job.speed ? " · " + fmtSpeed(job.speed) : ""}`;
        return h("div", { class: `job ${job.status}` },
          h("div", { class: "job-top" },
            h("span", { class: "job-name" }, job.name),
            h("span", { class: "job-pct" }, job.status === "extracting" ? "ZIP" : `${pct}%`),
            ["queued", "downloading", "extracting"].includes(job.status)
              ? h("button", { class: "x", title: "Cancel", "aria-label": "Cancel download", onClick: () => cancelJob(job.id) }, icon("close", "icon"))
              : null,
          ),
          h("div", { class: "bar" }, h("i", { style: { width: `${pct}%` } })),
          h("div", { class: "note" }, note),
        );
      }),
    ),
  );
}

async function cancelJob(id) {
  try {
    await api.cancelDownload(id);
    await pollDownloads();
  } catch (error) { toast(error.message, "bad"); }
}

function handleDeepLink(target) {
  // On a cabinet the link is the whole point: RomM's own Play button on a phone
  // should start the game, and neither the game page nor a platform page exists
  // there to land on.
  if (kioskOn()) {
    const suffix = target.rom
      ? `#rom=${Number(target.rom)}`
      : target.platform ? `#platform=${encodeURIComponent(target.platform)}` : "";
    toCabinet(suffix);
    return;
  }
  // A link names a game or a platform: the platform one lands on its page so a
  // game can be picked there.
  if (!target.rom && target.platform) {
    toast(`RomMArcade opening ${target.name || target.platform}`, "info", 2600);
    if (target.server) clearClientCaches();
    setRoute("platform", String(target.platform));
    return;
  }
  const label = target.name ? `“${target.name}”` : `ROM ${target.rom}`;
  toast(`RomMArcade opening ${label}`, "info", 2600);
  if (target.server) clearClientCaches();
  state.autoPlay = { romId: target.rom, play: Boolean(target.play) };
  setRoute("game", String(target.rom));
}

// --------------------------------------------------------------- setup ----
function activeServer() {
  const cfg = state.config || {};
  return (cfg.servers || []).find((server) => server.id === cfg.active_server) || {};
}

function setupState() {
  if (!state.setup) {
    const active = activeServer();
    const auth = active.auth || {};
    state.setup = {
      step: 1,
      url: active.url || "",
      authMode: auth.mode === "token" ? "token" : auth.mode === "password" ? "password" : "pair",
      storedMode: auth.mode || "none",
      storedAuth: Boolean(auth.has_secret),
      keepStored: false,
      token: "",
      username: auth.mode === "password" ? auth.username || "" : "",
      password: "",
      probe: null,
      pair: null,
      pairing: false,
      error: "",
      busy: false,
    };
  }
  return state.setup;
}

function setupCredential(setup) {
  if (setup.authMode === "token" && setup.token.trim()) return { mode: "token", token: setup.token.trim() };
  if (setup.authMode === "password" && setup.username.trim() && setup.password) {
    return { mode: "password", username: setup.username.trim(), password: setup.password };
  }
  return null;
}

// Only the sign-in method that already has a stored secret can be kept blank.
function keepsStored(setup) {
  return Boolean(setup.keepStored && setup.authMode === setup.storedMode);
}

function startSetup() {
  state.setup = null;
  state.setupReturn = String(location.hash || "").startsWith("#/settings") ? location.hash : "#/settings/server";
  setRoute("setup");
}

function cancelSetup() {
  const back = state.setupReturn || "#/library";
  state.setup = null;
  state.setupReturn = null;
  location.hash = back;
}

async function renderSetup() {
  const setup = setupState();
  const steps = h("div", { class: "steps" },
    [1, 2, 3].map((n) => h("span", { class: `step-dot ${setup.step > n ? "done" : setup.step === n ? "now" : ""}` })),
  );
  const card = h("div", { class: "setup-card" });
  if (setup.step === 1) setupServerStep(card, setup);
  else if (setup.step === 2) await setupAuthStep(card, setup);
  else await setupLibraryStep(card, setup);
  viewEl.replaceChildren(
    h("div", { class: "setup" },
      state.setupReturn
        ? h("div", { class: "setup-cancel" },
            h("button", { class: "btn ghost small", onClick: cancelSetup }, icon("close"), "Cancel setup"))
        : null,
      h("div", { class: "setup-brand" },
        h("div", { class: "mark" }, h("span", null, "RomM"), h("span", null, "Arcade")),
        h("p", null, "Point it at a RomM server, pair this machine, and let EmuLibrary do the playing."),
      ),
      steps,
      card,
    ),
  );
}

function setupServerStep(card, setup) {
  const input = h("input", {
    class: "input",
    type: "url",
    placeholder: "http://romm.local:7676",
    value: setup.url,
    autocomplete: "url",
    spellcheck: "false",
    onInput: (event) => { setup.url = event.target.value; },
    onKeydown: (event) => { if (event.key === "Enter") testSetupServer(setup, card); },
  });
  setTimeout(() => input.focus(), 30);
  mount(card, 
    h("h2", null, "Where is your RomM server?"),
    h("p", { class: "lead" }, "RomMArcade talks to RomM (or its ROMulus fork) over its HTTP API. Use the address you open in a browser, including the port, and any sub-path."),
    h("div", { class: "field" }, h("label", { for: "setupUrl" }, "Server URL"), input),
    setup.error ? h("p", { class: "hint bad", style: { marginTop: "10px" } }, setup.error) : null,
    setup.probe ? h("p", { class: "hint good", style: { marginTop: "10px" } },
      `RomM ${setup.probe.version || ""} answered${setup.probe.user ? " as " + setup.probe.user.username : ""}.`) : null,
    h("div", { class: "setup-actions" },
      h("button", { class: "btn primary", disabled: setup.busy, onClick: () => testSetupServer(setup, card) },
        setup.busy ? h("span", { class: "spinner" }) : icon("arrow"), "Continue"),
    ),
  );
  input.id = "setupUrl";
}

async function testSetupServer(setup, card) {
  setup.error = "";
  setup.probe = null;
  setup.busy = true;
  setupServerStep(card, setup);
  try {
    // With no typed secret the service reuses the stored credentials when the
    // URL matches the active server, so re-running setup can keep them.
    const auth = setupCredential(setup);
    const result = await api.testServer(auth ? { url: setup.url, auth } : { url: setup.url });
    setup.probe = result.server;
    setup.url = result.server.url;
    const activeUrl = state.status?.server?.url || "";
    setup.keepStored = Boolean(setup.storedAuth && activeUrl && result.server.url === activeUrl);
    setup.step = 2;
  } catch (error) {
    setup.error = error.message;
  } finally {
    setup.busy = false;
    renderSetup();
  }
}

async function setupAuthStep(card, setup) {
  const choice = (mode, title, subtitle) => h("div", {
    class: `auth-option ${setup.authMode === mode ? "active" : ""}`,
    onClick: () => { setup.authMode = mode; setup.pair = null; setup.pairing = false; renderSetup(); },
  }, h("span", { class: "radio" }), h("div", null, h("div", { class: "t" }, title), h("div", { class: "s" }, subtitle)));

  const widgets = [];
  const keeps = keepsStored(setup);
  if (setup.authMode === "pair") {
    if (setup.pair) {
      widgets.push(h("div", { class: "pair-box" },
        h("div", { class: "hint", style: { textAlign: "center" } }, "Enter this code in RomM to approve RomMArcade"),
        h("div", { class: "pair-code" }, setup.pair.user_code),
        h("a", { class: "pair-url", href: setup.pair.verification_url, target: "_blank", rel: "noreferrer" }, setup.pair.verification_url),
        h("div", { class: "pair-wait" }, setup.pairing ? h("span", { class: "spinner" }) : null,
          setup.pairing ? "Waiting for approval…" : (setup.error || "Approval needed")),
      ));
    } else {
      widgets.push(h("p", { class: "hint", style: { marginBottom: "12px" } },
        "RomM shows a short code; approve it there and this machine receives its own token. No password is stored."));
    }
  } else if (setup.authMode === "token") {
    widgets.push(h("div", { class: "field" },
      h("label", { for: "setupToken" }, "Client token"),
      h("input", {
        class: "input", id: "setupToken", type: "password",
        placeholder: keeps ? "•••••••• stored — leave blank to keep" : "rmm_…",
        autocomplete: "off",
        onInput: (event) => { setup.token = event.target.value; },
      }),
      h("div", { class: "hint" }, keeps
        ? "A token is stored for this server. Leave this blank to keep it, or paste a new one."
        : "Create one in RomM under Settings, Client tokens. RomMArcade asks for roms, platforms, assets, firmware and devices — write access where it needs it, including platforms.write to add a platform."),
    ));
  } else if (setup.authMode === "password") {
    widgets.push(h("div", { class: "form-grid" },
      h("div", { class: "field" }, h("label", { for: "setupUser" }, "Username"),
        h("input", { class: "input", id: "setupUser", autocomplete: "username", value: setup.username, onInput: (event) => { setup.username = event.target.value; } })),
      h("div", { class: "field" }, h("label", { for: "setupPass" }, "Password"),
        h("input", {
          class: "input", id: "setupPass", type: "password", autocomplete: "current-password",
          placeholder: keeps ? "•••••••• stored — leave blank to keep" : "",
          onInput: (event) => { setup.password = event.target.value; },
        })),
    ));
    widgets.push(h("p", { class: "hint", style: { marginTop: "10px" } }, keeps
      ? "A password is stored for this server. Leave it blank to keep it."
      : "Stored in RomMArcade's config file (mode 600) and sent as HTTP Basic to RomM."));
  }

  mount(card, 
    h("h2", null, "How should this machine sign in?"),
    h("p", { class: "lead" }, "Pairing is the cleanest: RomM issues a token for RomMArcade alone and you can revoke it later."),
    h("div", { class: "auth-choice" },
      choice("pair", "Pair this device", "Approve a short code in RomM's browser UI"),
      choice("token", "Paste a client token", "Already have an rmm_ token?"),
      choice("password", "Use username and password", "HTTP Basic, stored locally"),
    ),
    ...widgets,
    setup.error ? h("p", { class: "hint bad" }, setup.error) : null,
    h("div", { class: "row", style: { marginTop: "6px" } },
      h("button", { class: "btn ghost small", onClick: () => { setup.step = 1; setup.error = ""; renderSetup(); } }, "Back"),
      h("div", { class: "spacer" }),
      setup.authMode === "pair"
        ? (setup.pairing ? null
          : h("button", { class: "btn primary", disabled: setup.busy, onClick: () => { setup.pair = null; setup.error = ""; startPairing(setup); } },
              icon("server"), setup.pair ? "Start pairing again" : "Start pairing"))
        : h("button", { class: "btn primary", disabled: setup.busy, onClick: () => finishAuth(setup) }, icon("arrow"), "Continue"),
    ),
  );
  if (setup.pairing) schedulePairPoll(setup);
}

async function startPairing(setup) {
  setup.busy = true;
  setup.error = "";
  try {
    setup.pair = await api.pairStart({ url: setup.url });
    setup.pairing = true;
    setup.pollStart = Date.now();
  } catch (error) {
    setup.error = error.message;
  } finally {
    setup.busy = false;
    renderSetup();
  }
}

let pairTimer = null;
function schedulePairPoll(setup) {
  clearTimeout(pairTimer);
  if (!setup.pairing || !setup.pair) return;
  const interval = Math.max(3, Number(setup.pair.interval) || 5) * 1000;
  if (Date.now() - setup.pollStart > (Number(setup.pair.expires_in) || 600) * 1000) {
    setup.pairing = false;
    setup.error = "The code expired. Start pairing again.";
    renderSetup();
    return;
  }
  pairTimer = setTimeout(async () => {
    try {
      const result = await api.pairPoll({ device_code: setup.pair.device_code });
      if (result.status === "approved") {
        setup.pairing = false;
        setup.pair = null;
        state.config = (await api.config()).config;
        state.status = await api.status();
        paintServerPill();
        toast(`Paired as ${result.user?.username || "a RomM user"}`, "good");
        setup.step = 3;
        renderSetup();
        return;
      }
      if (result.status === "denied" || result.status === "expired") {
        setup.pairing = false;
        setup.error = result.status === "denied" ? "The request was denied in RomM." : "The code expired. Start again.";
        renderSetup();
        return;
      }
    } catch (error) {
      setup.error = error.message;
    }
    schedulePairPoll(setup);
  }, interval);
}

async function finishAuth(setup) {
  setup.busy = true;
  setup.error = "";
  try {
    const auth = setupCredential(setup);
    if (!auth && !keepsStored(setup)) throw new Error("Enter the credentials for this server.");
    if (auth) {
      const probe = await api.testServer({ url: setup.url, auth });
      setup.probe = probe.server;
      setup.url = probe.server.url;
    }
    const server = { url: setup.url };
    if (auth) server.auth = auth;
    const result = await api.saveConfig({ server });
    state.config = result.config;
    state.status = await api.status();
    paintServerPill();
    setup.step = 3;
  } catch (error) {
    setup.error = error.message;
  } finally {
    setup.busy = false;
    renderSetup();
  }
}

function libraryCard(lib, { onEdit = null, onRemove = null } = {}) {
  const total = (lib?.platforms || []).length;
  const mapped = Number(lib?.mapped || 0);
  return h("div", { class: "card" },
    h("div", { class: "card-head" },
      h("div", { class: "grow" },
        h("h3", null, "Game folders"),
        h("p", { class: "sub" }, lib?.mode === "romm"
          ? "Mirrors your RomM server's own layout on this machine."
          : "Your own folder, one subfolder per system."),
      ),
      onEdit ? h("button", { class: "btn small", onClick: onEdit }, icon("settings"), "Change") : null,
    ),
    h("div", { class: "emu-status" },
      h("div", { class: "glyph" }, icon("folder")),
      h("div", { class: "txt" },
        h("div", { class: "t" }, lib?.root || "No folder"),
        h("div", { class: "s" }, `ROMs ${lib?.roms_root || "—"}`),
        h("div", { class: "s" }, `BIOS ${lib?.bios_root || "—"}`),
        h("div", { class: "s" }, total ? `${mapped} of ${total} systems have a folder` : "No platforms with games yet"),
      ),
      h("span", { class: `badge ${lib?.exists !== false ? "local" : "warn"}` }, lib?.exists !== false ? "Ready" : "Missing"),
    ),
    lib?.exists === false
      ? h("p", { class: "hint bad", style: { marginTop: "10px" } }, "That folder is not on this machine right now. Reconnect the drive, or choose another folder.")
      : null,
    onRemove ? h("div", { class: "row end", style: { marginTop: "12px" } },
      h("button", { class: "btn small ghost", onClick: onRemove }, "Clear this folder"),
    ) : null,
  );
}

function libraryChooser(container, lib, { onDone = null, onCancel = null } = {}) {
  const suggestions = lib?.suggestions || {};
  const rows = (lib?.platforms || []).filter((row) => Number(row.games) > 0);
  const editing = Boolean(lib?.configured);
  const ui = {
    mode: editing && lib?.mode === "custom" ? "custom" : "romm",
    rommRoot: editing && lib?.mode === "romm" && lib?.root ? lib.root : (suggestions.romm || "~/RomM"),
    customRoot: editing && lib?.mode === "custom" && lib?.root ? lib.root : (suggestions.custom || "~/ROMs"),
    busy: false,
    error: "",
    done: false,
  };
  const systems = rows.length;

  const create = async () => {
    if (ui.busy) return;
    const root = String((ui.mode === "romm" ? ui.rommRoot : ui.customRoot) || "").trim();
    if (!root) { ui.error = "Choose a folder for the games."; draw(); return; }
    ui.busy = true;
    ui.error = "";
    draw();
    try {
      const result = await api.saveLibrary({ mode: ui.mode, root, create: true });
      let provider = state.emulation?.provider || state.status?.emulation?.provider;
      if (!provider) {
        try { provider = (await api.emulation()).provider; } catch { provider = ""; }
      }
      if (provider === "emulibrary") {
        const clean = root.replace(/\/+$/, "");
        const biosRoot = ui.mode === "romm"
          ? `${clean}/bios`
          : clean.endsWith("/roms") ? `${clean.slice(0, -5)}bios` : `${clean}/bios`;
        try {
          await api.setEmulationLayout(ui.mode === "romm"
            ? { preset: "romm", root: clean, create: true }
            : { preset: "custom", root: clean, roms_root: clean, bios_root: biosRoot, create: true });
          state.emulation = null;
        } catch { /* the Emulators page can still set it later */ }
      }
      state.status = await api.status();
      state.platforms = null;
      state.installs = null;
          paintServerPill();
      const created = result.created?.length || 0;
      toast(created ? `Created ${created} game folder${created === 1 ? "" : "s"}` : "Game folders ready", "good");
      ui.done = true;
      if (onDone) onDone();
      else route();
    } catch (error) {
      ui.error = error.message;
    } finally {
      ui.busy = false;
      if (!ui.done) draw();
    }
  };

  const option = (mode, title, subtitle) => h("div", {
    class: `auth-option ${ui.mode === mode ? "active" : ""}`,
    onClick: () => { if (ui.busy) return; ui.mode = mode; ui.error = ""; draw(); },
  },
    h("span", { class: "radio" }),
    h("div", null, h("div", { class: "t" }, title), h("div", { class: "s" }, subtitle)),
  );

  const draw = () => {
    const rootValue = ui.mode === "romm" ? ui.rommRoot : ui.customRoot;
    const clean = String(rootValue || "").trim().replace(/\/+$/, "");
    const romPreview = ui.mode === "romm" ? `${clean}/roms/<system>` : `${clean}/<system>`;
    const biosPreview = `${clean}/bios`;
    const input = h("input", {
      class: "input",
      id: "libraryRoot",
      type: "text",
      spellcheck: "false",
      autocomplete: "off",
      placeholder: ui.mode === "romm" ? "/home/you/RomM" : "/home/you/ROMs",
      value: rootValue,
      disabled: ui.busy,
      onInput: (event) => {
        if (ui.mode === "romm") ui.rommRoot = event.target.value;
        else ui.customRoot = event.target.value;
      },
      onKeydown: (event) => { if (event.key === "Enter") create(); },
    });
    if (!ui.busy) setTimeout(() => input.focus(), 30);
    mount(container,
      h("h2", null, editing ? "Choose a different game folder" : "Where should your games live?"),
      h("p", { class: "lead" }, editing
        ? "Pick the layout you want from now on. Existing folders and installed games are left alone; missing system folders are added."
        : "This machine has no game folders yet. RomMArcade can copy the folder layout your RomM server uses, or create one in a folder you choose. You can also set this up later — browsing works either way."),
      h("div", { class: "auth-choice" },
        option("romm", "Same as my RomM server", "Mirrors the server's own layout: <root>/roms/<system> and <root>/bios"),
        option("custom", "My own folder", "One <system> folder per platform directly inside a folder you pick"),
      ),
      h("div", { class: "field" },
        h("label", { for: "libraryRoot" }, ui.mode === "romm" ? "Library root" : "Games folder"),
        input,
      ),
      h("div", { class: "hint", style: { marginTop: "10px", lineHeight: "1.7" } },
        systems
          ? `${systems} system folder${systems === 1 ? "" : "s"} from your RomM library will be created.`
          : "Folders are created from the platforms in your RomM library.",
        h("br"),
        h("code", null, romPreview), " · BIOS in ", h("code", null, biosPreview),
      ),
      ui.error ? h("p", { class: "hint bad", style: { marginTop: "10px" } }, ui.error) : null,
      h("div", { class: "setup-actions" },
        onCancel ? h("button", { class: "btn ghost", disabled: ui.busy, onClick: onCancel }, "Cancel") : null,
        onDone ? h("button", { class: "btn ghost", disabled: ui.busy, onClick: () => { ui.done = true; onDone(); } }, "Set up later") : null,
        h("button", { class: "btn primary", disabled: ui.busy, onClick: create },
          ui.busy ? h("span", { class: "spinner" }) : icon("folder"),
          ui.mode === "romm" ? "Create server folders" : "Create folders"),
      ),
    );
  };

  draw();
}

async function setupLibraryStep(card, setup) {
  let lib = null;
  try { lib = await api.library(); } catch { /* optional */ }
  if (lib?.configured) {
    mount(card,
      h("h2", null, "Give it a place to play"),
      h("p", { class: "lead" }, "EmuLibrary keeps this machine's games, BIOS and saves, and launches them with the emulators it installs. These folders are already set up."),
      libraryCard(lib),
      h("div", { class: "setup-actions" },
        state.setupReturn ? null
          : h("a", { class: "btn ghost", href: "#/library", onClick: () => finishSetup(setup, false) }, "Skip for now"),
        h("button", { class: "btn primary", onClick: () => finishSetup(setup, true) }, icon("play"),
          state.setupReturn ? "Done" : "Enter the arcade"),
      ),
    );
    return;
  }
  libraryChooser(card, lib, { onDone: () => finishSetup(setup, true) });
}

async function finishSetup(setup, save) {
  if (save) {
    try {
      state.config = (await api.config()).config;
    } catch { /* keep going */ }
  }
  const back = state.setupReturn || "#/library";
  state.setup = null;
  state.setupReturn = null;
  state.status = await api.status();
  state.platforms = null;
  state.installs = null;
  paintServerPill();
  if (!state.status.configured) {
    toast("No server is configured yet", "bad");
    return;
  }
  location.hash = back;
  await route();
}

// ----------------------------------------------------------- emulators ---
async function renderEmulators(token) {
  viewEl.replaceChildren(pageSkeleton({ cards: 0, rows: 8 }));
  let emulation = state.emulation;
  if (!emulation) {
    try { emulation = await api.emulation(); state.emulation = emulation; } catch (error) {
      mount(viewEl, emptyState({
        glyph: "alert",
        title: "The emulator page could not load",
        body: error.message || String(error),
        action: h("button", { class: "btn", onClick: () => route() }, icon("refresh"), "Retry"),
      }));
      return;
    }
  }
  const platforms = await getPlatforms(false, { quiet: true }).catch(() => []);
  const gamePlatforms = platforms.filter((p) => p.is_game_platform !== false);
  const selected = state.emulationPlatform
    || gamePlatforms.find((p) => p.local?.path)?.fs_slug
    || gamePlatforms[0]?.fs_slug
    || "";
  state.emulationPlatform = selected;
  const [emulatorData, bios, saves, configs, layout, cores, cheevos] = await Promise.all([
    api.emulationEmulators(selected).catch((error) => ({ error: error.message, emulators: [] })),
    selected ? api.emulationBios(selected).catch((error) => ({ error: error.message, groups: [] })) : Promise.resolve(null),
    selected ? api.emulationSaves(selected).catch((error) => ({ error: error.message, saves: [] })) : Promise.resolve(null),
    selected ? api.emulationConfigs({ platform: selected }).catch((error) => ({ error: error.message, items: [] })) : Promise.resolve({ items: [] }),
    api.emulationLayout().catch((error) => ({ error: error.message })),
    selected ? api.emulationCores({ platform: selected, emulator: "retroarch" }).catch((error) => ({ error: error.message, supported: false })) : Promise.resolve(null),
    emulation.emulibrary?.available ? api.cheevos().catch((error) => ({ error: error.message, accounts: [] })) : Promise.resolve(null),
  ]);
  if (token !== state.renderToken) return;

  const lib = emulation.emulibrary || {};
  const available = Boolean(lib.available);
  const provider = emulation.provider || "off";
  const platformSelect = h("select", { class: "select", id: "emulationPlatform", "aria-label": "Platform to inspect" },
    gamePlatforms.map((p) => h("option", { value: p.fs_slug, selected: p.fs_slug === selected },
      `${p.display_name || p.name || p.fs_slug}${p.game_count ? ` · ${p.game_count} games` : ""}`)),
  );
  platformSelect.addEventListener("change", async (event) => {
    state.emulationPlatform = event.target.value;
    await route();
  });

  const head = h("div", { class: "page-head" },
    h("div", { class: "grow" },
      h("p", { class: "eyebrow" }, "Emulation"),
      h("h1", { class: "page-title" }, "Emulators"),
      h("p", { class: "page-sub" }, "EmuLibrary manages emulators, BIOS, saves, named configs, game folders and launches. Its updates are offered from the Update button."),
    ),
    h("div", { class: "page-actions" },
      h("span", { class: `chip ${available ? "ok" : "warn"}` }, available ? `EmuLibrary ${lib.version || ""}` : "EmuLibrary unavailable"),
      h("button", { class: "btn small ghost", onClick: () => openUpdatesModal({ force: true }) }, icon("download"), "Check for updates"),
    ),
  );

  const body = h("div", { class: "settings-body" });
  const providerCard = h("div", { class: "card" },
    h("div", { class: "card-head" },
      h("div", { class: "grow" },
        h("h3", null, "Emulator manager"),
        h("p", { class: "sub" }, "EmuLibrary owns emulator inventory, BIOS checks, saves, configuration, game folders and launching."),
      ),
      h("div", { class: "row" },
        h("label", { class: "switch", title: "Toggle emulator management" },
          h("input", {
            type: "checkbox",
            checked: emulation.enabled,
            onChange: (event) => setEmulationEnabled(event.target.checked),
          }),
          h("span", null, emulation.enabled ? "Manager on" : "Manager off"),
        ),
        platformSelect),
    ),
    !available
      ? h("div", { class: "bios-banner" }, icon("alert"),
          h("div", { class: "txt" }, h("b", null, "EmuLibrary is not installed."),
            h("div", null, lib.error || "Set EMULIBRARY_PATH to a checkout, or install the package.")))
      : h("div", { class: "emu-status" },
          h("div", { class: "glyph" }, icon("cart")),
          h("div", { class: "txt" },
            h("div", { class: "t" }, `${lib.os?.label || lib.os?.canonical || "This host"}${lib.native_version && lib.native_version !== lib.version ? ` · native core ${lib.native_version}` : ""}`),
            h("div", { class: "s" }, `${lib.catalog?.platforms || 0} platforms · ${lib.catalog?.emulators || 0} emulators · ${lib.catalog?.bios_groups || 0} BIOS groups · ${lib.catalog?.builtin_configs || 0} configs`),
          ),
          h("span", { class: "badge local" }, "Ready"),
        ),
  );
  body.append(providerCard);
  if (layout && !layout.error) body.append(layoutCard(layout, emulation.enabled !== false));

  if (state.emulationJob) body.append(emulationJobCard(state.emulationJob, token));

  const emulators = emulatorData.emulators || [];
  if (emulatorData.error) {
    body.append(h("div", { class: "bios-banner" }, icon("alert"),
      h("div", { class: "txt" }, h("b", null, "Emulator inventory unavailable"), h("div", null, emulatorData.error))));
  } else {
    body.append(h("div", { class: "card" },
      h("div", { class: "card-head" },
        h("div", { class: "grow" },
          h("h3", null, selected ? `Emulators for ${platformName(platforms, selected)}` : "Emulators"),
          h("p", { class: "sub" }, `${emulatorData.installed_count || 0} installed of ${emulatorData.count || 0} known ${selected ? "for this platform" : "on this host"} on ${emulatorData.host_os || "this OS"}.`),
        ),
      ),
      emulators.length
        ? h("div", { class: "map-wrap" }, h("table", { class: "map-table" },
            h("thead", null, h("tr", null,
              h("th", null, "Emulator"), h("th", null, "Platforms"), h("th", null, "State"),
              h("th", null, "Method"), h("th", null, "Action"))),
            h("tbody", null, emulators.map((emulator) => emulationRow(emulator, selected))),
          ))
        : h("p", { class: "sub" }, "No emulator is registered for this platform."),
    ));
  }

  if (cheevos) body.append(cheevosCard(cheevos, emulation.enabled !== false));
  // The core list belongs to RetroArch; a platform it does not serve has none.
  if (cores && selected && emulators.some((row) => row.id === "retroarch")) body.append(coresCard(cores));
  if (bios && selected) body.append(biosCard(bios));
  if (saves && selected) body.append(savesCard(saves));
  if (configs && selected) body.append(configsCard(configs));

  mount(viewEl, head, body);
  if (state.emulationJob && !isEmulationJobTerminal(state.emulationJob)) {
    void pollEmulationJob(state.emulationJob.id);
  }
}

function cheevosCard(data, canEdit) {
  const accounts = data.accounts || [];
  const unsupported = data.unsupported || [];
  const stored = data.account || {};
  const legacy = Boolean(stored.legacy);
  const signedIn = accounts.filter((row) => row.signed_in);

  const userInput = h("input", {
    class: "input", id: "cheevosUser", placeholder: "RetroAchievements username",
    value: stored.username || (signedIn[0]?.username || ""), autocomplete: "username", spellcheck: "false",
  });
  const passwordInput = h("input", {
    class: "input", id: "cheevosPassword", type: "password",
    placeholder: stored.token_set ? "•••••••• token saved — leave blank to reuse" : "RetroAchievements password",
    autocomplete: "current-password",
  });
  const hardcore = h("input", { type: "checkbox" });
  const signIn = h("button", { class: "btn primary", disabled: !canEdit },
    icon("check"), "Sign in to all");

  const runLogin = async (emulator) => {
    const body = { username: userInput.value.trim(), password: passwordInput.value, hardcore: hardcore.checked };
    if (emulator) body.emulator = emulator;
    if (!body.username) { toast("Enter your RetroAchievements username", "bad"); return null; }
    if (!body.password && !stored.token_set) { toast("Enter your RetroAchievements password", "bad"); return null; }
    try {
      const result = await api.cheevosLogin(body);
      const written = Number(result.written ?? (result.action === "written" ? 1 : 0));
      const errors = Number(result.errors || 0);
      const who = result.account?.username || body.username;
      if (errors) toast(`${who} signed in to ${written} emulator${written === 1 ? "" : "s"}; ${errors} could not be written`, "bad", 7000);
      else toast(`${who} signed in${emulator ? "" : ` to ${written} emulator${written === 1 ? "" : "s"}`} — restart an open emulator to pick it up`, "good", 6500);
      passwordInput.value = "";
      state.emulation = null;
      await route();
      return result;
    } catch (error) {
      toast(error.message, "bad", 7000);
      return null;
    }
  };
  signIn.addEventListener("click", () => runLogin(null));

  const signOut = async (emulator, forget = false) => {
    try {
      await api.cheevosLogout(emulator, forget);
      toast(forget ? "RetroAchievements account forgotten" : `Signed out of ${emulator}`, "good");
      state.emulation = null;
      await route();
    } catch (error) {
      toast(error.message, "bad");
    }
  };

  const rows = accounts.map((row) => {
    // An account written by 0.13.0 holds a Web API key, not a login token.
    // Offer a fresh sign-in even though the keys are populated.
    const reauth = legacy && row.username === stored.username;
    // DuckStation encrypts its token with this machine's identifier; a host
    // that cannot read one keeps the account but cannot be signed in from here.
    const writable = row.writable !== false;
    return h("tr", null,
      h("td", null, h("b", null, row.name),
        h("div", { class: "sub" }, row.path || "no config file yet"),
        writable ? null : h("div", { class: "hint" }, row.write_reason || "Sign in inside the emulator.")),
      h("td", null, row.exists ? h("span", { class: "badge local" }, row.format.toUpperCase()) : h("span", { class: "badge" }, "No file")),
      h("td", null, row.signed_in && !reauth
        ? h("span", { class: "chip ok" }, icon("check"), row.username)
        : h("span", { class: "chip" }, reauth ? "Needs re-login" : "Not signed in")),
      h("td", null, !writable
        ? h("span", { class: "hint", title: row.write_reason || "" }, "Set in the emulator")
        : row.signed_in && !reauth
          ? h("button", { class: "btn small ghost", disabled: !canEdit, onClick: () => signOut(row.emulator) }, "Sign out")
          : h("button", { class: "btn small", disabled: !canEdit || !row.exists, title: row.exists ? "Write this account into the emulator" : "Launch the emulator once so it writes its config", onClick: () => runLogin(row.emulator) }, "Sign in")),
    );
  });

  return h("div", { class: "card" },
    h("div", { class: "card-head" },
      h("div", { class: "grow" },
        h("h3", null, "RetroAchievements"),
        h("p", { class: "sub" }, "One account, written into each emulator's own settings. EmuLibrary knows which key every emulator reads, and changes only those keys."),
      ),
      stored.token_set
        ? h("span", { class: "chip ok" }, icon("check"), `Saved: ${stored.username}`)
        : legacy
          ? h("span", { class: "chip" }, "Re-sign-in needed")
          : h("span", { class: "chip" }, "No saved account"),
    ),
    legacy
      ? h("p", { class: "bios-banner" }, icon("alert"),
          h("div", { class: "txt" },
            h("b", null, "The saved credential is a Web API key, not a login token"),
            h("div", null, "Emulators cannot use it. Enter your RetroAchievements password once to replace it everywhere; the old key is ignored.")))
      : null,
    canEdit
      ? h("div", { class: "form-grid" },
          h("div", { class: "field" }, h("label", { for: "cheevosUser" }, "Username"), userInput),
          h("div", { class: "field" }, h("label", { for: "cheevosPassword" }, "Password"), passwordInput),
          h("div", { class: "field" },
            h("label", null, "Hardcore"),
            h("label", { class: "switch" }, hardcore, h("span", null, "Turn hardcore mode on")),
            h("div", { class: "hint" }, "Used once to get a login token; the password itself is not saved."),
          ),
          h("div", { class: "field" }, h("label", null, " "), signIn),
        )
      : h("p", { class: "hint" }, "Turn the emulator manager on to sign in."),
    accounts.length
      ? h("div", { class: "map-wrap" }, h("table", { class: "map-table" },
          h("thead", null, h("tr", null,
            h("th", null, "Emulator"), h("th", null, "Settings"), h("th", null, "Account"), h("th", null, "Action"))),
          h("tbody", null, rows),
        ))
      : h("p", { class: "sub" }, "No installed emulator on this machine supports RetroAchievements through EmuLibrary."),
    unsupported.length
      ? h("p", { class: "hint" },
          `${unsupported.length} installed emulator${unsupported.length === 1 ? "" : "s"} (${unsupported.map((row) => row.name).join(", ")}) `
          + `${unsupported.length === 1 ? "does" : "do"} not support RetroAchievements`
          + `${unsupported.some((row) => !row.verified) ? ", or have no verified settings" : ""}.`)
      : null,
    stored.token_set
      ? h("div", { class: "row", style: { marginTop: "12px" } },
          h("button", { class: "btn small ghost", disabled: !canEdit, onClick: () => signOut("", true) }, "Forget the saved account"))
      : null,
  );
}

function layoutCard(layout, canEdit) {
  const presets = layout.presets || [];
  const select = h("select", { class: "select", disabled: !canEdit, "aria-label": "EmuLibrary directory structure" },
    presets.map((preset) => h("option", {
      value: preset.id,
      selected: preset.id === (layout.requested_preset || layout.preset),
    }, preset.label)),
  );
  const rootInput = h("input", {
    class: "input",
    value: layout.root || "",
    disabled: !canEdit,
    spellcheck: "false",
    placeholder: "Absolute path, for example /home/james/EmuLibrary",
  });
  const description = h("p", { class: "sub" }, (presets.find((p) => p.id === select.value) || {}).description || "");
  select.addEventListener("change", () => {
    const preset = presets.find((item) => item.id === select.value) || {};
    description.textContent = preset.description || "";
    rootInput.disabled = !canEdit;
  });
  const save = h("button", {
    class: "btn",
    disabled: !canEdit,
    title: canEdit ? "Create the selected folders and save this layout" : "Turn emulator management on to edit",
    onClick: async () => {
      save.disabled = true;
      try {
        await api.setEmulationLayout({ preset: select.value, root: rootInput.value.trim(), create: true });
        state.emulation = null;
        state.platforms = null;
        state.installs = null;
        toast("EmuLibrary directory structure saved", "good");
        await route();
      } catch (error) {
        save.disabled = false;
        toast(error.message, "bad");
      }
    },
  }, icon("check"), "Save layout");
  const facts = h("div", { class: "row", style: { marginTop: "12px" } },
    fact("ROMs", layout.roms_root, "", true),
    fact("BIOS", layout.bios_root, "", true),
    fact("Saves", layout.saves_root, "", true),
    fact("States", layout.states_root, "", true),
    fact("Tools", layout.tools_root, "", true),
  );
  return h("div", { class: "card" },
    h("div", { class: "card-head" },
      h("div", { class: "grow" },
        h("h3", null, "EmuLibrary directory structure"),
        h("p", { class: "sub" }, "Where EmuLibrary keeps its ROM, BIOS, save, state and tool roots. ROM/BIOS installs use these roots; emulator save discovery still follows each emulator's own folders. Emulator binaries stay in their normal Flatpak/native locations."),
        description,
      ),
      h("div", { class: "row" }, select, rootInput, save),
    ),
    facts,
    layout.warnings?.length
      ? h("div", { class: "hint", style: { marginTop: "10px" } }, layout.warnings.join(" · "))
      : null,
    h("p", { class: "hint", style: { marginTop: "10px" } },
      `Resolved preset: ${layout.preset} · folder naming: ${layout.naming}${canEdit ? "" : " · turn emulator management on to edit"}`),
  );
}

function platformName(platforms, slug) {
  const found = platforms.find((p) => p.fs_slug === slug || p.slug === slug);
  return found?.display_name || found?.name || slug;
}

function emulationRow(emulator, platform, { compact = false } = {}) {
  const methods = (emulator.install_methods || []).filter((method) => method.applicable);
  const method = methods.find((entry) => entry.available && entry.type !== "system")
    || methods.find((entry) => entry.available)
    || methods[0] || null;
  const installed = Boolean(emulator.installed);
  // What is on disk is the truth about how this build was installed; the
  // method list is about how one *could* be installed, which reads as a lie on
  // an AppImage build that lists only a Flatpak method.
  const inUse = (emulator.installs || []).find((entry) => entry.path) || null;
  const removable = (emulator.installs || []).find((entry) =>
    ["flatpak", "appimage"].includes(entry.kind) && (entry.app_id || entry.path));
  const uninstall = installed && removable
    ? h("button", {
        class: "btn small ghost",
        title: removable.kind === "flatpak"
          ? `Uninstall the Flatpak app ${removable.app_id || ""}`
          : `Remove ${removable.path || "the AppImage"}`,
        onClick: () => openEmulatorUninstall(emulator),
      }, icon("trash"), removable.kind === "flatpak" ? "Uninstall app" : "Uninstall")
    : null;
  return h("tr", null,
    h("td", { class: "platform" }, emulator.name,
      h("small", null, emulator.homepage ? emulator.homepage.replace(/^https?:\/\//, "") : emulator.id)),
    compact
      ? null
      : h("td", null, h("span", { class: "launcher-chips" }, (emulator.platforms || []).slice(0, 5).map((id) =>
          h("span", { class: "launcher-chip" }, id)),
          (emulator.platforms || []).length > 5 ? h("span", { class: "launcher-chip" }, `+${emulator.platforms.length - 5}`) : null)),
    h("td", null,
      h("span", { class: `chip ${installed ? "ok" : "warn"}` }, installed ? "Installed" : (emulator.install_state || "not installed").replace(/_/g, " "))),
    h("td", null, installed && inUse
      ? h("div", null,
          `${inUse.kind}${inUse.app_id ? ` · ${inUse.app_id}` : inUse.path ? ` · ${inUse.path}` : ""}`,
          h("div", { class: "mono", style: { fontSize: "11px", color: "var(--muted-2)" } }, "on disk"))
      : method
        ? h("div", null,
            h("div", null, method.type + (method.app_id ? ` · ${method.app_id}` : method.package ? ` · ${method.package}` : "") + (method.scope ? ` · ${method.scope} scope` : "")),
            h("div", { class: "mono", style: { fontSize: "11px", color: "var(--muted-2)" } }, method.reason || method.runtime_support || ""))
        : h("span", { class: "muted" }, "No applicable method")),
    h("td", null,
      installed
        ? h("div", { class: "row" },
            h("span", { class: "chip ok" }, icon("check"), "Ready"),
            uninstall)
        : method && method.type === "manual"
          ? h("a", { class: "btn small ghost", href: emulator.homepage || "#", target: "_blank", rel: "noopener noreferrer", title: `Install ${emulator.name} from its project page` },
              icon("external"), "Get it")
          : method && method.type === "system"
          ? h("span", { class: "chip warn", title: "System packages require sudo. Install from your package manager or choose a Flatpak/AppImage." }, "Needs sudo")
          : method && !method.available
            ? h("button", { class: "btn small", disabled: true, title: method.reason || "This install method is not available" }, icon("alert"), method.reason === "FLATPAK_NOT_AVAILABLE" ? "Needs Flatpak" : "Unavailable")
            : method
              ? h("button", {
                  class: "btn small",
                  onClick: () => runEmulationInstall(emulator.id, method.id, false),
                  title: `Install ${emulator.name} with ${method.type}`,
                }, icon("download"), "Install")
              : h("span", { class: "chip warn" }, "Manual")),
  );
}

function openEmulatorUninstall(emulator) {
  const target = (emulator.installs || []).find((entry) =>
    ["flatpak", "appimage"].includes(entry.kind) && (entry.app_id || entry.path));
  if (!target) {
    toast("This emulator is managed by the system or another installer.", "bad");
    return;
  }
  const isFlatpak = target.kind === "flatpak";
  const label = isFlatpak ? target.app_id : target.path;
  const confirm = h("button", { class: "btn danger" }, icon("trash"), "Uninstall");
  confirm.addEventListener("click", async () => {
    confirm.disabled = true;
    confirm.textContent = "Removing…";
    try {
      const result = await api.emulationUninstall({
        emulator: emulator.id,
        kind: target.kind,
      });
      closeModal();
      state.emulation = null;
      state.platforms = null;
      state.installs = null;
      state.emulationJob = null;
      toast(`Uninstalled ${emulator.name}${isFlatpak ? " (user data kept)" : ""}`, "good");
      await route();
    } catch (error) {
      confirm.disabled = false;
      confirm.replaceChildren(icon("trash"), "Uninstall");
      toast(error.message, "bad");
    }
  });
  openModal(h("div", { class: "sheet" },
    h("h2", null, `Uninstall ${emulator.name}?`),
    h("p", null, isFlatpak
      ? `This removes the user Flatpak app ${label}. Save data and configuration inside the app remain.`
      : `This deletes the AppImage at ${label}. Save data remains.`),
    h("p", { class: "hint" }, "System packages and native installs are never removed from here."),
    h("div", { class: "row end" },
      h("button", { class: "btn ghost", onClick: closeModal }, "Cancel"),
      confirm,
    ),
  ));
}

// ------------------------------------- one platform's emulator, up close ---
// The Platform page and the game page both answer one question — "how do I
// manage the emulator for this system?" — so both are built from here.  The
// Emulators page keeps the host-wide view; this is the same cards scoped to a
// single platform: its emulators, updates, pad, cores, BIOS, configs and saves.

async function runEmulatorUpdate(row, button, after) {
  if (button) {
    button.disabled = true;
    button.replaceChildren(h("span", { class: "spinner" }), h("span", null, "Updating…"));
  }
  try {
    const result = await api.updateEmulator({ emulator: row.emulator, app_id: row.app_id || row.path || "" });
    const job = await watchEmulationJob(result.job.id, (tick) => {
      if (!button?.isConnected) return;
      const pct = Math.round(Number(tick.progress || 0));
      button.replaceChildren(h("span", { class: "spinner" }),
        h("span", null, tick.phase ? `${tick.phase} · ${pct}%` : `${pct}%`));
    });
    if (job?.state === "succeeded") {
      toast(`${row.name || row.emulator} updated`, "good");
      state.emulation = null;
      state.platforms = null;
      state.status = await api.status();
      await loadEmulatorUpdates(true);
      await after?.();
    } else {
      toast(`${row.name || row.emulator} update failed${job?.error?.message ? `: ${job.error.message}` : "."}`, "bad", 7000);
    }
  } catch (error) {
    toast(error.message, "bad");
  } finally {
    if (button?.isConnected) {
      button.disabled = false;
      button.replaceChildren(icon("download"), "Update");
    }
  }
}

function emulatorInputCard(data, reload) {
  const input = data?.input || {};
  const pads = input.pads || data?.pads || [];
  const name = data?.emulator_name || "The emulator";
  const supported = Boolean(data?.supported);
  const setUp = h("button", { class: "btn small" }, icon("cart"), "Set up controller");
  setUp.addEventListener("click", async () => {
    setUp.disabled = true;
    setUp.replaceChildren(h("span", { class: "spinner" }), h("span", null, "Binding…"));
    try {
      const result = await api.emulationPrepareInput(data?.platform || "");
      const bound = result.input || {};
      toast(bound.changed
        ? `${name} now binds ${(bound.pads || [])[0]?.name || "the connected pad"}`
        : (bound.reason || "The controller was already set up"), bound.changed ? "good" : "info", 6000);
      await reload();
    } catch (error) {
      toast(error.message, "bad");
      setUp.disabled = false;
      setUp.replaceChildren(icon("cart"), "Set up controller");
    }
  });
  const padLine = pads.length
    ? pads.map((pad) => `${pad.name}${pad.index ? ` #${pad.index + 1}` : ""}`).join(", ")
    : "No controller is connected.";
  return h("div", { class: "card" },
    h("div", { class: "card-head" },
      h("div", { class: "grow" },
        h("h3", null, "Controller"),
        h("p", { class: "sub" }, supported
          ? "Azahar binds a pad by its SDL identity: a profile written for a different controller matches nothing, so a replaced pad stops working without a word."
          : `${name} keeps its own controller settings; RomMArcade only binds Azahar's pad for you.`),
      ),
      supported
        ? (input.ready ? h("span", { class: "chip ok" }, icon("check"), "Pad bound") : h("span", { class: "chip warn" }, "No pad bound"))
        : h("span", { class: "chip" }, pads.length ? `${pads.length} connected` : "None connected"),
    ),
    h("div", { class: "facts" },
      fact("Pads", padLine, pads.length ? "" : "bad"),
      supported ? fact("Profile", input.profile || "—") : null,
      supported ? fact("Settings", input.config || "Not written yet", "", true, true) : null,
    ),
    supported && input.reason ? h("p", { class: "note" }, input.reason) : null,
    supported
      ? h("div", { class: "row", style: { marginTop: "10px" } }, setUp)
      : null,
  );
}

/**
 * Everything for one platform's emulator, with its own reload: an install, an
 * update or a pad fix repaints this block instead of the whole page.
 */
function emulatorManager(slug, { token = null } = {}) {
  const host = h("div", { class: "emu-manager" });
  let busy = false;

  const draw = async () => {
    if (busy) return;
    busy = true;
    const skeleton = h("div", { class: "skel", style: { height: "150px", borderRadius: "16px" } });
    host.replaceChildren(skeleton);
    let platformInfo = null, emulatorData = null, saves = null, configs = null, cores = null, inputData = null;
    try {
      [platformInfo, emulatorData, saves, configs, cores, inputData] = await Promise.all([
        api.emulationPlatform(slug).catch((error) => ({ error: error.message })),
        api.emulationEmulators(slug).catch((error) => ({ error: error.message, emulators: [] })),
        api.emulationSaves(slug).catch((error) => ({ error: error.message, saves: [] })),
        api.emulationConfigs({ platform: slug }).catch((error) => ({ error: error.message, items: [] })),
        api.emulationCores({ platform: slug, emulator: "retroarch" }).catch((error) => ({ error: error.message, supported: false })),
        api.emulationInput(slug).catch((error) => ({ error: error.message })),
      ]);
    } finally {
      busy = false;
    }
    if (token !== null && token !== state.renderToken) return;
    // The status snapshot already knows whether the machine has pending
    // emulator updates; when it does, asking the server is a cache read, not a
    // fresh flatpak scan, and the tab can show this platform's share of them.
    if (state.emulatorUpdates === null && emulatorUpdateCount() > 0) {
      await loadEmulatorUpdates(false);
    }
    const rows = emulatorData?.emulators || [];
    const known = new Set(rows.map((row) => row.id));
    const chosen = platformInfo?.emulator || null;
    const installed = rows.filter((row) => row.installed);
    const updates = (state.emulatorUpdates?.updates || []).filter((row) => known.has(row.emulator));
    const label = platformInfo?.platform || slug;

    const summary = h("div", { class: "card" },
      h("div", { class: "card-head" },
        h("div", { class: "grow" },
          h("h3", null, `Launching ${platformName(state.platforms || [], label)}`),
          h("p", { class: "sub" }, chosen
            ? `${chosen.name}${chosen.installed ? "" : " (not installed)"} is the emulator EmuLibrary hands this system's games to${chosen.core ? ` · core ${chosen.core}` : ""}.`
            : "No emulator is registered for this system, so nothing can launch yet."),
        ),
        h("span", { class: `chip ${installed.length ? "ok" : "warn"}` },
          `${installed.length} of ${rows.length} installed`),
      ),
      installed.length
        ? h("div", { class: "launcher-chips" }, installed.map((row) =>
            h("span", { class: `launcher-chip ${row.id === chosen?.id ? "ready" : ""}` }, row.name)))
        : h("p", { class: "sub" }, "Install one below to make this platform playable."),
    );

    const emulatorCard = h("div", { class: "card" },
      h("div", { class: "card-head" },
        h("div", { class: "grow" },
          h("h3", null, `Emulators for ${platformName(state.platforms || [], label)}`),
          h("p", { class: "sub" }, emulatorData?.error
            ? emulatorData.error
            : `${rows.length} known for this platform on ${emulatorData?.host_os || "this OS"}.`),
        ),
        h("button", { class: "btn small ghost", onClick: () => draw() }, icon("refresh"), "Refresh"),
      ),
      rows.length
        ? h("div", { class: "map-wrap" }, h("table", { class: "map-table" },
            h("thead", null, h("tr", null,
              h("th", null, "Emulator"), h("th", null, "State"),
              h("th", null, "Method"), h("th", null, "Action"))),
            h("tbody", null, rows.map((row) => emulationRow(row, slug, { compact: true }))),
          ))
        : h("p", { class: "sub" }, "No emulator is registered for this platform."),
    );

    const nodes = [summary];
    if (updates.length) {
      nodes.push(h("div", { class: "card" },
        h("div", { class: "card-head" },
          h("div", { class: "grow" },
            h("h3", null, "Updates for this platform"),
            h("p", { class: "sub" }, "Newer releases from the emulators' own channels. The download is checked against the published SHA-256 before the file is replaced."),
          ),
          h("span", { class: "chip warn" }, `${updates.length} available`),
        ),
        ...updates.map((row) => {
          const update = h("button", { class: "btn small primary" }, icon("download"), "Update");
          update.addEventListener("click", () => runEmulatorUpdate(row, update, draw));
          return h("div", { class: "update-row" },
            h("div", { class: "grow" },
              h("div", { class: "t" }, row.name || row.emulator),
              h("div", { class: "s" },
                `${row.kind === "appimage" ? "AppImage" : row.kind} · `
                + (row.current_version && row.latest_version
                  ? `${row.current_version} → ${row.latest_version}`
                  : row.latest_version ? `installed build → ${row.latest_version}` : "a newer release is published")),
              row.asset ? h("div", { class: "s" }, row.asset) : null,
            ),
            update,
          );
        }),
      ));
    } else {
      const check = h("button", { class: "btn small ghost" }, icon("refresh"), "Check for updates");
      check.addEventListener("click", async () => {
        check.disabled = true;
        check.replaceChildren(h("span", { class: "spinner" }), h("span", null, "Checking…"));
        try {
          await loadEmulatorUpdates(true);
          await draw();
        } finally {
          if (check.isConnected) {
            check.disabled = false;
            check.replaceChildren(icon("refresh"), "Check for updates");
          }
        }
      });
      nodes.push(h("div", { class: "card" },
        h("div", { class: "card-head" },
          h("div", { class: "grow" },
            h("h3", null, "Updates for this platform"),
            h("p", { class: "sub" }, state.emulatorUpdates?.checked_at
              ? `Nothing pending; checked ${timeAgo(state.emulatorUpdates.checked_at)}.`
              : "The emulators' release channels have not been asked yet."),
          ),
          check,
        ),
      ));
    }
    nodes.push(emulatorCard);
    nodes.push(emulatorInputCard(inputData || {}, draw));
    // RetroArch is a candidate only where the catalogue offers it: the 3DS has
    // Azahar and Lime3DS, and a core list there is noise, not management.
    const usesRetroArch = rows.some((row) => row.id === "retroarch");
    if (cores && (cores.supported || cores.error) && (usesRetroArch || cores.error)) nodes.push(coresCard(cores));
    if (platformInfo?.bios) nodes.push(biosCard(platformInfo.bios));
    if (configs) nodes.push(configsCard(configs));
    if (saves) nodes.push(savesCard(saves));
    host.replaceChildren(...nodes);
  };

  void draw();
  return { node: host, reload: draw };
}

function openPlatformEmulators(platform) {
  const slug = platform.fs_slug || platform.slug || "";
  const title = platform.display_name || platform.name || slug;
  const manager = emulatorManager(slug);
  openModal(h("div", { class: "sheet wide" },
    h("div", { class: "update-sheet-head" },
      h("div", { class: "grow" },
        h("h2", null, `Emulator · ${title}`),
        h("p", { class: "sub" }, "This system's emulator, updates, controller, cores, BIOS and configs. The whole machine lives on the Emulators page."),
      ),
      h("button", { class: "icon-btn", onClick: closeModal, "aria-label": "Close" }, icon("close")),
    ),
    manager.node,
    h("div", { class: "row end sheet-actions" },
      h("a", {
        class: "btn ghost",
        href: "#/emulators",
        onClick: () => { state.emulationPlatform = slug; closeModal(); },
      }, "Open Emulators page"),
      h("button", { class: "btn", onClick: closeModal }, "Close"),
    ),
  ));
}

function coresCard(cores) {
  if (!cores || cores.error) {
    return cores?.error
      ? h("div", { class: "card" }, h("div", { class: "card-head" },
          h("div", { class: "grow" }, h("h3", null, "RetroArch cores"),
            h("p", { class: "sub" }, cores.error))))
      : null;
  }
  if (!cores.supported) return null;
  const installed = new Map((cores.installed || []).map((item) => [item.name, item]));
  const preferred = cores.preferred || [];
  const others = (cores.installed || []).filter((item) => !preferred.includes(item.name));
  const refresh = async () => { state.emulation = null; await route(); };

  const install = (core) => {
    const confirm = h("button", { class: "btn primary" }, icon("download"), "Download core");
    confirm.addEventListener("click", async () => {
      confirm.disabled = true;
      confirm.textContent = "Downloading…";
      try {
        await api.emulationCoreInstall({
          platform: cores.platform, emulator: cores.emulator, core, allow_download: true,
        });
        closeModal();
        toast(`Installed ${core}`, "good");
        await refresh();
      } catch (error) {
        confirm.disabled = false;
        confirm.replaceChildren(icon("download"), "Download core");
        toast(error.message, "bad");
      }
    });
    openModal(h("div", { class: "sheet" },
      h("h2", null, `Install ${core}?`),
      h("p", null, "This downloads the core from the Libretro buildbot and places it in the RetroArch core directory."),
      h("p", { class: "hint" }, cores.core_dirs?.[0] || ""),
      h("div", { class: "row end" },
        h("button", { class: "btn ghost", onClick: closeModal }, "Cancel"),
        confirm,
      ),
    ));
  };

  const remove = (core) => {
    const confirm = h("button", { class: "btn danger" }, icon("trash"), "Uninstall core");
    confirm.addEventListener("click", async () => {
      confirm.disabled = true;
      confirm.textContent = "Removing…";
      try {
        await api.emulationCoreUninstall({ platform: cores.platform, emulator: cores.emulator, core });
        closeModal();
        toast(`Uninstalled ${core}`, "good");
        await refresh();
      } catch (error) {
        confirm.disabled = false;
        confirm.replaceChildren(icon("trash"), "Uninstall core");
        toast(error.message, "bad");
      }
    });
    openModal(h("div", { class: "sheet" },
      h("h2", null, `Uninstall ${core}?`),
      h("p", null, "This removes the core file from RetroArch. Games that need this core will not launch until it is installed again."),
      h("div", { class: "row end" },
        h("button", { class: "btn ghost", onClick: closeModal }, "Cancel"),
        confirm,
      ),
    ));
  };

  const rowFor = (core) => {
    const item = installed.get(core);
    return h("div", { class: "row", style: { justifyContent: "space-between", padding: "7px 0", borderBottom: "1px solid var(--border)" } },
      h("div", { class: "row" },
        h("span", { class: `chip ${item ? "ok" : "warn"}` }, item ? "Installed" : "Missing"),
        h("span", { class: "mono" }, core),
      ),
      item
        ? h("button", { class: "btn small ghost", onClick: () => remove(core) }, icon("trash"), "Uninstall")
        : h("button", {
            class: "btn small",
            disabled: !cores.can_install,
            title: cores.can_install ? `Download ${core} from the Libretro buildbot` : cores.install_note,
            onClick: () => install(core),
          }, icon("download"), "Install"),
    );
  };

  return h("div", { class: "card" },
    h("div", { class: "card-head" },
      h("div", { class: "grow" },
        h("h3", null, "RetroArch cores"),
        h("p", { class: "sub" }, "RetroArch launches a libretro core rather than an emulator binary. Install or remove the core for this platform."),
      ),
      h("span", { class: `chip ${preferred.length && cores.platform_core ? "ok" : "warn"}` },
        preferred.length ? (cores.platform_core || "No core") : "No core"),
    ),
    h("div", { class: "hint" }, cores.core_dirs?.[0] || "No core directory was found."),
    preferred.length
      ? h("div", null, preferred.map(rowFor))
      : h("p", { class: "sub" }, "No preferred core is registered for this platform."),
    others.length
      ? h("div", { class: "row", style: { marginTop: "10px" } },
          h("span", { class: "muted" }, "Other installed:"),
          others.slice(0, 12).map((item) => h("span", { class: "launcher-chip ready" }, item.name)))
      : null,
    !cores.can_install
      ? h("p", { class: "hint", style: { marginTop: "10px" } }, cores.install_note || "")
      : null,
  );
}

async function setEmulationEnabled(enabled) {
  try {
    const result = await api.saveConfig({ emulation: { enabled: Boolean(enabled) } });
    state.config = result.config;
    state.status = await api.status();
    state.emulation = null;
    state.platforms = null;
    state.installs = null;
    paintServerPill();
    toast(enabled ? "Emulator management is on" : "Emulator management is off", "good");
    await route();
  } catch (error) {
    toast(error.message, "bad");
  }
}

async function runEmulationInstall(emulator, method, dryRun) {
  try {
    const result = await api.emulationInstall({ emulator, method, dry_run: Boolean(dryRun) });
    const job = result.job || {};
    state.emulationJob = job;
    // A terminal install result is already reflected in the server status; do
    // not render the pre-install snapshot or the row will look stale.
    state.emulation = isEmulationJobTerminal(job) ? null : (result.emulation || state.emulation);
    if (isEmulationJobTerminal(job)) state.platforms = null;
    if (job.state === "failed") {
      toast(`${job.error?.code || "Install failed"}: ${job.error?.message || job.plan?.reason || "not applicable"}`, "bad");
    } else if (job.state === "planned") {
      toast(`Plan ready: ${job.plan?.reason || job.plan?.method || "no changes"}`, job.plan?.applicable ? "good" : "bad");
    } else {
      toast(`Install ${job.state || "queued"}: ${emulator}`, "good");
    }
    await route();
    if (job.id && !isEmulationJobTerminal(job)) {
      void pollEmulationJob(job.id);
    } else if (job.id) {
      scheduleEmulationJobDismiss(job);
    }
  } catch (error) {
    toast(error.message, "bad");
  }
}

function isEmulationJobTerminal(job) {
  return !job || ["succeeded", "failed", "cancelled", "planned"].includes(job.state);
}

function updateEmulationJobCard(job) {
  const card = document.querySelector("[data-emulation-job]");
  if (card) card.replaceWith(emulationJobCard(job, state.renderToken));
}

async function pollEmulationJob(jobId) {
  if (!jobId || state.emulationJobPoll === jobId) return;
  state.emulationJobPoll = jobId;
  try {
    while (state.emulationJobPoll === jobId) {
      await new Promise((resolve) => setTimeout(resolve, 1000));
      const result = await api.emulationJob(jobId);
      const job = result.job || {};
      if (state.emulationJob?.id !== jobId) {
        state.emulationJobPoll = null;
        return;
      }
      state.emulationJob = job;
      updateEmulationJobCard(job);
      if (!isEmulationJobTerminal(job)) continue;
      state.emulationJobPoll = null;
      state.emulation = null;
      state.platforms = null;
      if (job.state === "succeeded") {
        toast(`Installed ${job.emulator || "emulator"}`, "good");
      } else if (job.state === "failed") {
        toast(`${job.error?.code || "Install failed"}: ${job.error?.message || "not applicable"}`, "bad");
      }
      if (parseRoute().name === "emulators") await route();
      scheduleEmulationJobDismiss(job);
      return;
    }
  } catch (error) {
    state.emulationJobPoll = null;
    toast(error.message, "bad");
  }
}

function dismissEmulationJob() {
  state.emulationJob = null;
  state.emulationJobPoll = null;
  if (parseRoute().name === "emulators") void route();
}

function scheduleEmulationJobDismiss(job) {
  const jobId = job?.id;
  if (!jobId) return;
  setTimeout(() => {
    if (state.emulationJob?.id !== jobId) return;
    state.emulationJob = null;
    state.emulationJobPoll = null;
    if (parseRoute().name === "emulators") void route();
  }, 8000);
}

function emulationJobCard(job, token) {
  const terminal = isEmulationJobTerminal(job);
  const progress = Math.max(0, Math.min(100, Number(job.progress || 0)));
  return h("div", { class: "card", dataset: { emulationJob: job.id || "" } },
    h("div", { class: "card-head" },
      h("div", { class: "grow" },
        h("h3", null, `${terminal ? "Install result" : "Installing"} ${job.emulator || ""}`),
        h("p", { class: "sub" }, `${job.state || "queued"} · ${job.phase || ""} · ${job.method || job.method_id || ""}`),
      ),
      h("div", { class: "row" },
        terminal
          ? h("button", { class: "btn small ghost", onClick: dismissEmulationJob }, "Dismiss")
          : h("button", {
              class: "btn small ghost",
              onClick: async () => {
                try {
                  const result = await api.emulationJob(job.id);
                  state.emulationJob = result.job;
                  if (token === state.renderToken) await route();
                } catch (error) { toast(error.message, "bad"); }
              },
            }, icon("refresh"), "Refresh"),
      ),
    ),
    h("div", { class: "update-progress", title: `${progress}%` },
      h("i", { style: { width: `${progress}%` } })),
    job.error
      ? h("div", { class: "bios-banner" }, icon("alert"),
          h("div", { class: "txt" }, h("b", null, job.error.code || "Install failed"),
            h("div", null, job.error.message || ""), job.error.remediation ? h("div", null, job.error.remediation) : null))
      : null,
    h("div", { class: "fact wide" },
      h("div", { class: "k" }, job.state === "failed" ? "Failed at" : "Progress"),
      h("div", { class: "v" }, `${Number(job.progress || 0)}% · ${job.id || ""}`),
    ),
    job.messages?.length
      ? h("div", { class: "launcher-chips", style: { marginTop: "10px" } },
          job.messages.slice(-4).map((message) => h("span", { class: `launcher-chip ${message.level === "error" ? "dead" : message.level === "warning" ? "" : "ready"}` },
            `${message.code || message.level}: ${message.message || ""}`)))
      : null,
  );
}

function biosCard(bios) {
  const groups = bios.groups || [];
  const missing = groups.flatMap((group) => (group.files || []).filter((file) =>
    file.required && !["valid", "present_unverified"].includes(file.status)).map((file) => file.name));
  return h("div", { class: "card" },
    h("div", { class: "card-head" },
      h("div", { class: "grow" },
        h("h3", null, "BIOS and system files"),
        h("p", { class: "sub" }, `${bios.platform_name || bios.platform || ""}${bios.emulator_name ? ` · ${bios.emulator_name}` : ""} · ${bios.summary?.required_satisfied || 0}/${bios.summary?.required_groups || 0} required groups satisfied`),
      ),
      h("span", { class: `chip ${bios.ready ? "ok" : "warn"}` }, bios.ready ? "Ready" : "Needs files"),
    ),
    missing.length
      ? h("div", { class: "launcher-chips" }, missing.slice(0, 12).map((name) => h("span", { class: "launcher-chip dead" }, name)))
      : h("p", { class: "sub" }, "No required file is missing for this emulator."),
    groups.length
      ? h("div", { class: "launcher-chips", style: { marginTop: "10px" } },
          groups.map((group) => h("span", { class: `launcher-chip ${group.satisfied ? "ready" : "dead"}` }, `${group.label}: ${group.status}`)))
      : null,
  );
}

function savesCard(saves) {
  const items = saves.saves || [];
  return h("div", { class: "card" },
    h("div", { class: "card-head" },
      h("div", { class: "grow" },
        h("h3", null, "Local saves"),
        h("p", { class: "sub" }, `${saves.count || 0} save artefacts found for ${saves.platform_name || saves.platform || "this platform"} across the registered emulator locations.`),
      ),
    ),
    items.length
      ? h("div", { class: "launcher-chips" }, items.slice(0, 10).map((save) =>
          h("span", { class: "launcher-chip", title: save.path }, `${save.rom_key || save.name || "save"} · ${save.kind || "save"}`)))
      : h("p", { class: "sub" }, "No saves found yet. Launch the emulator once, then refresh."),
  );
}

function configsCard(configs) {
  const items = configs.items || [];
  return h("div", { class: "card" },
    h("div", { class: "card-head" },
      h("div", { class: "grow" },
        h("h3", null, "Named configs"),
        h("p", { class: "sub" }, "Per-OS and per-device profiles from EmuLibrary, including community submissions after approval."),
      ),
    ),
    items.length
      ? h("div", { class: "launcher-chips" }, items.slice(0, 12).map((config) =>
          h("span", { class: "launcher-chip ready", title: `${config.os_label || ""} ${config.device || ""}` },
            `${config.name}${config.device ? ` · ${config.device}` : ""}`)))
      : h("p", { class: "sub" }, "No published config matches this platform and host."),
  );
}

// ------------------------------------------------------------- settings ---

async function renderSettings(tab, token) {
  viewEl.replaceChildren(pageSkeleton({ cards: 0, rows: 6 }));
  const tabsDef = [
    ["server", "Server", "server"],
    ["emulators", "Emulators", "cart"],
    ["kiosk", "Kiosk", "settings"],
    ["platforms", "Platforms", "grid"],
    ["about", "About", "grid"],
  ];
  const def = tabsDef.some(([key]) => key === tab) ? tab : "server";
  const tabs = h("nav", { class: "tabs", "aria-label": "Settings" },
    tabsDef.map(([key, label, glyph]) =>
      h("a", { class: `tab ${def === key ? "active" : ""}`, href: `#/settings/${key}` }, icon(glyph), label)),
  );
  const body = h("div", { class: "settings-body" });
  viewEl.replaceChildren(
    h("div", { class: "page-head" },
      h("div", { class: "grow" },
        h("p", { class: "eyebrow" }, "Setup"),
        h("h1", { class: "page-title" }, "Settings"),
        h("p", { class: "page-sub" }, "Server, emulator display, kiosk mode and how RomMArcade behaves on this machine."),
      ),
      h("div", { class: "page-actions" },
        h("button", {
          class: "btn",
          onClick: startSetup,
          title: "Reopen the first-run wizard for the server, sign-in and game folders",
        }, icon("refresh"), "Run setup again"),
      ),
    ),
    h("div", { class: "settings-grid" }, tabs, body),
  );
  if (def === "server") await settingsServer(body, token);
  else if (def === "emulators") await settingsEmulators(body, token);
  else if (def === "kiosk") await settingsKiosk(body, token);
  else if (def === "platforms") await settingsPlatforms(body, token);
  else settingsAbout(body);
}

async function settingsServer(body, token) {
  const cfg = state.config || (await api.config()).config;
  const server = state.status?.server || {};
  const activeId = cfg.active_server;
  const list = (cfg.servers || []).map((s) => h("div", { class: "server-row" },
    h("div", { class: "info" },
      h("div", { class: "name" }, s.name || hostOf(s.url)),
      h("div", { class: "url" }, s.url),
    ),
    s.id === activeId ? h("span", { class: "pillty" }, "Active") : h("button", { class: "btn small ghost", onClick: () => activateServer(s.id) }, "Use"),
    h("button", { class: "icon-btn small", title: "Remove server", "aria-label": `Remove ${s.url}`, onClick: () => removeServer(s.id) }, icon("trash")),
  ));

  const authMode = h("select", { class: "select", id: "srvAuthMode" },
    [["pair", "Pair a new token"], ["token", "Client token"], ["password", "Username & password"]].map(([v, l]) => h("option", { value: v }, l)),
  );
  const activeEntry = (cfg.servers || []).find((item) => item.id === activeId) || {};
  const existingAuth = activeEntry.auth || {};
  authMode.value = existingAuth.mode === "token" ? "token" : existingAuth.mode === "password" ? "password" : "pair";
  const urlInput = h("input", { class: "input", id: "srvUrl", placeholder: "http://192.168.86.30:7676", value: server.url || "", spellcheck: "false" });
  const nameInput = h("input", { class: "input", id: "srvName", placeholder: "Living-room RomM", value: server.name || "" });
  const tokenInput = h("input", { class: "input", id: "srvToken", type: "password", placeholder: existingAuth.has_secret ? "•••••••• stored — leave blank to keep" : "rmm_…", autocomplete: "off" });
  const userInput = h("input", { class: "input", id: "srvUser", placeholder: "james", autocomplete: "username", value: existingAuth.mode === "password" ? existingAuth.username || "" : "" });
  const passInput = h("input", { class: "input", id: "srvPass", type: "password", autocomplete: "current-password", placeholder: existingAuth.has_secret ? "•••••••• stored — leave blank to keep" : "" });
  const authFields = h("div", { class: "form-grid", id: "srvAuthFields" });
  const statusLine = h("p", { class: "hint" }, server.reachable ? `Reachable · RomM ${server.version || ""}` : (server.error || ""));
  if (server.reachable) statusLine.classList.add("good");

  function paintAuthFields() {
    const mode = authMode.value;
    authFields.replaceChildren();
    if (mode === "pair") {
      authFields.append(h("div", { class: "field span" },
        h("div", { class: "hint" }, "Save the address, then start a pairing to approve in RomM. This creates a token dedicated to RomMArcade."),
        h("button", { class: "btn", style: { marginTop: "10px" }, onClick: () => startPairFromSettings(urlInput.value, nameInput.value) }, icon("server"), "Start pairing"),
      ));
    } else if (mode === "token") {
      authFields.append(h("div", { class: "field span" }, h("label", { for: "srvToken" }, "Client token"), tokenInput,
        h("div", { class: "hint" }, "A token from RomM, Client tokens. Leave the masked value untouched to keep the stored one.")));
    } else {
      authFields.append(
        h("div", { class: "field" }, h("label", { for: "srvUser" }, "Username"), userInput),
        h("div", { class: "field" }, h("label", { for: "srvPass" }, "Password"), passInput),
      );
    }
  }
  authMode.addEventListener("change", paintAuthFields);
  paintAuthFields();

  const card = h("div", { class: "card" },
    h("div", { class: "card-head" },
      h("div", { class: "grow" }, h("h3", null, "Servers"), h("p", { class: "sub" }, "RomMArcade can keep several RomM addresses and switch between them. The active one feeds the library.")),
    ),
    list.length ? h("div", { class: "server-list" }, list) : h("p", { class: "hint", style: { marginBottom: "14px" } }, "No server yet."),
    h("div", { class: "divider" }),
    h("div", { class: "form-grid" },
      h("div", { class: "field span" }, h("label", { for: "srvUrl" }, "Server URL"), urlInput),
      h("div", { class: "field" }, h("label", { for: "srvName" }, "Display name"), nameInput),
      h("div", { class: "field" }, h("label", { for: "srvAuthMode" }, "Authentication"), authMode),
      h("div", { class: "field span" }, authFields),
    ),
    statusLine,
    h("div", { class: "row end", style: { marginTop: "16px" } },
      h("button", { class: "btn", onClick: () => testFromSettings(urlInput.value, statusLine) }, icon("refresh"), "Test"),
      h("button", { class: "btn primary", onClick: () => saveServerFromSettings(urlInput.value, nameInput.value, authMode.value, { token: tokenInput.value, username: userInput.value, password: passInput.value }) }, icon("check"), "Save server"),
    ),
  );
  body.append(card);
}

async function activateServer(id) {
  try {
    const result = await api.activateServer(id);
    state.status = await api.status();
    clearClientCaches();
    state.config = (await api.config()).config;
    paintServerPill();
    toast(`Now using ${result.server.name || hostOf(result.server.url)}`, "good");
    route();
  } catch (error) { toast(error.message, "bad"); }
}

async function removeServer(id) {
  if (!confirm("Remove this server from RomMArcade? Installed games stay on disk.")) return;
  try {
    await api.removeServer(id);
    state.config = (await api.config()).config;
    state.status = await api.status();
    clearClientCaches();
    paintServerPill();
    route();
  } catch (error) { toast(error.message, "bad"); }
}

async function saveServerFromSettings(url, name, mode, secrets) {
  try {
    let auth;
    if (mode === "token" && secrets.token) auth = { mode: "token", token: secrets.token };
    else if (mode === "password" && secrets.username && secrets.password) auth = { mode: "password", username: secrets.username, password: secrets.password };
    else if (mode === "pair") auth = undefined;
    else auth = undefined; // blank secret: keep the stored auth untouched
    if (mode === "pair") {
      const cfg = await api.saveConfig({ server: { url, name } });
      state.config = cfg.config;
      await startPairFromSettings(url, name);
      return;
    }
    const result = await api.saveConfig(auth ? { server: { url, name, auth } } : { server: { url, name } });
    state.config = result.config;
    state.status = await api.status();
    state.platforms = null;
    state.installs = null;
    paintServerPill();
    toast("Server saved", "good");
    route();
  } catch (error) { toast(error.message, "bad"); }
}

async function startPairFromSettings(url, name) {
  if (!url) { toast("Enter a server URL first", "bad"); return; }
  try {
    const pair = await api.pairStart({ url, name });
    const sheet = h("div", { class: "sheet" },
      h("h2", null, "Pair with RomM"),
      h("p", null, "Open this address in RomM and approve the device. RomMArcade receives its own token."),
      h("div", { class: "pair-box" },
        h("div", { class: "pair-code" }, pair.user_code),
        h("a", { class: "pair-url", href: pair.verification_url, target: "_blank", rel: "noreferrer" }, pair.verification_url),
        h("div", { class: "pair-wait" }, h("span", { class: "spinner" }), "Waiting for approval…"),
      ),
      h("div", { class: "row end" }, h("button", { class: "btn ghost", onClick: closeModal }, "Later")),
    );
    const close = openModal(sheet);
    const started = Date.now();
    const poll = async () => {
      try {
        const result = await api.pairPoll({ device_code: pair.device_code });
        if (result.status === "approved") {
          state.config = (await api.config()).config;
          state.status = await api.status();
          state.platforms = null;
          state.installs = null;
          paintServerPill();
          close();
          toast(`Paired as ${result.user?.username || "a RomM user"}`, "good");
          route();
          return;
        }
        if (["denied", "expired"].includes(result.status)) {
          close();
          toast(result.status === "denied" ? "Pairing was denied in RomM" : "The pairing code expired", "bad");
          return;
        }
      } catch (error) { /* keep waiting */ }
      if (Date.now() - started < (Number(pair.expires_in) || 600) * 1000 && !document.getElementById("modal").hidden) {
        setTimeout(poll, Math.max(3, Number(pair.interval) || 5) * 1000);
      }
    };
    setTimeout(poll, Math.max(3, Number(pair.interval) || 5) * 1000);
  } catch (error) { toast(error.message, "bad"); }
}

async function testFromSettings(url, statusLine) {
  statusLine.className = "hint";
  statusLine.textContent = "Testing…";
  try {
    const result = await api.testServer({ url });
    statusLine.textContent = `Reachable · RomM ${result.server.version || ""}${result.server.user ? " · " + result.server.user.username : ""}`;
    statusLine.classList.add("good");
  } catch (error) {
    statusLine.textContent = error.message;
    statusLine.classList.add("bad");
  }
}

async function rescanEmulator(button) {
  if (button) button.disabled = true;
  try {
    state.platforms = null;
    state.emulation = null;
    state.emulatorUpdates = null;
    state.status = await api.status();
    toast("Emulator scan refreshed", "good");
    route();
  } catch (error) {
    toast(error.message, "bad");
  } finally {
    if (button) button.disabled = false;
  }
}

function fullscreenCard(platforms) {
  const table = { ...((state.config?.launch || {}).fullscreen || {}) };
  const seen = new Map();
  for (const platform of platforms || []) {
    const local = platform.local || {};
    // Every emulator this platform can use, not only the one picked now: the
    // fullscreen switch belongs to the emulator, and choosing another one must
    // not hide its row (or invent a second one under the same name).
    const rows = Array.isArray(local.emulators) && local.emulators.length
      ? local.emulators
      : [{ id: local.launcher, name: local.launcher_name, fullscreen_flag: local.fullscreen_flag }];
    for (const row of rows) {
      const id = String(row.id || "").trim();
      if (!id || seen.has(id)) continue;
      seen.set(id, {
        id,
        name: row.name || id,
        flag: row.fullscreen_flag !== undefined ? Boolean(row.fullscreen_flag) : Boolean(local.fullscreen_flag),
      });
    }
  }
  const emulators = [...seen.values()].sort((a, b) => a.name.localeCompare(b.name));
  const rows = emulators.map((emulator) => {
    const box = h("input", { type: "checkbox" });
    box.checked = table[emulator.id] !== false;
    box.addEventListener("change", async () => {
      table[emulator.id] = box.checked;
      try {
        const result = await api.saveConfig({ launch: { fullscreen: { ...table } } });
        state.config = result.config;
        toast(`${emulator.name} opens ${box.checked ? "fullscreen" : "in a window"}`, "good");
      } catch (error) {
        box.checked = !box.checked;
        toast(error.message, "bad");
      }
    });
    return h("label", { class: "plat-row" },
      h("div", { class: "grow" },
        h("div", { class: "nm" }, emulator.name),
        h("div", { class: "sub" }, emulator.flag
          ? "Asked for fullscreen on launch"
          : "No fullscreen option, so it keeps its own window"),
      ),
      h("span", { class: "plat-toggle" }, box, "Fullscreen"),
    );
  });
  return h("div", { class: "card" },
    h("div", { class: "card-head" },
      h("div", { class: "grow" },
        h("h3", null, "Fullscreen"),
        h("p", { class: "sub" }, "Every emulator opens fullscreen unless you turn it off here. The flag goes to the emulator itself, so the game never starts in a window."),
      ),
    ),
    emulators.length
      ? h("div", { class: "plat-list", style: { marginTop: "12px" } }, rows)
      : h("p", { class: "note" }, "No launcher is mapped yet."),
  );
}

async function settingsEmulators(body, token) {
  let platforms = [];
  let displays = { displays: [], source: "none", current: "" };
  try { platforms = await getPlatforms(); } catch { platforms = []; }
  try { displays = await api.displays(); } catch { /* the list stays empty */ }
  if (token !== state.renderToken) return;
  const emulation = state.status?.emulation || {};
  const lib = emulation.emulibrary || {};
  const emuCard = h("div", { class: "card" },
    h("div", { class: "card-head" },
      h("div", { class: "grow" },
        h("h3", null, "Emulators"),
        h("p", { class: "sub" }, "EmuLibrary owns emulator inventory, installs, BIOS, saves, game folders and launching."),
      ),
      h("a", { class: "btn small", href: "#/emulators" }, icon("cart"), "Open Emulators"),
    ),
    lib.available
      ? h("div", { class: "emu-status" },
          h("div", { class: "glyph" }, icon("cart")),
          h("div", { class: "txt" },
            h("div", { class: "t" }, `EmuLibrary ${lib.version || ""}`),
            h("div", { class: "s" }, `${lib.layout?.preset ? `Layout ${lib.layout.preset} · ` : ""}${lib.layout?.roms_root || "No layout yet"}`),
          ),
          h("span", { class: "badge local" }, "Ready"),
        )
      : h("div", { class: "bios-banner" }, icon("alert"),
          h("div", { class: "txt" }, h("b", null, "EmuLibrary is not installed."),
            h("div", null, lib.error || "Set EMULIBRARY_PATH to a checkout, or install the package."))),
  );

  const currentDisplay = displays.current || state.config?.launch?.display || "";
  const displaySelect = h("select", { class: "select", id: "launchDisplay", "aria-label": "Display for game windows" },
    h("option", { value: "" }, "Automatic — the emulator decides"),
    (displays.displays || []).map((entry) => h("option", {
      value: entry.name,
      selected: entry.name === currentDisplay,
    }, `${entry.label || entry.name}${entry.primary ? " · primary" : ""}${entry.width ? ` · ${entry.width}×${entry.height}` : ""}`)),
  );
  if (currentDisplay && !(displays.displays || []).some((entry) => entry.name === currentDisplay)) {
    displaySelect.prepend(h("option", { value: currentDisplay, selected: true }, `${currentDisplay} (not connected)`));
  }
  displaySelect.addEventListener("change", async () => {
    displaySelect.disabled = true;
    try {
      await api.saveConfig({ launch: { display: displaySelect.value } });
      state.config = (await api.config()).config;
      toast(displaySelect.value ? `New games are asked to open on ${displaySelect.value}` : "Games use the emulator's own display", "good");
    } catch (error) { toast(error.message, "bad"); }
    finally { displaySelect.disabled = false; }
  });

  const playbackCard = h("div", { class: "card" },
    h("div", { class: "card-head" },
      h("div", { class: "grow" },
        h("h3", null, "Game display"),
        h("p", { class: "sub" }, "Which monitor a game should open on. One setting for every system."),
      ),
    ),
    h("div", { class: "form-grid" },
      h("div", { class: "field span" },
        h("label", { for: "launchDisplay" }, "Display"),
        displaySelect,
        h("div", { class: "hint" },
          (displays.displays || []).length
            ? "RetroArch is asked for this monitor, SDL-based emulators get the display hint, and Ryujinx's window is placed on it before launch. The desktop compositor still owns the final placement, so on Wayland an emulator can open where it likes."
            : "No displays were reported. A headless service (`rommarcade serve` on another machine) cannot see this screen's monitors."),
      ),
    ),
  );
  const statesOn = state.config?.save_sync?.states_enabled !== false;
  const statesButton = h("button", { class: "btn small" }, statesOn ? "Turn off" : "Turn on");
  statesButton.addEventListener("click", async () => {
    statesButton.disabled = true;
    try {
      const result = await api.saveConfig({ save_sync: { states_enabled: !statesOn } });
      state.config = result.config;
      toast(statesOn ? "Save-state tab hidden" : "Save-state tab shown", "good");
      route();
    } catch (error) {
      toast(error.message, "bad");
      statesButton.disabled = false;
    }
  });
  const statesCard = h("div", { class: "card" },
    h("div", { class: "card-head" },
      h("div", { class: "grow" },
        h("h3", null, "Save states"),
        h("p", { class: "sub" },
          "Show save-state management on game pages. Turning it off hides the States tab and leaves every state file untouched."),
      ),
      statesButton,
    ),
  );

  body.append(emuCard, playbackCard, fullscreenCard(platforms), statesCard);
}
function settingsAbout(body) {
  const link = (href, label) => h("a", { class: "btn small", href, target: "_blank", rel: "noreferrer" }, label, icon("external"));
  body.append(
    updateCard(),
    h("div", { class: "card" },
      h("div", { class: "card-head" },
        h("div", { class: "grow" }, h("h3", null, "RomMArcade"), h("p", { class: "sub" }, state.status?.tagline || "Your RomM library, in an arcade shell.")),
      ),
      h("div", { class: "facts" },
        fact("Version", state.status?.version || "—"),
        fact("Server", state.status?.server?.url || "Not configured"),
        fact("Emulators", state.status?.emulation?.emulibrary?.version
          ? `EmuLibrary ${state.status.emulation.emulibrary.version}` : "EmuLibrary unavailable"),
        fact("Data", "/.local/share/rommarcade", "", true),
      ),
      h("div", { class: "row", style: { marginTop: "16px" } },
        link("https://github.com/jkoehler11/RomMArcade", "Source"),
        h("button", { class: "btn small", onClick: () => showLog() }, icon("folder"), "Service log"),
        h("button", { class: "btn small", onClick: () => showDeeplinkHelp() }, icon("external"), "URL scheme"),
      ),
    ),
    h("div", { class: "card" },
      h("h3", null, "How the pieces fit"),
      h("p", { class: "sub", style: { marginTop: "8px", lineHeight: "1.65" } },
        "RomMArcade is a local service and this web UI. It reads your RomM library over HTTP, installs games into the active provider's folders, and launches through that provider. Saves, BIOS and emulator settings stay with the provider, not RomMArcade."),
    ),
  );
}

async function showLog() {
  try {
    const data = await api.log(250);
    openModal(h("div", { class: "sheet" },
      h("h2", null, "Service log"),
      h("pre", { class: "mono", style: { fontSize: "10.5px", lineHeight: "1.5", color: "var(--muted)", whiteSpace: "pre-wrap", maxHeight: "60vh", overflow: "auto" } }, (data.lines || []).join("\n") || "Empty."),
      h("div", { class: "row end" }, h("button", { class: "btn", onClick: closeModal }, "Close")),
    ));
  } catch (error) { toast(error.message, "bad"); }
}

function showDeeplinkHelp() {
  openModal(h("div", { class: "sheet" },
    h("h2", null, "rommarcade:// links"),
    h("p", null, "Registering the URL handler lets RomM, a desktop shortcut or a script open a game here. The service consumes the target once, so a reload does not navigate again."),
    h("pre", { class: "mono", style: { padding: "12px", background: "#0a0d1a", border: "1px solid var(--line)", borderRadius: "9px", fontSize: "11px", whiteSpace: "pre-wrap" } },
      "rommarcade://open?rom=168&platform=nes&name=1942\nrommarcade://open?rom=168&play=1"),
    h("p", { class: "hint" }, "Install the handler with packaging/rommarcade-open and packaging/rommarcade-url.desktop, then approve the button in RomM."),
    h("div", { class: "row end" }, h("button", { class: "btn", onClick: closeModal }, "Close")),
  ));
}

// ---------------------------------------------------------------- utils ---
function hostOf(url) {
  try { return new URL(url).host; } catch { return url || ""; }
}


// ---------------------------------------------------- settings: kiosk -----
function kioskCard() {
  const kiosk = state.status?.kiosk || {};
  const card = h("div", { class: "card" });
  const paint = async () => {
    state.status = await api.status();
    const now = state.status?.kiosk || {};
    card.replaceChildren(...kioskCardBody(now));
  };
  card.replaceChildren(...kioskCardBody(kiosk));
  card.dataset.paint = "kiosk";
  card._paint = paint;
  return card;
}

function kioskCardBody(kiosk) {
  const parts = [
    h("div", { class: "card-head" },
      h("div", { class: "grow" },
        h("h3", null, "Kiosk mode"),
        h("p", { class: "sub" }, kiosk.enabled
          ? "On: only the platform wall and Play. Changing anything needs the PIN."
          : "Off: the full app. Turning it on locks this machine to the game shelf."),
      ),
      kiosk.enabled ? h("span", { class: "chip ok" }, "On") : h("span", { class: "chip" }, "Off"),
    ),
    h("p", { class: "hint" },
      "Kiosk mode is a front-door lock for a cabinet: the PIN turns it off and exits it. "
      + "It is not a security boundary — anyone with this computer's files can still edit the config."),
  ];

  if (!kiosk.enabled) {
    parts.push(h("div", { class: "row", style: { marginTop: "14px", gap: "10px", flexWrap: "wrap" } },
      h("button", {
        class: "btn primary",
        onClick: () => openPinDialog({
          title: kiosk.has_pin ? "Set a new kiosk PIN" : "Choose a kiosk PIN",
          note: "Four digits. Write it down: it is the only way out of kiosk mode.",
          onSubmit: async (pin) => {
            if (kiosk.has_pin) await api.kioskUnlock(pin);
            await api.kioskSetPin(kiosk.has_pin ? pin : "", pin);
            await repaintKioskSettings();
            toast("Kiosk PIN saved", "good");
          },
        }),
      }, icon("settings"), kiosk.has_pin ? "Change PIN" : "Set a 4-digit PIN"),
      kiosk.has_pin
        ? h("button", {
          class: "btn",
          onClick: () => openPinDialog({
            title: "Turn on kiosk mode",
            note: "Enter the PIN to confirm. This window becomes fullscreen and locked.",
            onSubmit: async (pin) => {
              await api.kioskUnlock(pin);    // prove it is the existing PIN
              await api.kioskEnable(pin);
              await repaintKioskSettings();
              toast("Kiosk mode is on — the Exit button needs the PIN", "good");
              toCabinet();
            },
          }),
        }, icon("play"), "Turn on kiosk mode")
        : null,
    ));
    if (!kiosk.has_pin) {
      parts.push(h("p", { class: "note" }, "Kiosk mode cannot be turned on without a PIN."));
    }
  } else {
    parts.push(h("div", { class: "row", style: { marginTop: "14px", gap: "10px", flexWrap: "wrap" } },
      h("button", { class: "btn", onClick: () => location.assign("/kiosk") }, icon("play"), "Open the cabinet view"),
      h("button", {
        class: "btn ghost",
        onClick: () => openPinDialog({
          title: "Turn off kiosk mode",
          note: "Enter the PIN to unlock this machine.",
          onSubmit: async (pin) => {
            await api.kioskDisable(pin);
            await repaintKioskSettings();
            toast("Kiosk mode is off", "good");
          },
        }),
      }, icon("close"), "Turn off (PIN)"),
    ));
  }
  return parts;
}

async function repaintKioskSettings() {
  const card = document.querySelector('[data-paint="kiosk"]');
  if (!card) return;
  state.status = await api.status();
  card.replaceChildren(...kioskCardBody(state.status?.kiosk || {}));
}

async function settingsKiosk(body, token) {
  const cfg = state.config || (await api.config()).config;
  const kiosk = state.status?.kiosk || {};
  let all = [];
  try { all = (await api.platformsAll({ quiet: true })).platforms || []; } catch { all = []; }
  if (token !== state.renderToken) return;

  const allow = new Set(kiosk.platforms || []);
  const rows = all.filter((p) => p.is_game_platform !== false).map((platform) => {
    const key = platform.fs_slug || platform.slug;
    const box = h("input", { type: "checkbox" });
    box.checked = allow.has(key);
    box.addEventListener("change", async () => {
      if (box.checked) allow.add(key);
      else allow.delete(key);
      await saveKioskPlatforms([...allow]);
    });
    return h("label", { class: "plat-row" },
      h("div", { class: "grow" },
        h("div", { class: "nm" }, platform.display_name || platform.name || key),
        h("div", { class: "sub" }, `${Number(platform.game_count ?? platform.rom_count) || 0} games`),
      ),
      h("span", { class: "plat-toggle" }, box, "Show"),
    );
  });

  const perf = h("select", { class: "select", id: "perfMode" },
    [["auto", "Automatic"], ["high", "Full effects"], ["low", "Fast (no blur)"]].map(([value, label]) =>
      h("option", { value }, label)),
  );
  perf.value = (cfg.ui || {}).perf || "auto";
  perf.addEventListener("change", async () => {
    const result = await api.saveConfig({ ui: { perf: perf.value } });
    state.config = result.config;
    applyDisplayMode();
  });

  const density = h("select", { class: "select", id: "densityMode" },
    [["auto", "Fit the window"], ["ten-foot", "Ten-foot (full width, larger)"]].map(([value, label]) =>
      h("option", { value }, label)),
  );
  density.value = (cfg.ui || {}).density === "ten-foot" ? "ten-foot" : "auto";
  density.addEventListener("change", async () => {
    const result = await api.saveConfig({ ui: { density: density.value } });
    state.config = result.config;
    applyDisplayMode();
  });

  const hardware = state.status?.hardware || {};
  body.append(
    kioskCard(),
    h("div", { class: "card" },
      h("div", { class: "card-head" },
        h("div", { class: "grow" },
          h("h3", null, "What the cabinet shows"),
          h("p", { class: "sub" }, kiosk.platforms?.length
            ? `${kiosk.platforms.length} platform${kiosk.platforms.length === 1 ? "" : "s"} allowed.`
            : "Every visible platform."),
        ),
      ),
      h("p", { class: "hint" }, "An empty list means every platform this device shows. Checking some makes it an allowlist."),
      rows.length ? h("div", { class: "plat-list", style: { marginTop: "14px" } }, rows) : h("p", { class: "note" }, "No platforms yet."),
    ),
    h("div", { class: "card" },
      h("div", { class: "card-head" }, h("div", { class: "grow" },
        h("h3", null, "Display"),
        h("p", { class: "sub" }, `This machine reads as ${hardware.label || hardware.tier || "desktop"}.`),
      )),
      h("div", { class: "form-grid", style: { marginTop: "10px" } },
        h("div", { class: "field" }, h("label", { for: "perfMode" }, "Effects"), perf,
          h("div", { class: "hint" }, "Fast mode drops the blurred panels and the gradient backdrop: the first things that stutter on a Pi.")),
        h("div", { class: "field" }, h("label", { for: "densityMode" }, "Layout"), density),
      ),
      h("div", { class: "row", style: { marginTop: "12px" } },
        h("button", {
          class: "btn small",
          onClick: () => toggleFullscreen(),
          title: "F11",
        }, "Toggle fullscreen"),
      ),
    ),
  );
}

async function saveKioskPlatforms(slugs) {
  try {
    const result = await api.saveConfig({ kiosk: { platforms: slugs } });
    state.config = result.config;
    state.status = await api.status();
    state.platforms = null;
    state.cache.library = null;
    toast(slugs.length ? `Cabinet shows ${slugs.length} platform${slugs.length === 1 ? "" : "s"}` : "Cabinet shows every platform", "good");
  } catch (error) {
    toast(error.message, "bad");
  }
}

// ------------------------------------------------- settings: platforms ----
async function settingsPlatforms(body, token) {
  const hardware = state.status?.hardware || {};
  let all = [];
  try {
    all = (await api.platformsAll({ quiet: true })).platforms || [];
  } catch (error) {
    if (token !== state.renderToken) return;
    body.append(h("div", { class: "card" },
      h("h3", null, "Platforms"),
      h("p", { class: "sub" }, error.status === 403
        ? "Kiosk mode is on. Enter the PIN from the Kiosk tab to change what this cabinet shows."
        : (error.message || "The platform list could not be read.")),
    ));
    return;
  }
  if (token !== state.renderToken) return;

  const hidden = new Set((state.config?.platforms?.hidden) || []);
  const rows = all.filter((p) => p.is_game_platform !== false).map((platform) => {
    const key = platform.fs_slug || platform.slug;
    const box = h("input", { type: "checkbox" });
    box.checked = !hidden.has(key);
    const row = h("label", { class: `plat-row ${hidden.has(key) ? "hidden-now" : ""}` },
      h("div", { class: "grow" },
        h("div", { class: "nm" }, platform.display_name || platform.name || key),
        h("div", { class: "sub" },
          `${Number(platform.game_count ?? platform.rom_count) || 0} games`
          + (platform.local?.installed_count ? ` · ${platform.local.installed_count} installed` : "")
          + (platform.too_heavy ? " · likely too heavy for this device" : ""),
        ),
      ),
      h("span", { class: "plat-toggle" }, box, "Show"),
    );
    box.addEventListener("change", async () => {
      if (box.checked) hidden.delete(key);
      else hidden.add(key);
      row.classList.toggle("hidden-now", hidden.has(key));
      await saveHiddenPlatforms([...hidden]);
    });
    return row;
  });

  const heavy = all.filter((p) => p.too_heavy && !hidden.has(p.fs_slug || p.slug));
  body.append(
    h("div", { class: "card" },
      h("div", { class: "card-head" },
        h("div", { class: "grow" },
          h("h3", null, "Platforms on this device"),
          h("p", { class: "sub" }, `${hidden.size} hidden · ${all.length - hidden.size} shown on ${hardware.label || hardware.tier || "this device"}.`),
        ),
        heavy.length
          ? h("button", {
            class: "btn small",
            onClick: async () => {
              for (const platform of heavy) hidden.add(platform.fs_slug || platform.slug);
              await saveHiddenPlatforms([...hidden]);
              await route();
            },
          }, icon("download"), `Hide ${heavy.length} that look too heavy`)
          : null,
      ),
      h("p", { class: "hint" },
        "Hiding a platform removes it from every shelf here, including search and Continue playing. "
        + "Nothing is deleted, and the games are still in RomM."),
      rows.length ? h("div", { class: "plat-list", style: { marginTop: "14px" } }, rows) : h("p", { class: "note" }, "No platforms yet."),
    ),
    h("div", { class: "card" },
      h("h3", null, "Hardware profile"),
      h("p", { class: "sub" }, `Detected: ${hardware.detected || "unknown"} · in use: ${hardware.tier || "desktop"}.`),
      h("p", { class: "hint" },
        "The suggestion above comes from a table of what RetroArch cores manage on each device. "
        + "It is a guess with a checkbox: nothing is hidden until you confirm it."),
    ),
  );
}

async function saveHiddenPlatforms(slugs) {
  try {
    const result = await api.saveConfig({ platforms: { hidden: slugs } });
    state.config = result.config;
    state.platforms = null;
    state.cache.library = null;
    toast(slugs.length ? `${slugs.length} platform${slugs.length === 1 ? "" : "s"} hidden` : "Every platform is shown", "good");
  } catch (error) {
    toast(error.message, "bad");
  }
}

boot();
