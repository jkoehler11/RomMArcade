// Jukebox: RomM's soundtrack library, with a player that outlives the page.
//
// RomM keeps a game's music in a `soundtrack/` subfolder and serves it from
// /api/music/*; the server proxies the bytes so the browser never needs the token.
// One <audio> element owns playback, the bar lives on <body> so it survives route
// changes, and the queue/position are remembered per browser.
import { api } from "./api.js";
import { h, icon, toast, emptyState, openModal, closeModal, fmtBytes, debounce } from "./ui.js";

const STORE_KEY = "rommarcade.jukebox";
const BAR_ID = "jukebox-bar";

// ---------------------------------------------------------------- player ----

function loadSaved() {
  try {
    const raw = JSON.parse(localStorage.getItem(STORE_KEY) || "null");
    if (!raw || !Array.isArray(raw.queue)) return null;
    return raw;
  } catch {
    return null;
  }
}

const bar = {
  node: null,
  cover: null,
  title: null,
  artist: null,
  play: null,
  prev: null,
  next: null,
  seek: null,
  time: null,
  length: null,
  volume: null,
  star: null,
  shuffle: null,
  repeat: null,
  queueLabel: null,
};

export const player = {
  audio: null,
  queue: [],
  index: 0,
  shuffle: false,
  repeat: "off",
  label: "",
  seeking: false,
  resumable: null,
  listeners: [],

  subscribe(callback) {
    this.listeners.push(callback);
    callback(this.current());
    return () => {
      this.listeners = this.listeners.filter((entry) => entry !== callback);
    };
  },

  notify() {
    const track = this.current();
    for (const callback of this.listeners) {
      try {
        callback(track);
      } catch {
        // One view failing to redraw must not stop the music.
      }
    }
  },

  init() {
    if (this.audio) return this;
    const audio = new Audio();
    audio.preload = "metadata";
    audio.crossOrigin = "anonymous";
    this.audio = audio;
    audio.addEventListener("timeupdate", () => this.paintProgress());
    audio.addEventListener("durationchange", () => this.paintProgress());
    audio.addEventListener("loadedmetadata", () => {
      this.paintProgress();
      this.paintSession();
    });
    audio.addEventListener("play", () => {
      this.paintState();
      this.paintSession();
    });
    audio.addEventListener("pause", () => this.paintState());
    audio.addEventListener("ended", () => this.advance(1, true));
    audio.addEventListener("error", () => {
      const track = this.current();
      if (track) toast(`Could not play “${track.title}”. The file may be gone from RomM.`, "bad");
      this.paintState();
    });
    const saved = loadSaved();
    if (saved) {
      this.queue = (saved.queue || []).filter((item) => item && item.stream);
      this.index = Math.min(Math.max(0, Number(saved.index) || 0), Math.max(0, this.queue.length - 1));
      this.shuffle = Boolean(saved.shuffle);
      this.repeat = ["off", "all", "one"].includes(saved.repeat) ? saved.repeat : "off";
      this.label = String(saved.label || "");
      audio.volume = Math.min(1, Math.max(0, Number(saved.volume ?? 0.8)));
      if (this.queue.length) {
        // Browsers block audio that starts on its own, so the position is only
        // restored: the first click or key press picks it up where it stopped.
        this.resumable = {
          index: this.index,
          position: Math.max(0, Number(saved.position) || 0),
          wasPlaying: Boolean(saved.playing),
        };
      }
    } else {
      audio.volume = 0.8;
    }
    this.paintBar();
    this.bindResume();
    return this;
  },

  bindResume() {
    if (this.resumeBound) return;
    this.resumeBound = true;
    const wake = () => {
      const pending = this.resumable;
      this.resumable = null;
      document.removeEventListener("pointerdown", wake, true);
      document.removeEventListener("keydown", wake, true);
      if (!pending || !this.queue.length) return;
      this.select(pending.index, { autoplay: pending.wasPlaying, position: pending.position });
    };
    document.addEventListener("pointerdown", wake, true);
    document.addEventListener("keydown", wake, true);
  },

  current() {
    return this.queue[this.index] || null;
  },

  saved() {
    const audio = this.audio;
    return {
      queue: this.queue,
      index: this.index,
      shuffle: this.shuffle,
      repeat: this.repeat,
      label: this.label,
      volume: audio ? audio.volume : 0.8,
      position: audio ? audio.currentTime || 0 : 0,
      playing: Boolean(audio && !audio.paused),
    };
  },

  persist() {
    try {
      localStorage.setItem(STORE_KEY, JSON.stringify(this.saved()));
    } catch {
      // A full or blocked storage is not a reason to stop the music.
    }
  },

  play(tracks, options = {}) {
    this.init();
    const list = (tracks || []).filter((track) => track && track.stream);
    if (!list.length) {
      toast("Nothing to play: this album has no tracks RomM can stream.", "bad");
      return;
    }
    this.queue = list;
    this.label = options.label || "";
    let start = Number(options.start || 0);
    if (options.shuffle) {
      this.shuffle = true;
      start = Math.floor(Math.random() * list.length);
    }
    this.index = Math.min(Math.max(0, start), list.length - 1);
    this.select(this.index, { autoplay: true });
  },

  select(index, { autoplay = true, position = 0 } = {}) {
    this.init();
    const track = this.queue[index];
    if (!track) return;
    this.index = index;
    const audio = this.audio;
    const same = audio.dataset.track === String(track.id) && audio.src;
    if (!same) {
      audio.dataset.track = String(track.id);
      audio.src = track.stream;
      audio.load();
    }
    if (position > 0) {
      const apply = () => {
        try {
          audio.currentTime = position;
        } catch {
          // Seeking before the metadata arrives is a no-op, not a failure.
        }
      };
      if (audio.readyState >= 1) apply();
      else audio.addEventListener("loadedmetadata", apply, { once: true });
    }
    if (autoplay) {
      audio.play().catch(() => {
        // Autoplay refused: the bar shows play, one click starts it.
        this.paintState();
      });
    }
    this.paintBar();
    this.persist();
  },

  toggle() {
    this.init();
    if (!this.queue.length) return;
    const audio = this.audio;
    if (!audio.src) {
      this.select(this.index, { autoplay: true });
      return;
    }
    if (audio.paused) audio.play().catch(() => toast("This machine refused playback.", "bad"));
    else audio.pause();
  },

  advance(step, fromEnd = false) {
    if (!this.queue.length) return;
    if (fromEnd && this.repeat === "one") {
      this.audio.currentTime = 0;
      this.audio.play().catch(() => {});
      return;
    }
    let next = this.index + step;
    if (this.shuffle && this.queue.length > 1) {
      do {
        next = Math.floor(Math.random() * this.queue.length);
      } while (next === this.index);
    }
    if (next >= this.queue.length) {
      if (this.repeat === "off" && fromEnd) {
        this.audio.pause();
        this.paintState();
        return;
      }
      next = 0;
    }
    if (next < 0) next = fromEnd ? 0 : this.queue.length - 1;
    this.select(next, { autoplay: true });
  },

  next() {
    this.advance(1);
  },

  previous() {
    const audio = this.audio;
    if (audio && audio.currentTime > 3) {
      audio.currentTime = 0;
      return;
    }
    this.advance(-1);
  },

  seek(seconds) {
    if (!this.audio) return;
    try {
      this.audio.currentTime = Math.max(0, Number(seconds) || 0);
    } catch {
      // Before metadata, the position is applied on load.
    }
  },

  setVolume(value) {
    this.init();
    this.audio.volume = Math.min(1, Math.max(0, Number(value)));
    this.persist();
    this.paintVolume();
  },

  cycleRepeat() {
    this.repeat = this.repeat === "off" ? "all" : this.repeat === "all" ? "one" : "off";
    this.paintBar();
    this.persist();
  },

  toggleShuffle() {
    this.shuffle = !this.shuffle;
    this.paintBar();
    this.persist();
  },

  // -- drawing ---------------------------------------------------------
  paintBar() {
    const node = ensureBar();
    const track = this.current();
    if (!track) {
      node.classList.remove("on");
      document.body.classList.remove("has-player");
      return;
    }
    node.classList.add("on");
    document.body.classList.add("has-player");
    if (bar.cover) {
      bar.cover.replaceChildren(track.has_cover
        ? h("img", { src: track.cover, alt: "", loading: "lazy" })
        : h("div", { class: "jukebox-cover-empty" }, icon("music")));
    }
    if (bar.title) bar.title.textContent = track.title || "Untitled track";
    if (bar.artist) {
      bar.artist.textContent = [track.artist || "Unknown artist", track.album || track.game]
        .filter(Boolean).join(" · ");
    }
    if (bar.queueLabel) {
      const count = this.queue.length;
      bar.queueLabel.textContent = `${this.index + 1} / ${count}${this.label ? ` · ${this.label}` : ""}`;
    }
    if (bar.star) {
      bar.star.classList.toggle("on", Boolean(track.favorite));
      bar.star.title = track.favorite ? "Starred in RomM" : "Star this track";
    }
    this.paintState();
    this.paintProgress();
    this.paintVolume();
    this.paintSession();
    this.notify();
  },

  paintState() {
    if (!bar.play || !this.audio) return;
    const playing = !this.audio.paused && Boolean(this.audio.src);
    bar.play.replaceChildren(icon(playing ? "pause" : "play"));
    bar.play.title = playing ? "Pause" : "Play";
    bar.play.setAttribute("aria-label", playing ? "Pause" : "Play");
    this.notify();
    if (bar.shuffle) bar.shuffle.classList.toggle("on", this.shuffle);
    if (bar.repeat) {
      bar.repeat.classList.toggle("on", this.repeat !== "off");
      bar.repeat.title = this.repeat === "one" ? "Repeat one track"
        : this.repeat === "all" ? "Repeat the queue" : "Repeat off";
      const glyph = this.repeat === "one" ? "repeat-one" : "repeat";
      bar.repeat.replaceChildren(icon(glyph));
    }
  },

  paintProgress() {
    const audio = this.audio;
    if (!audio || !bar.seek) return;
    const duration = Number.isFinite(audio.duration) ? audio.duration : 0;
    if (this.seeking) return;
    bar.seek.max = String(duration || 0);
    bar.seek.value = String(audio.currentTime || 0);
    const percent = duration ? (audio.currentTime / duration) * 100 : 0;
    bar.seek.style.setProperty("--played", `${percent}%`);
    if (bar.time) bar.time.textContent = clock(audio.currentTime);
    if (bar.length) bar.length.textContent = duration ? clock(duration) : "--:--";
  },

  paintVolume() {
    if (!bar.volume || !this.audio) return;
    bar.volume.value = String(Math.round(this.audio.volume * 100));
  },

  paintSession() {
    if (!("mediaSession" in navigator) || !this.audio) return;
    const track = this.current();
    if (!track) return;
    try {
      navigator.mediaSession.metadata = new MediaMetadata({
        title: track.title || "Untitled track",
        artist: track.artist || track.game || "",
        album: track.album || track.game || "",
        artwork: track.has_cover ? [{ src: track.cover, sizes: "512x512", type: "image/jpeg" }] : [],
      });
      navigator.mediaSession.setActionHandler("play", () => this.toggle());
      navigator.mediaSession.setActionHandler("pause", () => this.toggle());
      navigator.mediaSession.setActionHandler("previoustrack", () => this.previous());
      navigator.mediaSession.setActionHandler("nexttrack", () => this.next());
      navigator.mediaSession.setActionHandler("seekto", (details) => {
        if (details && typeof details.seekTime === "number") this.seek(details.seekTime);
      });
      navigator.mediaSession.playbackState = this.audio.paused ? "paused" : "playing";
    } catch {
      // Media Session is optional; the browser still plays the track.
    }
  },

  async toggleFavorite() {
    const track = this.current();
    if (!track) return;
    const next = !track.favorite;
    try {
      await api.favoriteTracks([track.id], next);
      track.favorite = next;
      this.paintBar();
      toast(next ? "Starred in RomM" : "Removed from your favourites", "good");
    } catch (error) {
      toast(error.message, "bad");
    }
  },
};

