// Tiny DOM helpers and formatting shared by every view.

export function h(tag, attrs = null, ...children) {
  const el = document.createElement(tag);
  if (attrs && typeof attrs === "object" && !(attrs instanceof Node) && !Array.isArray(attrs)) {
    for (const [key, value] of Object.entries(attrs)) {
      if (value === null || value === undefined || value === false) continue;
      if (key === "class" || key === "className") el.className = value;
      else if (key === "dataset") Object.assign(el.dataset, value);
      else if (key === "style" && typeof value === "object") Object.assign(el.style, value);
      else if (key === "html") el.innerHTML = value;
      else if (key.startsWith("on") && typeof value === "function") el.addEventListener(key.slice(2).toLowerCase(), value);
      else if (value === true) el.setAttribute(key, "");
      else el.setAttribute(key, value);
    }
  } else if (attrs !== null && attrs !== undefined) {
    children.unshift(attrs);
  }
  append(el, children);
  return el;
}

function append(el, children) {
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    el.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
}

const SVG_NS = "http://www.w3.org/2000/svg";
export function icon(name, cls = "icon") {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("class", cls);
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS(SVG_NS, "use");
  use.setAttribute("href", `#i-${name}`);
  svg.append(use);
  return svg;
}

export function fmtBytes(bytes) {
  const value = Number(bytes) || 0;
  if (value < 1024) return `${value} B`;
  const units = ["KB", "MB", "GB", "TB"];
  let n = value / 1024;
  let i = 0;
  while (n >= 1024 && i < units.length - 1) { n /= 1024; i += 1; }
  return `${n >= 10 || i === 0 ? n.toFixed(0) : n.toFixed(1)} ${units[i]}`;
}

export function fmtSpeed(bytesPerSecond) {
  if (!bytesPerSecond) return "";
  return `${fmtBytes(bytesPerSecond)}/s`;
}

export function installLabel(job) {
  if (!job) return "Installing";
  if (job.status === "extracting") return "Extracting";
  if (job.status === "queued") return "Queued";
  const pct = Math.max(0, Math.min(100, Math.round(Number(job.progress || 0) * 100)));
  return pct > 0 ? `Installing ${pct}%` : "Installing";
}

export function timeAgo(iso) {
  if (!iso) return "";
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return "";
  const seconds = Math.max(1, Math.round((Date.now() - then) / 1000));
  if (seconds < 60) return "just now";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.round(hours / 24);
  if (days < 30) return `${days}d ago`;
  return new Date(then).toLocaleDateString();
}

export function shortDate(iso) {
  if (!iso) return "";
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? "" : date.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
}

export function debounce(fn, wait = 300) {
  let timer = null;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), wait);
  };
}

export function initials(name) {
  return String(name || "?")
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((word) => word[0])
    .join("")
    .toUpperCase();
}

export function toast(message, kind = "info", timeout = 4200) {
  const root = document.getElementById("toasts");
  if (!root) return;
  const glyph = kind === "good" ? "check" : kind === "bad" ? "alert" : "cart";
  const el = h("div", { class: `toast ${kind}` },
    icon(glyph),
    h("div", { class: "msg" }, message),
    h("button", { class: "close", "aria-label": "Dismiss", onClick: () => el.remove() }, icon("close", "icon")),
  );
  root.append(el);
  setTimeout(() => el.remove(), timeout);
}

let activeClose = null;

export function openModal(node, { onClose } = {}) {
  if (activeClose) activeClose();
  const root = document.getElementById("modal");
  root.hidden = false;
  root.replaceChildren(node);
  const close = (event) => {
    if (event && event.target !== root) return;
    if (!root.hidden) {
      root.hidden = true;
      root.replaceChildren();
    }
    document.removeEventListener("keydown", onKey);
    root.removeEventListener("click", close);
    if (activeClose === close) activeClose = null;
    onClose?.();
  };
  const onKey = (event) => { if (event.key === "Escape") close(); };
  root.addEventListener("click", close);
  document.addEventListener("keydown", onKey);
  activeClose = close;
  return close;
}

export function closeModal() {
  if (activeClose) { activeClose(); return; }
  const root = document.getElementById("modal");
  if (!root || root.hidden) return;
  root.hidden = true;
  root.replaceChildren();
}

export function emptyState({ glyph = "cart", title, body, action = null }) {
  return h("div", { class: "empty" },
    h("div", { class: "glyph" }, icon(glyph)),
    h("h3", null, title),
    body ? h("p", null, body) : null,
    action,
  );
}

