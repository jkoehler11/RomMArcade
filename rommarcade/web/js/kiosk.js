// The cabinet page: a wall of platforms, a wall of covers, and Play.
//
// This file is the whole front end of a kiosk. It loads api.js and ui.js and
// nothing else — app.js (the library, the settings, the tray) never runs on a
// cabinet, which is most of the reason a Pi can be slow. If the web stack ever
// fails the cabinet test, this is the one file a QML rewrite would replace.
import { api } from "./api.js";
import { h, icon, toast, coverImage, platformArt, fmtBytes } from "./ui.js";
import { openPinDialog } from "./pin.js";

const viewEl = document.getElementById("view");
const status = { kiosk: null, platforms: null, busy: false, renderToken: 0 };

// --------------------------------------------------------------- routing ---
// One hash, two shapes: `#` is the wall, `#<platform>` is a shelf. A RomM Play
// press from a phone arrives as `#rom=<id>` and starts the game directly.
function readRoute() {
  const raw = (location.hash || "").replace(/^#/, "");
  if (!raw) return { slug: "" };
  if (raw.startsWith("rom=")) return { slug: "", rom: Number(raw.slice(4)) };
  if (raw.startsWith("platform=")) return { slug: decodeURIComponent(raw.slice(9)) };
  return { slug: decodeURIComponent(raw) };
}

function go(slug = "") {
  const next = slug ? `#${encodeURIComponent(slug)}` : "#";
  if (location.hash === next) void render();
  else location.hash = next;
}

// ----------------------------------------------------------------- chrome ---
function clockText() {
  return new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function head(title, subtitle) {
  return h("div", { class: "kiosk-head" },
    h("div", { class: "grow" },
      h("p", { class: "eyebrow" }, "RomMArcade"),
      h("h1", { class: "page-title" }, title),
      subtitle ? h("p", { class: "page-sub" }, subtitle) : null,
    ),
    h("span", { class: "clock" }, clockText()),
    h("button", {
      class: "btn ghost",
      title: "Leave kiosk mode (PIN)",
      onClick: () => requestExit(),
    }, icon("close"), "Exit"),
  );
}

function empty(title = "No platforms are shown on this cabinet.", hint = "An operator can add some in Settings, Platforms.") {
  return h("div", { class: "kiosk-empty" },
    h("p", { class: "page-sub" }, title),
    h("p", { class: "hint" }, hint),
  );
}

// ---------------------------------------------------------------- render ---
async function platforms() {
  if (!status.platforms) {
    const data = await api.platforms();
    status.platforms = data.platforms || [];
  }
  return status.platforms;
}

async function render() {
  const token = ++status.renderToken;
  const route = readRoute();
  if (route.rom) {
    await openRom(route.rom, token);
    return;
  }
  let list = [];
  try {
    list = await platforms();
  } catch (error) {
    if (token !== status.renderToken) return;
    viewEl.replaceChildren(h("div", { class: "kiosk-shell" },
      head("RomMArcade"),
      h("p", { class: "page-sub" }, error.message || "The library could not be read."),
    ));
    return;
  }
  if (token !== status.renderToken) return;

  // A cabinet cannot install anything, so the wall is what can actually be
  // played: a platform with nothing installed is a dead end, not a shelf. The
  // game count matters too — RomM lists alias rows for one console (`dc` and
  // `dreamcast`) and an empty one would open an empty shelf.
  const playable = list.filter((item) =>
    item.is_game_platform !== false
    && Number(item.game_count ?? item.rom_count) > 0
    && Number(item.local?.installed_count) > 0,
  );

  if (!route.slug) {
    const tiles = playable.map((item) => {
      const key = item.fs_slug || item.slug;
      const ready = Number(item.local?.installed_count) || 0;
      return h("button", {
        class: "kiosk-tile",
        "data-kiosk-item": "",
        onClick: () => go(key),
      },
        platformArt(item),
        h("span", { class: "n" }, item.display_name || item.name || key),
        h("span", { class: "c" }, `${ready} ready to play`),
      );
    });
    viewEl.replaceChildren(h("div", { class: "kiosk-shell" },
      head("Choose a platform",
        playable.length ? `${playable.length} platform${playable.length === 1 ? "" : "s"} with games ready` : ""),
      tiles.length ? h("div", { class: "kiosk-wall" }, tiles) : empty(
        "This cabinet has no games installed yet.",
        "An operator can install them from the library, or turn kiosk mode off and do it here."),
    ));
    focusFirst();
    return;
  }

  const platform = list.find((item) => (item.fs_slug || item.slug) === route.slug || item.slug === route.slug);
  if (!platform) {
    go("");
    return;
  }
  let data = null;
  try {
    data = await api.roms({ platform: platform.fs_slug || platform.slug, limit: 150, sort: "name" });
  } catch (error) {
    if (token !== status.renderToken) return;
    viewEl.replaceChildren(h("div", { class: "kiosk-shell" },
      head(platform.display_name || route.slug),
      h("p", { class: "page-sub" }, error.message || "That shelf could not be read."),
    ));
    return;
  }
  if (token !== status.renderToken) return;

  // Only what is on this machine: an uninstalled cover is a button that can only
  // apologise.
  const ready = (data.items || []).filter((rom) => rom.installed);
  const cards = ready.map((rom) => h("button", {
    class: "kiosk-card",
    "data-kiosk-item": "",
    onClick: () => launch(rom),
    title: `Play ${rom.name}`,
  },
    coverImage(rom, { size: "large", loading: "lazy" }),
    h("span", { class: "n" }, rom.name),
    h("span", { class: "s" }, rom.size ? fmtBytes(rom.size) : "Ready to play"),
  ));
  viewEl.replaceChildren(h("div", { class: "kiosk-shell" },
    head(platform.display_name || platform.name || route.slug, `${cards.length} ready to play`),
    h("div", { class: "row", style: { marginBottom: "6px" } },
      h("button", { class: "btn small ghost", onClick: () => go("") }, "← All platforms"),
    ),
    cards.length ? h("div", { class: "kiosk-grid" }, cards) : empty(
      "Nothing from this platform is installed.",
      "Pick another platform, or let an operator install a game from the library."),
  ));
  focusFirst();
}

// ------------------------------------------------------------------ play ---
async function launch(rom) {
  if (status.busy) return;
  if (!rom.installed) {
    toast(`${rom.name} is not installed — an operator can install it from the library.`, "bad", 6000);
    return;
  }
  status.busy = true;
  try {
    // A cabinet has no one to answer an update prompt: it plays the build that
    // is installed, and the operator updates from the main window.
    const result = await api.play(rom.id, false, true);
    const label = result.core ? `${result.launcher} (${result.core})` : (result.launcher || "the emulator");
    toast(`Launching ${label}`, "good");
  } catch (error) {
    // The service watches the first seconds of a launch, so this is where an
    // emulator that died on startup says so. A cabinet shows the verdict, not
    // the argv: the full child output is in <data>/launcher.log.
    toast(firstLine(error.message), "bad", 8000);
  } finally {
    status.busy = false;
  }
}

// A failure can carry the whole launcher output, argv included. A customer wants
// the verdict, not the command: keep the first sentence, and only that.
function firstLine(text, limit = 180) {
  const line = String(text || "").split("\n")[0].replace(/\s+/g, " ").trim();
  const stop = line.indexOf(". ");
  const verdict = stop > 20 ? line.slice(0, stop + 1) : line;
  return verdict.length > limit ? verdict.slice(0, limit - 1) + "…" : verdict;
}

// A RomM Play press from a phone lands here with a rom id.
async function openRom(romId, token) {
  let rom = null;
  try {
    // The detail route answers with an envelope: { rom, saves, ... }.
    rom = (await api.rom(romId, { quiet: true })).rom || null;
  } catch {
    rom = null;   // 404: a platform this cabinet does not show
  }
  if (token !== status.renderToken) return;
  go("");
  if (!rom) {
    toast(`ROM ${romId} is not on this cabinet`, "bad", 6000);
    return;
  }
  if (!rom.installed) {
    toast(`${rom.name} is not installed — an operator can install it from the library.`, "bad", 6000);
    return;
  }
  await launch(rom);
}

// ----------------------------------------------------------------- input ---
// A grid cannot be driven by tab order, and a cabinet has four directions and
// two buttons. Nearest-neighbour on measured rects is enough and needs no
// library.
function items() {
  return Array.from(document.querySelectorAll("[data-kiosk-item]"))
    .filter((el) => el.offsetParent !== null);
}

function focusFirst() {
  const list = items();
  if (list.length) list[0].focus({ preventScroll: true });
}

function move(direction) {
  const list = items();
  if (!list.length) return;
  const index = list.indexOf(document.activeElement);
  if (index < 0) { focusFirst(); return; }
  const from = list[index].getBoundingClientRect();
  const origin = { x: from.left + from.width / 2, y: from.top + from.height / 2 };
  let best = -1;
  let bestScore = Infinity;
  list.forEach((el, i) => {
    if (i === index) return;
    const box = el.getBoundingClientRect();
    const dx = box.left + box.width / 2 - origin.x;
    const dy = box.top + box.height / 2 - origin.y;
    const primary = direction === "left" ? -dx : direction === "right" ? dx : direction === "up" ? -dy : dy;
    if (primary <= 4) return;
    const cross = direction === "left" || direction === "right" ? Math.abs(dy) : Math.abs(dx);
    const score = primary + cross * 1.6;
    if (score < bestScore) { bestScore = score; best = i; }
  });
  if (best >= 0) list[best].focus({ preventScroll: false });
}

const KEYS = { ArrowLeft: "left", ArrowRight: "right", ArrowUp: "up", ArrowDown: "down" };
let padState = {};

function modalOpen() {
  return document.getElementById("modal").hidden === false;
}

let idleTimer = null;

function touch() {
  clearTimeout(idleTimer);
  if (modalOpen()) return;
  const seconds = Number(status.kiosk?.idle_seconds) || 0;
  if (seconds <= 0) return;
  idleTimer = setTimeout(() => {
    if (!modalOpen() && readRoute().slug) go("");   // back to the wall
  }, seconds * 1000);
}

async function toggleWindowFullscreen() {
  try {
    const result = await api.windowFullscreen();
    if (result && result.supported === false) {
      // A browser tab: the browser owns F11 there.
      if (document.fullscreenElement) await document.exitFullscreen();
      else await document.documentElement.requestFullscreen();
    }
  } catch (error) {
    if (error.status !== 409) toast(error.message, "bad");
  }
}

function installInput() {
  for (const type of ["pointerdown", "wheel", "touchstart"]) {
    document.addEventListener(type, touch, { passive: true });
  }
  document.addEventListener("keydown", (event) => {
    if (modalOpen()) return;
    touch();
    if (event.key === "F11") {
      event.preventDefault();
      void toggleWindowFullscreen();
      return;
    }
    if (event.altKey && event.ctrlKey && event.shiftKey && event.key.toLowerCase() === "q") {
      event.preventDefault();
      requestExit();
      return;
    }
    const direction = KEYS[event.key];
    if (direction) {
      event.preventDefault();
      move(direction);
      return;
    }
    if (event.key === "Escape" || event.key === "Backspace") {
      if (readRoute().slug) {
        event.preventDefault();
        go("");
      }
    }
  }, true);

  const poll = () => {
    const pads = navigator.getGamepads ? navigator.getGamepads() : [];
    for (const pad of pads) {
      if (!pad) continue;
      const axisX = pad.axes[0] || 0;
      const axisY = pad.axes[1] || 0;
      const pressed = (i) => Boolean(pad.buttons[i]?.pressed);
      const fire = (name, active) => {
        if (active && !padState[name]) {
          if (name === "up") move("up");
          else if (name === "down") move("down");
          else if (name === "left") move("left");
          else if (name === "right") move("right");
          else if (name === "a") document.activeElement?.click?.();
          else if (name === "b" && readRoute().slug) go("");
          else if (name === "exit") requestExit();
        }
        padState[name] = active;
      };
      if (Math.abs(axisX) > 0.2 || Math.abs(axisY) > 0.2 || pad.buttons.some((b) => b.pressed)) touch();
      fire("left", axisX < -0.6 || pressed(14));
      fire("right", axisX > 0.6 || pressed(15));
      fire("up", axisY < -0.6 || pressed(12));
      fire("down", axisY > 0.6 || pressed(13));
      fire("a", pressed(0));
      fire("b", pressed(1));
      fire("exit", pressed(8) && pressed(9));
    }
    requestAnimationFrame(poll);
  };
  requestAnimationFrame(poll);
}

// ------------------------------------------------------------------ exit ---
function requestExit() {
  openPinDialog({
    title: "Leave kiosk mode",
    note: "Enter the PIN to turn kiosk mode off on this machine.",
    onSubmit: async (pin) => {
      await api.kioskDisable(pin);
      location.replace("/");
    },
  });
}

// ------------------------------------------------------------------ boot ---
function applyDisplayMode(config) {
  const ui = (config || {}).ui || {};
  const cores = Number(navigator.hardwareConcurrency || 8);
  const low = cores <= 4 || /arm|aarch64|raspberry/i.test(navigator.userAgent || "");
  document.documentElement.dataset.perf = ui.perf === "low" || ui.perf === "high" ? ui.perf : (low ? "low" : "high");
  if (ui.density === "ten-foot") document.documentElement.dataset.density = "ten-foot";
  else delete document.documentElement.dataset.density;
}

// The clock is the one thing on screen that has to move.
setInterval(() => {
  for (const node of document.querySelectorAll(".kiosk-head .clock")) node.textContent = clockText();
}, 20000);

async function boot() {
  let payload = null;
  try {
    payload = await api.status();
  } catch (error) {
    viewEl.replaceChildren(h("div", { class: "kiosk-shell" },
      head("RomMArcade"),
      h("p", { class: "page-sub" }, error.message || "The local service is not answering."),
    ));
    return;
  }
  status.kiosk = payload.kiosk || {};
  // A cabinet with kiosk off is an ordinary app: go where the library lives.
  if (!payload.configured || !status.kiosk.enabled) {
    location.replace("/");
    return;
  }
  try { applyDisplayMode((await api.config()).config); } catch { applyDisplayMode(null); }
  installInput();
  touch();
  window.addEventListener("hashchange", () => { void render(); });
  await render();

  // An operator may install a game, or turn kiosk off, from the other window.
  setInterval(async () => {
    try {
      const next = await api.status();
      if (!next.kiosk?.enabled) { location.replace("/"); return; }
      status.kiosk = next.kiosk;
      if (!modalOpen() && !readRoute().slug) {
        status.platforms = null;          // a new install should appear
        await render();
      }
    } catch { /* the service is restarting; the next tick will say so */ }
  }, 60000);
}

void boot();