function clock(seconds) {
  const value = Number(seconds);
  if (!Number.isFinite(value) || value < 0) return "0:00";
  const total = Math.floor(value);
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
}

function ensureBar() {
  if (bar.node) return bar.node;
  const cover = h("div", { class: "jukebox-cover" });
  const title = h("div", { class: "jukebox-title" }, "Nothing playing");
  const artist = h("div", { class: "jukebox-artist" }, "Pick an album in the jukebox");
  const queueLabel = h("div", { class: "jukebox-queue" }, "");
  const prev = h("button", { class: "jukebox-btn", title: "Previous track", onClick: () => player.previous() }, icon("prev"));
  const play = h("button", { class: "jukebox-btn primary", title: "Play", onClick: () => player.toggle() }, icon("play"));
  const next = h("button", { class: "jukebox-btn", title: "Next track", onClick: () => player.next() }, icon("next"));
  const seek = h("input", {
    class: "jukebox-seek", type: "range", min: "0", max: "0", step: "1", value: "0",
    onInput: () => { player.seeking = true; },
    onChange: (event) => {
      player.seeking = false;
      player.seek(event.target.value);
    },
  });
  const time = h("span", { class: "jukebox-time" }, "0:00");
  const length = h("span", { class: "jukebox-time" }, "--:--");
  const volume = h("input", {
    class: "jukebox-volume", type: "range", min: "0", max: "100", value: "80",
    title: "Volume", onInput: (event) => player.setVolume(Number(event.target.value) / 100),
  });
  const star = h("button", { class: "jukebox-btn", title: "Star this track", onClick: () => player.toggleFavorite() }, icon("star"));
  const shuffle = h("button", { class: "jukebox-btn", title: "Shuffle", onClick: () => player.toggleShuffle() }, icon("shuffle"));
  const repeat = h("button", { class: "jukebox-btn", title: "Repeat off", onClick: () => player.cycleRepeat() }, icon("repeat"));

  const node = h("div", { class: "jukebox-bar", id: BAR_ID },
    cover,
    h("div", { class: "jukebox-meta" }, title, artist, queueLabel),
    h("div", { class: "jukebox-controls" }, prev, play, next),
    h("div", { class: "jukebox-line" }, time, seek, length),
    h("div", { class: "jukebox-extras" }, shuffle, repeat, star, volume),
  );
  document.body.append(node);
  Object.assign(bar, { node, cover, title, artist, queueLabel, prev, play, next, seek, time, length, volume, star, shuffle, repeat });
  return node;
}