export function coverImage(rom, { size = "small", className = "", loading = "lazy" } = {}) {
  const wrap = h("div", { class: `cover ${className}` });
  if (rom.cover) {
    const img = h("img", {
      src: `/api/cover/${rom.id}?size=${size}`,
      alt: "",
      loading,
      decoding: "async",
    });
    img.addEventListener("error", () => {
      img.remove();
      wrap.prepend(fallbackCover(rom));
    }, { once: true });
    wrap.append(img);
  } else {
    wrap.append(fallbackCover(rom));
  }
  return wrap;
}

function fallbackCover(rom) {
  const label = rom.platform_name || rom.platform_fs_slug || "RomM";
  return h("div", { class: "cover-fallback" },
    h("div", { class: "glyph" }, icon("cart")),
    h("div", { class: "name" }, rom.name || label),
  );
}

function cardState(rom) {
  const installed = Boolean(rom.installed);
  const job = rom.install_job || null;
  const installing = Boolean(job);
  const canPlay = Boolean(rom.mapping?.launcher && rom.mapping?.launcher_ready !== false);
  const badges = h("div", { class: "badges" });
  if (installed) badges.append(h("span", { class: "badge local" }, "Local"));
  if (installing) badges.append(h("span", { class: "badge cloud", "data-install-badge": rom.id }, installLabel(job)));
  if (rom.has_multiple_files) badges.append(h("span", { class: "badge muted" }, "Multi"));
  if (Number(rom.version_count) > 1) badges.append(h("span", { class: "badge muted" }, `${rom.version_count} versions`));
  if (!installed && !installing && rom.mapping && !rom.mapping.exists) {
    const pending = Boolean(rom.mapping.path);
    badges.append(h("span", {
      class: `badge ${pending ? "muted" : "warn"}`,
      title: pending ? "This folder is created on the first install" : "No game folder is mapped",
    }, pending ? "Creates folder" : "No folder"));
  }
  return { installed, installing, canPlay, badges };
}

// One play control for both layouts; CSS decides whether it floats over a cover
// or sits inline at the end of a row.
function playControl(rom, { installed, installing, canPlay, showPlay = true }) {
  if (!showPlay) return null;
  if (installing) {
    return h("button", {
      class: "card-play installing",
      disabled: true,
      "data-install-rom": rom.id,
      title: installLabel(rom.install_job),
      "aria-label": `${installLabel(rom.install_job)}: ${rom.name}`,
    }, h("span", { class: "spinner", "aria-hidden": "true" }));
  }
  if (installed && !canPlay) return null;
  return h("button", {
    class: "card-play",
    "data-stop": "",
    dataset: { playRom: String(rom.id) },
    title: installed ? "Play" : canPlay ? "Install and play" : "Install game",
    "aria-label": installed ? `Play ${rom.name}` : `Install ${rom.name}`,
    onClick: (event) => {
      event.stopPropagation();
      if (installed) window.dispatchEvent(new CustomEvent("rommarcade:play", { detail: { romId: rom.id } }));
      else window.dispatchEvent(new CustomEvent("rommarcade:install", { detail: { romId: rom.id, play: canPlay } }));
    },
  }, icon("play"));
}

function openGame(rom) {
  return {
    onClick: (event) => {
      if (event.target.closest("[data-stop]")) return;
      location.hash = `#/game/${rom.id}`;
    },
    onKeydown: (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        location.hash = `#/game/${rom.id}`;
      }
    },
  };
}

function gameSub(rom, playedAt) {
  return h("p", { class: "game-sub" },
    h("span", null, rom.platform_name || rom.platform_fs_slug || "Unknown"),
    h("span", { class: "size" }, rom.size ? fmtBytes(rom.size) : ""),
    playedAt ? h("span", { class: "played" }, timeAgo(playedAt)) : null,
  );
}

export function gameCard(rom, { showPlay = true, eager = false, playedAt = "" } = {}) {
  const info = cardState(rom);
  const card = h("article", {
    class: `game-card ${info.installing || rom.installing ? "installing" : ""}`,
    dataset: { rom: rom.id },
    tabindex: "0",
    role: "link",
    "aria-label": rom.name,
    ...openGame(rom),
  });
  const cover = coverImage(rom, { size: "small", loading: eager ? "eager" : "lazy" });
  const play = playControl(rom, { ...info, showPlay });
  if (play) cover.append(play);
  card.append(cover, info.badges);
  card.append(h("div", { class: "meta" },
    h("h3", { class: "game-name" }, rom.name),
    gameSub(rom, playedAt),
  ));
  return card;
}

// The same game as a table-like row: thumbnail, title, platform/size, actions.
// Shares gameCard's classes and data attributes so live install updates and
// play buttons keep working without a second code path.
export function gameRow(rom, { showPlay = true, playedAt = "" } = {}) {
  const info = cardState(rom);
  return h("article", {
    class: `game-card game-row ${info.installing || rom.installing ? "installing" : ""}`,
    dataset: { rom: rom.id },
    tabindex: "0",
    role: "link",
    "aria-label": rom.name,
    ...openGame(rom),
  },
    coverImage(rom, { size: "small", className: "row-cover" }),
    h("div", { class: "row-body" },
      h("h3", { class: "game-name" }, rom.name),
      gameSub(rom, playedAt),
      info.badges,
    ),
    h("div", { class: "row-side" },
      playControl(rom, { ...info, showPlay }),
      h("span", { class: "row-go", "aria-hidden": "true" }, icon("arrow")),
    ),
  );
}