export function mountPlayer() {
  player.init();
  ensureBar();
  if (player.current()) {
    player.paintBar();
    if (player.resumable?.wasPlaying) {
      // Say what will happen rather than showing a paused track as if it stopped.
      if (bar.title && player.current()) {
        bar.title.textContent = player.current().title || "Untitled track";
      }
    }
  }
  window.addEventListener("beforeunload", () => player.persist());
  document.addEventListener("keydown", (event) => {
    if (event.target && /^(INPUT|TEXTAREA|SELECT)$/.test(event.target.tagName)) return;
    if (event.code === "Space" && event.altKey) {
      event.preventDefault();
      player.toggle();
    }
  });
}

// ------------------------------------------------------------- jukebox UI ----

const FACETS = [
  { id: "games", label: "Games" },
  { id: "albums", label: "Albums" },
  { id: "artists", label: "Artists" },
  { id: "platforms", label: "Platforms" },
  { id: "playlists", label: "Playlists" },
  { id: "favorites", label: "Starred" },
];

function trackRow(track, { onPlay, index = 0, onDelete = null } = {}) {
  const star = h("button", {
    class: `icon-btn${track.favorite ? " on" : ""}`, title: track.favorite ? "Unstar" : "Star",
    onClick: async (event) => {
      event.stopPropagation();
      try {
        await api.favoriteTracks([track.id], !track.favorite);
        track.favorite = !track.favorite;
        star.classList.toggle("on", track.favorite);
      } catch (error) {
        toast(error.message, "bad");
      }
    },
  }, icon("star"));
  const play = h("button", {
    class: "jukebox-row-play", title: `Play ${track.title}`,
    onClick: () => onPlay?.(),
  }, icon("play"));
  const current = player.current();
  const playing = current && String(current.id) === String(track.id);
  return h("div", {
    class: `jukebox-track${playing ? " current" : ""}`,
    dataset: { track: String(track.id) },
    onClick: () => onPlay?.(),
  },
    h("span", { class: "jukebox-index" }, track.track ? String(track.track) : String(index + 1).padStart(2, "0")),
    play,
    h("div", { class: "jukebox-track-main" },
      h("div", { class: "jukebox-track-title" }, track.title || track.file_name),
      h("div", { class: "jukebox-track-sub" },
        [track.artist || "", track.album || track.game || "", track.genre || ""].filter(Boolean).join(" · ")),
    ),
    track.year ? h("span", { class: "chip" }, String(track.year)) : null,
    h("span", { class: "jukebox-duration" }, track.duration ? clock(track.duration) : "—"),
    star,
    onDelete ? h("button", {
      class: "icon-btn danger", title: "Delete this file from RomM",
      onClick: (event) => { event.stopPropagation(); onDelete(); },
    }, icon("trash")) : null,
  );
}

function inTrackOrder(tracks) {
  const numbered = tracks.some((track) => Number(track.track) > 0);
  if (!numbered) return tracks;
  return [...tracks].sort((a, b) =>
    (Number(a.disc) || 0) - (Number(b.disc) || 0)
    || (Number(a.track) || 0) - (Number(b.track) || 0)
    || String(a.title || "").localeCompare(String(b.title || "")));
}

function trackList(tracks, options = {}) {
  if (!tracks.length) return h("p", { class: "note" }, options.empty || "Nothing here yet.");
  return h("div", { class: "jukebox-tracks" },
    tracks.map((track, index) => trackRow(track, {
      index,
      onPlay: () => player.play(tracks, { start: index, label: options.label || "" }),
      onDelete: options.onDelete ? () => options.onDelete(track) : null,
    })),
  );
}

export function jukeboxPage() {
  const host = h("div", { class: "jukebox" });
  const listHost = h("div", { class: "jukebox-list" });
  const tracksHost = h("div", { class: "jukebox-selection" });
  const search = h("input", {
    class: "input jukebox-search", type: "search", placeholder: "Search titles, artists, albums",
  });
  const stats = h("div", { class: "jukebox-stats" }, "Reading the jukebox…");

  let facet = "games";
  let selection = null;      // { kind, value, label }
  let home = null;

  const playAll = (tracks, label) => player.play(tracks, { label });

  const renderTracks = (data, label) => {
    const items = inTrackOrder(data.items || []);
    tracksHost.replaceChildren(
      h("div", { class: "jukebox-selection-head" },
        h("div", { class: "section-title small" }, `${label} · ${data.total || items.length}`),
        h("div", { class: "row" },
          h("button", { class: "btn small primary", disabled: !items.length, onClick: () => playAll(items, label) },
            icon("play"), "Play"),
          h("button", {
            class: "btn small", disabled: !items.length,
            onClick: () => player.play(items, { shuffle: true, label }),
          }, icon("shuffle"), "Shuffle"),
        ),
      ),
      trackList(items, { label, empty: "No tracks in this selection." }),
    );
  };

  const loadTracks = async (params, label) => {
    tracksHost.replaceChildren(h("p", { class: "note" }, "Reading tracks from RomM…"));
    try {
      const data = await api.musicTracks(params);
      renderTracks(data, label);
    } catch (error) {
      tracksHost.replaceChildren(h("p", { class: "note" }, error.message));
    }
  };

  const facetButton = (item) => h("button", {
    class: `chip-btn${facet === item.id ? " active" : ""}`,
    onClick: () => { facet = item.id; selection = null; draw(); },
  }, item.label);

  const selectionCard = (entry) => {
    const title = entry.name || entry.value || entry.label || "";
    const count = entry.count ?? entry.tracks ?? 0;
    const sub = entry.platform ? `${entry.platform} · ${count} tracks` : `${count} tracks`;
    const art = entry.cover
      ? h("div", { class: "jukebox-card-art" }, h("img", { src: entry.cover, alt: "", loading: "lazy" }))
      : h("div", { class: "jukebox-card-art empty" }, icon(entry.value ? "music" : "cart"));
    return h("button", {
      class: "jukebox-card",
      onClick: () => {
        selection = entry;
        openSelection(entry);
      },
    }, art, h("div", { class: "jukebox-card-text" },
      h("div", { class: "jukebox-card-title" }, title),
      h("div", { class: "jukebox-card-sub" }, sub),
    ));
  };

  const openSelection = (entry) => {
    if (facet === "playlists") {
      loadPlaylist(entry);
      return;
    }
    if (facet === "games") {
      loadTracks({ rom_id: entry.rom_id, order_by: "track" }, entry.name);
      return;
    }
    const params = { order_by: "track" };
    if (facet === "albums") params.album = entry.value;
    if (facet === "artists") params.artist = entry.value;
    if (facet === "platforms") params.platform_ids = entry.id;
    loadTracks(params, entry.name || entry.value);
  };

  const loadPlaylist = async (entry) => {
    tracksHost.replaceChildren(h("p", { class: "note" }, "Reading the playlist…"));
    try {
      const data = await api.musicPlaylistTracks(entry.id, { limit: 500, order_by: "position" });
      renderTracks(data, entry.name);
    } catch (error) {
      tracksHost.replaceChildren(h("p", { class: "note" }, error.message));
    }
  };

  const draw = async () => {
    host.replaceChildren(
      h("div", { class: "page-head" },
        h("div", null,
          h("h1", { class: "page-title" }, "Jukebox"),
          stats,
        ),
        h("div", { class: "row" },
          h("button", { class: "btn small", onClick: () => loadHome(true) }, icon("refresh"), "Refresh"),
        ),
      ),
      h("div", { class: "jukebox-toolbar" },
        h("div", { class: "chip-row" }, FACETS.map(facetButton)),
        search,
      ),
      listHost,
      tracksHost,
    );
    await drawList();
  };

  const drawList = async () => {
    if (facet === "favorites") {
      listHost.replaceChildren();
      await loadFavorites();
      return;
    }
    if (facet === "playlists") {
      const items = home?.playlists || [];
      listHost.replaceChildren(items.length
        ? h("div", { class: "jukebox-grid" }, items.map(selectionCard))
        : h("p", { class: "note" }, "No playlists yet. Build them in RomM and they appear here."));
      return;
    }
    if (facet === "games") {
      const items = home?.games || [];
      listHost.replaceChildren(items.length
        ? h("div", { class: "jukebox-grid" }, items.map(selectionCard))
        : h("p", { class: "note" }, "No game has a soundtrack yet."));
      return;
    }
    listHost.replaceChildren(h("p", { class: "note" }, "Reading…"));
    try {
      const data = await api.musicFacet(facet, { limit: 200, order_by: "value" });
      const items = data.items || [];
      listHost.replaceChildren(items.length
        ? h("div", { class: "ctx-list" }, items.map((entry) => h("button", {
          class: "ctx-item",
          onClick: () => { selection = entry; openSelection(entry); },
        }, h("span", { class: "name" }, entry.name || entry.value),
          h("span", { class: "chip" }, `${entry.count} tracks`))))
        : h("p", { class: "note" }, "Nothing in this list."));
    } catch (error) {
      listHost.replaceChildren(h("p", { class: "note" }, error.message));
    }
  };

  const loadFavorites = async () => {
    tracksHost.replaceChildren(h("p", { class: "note" }, "Reading your starred tracks…"));
    try {
      const data = await api.musicFavorites({ limit: 300 });
      renderTracks(data, "Starred");
    } catch (error) {
      tracksHost.replaceChildren(h("p", { class: "note" }, error.message));
    }
  };

  const loadHome = async (fresh = false) => {
    try {
      home = await api.musicHome(fresh);
      const duration = home.duration ? ` · ${Math.round(home.duration / 60)} minutes of music` : "";
      stats.textContent = home.tracks
        ? `${home.tracks} track${home.tracks === 1 ? "" : "s"} across ${home.games_total} game${home.games_total === 1 ? "" : "s"}${duration}`
        : "No soundtrack files found yet";
      if (home.error) stats.textContent = home.error;
      await drawList();
    } catch (error) {
      stats.textContent = error.message;
    }
  };

  search.addEventListener("input", debounce(async () => {
    const term = search.value.trim();
    if (!term) { await drawList(); return; }
    try {
      const data = await api.musicTracks({ search: term, limit: 200 });
      renderTracks(data, `Search “${term}”`);
    } catch (error) {
      tracksHost.replaceChildren(h("p", { class: "note" }, error.message));
    }
  }, 350));

  // Keep the list in step with the player without redrawing it: the row of the
  // track that is playing is marked, and its button shows pause.
  player.subscribe((track) => {
    const id = track ? String(track.id) : "";
    const paused = !player.audio || player.audio.paused;
    host.querySelectorAll(".jukebox-track").forEach((row) => {
      const on = Boolean(id) && row.dataset.track === id;
      row.classList.toggle("current", on);
      const button = row.querySelector(".jukebox-row-play");
      if (button) button.replaceChildren(icon(on && !paused ? "pause" : "play"));
    });
  });

  draw();
  loadHome();
  return host;
}