const NO_LOGO_LABELS = { gba: "GBA", n64: "N64", "3ds": "3DS", n3ds: "3DS", ps4: "PS4", psx: "PS1" };

// The platform artwork, with the monogram fallback RomM's missing logos need.
// One home for it: the library's platform cards and the cabinet's tiles have to
// look like the same shelf.
export function platformArt(platform) {
  const slug = String(platform.fs_slug || platform.slug || "").toLowerCase();
  const iconKey = String(platform.slug || platform.fs_slug || "").toLowerCase();
  const altKey = String(platform.fs_slug || "").toLowerCase();
  const monogram = NO_LOGO_LABELS[slug] || platform.abbreviation || initials(platform.display_name || platform.name || platform.slug);
  let iconURL = `/api/platform-icon/${encodeURIComponent(iconKey)}`;
  if (altKey && altKey !== iconKey) iconURL += `?alt=${encodeURIComponent(altKey)}`;
  const art = h("div", { class: "plat-art" });
  const artImage = h("img", {
    class: "plat-icon",
    alt: "",
    loading: "lazy",
    onError: () => {
      artImage.remove();
      art.append(h("span", { class: "plat-initials" }, monogram));
    },
    src: iconURL,
  });
  art.append(artImage);
  return art;
}

export function platformCard(platform, active = false) {
  const local = platform.local || {};
  const roms = Number(platform.game_count ?? platform.rom_count) || 0;
  const enabled = local.enabled !== false;
  const mapped = Boolean(enabled && local.exists);
  const pending = Boolean(enabled && !local.exists && local.path);
  const launchable = Boolean(mapped && local.launcher);
  const art = platformArt(platform);
  return h("a", {
    class: `plat-card ${active ? "active" : ""}`,
    href: `#/platform/${encodeURIComponent(platform.fs_slug || platform.slug)}`,
    title: mapped
      ? launchable
        ? `${platform.display_name || platform.name}: ${local.launcher_name || local.launcher}${local.core ? " / " + local.core : ""}`
        : `${platform.display_name || platform.name}: game folder ready, no launcher on this machine`
      : pending
        ? `${platform.display_name || platform.name}: folder will be created on first install`
        : `${platform.display_name || platform.name}: no game folder mapped`,
  },
    art,
    h("div", { class: "plat-info" },
      h("div", null,
        h("div", { class: "plat-name" }, platform.display_name || platform.name || platform.fs_slug),
        h("div", { class: "plat-sub" },
          h("span", null, `${roms} game${roms === 1 ? "" : "s"}`),
          local.installed_count ? h("span", { class: "local" }, `${local.installed_count} local`) : null,
          enabled ? h("span", { class: `plat-state ${mapped ? "ok" : "warn"}`, title: mapped ? (launchable ? "Folder and launcher mapped" : "Game folder ready") : pending ? "Folder will be created on first install" : "No game folder mapped" }) : null,
        ),
      ),
      h("span", { class: "plat-go", "aria-hidden": "true" }, icon("arrow")),
    ),
  );
}

export function skeletonGrid(count = 12) {
  return h("div", { class: "grid" }, Array.from({ length: count }, () => h("div", { class: "skel card" })));
}

/**
 * What a page shows while its data is on the way: the shape of the page, greyed.
 * It replaces the full-screen "loading from RomM" bar for anything that already
 * knows what it is going to look like.
 */
export function pageSkeleton({ cards = 12, rows = 0, lines = 2 } = {}) {
  return h("div", { class: "page-skeleton", "aria-busy": "true" },
    h("div", { class: "page-head" },
      h("div", { class: "grow" },
        h("div", { class: "skel line", style: { width: "90px", height: "11px" } }),
        h("div", { class: "skel line", style: { width: "260px", height: "30px", marginTop: "10px" } }),
        h("div", { class: "skel line", style: { width: "340px", height: "12px", marginTop: "10px" } }),
      ),
      h("div", { class: "page-actions" }, h("div", { class: "skel line", style: { width: "120px", height: "36px" } })),
    ),
    rows
      ? h("div", { class: "skeleton-rows" }, Array.from({ length: rows }, () =>
          h("div", { class: "skel row" })))
      : null,
    cards ? skeletonGrid(cards) : null,
    lines ? h("span", { class: "visually-hidden" }, "Loading from RomM") : null,
  );
}