// --------------------------------------------------- the game's soundtrack ----

export function soundtrackSection(rom) {
  const host = h("div", { class: "jukebox soundtrack" });
  let data = null;

  const upload = h("input", { type: "file", accept: "audio/*,.spc,.vgm,.vgz,.gym", multiple: true, hidden: true });
  upload.addEventListener("change", async () => {
    const files = [...(upload.files || [])];
    upload.value = "";
    for (const file of files) {
      try {
        toast(`Uploading ${file.name}…`);
        data = await api.uploadSoundtrack(rom.id, file.name, await toBase64(file));
        draw();
        toast(`${file.name} uploaded to RomM`, "good");
      } catch (error) {
        toast(error.message, "bad");
      }
    }
  });

  const remove = (file) => {
    const confirm = h("button", { class: "btn danger" }, icon("trash"), "Delete file");
    confirm.addEventListener("click", async () => {
      confirm.disabled = true;
      try {
        data = await api.deleteSoundtrack(rom.id, file.file_id);
        closeModal();
        draw();
        toast(`${file.file_name} deleted`, "good");
      } catch (error) {
        confirm.disabled = false;
        toast(error.message, "bad");
      }
    });
    openModal(h("div", { class: "sheet" },
      h("h2", null, `Delete ${file.file_name}?`),
      h("p", null, "The file is removed from the game's soundtrack folder on RomM. This cannot be undone."),
      h("div", { class: "row end" },
        h("button", { class: "btn ghost", onClick: closeModal }, "Cancel"),
        confirm,
      ),
    ));
  };

  const rescan = h("button", {
    class: "btn small", title: "Ask RomM to look at this game again",
    onClick: async (event) => {
      const button = event.currentTarget;
      button.disabled = true;
      try {
        await api.rescanRom(rom.id);
        toast("RomM is scanning this game: tracks appear in a moment.", "good");
        setTimeout(() => { load(true); }, 4000);
      } catch (error) {
        toast(error.message, "bad");
      } finally {
        button.disabled = false;
      }
    },
  }, icon("refresh"), "Rescan game");

  const draw = () => {
    if (!data) {
      host.replaceChildren(h("p", { class: "note" }, "Reading the soundtrack from RomM…"));
      return;
    }
    const files = data.files || [];
    const tracks = inTrackOrder(files.filter((file) => file.playable).map((file) => ({
      id: file.file_id,
      rom_id: rom.id,
      title: file.title || file.file_name,
      artist: file.artist,
      album: file.album || rom.name,
      genre: file.genre,
      year: file.year,
      track: file.track,
      duration: file.duration,
      favorite: false,
      game: rom.name,
      stream: file.stream,
      cover: file.cover,
      has_cover: file.has_cover,
      file_name: file.file_name,
    })));
    const children = [
      h("div", { class: "jukebox-selection-head" },
        h("div", null,
          h("div", { class: "section-title small" },
            files.length ? `Soundtrack · ${files.length} file${files.length === 1 ? "" : "s"} · ${fmtBytes(data.bytes || 0)}`
              : "Soundtrack"),
          h("p", { class: "note" },
            `RomM plays audio from a ${data.folder} folder beside the game. Upload here, or drop files in and rescan.`),
        ),
        h("div", { class: "row" },
          h("button", { class: "btn small primary", disabled: !tracks.length, onClick: () => player.play(tracks, { label: rom.name }) },
            icon("play"), "Play all"),
          h("button", { class: "btn small", disabled: !tracks.length, onClick: () => player.play(tracks, { shuffle: true, label: rom.name }) },
            icon("shuffle"), "Shuffle"),
          data.can_write === false ? null : h("button", { class: "btn small", onClick: () => upload.click() },
            icon("upload"), "Upload"),
          rescan,
        ),
      ),
    ];
    if (data.can_write === false) {
      children.push(h("div", { class: "bios-banner" }, icon("info"), h("div", { class: "txt" }, data.reason || "")));
    }
    if (!files.length) {
      children.push(emptyState({
        glyph: "music",
        title: "No soundtrack files for this game",
        body: `Put audio files (mp3, flac, ogg, spc…) in a ${data.folder} folder beside the game on the RomM server, then press Rescan game.`,
      }));
    } else {
      children.push(trackList(inTrackOrder(files.map((file) => ({ ...file, id: file.file_id }))), {
        label: rom.name,
        onDelete: data.can_write === false ? null : remove,
      }));
    }
    host.replaceChildren(...children);

    // The list above groups by file; this is the same list with tags applied.
    if (files.length) {
      const untagged = files.filter((file) => !file.tagged).length;
      if (untagged) {
        host.append(h("p", { class: "note" },
          `${untagged} of ${files.length} files carry no tags, so they show their file name. Tagged rips show title, artist and album here.`));
      }
    }
    if (tracks.length) {
      host.append(h("p", { class: "note" },
        "These tracks also appear in the Jukebox under this game, its platform and its tags."));
    }
  };

  const load = async (fresh = false) => {
    try {
      data = await api.romSoundtracks(rom.id, fresh);
      draw();
    } catch (error) {
      host.replaceChildren(h("p", { class: "note" }, `The soundtrack could not be read from RomM: ${error.message}`));
    }
  };

  player.subscribe((track) => {
    const id = track ? String(track.id) : "";
    const paused = !player.audio || player.audio.paused;
    host.querySelectorAll(".jukebox-track").forEach((row) => {
      const on = Boolean(id) && row.dataset.track === id;
      row.classList.toggle("current", on);
      const button = row.querySelector(".jukebox-row-play");
      if (button) button.replaceChildren(icon(on && !paused ? "pause" : "play"));
    });
  });

  draw();
  load();
  return host;
}

function toBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const result = String(reader.result || "");
      resolve(result.slice(result.indexOf(",") + 1));
    };
    reader.onerror = () => reject(new Error(`Could not read ${file.name}`));
    reader.readAsDataURL(file);
  });
}
