"""The local RomMArcade service: JSON API, static UI, downloads and launching."""

from __future__ import annotations

import glob
import io
import hashlib
import json
import mimetypes
import os
import posixpath
import re
import shutil
import socket
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import base64
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

try:  # Optional: turns IGDB's black/white-backed logos into tidy tiles.
    from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageOps, ImageStat

    PIL_AVAILABLE = True
except ImportError:  # pragma: no cover - the app still runs, just plainer
    PIL_AVAILABLE = False

from . import CLIENT_ID, PRODUCT, PRODUCT_TAGLINE, REQUESTED_SCOPES, USER_AGENT, __version__
from ._build import COMMIT
from . import kiosk as kiosk_policy
from . import launching
from . import request_guard
from . import tls
from .config import (
    CONFIG_SECTIONS,
    ConfigError,
    ConfigStore,
    cache_dir,
    config_dir,
    data_dir,
    log_path,
)

from . import audiotags
from . import audio_requirements
from . import troubleshoot
from . import mpris as mpris_bridge
from . import search as searchlib
from .mpris import PlayerState
from .music import (
    AUDIO_EXTENSIONS,
    audio_name,
    facet_page,
    game_page,
    music_params,
    platform_facet,
    playlist as playlist_row,
    soundtrack_file,
    track_page,
)
from .deeplink import DeepLinkError, DeepLinkQueue, handler_status, parse_deeplink
from .downloads import DownloadManager
from . import controllers
from . import hardware
from .cheevos import AccountStore
from .emulator_updates import AlreadyCurrent, EmulatorUpdates
from .emulibrary import EmuLibraryService, EmuLibraryUnavailable, _file_stamp
from .highscores import HighScores, game_name as highscore_game_name, is_supported as highscore_supported
from . import inputs
from . import media
from .launching import apply_display, list_displays, spawn_process
from .naming import InstallError, bios_target, install_path, matches_rom_stem, rom_file, rom_target_name
from .romm import RomMClient, RomMError
from .saves import LibrarySaves, SaveSyncError, SaveSyncService, rom_stem
from .states import (
    STATE_IMAGE_EXTENSIONS,
    STATE_SUBDIR_DEPTH,
    StateError,
    clear_local_states,
    download_state,
    list_states,
    stage_state,
    upload_state,
)
from .state import StateStore, ensure_dirs
from .updates import UpdateError, UpdateService

WEB_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")


def version_fields() -> dict[str, str]:
    """Identity as `/api/status` answers it: `version` stays the bare number.

    `build` is the CI stamp from `_build.py`, empty in a source checkout.  It is
    a separate key on purpose — appending the commit to `version` would change
    the string the updater compares and RomM sees in `USER_AGENT`.
    """
    return {"product": PRODUCT, "version": __version__, "build": COMMIT}

# The kinds of metadata-derived collection RomM can build, in the order its own
# settings offer them.
VIRTUAL_KINDS = ("collection", "franchise", "genre", "mode", "company",
                 "publisher", "developer", "all")
# The queue a game page's Play Next button writes to.  It is a normal RomM
# collection under this name, created the first time something is queued.
PLAY_NEXT_NAME = "Play Next"
MAX_BODY = 2 * 1024 * 1024
# A single uploaded game: large enough for a PS4/PS5 dump (Gran Turismo 7 is
# 85 GB), still a bound so a wrong file cannot stream forever. RomM assembles
# the chunks on the server, so this is a sanity cap, not a memory limit.
ROM_UPLOAD_LIMIT = 512 * 1024 * 1024 * 1024
# A patch file is small; the patched ROM it produces is streamed to disk.
PATCH_UPLOAD_LIMIT = 64 * 1024 * 1024
PATCH_DISK_RESERVE = 1024 * 1024 * 1024
# A BIOS file goes to RomM as firmware, and some of them are large: Sony's PS3
# system update is 206 MB and a PS4 one is about 460 MB.  Neither transfer needs
# the file in memory — the local path is streamed from disk and a picked file is
# staged in a temporary file — so this bound is a sanity check, not a limit of
# the design.  A 64 MB cap silently refused the PS3 firmware the platform needs.
FIRMWARE_UPLOAD_LIMIT = 2 * 1024 * 1024 * 1024
# The older JSON route carries the file base64 inside the body: a 380 MB BIOS
# grows to 507 MB of text, so the request bound has to allow the encoding too.
FIRMWARE_JSON_LIMIT = 768 * 1024 * 1024

# The only writes a kiosk performs: playing a game (which also pulls and pushes
# saves) and taking a deep link from RomM's own Play menu.
KIOSK_ALLOWED_WRITES = {
    ("POST", "/api/play"),
    ("POST", "/api/play/stop"),
    ("POST", "/api/deeplink"),
    # F11 on a cabinet: it resizes the window and changes no setting, and the
    # person in front of it may well be an operator with a keyboard.
    ("POST", "/api/window/fullscreen"),
}

COVER_LIMIT = 12 * 1024 * 1024
HERO_LIMIT = 12 * 1024 * 1024
BADGE_LIMIT = 1024 * 1024
SOUNDTRACK_LIMIT = 200 * 1024 * 1024
SCREENSHOT_LIMIT = 4 * 1024 * 1024
MEDIA_LIMIT = 64 * 1024 * 1024
MAX_LIBRARY = 5000
# An extension that is a ROM on one platform and a document on another.  A Sega
# Mega Drive dump is a `.md` file (Markdown!), and treating it as a tool file
# hid 847 of a real Genesis library: the platform page listed the handful of
# `.zip`/`.bin` games and nothing else.
PLATFORM_ROM_EXTENSIONS = {
    "genesis": {".md", ".gen", ".smd", ".bin"},
    "megadrive": {".md", ".gen", ".smd", ".bin"},
    "sega32x": {".md", ".bin", ".32x"},
}
# Names that are documentation wherever they sit, even on a platform whose ROM
# extension (`Genesis .md`) is not a document at all.
DOCUMENT_STEMS = {"readme", "license", "licence", "copying", "changelog", "notice", "authors"}
TOOL_PLATFORMS = {"emulators", "cloud", "remoteplay"}
# A platform folder RomM can create. The docs' rule is lowercase, dashes and no
# whitespace; requiring whole words also keeps out the shapes that become a
# confusing path (`..`, `a//b`, a trailing dash).
PLATFORM_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
PLATFORM_SLUG_MAX = 100
PLATFORM_NAME_MAX = 400
SAVE_FILE_EXTENSIONS = {
    ".srm", ".sav", ".state", ".st", ".ss", ".rtc", ".eep", ".fla", ".mpk", ".mcd",
    ".mem", ".nv", ".ps2", ".psu", ".mcr", ".sra", ".frz", ".bcr", ".bcs", ".gci",
}
TOOL_EXTENSIONS = {
    ".sh", ".exe", ".appimage", ".desktop", ".bat", ".cmd", ".py", ".dll", ".so",
    ".msi", ".dmg", ".pkg", ".deb", ".rpm", ".txt", ".md", ".json", ".xml", ".ini",
    ".cfg", ".log", ".toml", ".yml", ".yaml", ".lock", ".db", ".sqlite", ".url", ".webloc",
    ".xpso", ".xsh", ".header", ".gpd", ".d3d12", ".rtv",
}


def _json_bytes(payload: Any) -> bytes:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _now() -> float:
    return time.time()


def _operator_token(headers: Any) -> str:
    """The operator cookie, from the request headers a BaseHTTPRequestHandler has."""
    try:
        cookie = headers.get("Cookie") or "" if headers is not None else ""
    except AttributeError:
        cookie = ""
    for part in str(cookie or "").split(";"):
        name, _, value = part.strip().partition("=")
        if name == kiosk_policy.OPERATOR_COOKIE:
            return value.strip()
    return ""


def _tail(path: str, lines: int = 6) -> str:
    """The last few useful lines of a log file, for an error message."""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            text = handle.read()[-4000:]
    except OSError:
        return ""
    wanted = [line.strip() for line in text.splitlines() if line.strip()]
    return " / ".join(wanted[-lines:])[-400:]


def platform_keys_visible(keys: Any, hidden: set[str], allow: set[str]) -> bool:
    """Is a platform (by any of its keys) one this installation shows?

    An empty allowlist means "everything", which is what a kiosk with no curated
    set asks for.  A hidden key always loses, even when the allowlist names it:
    the two lists answering the same question differently is how a platform
    sneaks back onto a cabinet.
    """
    known = {str(key).lower() for key in keys if key not in (None, "")}
    if not known:
        return True
    if allow and not (allow & known):
        return False
    return not (hidden & known)


def rom_platform_visible(rom: dict[str, Any], hidden: set[str], allow: set[str]) -> bool:
    return platform_keys_visible(
        (rom.get("platform_fs_slug"), rom.get("platform_slug"), rom.get("platform")),
        hidden,
        allow,
    )


class HttpError(Exception):
    def __init__(self, status: int, message: str, **extra):
        super().__init__(message)
        self.status = status
        self.message = message
        self.extra = extra

    def payload(self) -> dict[str, Any]:
        out = {"error": self.message}
        out.update(self.extra)
        return out


def _both_names(status: dict[str, Any]) -> dict[str, Any]:
    """The lock's status under both names, for one release.

    A window that reloads mid-update can be served the new API with the bundle
    it already has, and the cabinet's scope is read from this payload: an
    absent key is an empty allowlist, and an empty allowlist shows *everything*.
    Remove `kiosk` in the release that drops 0.20.5 (same expiry as the config
    mirror and the route aliases).
    """
    return {"lock": status, "kiosk": status}


class App:
    def __init__(self, config: ConfigStore | None = None, *, owns_downloads: bool = True):
        ensure_dirs()
        self.config = config or ConfigStore()
        self.state = StateStore()
        self.deeplinks = DeepLinkQueue()
        self.log_file = log_path()
        cfg = self.config.get()
        # The version this launch found on disk, before the boot overwrites it.
        # "" means a fresh install: nothing changed for this person to be told.
        self.previous_version = str((cfg.get("ui") or {}).get("last_seen_version") or "")
        if self.previous_version != __version__:
            # Recorded on every start that finds a different version, once, and
            # before any UI asks. A failed write simply shows the card again next
            # launch, which is the honest outcome rather than a permanent no-op.
            self.config.update({"ui": {"last_seen_version": __version__}})
        self._lock = threading.RLock()
        # Upload scans: one quick scan in flight per platform, concurrent
        # uploads join it and ask for a follow-up once it finishes (#538).
        self._scan_state_lock = threading.Lock()
        self._scan_platform_locks: dict[int, threading.Lock] = {}
        self._active_upload_scans: dict[int, tuple[str, float]] = {}
        self._upload_rescan: set[int] = set()
        self._upload_scan_watchers: set[tuple[int, str]] = set()
        # None until a note write answers whether this token may write them.
        self._notes_writable: dict[str, bool] = {}
        # rom_file_id -> the RomM paths behind a track (stream and album art).
        self._music_index: dict[int, dict[str, str]] = {}
        # What the UI is playing, so the OS media widget can show and drive it.
        self.player = PlayerState()
        self.mpris = None
        # None until a soundtrack write answers whether this token may write them.
        self._soundtrack_writable: dict[str, bool] = {}
        # One builder at a time: a warm thread and a request both wanting the
        # platform list must not run RomM's 4-second scan twice in parallel.
        self._platforms_lock = threading.Lock()
        self._library_lock = threading.Lock()
        self._cache: dict[str, tuple[float, Any]] = {}
        # The cross-type search pool, rebuilt by anything that clears the cache
        # and by its own TTL; None until the first keystroke asks for it.
        self._search_index: Any = None
        # When the cached library last asked RomM how big its list is; see
        # `_library_moved`.
        self._library_probe_at = 0.0
        # Non-empty when a rebuild failed and the previous snapshot is being
        # served; `/api/roms` reports it so the shelf can say it is behind.
        self._library_stale = ""
        # The last library snapshot survives a restart, so the home page paints
        # from it instead of waiting for RomM's slow paged scan.  A count probe
        # and the ten-minute TTL still refresh it.
        self._load_library_snapshot()
        self.downloads = DownloadManager(
            self.state,
            self.log_file,
            int(cfg.get("downloads", {}).get("concurrency", 2)),
            on_rom_installed=self._rom_installed,
            queue_path=os.path.join(data_dir(), "transfers.json"),
        )
        self._bios_done_seen: set[str] = set()
        # Emulator install jobs that have reached a terminal state and already
        # dropped the cached mapping answers; see `_note_emulation_job`.
        self._emulation_done_seen: set[str] = set()
        self._emulators_marker = os.path.join(data_dir(), "emulators-changed")
        self._emulators_stamp = _file_stamp(self._emulators_marker)
        self.started = _now()
        self._pairings: dict[str, dict[str, Any]] = {}
        self._device_identifier = self._load_device_identifier()
        # (when, server id, payload): keyed by server so switching cannot show
        # the previous server's name, and only successful probes are kept.
        self._reachability: tuple[float, str, dict[str, Any]] | None = None
        self.save_sync = SaveSyncService(self.config, self.log, self._device_identifier)
        # The Rust core shares config.json (Phase 5, #270): remember the stamp
        # this process last loaded so an external write reloads and clears the
        # caches this process built from the old config.
        self._config_stamp_seen = self.config._stamp
        self.emulibrary = EmuLibraryService(self.config, self.log)
        self.emulator_updates = EmulatorUpdates(self.emulibrary, self.log, data_dir=data_dir())
        self.cheevos_accounts = AccountStore()
        # EmuLibrary knows where each emulator keeps its saves, so sync reads
        # that inventory instead of scanning a folder shape of its own.
        self.save_sync.library = LibrarySaves(self.emulibrary, self.config, self.log)
        # High scores are read from the same MAME folders EmuLibrary reports as
        # this platform's saves, so the service shares that inventory.
        self.highscores = HighScores(self.config, self.log,
                                     library=self.save_sync.library)
        self.save_sync.library_active = lambda: (
            str(self.emulation_status().get("provider") or "") == "emulibrary"
        )
        # Kiosk: the operator unlock lives in memory, so a restart re-locks.
        # Read through the clamped reader so the session window matches the
        # `unlock_minutes` that `/api/kiosk` publishes for an out-of-range file.
        self.operator = kiosk_policy.OperatorSession(self.kiosk_unlock_minutes())
        # The stored window the live sessions were granted under, so lowering
        # it through `PUT /api/config` can tell a tightening from a raise.
        self._operator_unlock_minutes = self.kiosk_unlock_minutes()
        # A `rommarcade kiosk` launch pins kiosk on for this process only.
        self.kiosk_forced = False
        # Set by the Linux desktop shell: its WebKitGTK window needs host
        # GStreamer plugins for the Jukebox.  A browser or another OS does not.
        self.jukebox_audio_check = False

        # Set by the desktop shell: how to quit after an update swapped the files.
        self.exit_hook: Any = None
        # Set by the desktop shell: how to bring its window forward when a
        # deep link lands.
        self.focus_hook: Any = None
        # Set by the desktop shell: hide the launcher while a game launched in
        # Big Picture runs, then bring the cabinet back when it exits.
        self.game_hook: Any = None
        self._game_lock = threading.RLock()
        self._game_session: dict[str, Any] | None = None
        self._game_process: Any = None
        self._game_input_watcher: Any = None
        self._controller_lock = threading.RLock()
        self._controller_probe: tuple[float, list[dict[str, Any]]] | None = None
        self.updates = UpdateService(
            log=self.log,
            busy=self.downloads_busy,
            on_exit=self.request_exit,
            # A window can close itself for the new copy; a headless service has
            # nothing to restart it, so the job must end honestly instead of
            # parking at "restarting" for ever.
            can_exit=lambda: self.exit_hook is not None,
        )
        # Start the expensive library scan before the first page asks for it, so
        # opening the app does not sit through RomM's slow platform list.
        self._warm_platforms()
        # Installs this machine left unfinished when it last quit go back on the
        # queue; a closed window must not silently drop a half-downloaded game.
        if owns_downloads:
            self._resume_transfers()

    # -- helpers ----------------------------------------------------------
    def log(self, message: str) -> None:
        try:
            os.makedirs(os.path.dirname(self.log_file) or ".", exist_ok=True)
            with open(self.log_file, "a", encoding="utf-8") as handle:
                handle.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}\n")
        except OSError:
            pass

    def _resume_transfers(self) -> None:
        """Re-queue the installs a previous session left unfinished.

        The queue file holds identifiers, not payloads, so each entry is looked
        up again: the game from RomM, the platform mapping from EmuLibrary.  An
        entry whose game or file is gone is dropped instead of retried on every
        launch.  Kept off the startup path: RomM may be slow or offline, and the
        window should still open.
        """
        entries = self.downloads.pending()
        if not entries:
            return

        def run() -> None:
            for entry in entries:
                try:
                    mapping = None
                    if entry.get("kind") == "rom":
                        mapping = self.emulibrary.platform_mapping(
                            str(entry.get("platform") or "")
                        ) or None
                    self.downloads.resume(entry, self.client(), mapping)
                    self.log(f"resumed {entry.get('kind')} {entry.get('name')!r} after a restart")
                except Exception as exc:  # noqa: BLE001 - one bad entry must not stop the rest
                    self.log(f"could not resume {entry.get('name')!r}: {exc}")
                    self.downloads.forget(str(entry.get("id") or ""))

        threading.Thread(target=run, daemon=True, name="rommarcade-resume").start()

    def _load_device_identifier(self) -> str:
        path = os.path.join(data_dir(), "device_identifier")
        try:
            with open(path, "r", encoding="utf-8") as handle:
                value = handle.read().strip()
            if value:
                return value
        except OSError:
            pass
        value = "rommarcade-" + uuid.uuid4().hex
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        try:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(value + "\n")
            os.chmod(path, 0o600)
        except OSError:
            pass
        return value

    def _cache_get(self, key: str, ttl: float):
        with self._lock:
            entry = self._cache.get(key)
        if entry and _now() - entry[0] <= ttl:
            return entry[1]
        return None

    def _cache_set(self, key: str, value: Any) -> Any:
        with self._lock:
            self._cache[key] = (_now(), value)
        return value

    def _cache_forget(self, key: str) -> None:
        with self._lock:
            self._cache.pop(key, None)

    def _cache_clear(self) -> None:
        with self._lock:
            self._cache.clear()
            self._search_index = None
            self._reachability = None
        self._warm_platforms()

    def _sync_external_config(self) -> None:
        """Reload files another writer (the Rust core) replaced.

        Covers this app's config.json and the EmuLibrary layout config, which
        a Rust `layout.set` rewrites behind the service's native handle.
        """
        layout_changed = self.emulibrary.sync_external_config()
        # The Rust core installed, updated or removed an emulator or a core.
        stamp = _file_stamp(self._emulators_marker)
        if stamp != self._emulators_stamp:
            self._emulators_stamp = stamp
            self.emulibrary.refresh()
            self.emulator_updates.invalidate()
            self._cache_forget_mappings()
        config_changed = self.config._disk_stamp() != self._config_stamp_seen
        if config_changed:
            self.config._sync()
            self._config_stamp_seen = self.config._stamp
            self.log("config: reloaded after an external write")
            self.emulibrary.refresh()
        if config_changed or layout_changed:
            self._cache_clear()

    def _cache_forget_mappings(self) -> None:
        """Drop cached answers that embed a platform mapping, keeping the library.

        Choosing another emulator changes the launcher, core, BIOS and save-state
        roots, but no RomM game metadata: the shelf should not pay for a full
        library rescan to change one platform's launcher.
        """
        with self._lock:
            for key in [
                name for name in self._cache
                if name == "platforms" or name.startswith(("rom:", "saves:", "states:"))
            ]:
                self._cache.pop(key, None)
            # BIOS, save and state rows in the pool come from the mapping this
            # call just invalidated (bios_folder, saves_root, states_root).
            self._search_index = None
        self._warm_platforms()

    # -- kiosk -------------------------------------------------------------
    def kiosk_config(self) -> dict[str, Any]:
        kiosk = self.config.get().get("lock")
        return kiosk if isinstance(kiosk, dict) else {}

    def kiosk_enabled(self) -> bool:
        return bool(self.kiosk_forced or self.kiosk_config().get("enabled"))

    def kiosk_has_pin(self) -> bool:
        kiosk = self.kiosk_config()
        return bool(kiosk.get("pin_salt") and kiosk.get("pin_hash"))

    def kiosk_locked_until(self) -> float:
        try:
            return float(self.kiosk_config().get("locked_until") or 0)
        except (TypeError, ValueError):
            return 0.0

    def jukebox_status(self, fresh: bool = False) -> dict[str, Any]:
        """Whether the Jukebox can play through this shell's webview.

        Only the Linux desktop shell asks: WebKitGTK delegates audio to the
        host's GStreamer, and a missing audio sink locks the window up on the
        first play.  A browser has its own audio stack and macOS/Windows
        webviews carry theirs, so both answer ready with nothing to install.
        """
        if not getattr(self, "jukebox_audio_check", False):
            return {"ready": True}
        info = audio_requirements.check(fresh=fresh)
        if not info.get("ready") and not getattr(self, "_jukebox_audio_logged", False):
            self._jukebox_audio_logged = True
            self.log(
                "jukebox: missing GStreamer pieces "
                f"({', '.join(info.get('missing_elements') or [])}); install "
                f"{', '.join(info.get('missing_packages') or []) or 'GStreamer plugins'}"
            )
        return info

    def pad_status(self) -> dict[str, Any]:
        """Whether the cabinet's pad edges are pushed in from below the engine.

        A hook the desktop shell sets when it starts its reader; `bridge: false`
        is a browser, or a build without one, where the page's own
        `navigator.getGamepads()` is the only source.  On Linux it is known to
        report nothing for a pad attached before load (#366), which is why the
        bridge exists at all.
        """
        status = getattr(self, "pad_hook", None)
        if status is None:
            return {"bridge": False, "pads": 0}
        try:
            return status()
        except Exception:  # noqa: BLE001 - a reader that died is not a 500
            return {"bridge": False, "pads": 0}

    def kiosk_status(self) -> dict[str, Any]:
        kiosk = self.kiosk_config()
        return {
            "enabled": self.kiosk_enabled(),
            "forced": bool(self.kiosk_forced),
            "has_pin": self.kiosk_has_pin(),
            "locked_until": self.kiosk_locked_until(),
            "unlock_minutes": self.kiosk_unlock_minutes(),
            "idle_seconds": self.kiosk_idle_seconds(),
            "platforms": [str(slug) for slug in (kiosk.get("platforms") or [])],
        }

    # -- controllers -------------------------------------------------------
    def controller_config(self) -> dict[str, Any]:
        section = self.config.get().get("controller")
        return section if isinstance(section, dict) else {}

    def controller_probe(self, fresh: bool = False) -> list[dict[str, Any]]:
        """Detected controllers, cached briefly so status polls stay cheap."""
        now = time.monotonic()
        with self._controller_lock:
            cached = self._controller_probe
            if not fresh and cached is not None and now - cached[0] < 2.0:
                return [dict(row) for row in cached[1]]
        rows = controllers.detect_controllers()
        with self._controller_lock:
            self._controller_probe = (time.monotonic(), [dict(row) for row in rows])
        return rows

    def controller_status(self, fresh: bool = False) -> dict[str, Any]:
        section = self.controller_config()
        payload = controllers.status(
            section.get("profile") or "auto",
            start_exits_game=bool(section.get("start_exits_game", True)),
            controllers=self.controller_probe(fresh=fresh),
        )
        # `status` lists controller rows; the status poll only needs the facts
        # a UI decides from, and the full rows stay on /api/controllers.
        return payload

    def controller_profile(self) -> str:
        return str(self.controller_status().get("profile") or "keyboard")

    # -- game session ------------------------------------------------------
    def game_session_status(self) -> dict[str, Any]:
        with self._game_lock:
            if not self._game_session:
                return {"active": False}
            payload = dict(self._game_session)
            payload["active"] = True
            return payload

    def _publish_game_event(self, event: str, session: dict[str, Any]) -> None:
        hook = getattr(self, "game_hook", None)
        if hook is None:
            return
        try:
            hook(event, dict(session))
        except Exception as exc:  # noqa: BLE001 - a shell hook must not break play
            self.log(f"game window hook failed ({event}): {exc}")

    def _begin_game_session(self, process: Any, rom: dict[str, Any], mapping: dict[str, Any],
                            emulator_id: str, started_at: float, game_mode: bool) -> None:
        session = {
            "active": True,
            "rom_id": int(rom.get("id") or 0),
            "name": str(rom.get("name") or ""),
            "platform": str(rom.get("platform_fs_slug") or mapping.get("platform") or ""),
            "emulator": emulator_id,
            "pid": getattr(process, "pid", None),
            "started_at": started_at,
            "game_mode": bool(game_mode),
        }
        with self._game_lock:
            self._game_session = session
            self._game_process = process
        self._publish_game_event("started", session)
        self.log(
            f"game session: rom {session['rom_id']} ({session['name']}) started"
            f"{' in Big Picture' if game_mode else ''} pid={session['pid']}"
        )

    def _start_start_watcher(self) -> None:
        section = self.controller_config()
        if not bool(section.get("start_exits_game", True)):
            return
        try:
            paths = controllers.start_paths()
        except Exception as exc:  # noqa: BLE001 - no controllers is not a launch failure
            self.log(f"controller: could not look for Start devices: {exc}")
            return
        if not paths:
            return
        watcher = controllers.StartWatcher(
            paths,
            lambda: self.stop_game("Start"),
            profile=self.controller_profile,
            log=self.log,
        )
        if watcher.start():
            with self._game_lock:
                self._game_input_watcher = watcher
            self.log(f"controller: watching {len(paths)} device(s) for Start")

    def _end_game_session(self, process: Any) -> None:
        watcher = None
        ended: dict[str, Any] | None = None
        with self._game_lock:
            current = self._game_session
            if current and (self._game_process is process or current.get("pid") == getattr(process, "pid", None)):
                ended = dict(current)
                self._game_session = None
                self._game_process = None
                watcher = self._game_input_watcher
                self._game_input_watcher = None
        if watcher is not None:
            try:
                watcher.stop()
            except Exception:  # noqa: BLE001
                pass
        if ended is not None:
            ended["active"] = False
            ended["ended_at"] = time.time()
            self.log(f"game session: rom {ended.get('rom_id')} ended")
            self._publish_game_event("ended", ended)

    def stop_game(self, reason: str = "") -> dict[str, Any]:
        """End the game this service launched, if one is still running."""
        with self._game_lock:
            process = self._game_process
            session = dict(self._game_session or {})
        if process is None or getattr(process, "poll", lambda: 0)() is not None:
            return {**self.game_session_status(), "stopped": False}
        self.log(f"game session: stopping rom {session.get('rom_id')} ({reason or 'requested'})")
        controllers.terminate_process(process, log=self.log)
        return {**self.game_session_status(), "stopped": True}

    def _watch_game_session(self, process: Any) -> None:
        def run() -> None:
            try:
                process.wait()
            except Exception:  # noqa: BLE001
                pass
            finally:
                self._end_game_session(process)
        threading.Thread(target=run, name="rommarcade-game-session", daemon=True).start()

    def kiosk_idle_seconds(self) -> int:
        try:
            return max(0, min(3600, int(self.kiosk_config().get("idle_seconds") or 0)))
        except (TypeError, ValueError):
            return 0

    def kiosk_unlock_minutes(self) -> int:
        try:
            return max(1, min(240, int(self.kiosk_config().get("unlock_minutes") or 10)))
        except (TypeError, ValueError):
            return 10

    def sync_operator_window(self) -> None:
        """Apply the stored unlock window, revoking live unlocks when it shrinks.

        Lowering `unlock_minutes` is a tightening: an existing token would keep
        its grant and `touch()` would slide it onto the new shorter window on
        the next write, so the setting would take effect only after the write it
        was meant to gate (#291).  Every live token is revoked in the same call
        instead.  Raising the value leaves tokens valid; they have something to
        slide into.  The comparison is against the window the sessions were last
        set to, not the raw file, so a stored value the reader clamps is not a
        one-time drop on the first sync.
        """
        minutes = self.kiosk_unlock_minutes()
        previous = self._operator_unlock_minutes
        self._operator_unlock_minutes = minutes
        self.operator.set_window(minutes)
        if minutes < previous:
            self.operator.revoke_all()
            self.log(
                f"kiosk: unlock window lowered {previous} -> {minutes} min; "
                "operator tokens revoked"
            )

    def kiosk_session(self, token: str | None) -> bool:
        """Whether a person is present who unlocked this cabinet.

        Not the write gate: `writes_allowed` also answers "may this request
        write?", which #329 widened to include a keyless lock.  Published as
        `authorized`, one field with one meaning — a session — so a home with
        no PIN cannot report a session that was never created, and #329's gate
        clause cannot change which shell renders (#329).
        """
        if not self.kiosk_enabled():
            return False
        # No `has_pin` here: a keyless home has no gate, so the session it can
        # mint is the whole answer (#333).  It is still a session — false until
        # somebody asks — which is the distinction #329 lost by publishing the
        # write gate, and the reason this is "did a person unlock", not "may
        # this request write".
        return self.operator.valid(token)

    def writes_allowed(self, token: str | None) -> bool:
        """The one predicate every mutating route consults.

        Two gates drifting apart is how a kiosk ends up half-locked; there is
        exactly one answer here and both the config PUT and the launch route
        ask the same question.
        """
        # A lock with no key cannot be enforced: an enabled lock that never got
        # a PIN would refuse every write and offer a remedy that does not exist
        # ("Enter the PIN in Settings" on a home where Settings has no PIN to
        # enter).  `_migrate` can produce exactly that from a v1 file that was
        # enabled before its PIN was written, and #328 makes the state reachable
        # on screen, so the gate stops pretending it is locked.
        if not self.kiosk_enabled() or not self.kiosk_has_pin():
            return True
        if self.operator.valid(token):
            self.operator.touch(token)
            return True
        return False

    def refuse_kiosk_write(self, method: str, path: str, headers: Any) -> None:
        """The kiosk gate, for a route that never reaches `_api`.

        The game and BIOS uploads are relayed by the `Handler` before
        `dispatch()` because their bodies are files, so the check in `_api`
        never sees them.  Same predicate and same answer here, or a cabinet can
        put a game in the library while every other write is refused.
        """
        if method.upper() not in ("POST", "PUT", "DELETE"):
            return
        route = (method.upper(), path.rstrip("/") or "/")
        if route in KIOSK_ALLOWED_WRITES or path.startswith("/api/kiosk/"):
            return
        self._require_operator(headers)

    def _require_operator(self, headers: Any) -> None:
        if not self.writes_allowed(_operator_token(headers)):
            # The gate is desktop-only: the cabinet's writes are the exit and the
            # idle relock, and both answer the 401 ladder instead.  So the
            # sentence names the screen the person is actually on — the fourth
            # use of one idiom — and `kiosk` stays for a bundle in hand.
            #
            # `pinRequired` was removed rather than wired: nothing read it, and a
            # producer with no consumer is deleted, not kept for a someday.
            raise HttpError(
                403,
                # Names the card, not just the page, and says what the remedy
                # costs: unlocking elsewhere does not replay the refused action.
                "Big Picture is locked. Enter the PIN in Settings → Big Picture, then try again.",
                kiosk=True,
            )

    def _record_pin_failure(self) -> int:
        attempts = int(self.kiosk_config().get("failed_attempts") or 0) + 1
        wait = kiosk_policy.backoff_seconds(attempts)
        self.config.update(
            {
                "lock": {
                    "failed_attempts": attempts,
                    "locked_until": (time.time() + wait) if wait else 0,
                }
            }
        )
        return attempts

    def kiosk_unlock(self, pin: Any) -> dict[str, Any]:
        if not self.kiosk_has_pin():
            # Nothing to check, and nothing to destroy: mint the session the
            # person is entitled to and let the desktop render, rather than
            # disabling Big Picture to reach it (#333).
            token = self.operator.grant()
            self.operator.touch(token)
            # Same shape as the PIN path: the route reads `token` and
            # `expires_in` for the cookie, and the status block rides along.
            return {**_both_names({**self.kiosk_status(), "authorized": True}),
                    "token": token, "expires_in": self.operator.window}
        remaining = self.kiosk_locked_until() - time.time()
        if remaining > kiosk_policy.MAX_BACKOFF:
            # A stamp beyond the ladder's ceiling cannot be a real penalty: the
            # longest one is 30 minutes. Repair it rather than clamp the
            # sentence, or a dead battery leaves a cabinet that refuses every
            # PIN forever while politely saying "wait 30 minutes" (#300).
            # `failed_attempts` stays at the cap so the next miss is the longest
            # wait rather than a fresh three guesses.
            self.log(
                f"kiosk: locked_until was {int(remaining)} s ahead, beyond the "
                f"{kiosk_policy.MAX_BACKOFF} s ceiling; clearing the stamp"
            )
            self.config.update({
                "lock": {
                    "locked_until": 0,
                    "failed_attempts": max(
                        int(self.kiosk_config().get("failed_attempts") or 0),
                        len(kiosk_policy.BACKOFF_SECONDS) - 1,
                    ),
                },
            })
            remaining = 0
        if remaining > 0:
            # `locked_until` is a persisted wall-clock stamp, so a dead CMOS
            # battery or a backward NTP step can make this years rather than
            # minutes — and the sentence is the entire remedy on a screen with
            # no other input. Clamp to the ladder's own ceiling: a bad stamp
            # then degrades to a 30-minute wait instead of a brick (#298).
            wait = min(int(remaining) + 1, kiosk_policy.MAX_BACKOFF)
            raise HttpError(
                429,
                kiosk_policy.refusal_sentence(None, wait),
                retry_after=wait,
            )
        kiosk = self.kiosk_config()
        if not kiosk_policy.pin_matches(pin, kiosk.get("pin_salt"), kiosk.get("pin_hash")):
            attempts = self._record_pin_failure()
            self.log(f"kiosk: wrong PIN ({attempts} in a row)")
            retry_after = kiosk_policy.backoff_seconds(attempts)
            left = max(0, kiosk_policy.MAX_ATTEMPTS - attempts)
            detail: dict[str, Any] = {"attempts": attempts, "retry_after": retry_after}
            if left:
                # `0` here would read as "a fresh window of three is coming".
                # It is not: the counter only resets on a correct PIN, so the
                # ladder escalates and the wait sentence is the whole answer.
                detail["attempts_left"] = left
            raise HttpError(
                401,
                kiosk_policy.refusal_sentence(left, retry_after),
                **detail,
            )
        self.config.update({"lock": {"failed_attempts": 0, "locked_until": 0}})
        self.sync_operator_window()
        token = self.operator.grant()
        self.log("kiosk: unlocked by PIN")
        return {"token": token, "expires_in": self.operator.window}

    def kiosk_enable(self, pin: Any) -> dict[str, Any]:
        if not kiosk_policy.valid_pin(pin):
            raise ConfigError("A kiosk PIN is four digits.")
        if self.kiosk_has_pin():
            # "Enter the PIN to confirm" checks the PIN that is already set;
            # it must not replace it with whatever digits were typed. Siblings
            # kiosk_disable and kiosk_set_pin use the same verification path,
            # so 401 shape, attempts and the backoff ladder stay shared.
            self.kiosk_unlock(pin)
        else:
            secret = kiosk_policy.hash_pin(str(pin))
            self.config.set_kiosk_secret(secret["pin_salt"], secret["pin_hash"])
        self.config.update({"lock": {"enabled": True}})
        if not self.kiosk_has_pin():
            raise ConfigError("The kiosk PIN could not be stored.")
        self.sync_operator_window()
        self.log("kiosk: enabled")
        return {**_both_names(self.kiosk_status()), "config": self.config.masked()}

    def kiosk_disable(self, pin: Any) -> dict[str, Any]:
        # A lock with no key cannot be enforced, so there is nothing to unlock
        # before disabling it: asking for a PIN that was never set made "leave"
        # fail on exactly the half-configured home it exists for (#333).
        if self.kiosk_has_pin():
            self.kiosk_unlock(pin)
        self.config.update({"lock": {"enabled": False}})
        self.operator.revoke_all()
        self.log("kiosk: disabled by PIN")
        return {**_both_names(self.kiosk_status()), "config": self.config.masked()}

    def kiosk_set_pin(self, current: Any, pin: Any) -> dict[str, Any]:
        if not kiosk_policy.valid_pin(pin):
            raise ConfigError("A kiosk PIN is four digits.")
        if self.kiosk_has_pin():
            self.kiosk_unlock(current)
        secret = kiosk_policy.hash_pin(str(pin))
        self.config.set_kiosk_secret(secret["pin_salt"], secret["pin_hash"])
        self.log("kiosk: PIN changed")
        return _both_names(self.kiosk_status())


    # -- platform visibility ----------------------------------------------
    # Two different reasons a platform is absent, and they are not the same
    # question: the device cannot run it (`platforms.hidden`) or the cabinet's
    # allowlist does not include it (`kiosk.platforms`).  Both resolve here so
    # every read path answers the same way.
    def visibility_sets(self) -> tuple[set[str], set[str]]:
        cfg = self.config.get()
        hidden = {str(slug).lower() for slug in ((cfg.get("platforms") or {}).get("hidden") or [])}
        allow: set[str] = set()
        if self.kiosk_enabled():
            allow = {str(slug).lower() for slug in ((cfg.get("lock") or {}).get("platforms") or [])}
        return hidden, allow

    @staticmethod
    def _visible(keys: Any, hidden: set[str], allow: set[str]) -> bool:
        return platform_keys_visible(keys, hidden, allow)

    def platform_visible(self, *keys: Any) -> bool:
        hidden, allow = self.visibility_sets()
        return platform_keys_visible(keys, hidden, allow)

    def rom_visible(self, rom: dict[str, Any]) -> bool:
        hidden, allow = self.visibility_sets()
        return rom_platform_visible(rom, hidden, allow)

    def visible_platforms(self) -> list[dict[str, Any]]:
        hidden, allow = self.visibility_sets()
        out: list[dict[str, Any]] = []
        for platform in self.platforms():
            if self._visible(
                (platform.get("fs_slug"), platform.get("slug"), platform.get("id")),
                hidden,
                allow,
            ):
                out.append(platform)
        return out

    def platforms_with_hidden(self) -> list[dict[str, Any]]:
        """Every platform, flagged, for the settings list only."""
        hidden, allow = self.visibility_sets()
        tier = self.hardware_tier()
        out = []
        for platform in self.platforms():
            item = dict(platform)
            item["hidden"] = not self._visible(
                (platform.get("fs_slug"), platform.get("slug"), platform.get("id")),
                hidden,
                allow,
            )
            platform_need = hardware.platform_tier(
                platform.get("fs_slug"), platform.get("slug"), platform.get("id")
            )
            item["required_tier"] = platform_need
            item["too_heavy"] = hardware.too_heavy(platform_need, tier)
            out.append(item)
        return out

    # -- launching ---------------------------------------------------------
    def set_window_action(self, action: str, value: bool | None = None) -> dict[str, Any]:
        """Ask the desktop shell to resize, minimise or close its window.

        The page cannot do this itself: in the desktop app the thing that owns
        the screen is the webview window, not the document.  The shell registers
        one control and names the actions it can carry; `serve` has none and
        says so rather than pretending.
        """
        control = getattr(self, "window_control", None)
        if control is None:
            raise HttpError(
                409,
                "There is no window to move here: this is the browser UI, where the "
                "browser owns its own frame.",
            )
        return control(action, value)

    def set_window_fullscreen(self, fullscreen: bool | None = None) -> dict[str, Any]:
        """Ask the desktop shell for a fullscreen window, or to toggle it.

        The page cannot do this itself: in the desktop app the thing that owns the
        screen is the webview window, not the document, and a browser hands F11 to
        its own chrome.  The shell registers the control; `serve` has none, and
        says so rather than pretending.
        """
        return self.set_window_action("fullscreen", fullscreen)

    def fullscreen_for(self, emulator: Any) -> bool:
        """Per-emulator, defaulting on: a game was asked for, not a desktop."""
        table = (self.config.get().get("launch") or {}).get("fullscreen")
        return launching.fullscreen_enabled(table, emulator)



    def _launch_failure(self, process: Any, log: str, name: str, seconds: float = 2.5,
                        emulator: str = "") -> dict[str, Any] | None:
        """A launch that dies in its first seconds is a failure, not a launch.

        Without this the window simply never appears and the only trace is the
        tail of launcher.log: "half of them just didn't do anything".
        """
        deadline = time.time() + seconds
        while time.time() < deadline:
            if process.poll() is not None:
                break
            time.sleep(0.12)
        if process.poll() is None or process.returncode == 0:
            return None
        tail = _tail(log, 6)
        hint = launching.failure_hint(emulator, tail)
        self.log(f"{name} exited early ({process.returncode}): {tail}")
        return {
            "message": f"{name} stopped right after starting (exit {process.returncode}). {tail}".strip() + hint,
            "tail": tail,
            "hint": hint.strip(),
        }

    def hardware_tier(self) -> str:
        configured = (self.config.get().get("hardware") or {}).get("tier")
        return hardware.effective_tier(configured)

    def hardware_status(self) -> dict[str, Any]:
        return {
            "tier": self.hardware_tier(),
            "detected": hardware.detect_tier(),
            "label": hardware.TIER_LABEL.get(self.hardware_tier(), ""),
        }

    def _warm_library(self) -> None:
        now = _now()
        with self._lock:
            if now - getattr(self, "_warm_library_at", 0.0) < 5.0:
                return
            self._warm_library_at = now
        if not self.active_server():
            return

        def run() -> None:
            try:
                self.library_roms()
            except Exception:
                pass

        threading.Thread(target=run, daemon=True).start()

    def _warm_platforms(self) -> None:
        """Rebuild the platform list in the background after a cache drop.

        The first `/api/platforms` after an install, a rescan or a server switch
        costs seconds (RomM's platform list plus a library scan); warming it means
        the next view opens from a filled cache instead of a spinner.  Throttled
        so a burst of cache drops does not hammer RomM.
        """
        now = _now()
        with self._lock:
            if now - getattr(self, "_warm_at", 0.0) < 5.0:
                return
            self._warm_at = now
        if not self.active_server():
            return

        def run() -> None:
            try:
                self.platforms()
            except Exception:
                pass

        threading.Thread(target=run, daemon=True).start()

    def _watch_scan(self, task_id: str, timeout: float = 900.0,
                    platform_id: int | None = None) -> None:
        """Drop the library cache once the scan this app queued has finished.

        An upload writes the file, and RomM registers it while its scan runs —
        after the caches were rebuilt from a library that did not contain it
        yet.  Without this the new game is invisible on every client (and every
        open window) until the ten-minute TTL runs out, which reads as "the
        upload never showed up".  Poll the task the upload was given, then throw
        the lists away so the next reader builds them from the scanned library.
        """
        deadline = time.monotonic() + timeout
        key = (platform_id, task_id)
        while time.monotonic() < deadline:
            time.sleep(SCAN_WATCH_INTERVAL)
            try:
                task = self.client().task(task_id)
            except (RomMError, HttpError, OSError, AttributeError):
                continue
            status = str((task or {}).get("status") or "").strip().lower()
            if status in ("finished", "failed", "stopped", "canceled", "cancelled", "error"):
                with self._lock:
                    self._cache.pop("library", None)
                    self._cache.pop("platforms", None)
                self.log(f"scan {task_id} {status}: library cache dropped")
                followup = False
                if platform_id is not None:
                    with self._scan_state_lock:
                        self._upload_scan_watchers.discard(key)
                        active = self._active_upload_scans.get(platform_id)
                        if active and active[0] == task_id:
                            self._active_upload_scans.pop(platform_id, None)
                        if platform_id in self._upload_rescan:
                            self._upload_rescan.discard(platform_id)
                            followup = True
                if followup and platform_id is not None:
                    # A second upload landed while this scan was running and
                    # joined it; scan once more so that file is not missed.
                    # That helper starts its own watcher for the new task.
                    new_task, error = self._scan_after_upload(self.client(), platform_id)
                    self.log(f"upload scan follow-up platform {platform_id} task {new_task!r}"
                             + (f" error {error}" if error else ""))
                return
        if platform_id is not None:
            with self._scan_state_lock:
                self._upload_scan_watchers.discard(key)
                active = self._active_upload_scans.get(platform_id)
                if active and active[0] == task_id:
                    self._active_upload_scans.pop(platform_id, None)
            self.log(f"scan {task_id} timed out after {int(timeout)}s; scan lease released")

    def _scan_after_upload(self, client: Any, platform_id: int) -> tuple[str, str]:
        """Queue one quick scan for this platform; concurrent uploads join it.

        Two uploads of the same file both finish the app path: one is the
        creator and one joins the landed row after RomM's O_EXCL refusal, and
        both used to POST /api/tasks/scan.  Overlapping scans can see the same
        file as unknown in both passes and create two game rows (#538), so
        keep one scan in flight per platform.  A joined caller is remembered
        for a follow-up scan once the current task reports finished, so a
        genuinely different file uploaded in the window is still discovered.
        Returns `(task_id, error)`.
        """
        with self._scan_state_lock:
            platform_lock = self._scan_platform_locks.setdefault(platform_id, threading.Lock())
        with platform_lock:
            now = time.monotonic()
            with self._scan_state_lock:
                active = self._active_upload_scans.get(platform_id)
                if active and now - active[1] < SCAN_LEASE_SECONDS:
                    self._upload_rescan.add(platform_id)
                    self.log(f"upload scan join platform {platform_id} task {active[0]} (rescan queued)")
                    return active[0], ""
            try:
                answer = client.scan(platform_ids=[platform_id], scan_type="quick")
            except RomMError as exc:
                self.log(f"upload scan failed platform {platform_id}: {exc}")
                return "", str(exc)
            task_id = str((answer or {}).get("task_id") or "")
            if not task_id:
                return "", ""
            with self._scan_state_lock:
                self._active_upload_scans[platform_id] = (task_id, time.monotonic())
                key = (platform_id, task_id)
                spawn = key not in self._upload_scan_watchers
                if spawn:
                    self._upload_scan_watchers.add(key)
            self.log(f"upload scan queued platform {platform_id} task {task_id}")
            if spawn:
                threading.Thread(
                    target=self._watch_scan,
                    args=(task_id, 900.0, platform_id),
                    daemon=True,
                ).start()
            return task_id, ""

    def _rom_installed(self, rom_id: int, platform: str) -> None:
        """A finished install changes a platform's folder and installed count.

        Patch the cached answers in place instead of dropping the platform and
        library lists.  Rebuilding the platform list is expensive (each platform
        with BIOS does its own directory scan), and every game detail resolves
        its mapping through that list, so dropping it left Play/Uninstall stale
        for many seconds after an install or uninstall finished.
        """
        self._install_state_changed(int(rom_id), str(platform or ""))

    def _install_state_changed(self, rom_id: int, platform: str) -> None:
        """Bring cached install-derived fields up to date after install/uninstall."""
        counts: dict[str, int] = {}
        for record in self.state.installs():
            key = str(record.get("platform") or "")
            if key:
                counts[key] = counts.get(key, 0) + 1
        exists: dict[str, bool] = {}
        with self._lock:
            entry = self._cache.get("platforms")
            rows = entry[1] if entry and isinstance(entry[1], list) else None
            for row in rows or []:
                local = row.get("local") if isinstance(row, dict) else None
                if not isinstance(local, dict):
                    continue
                key = str(local.get("platform") or "")
                slug = str(row.get("fs_slug") or row.get("slug") or "")
                local["installed_count"] = counts.get(key, counts.get(slug, 0))
                path = str(local.get("path") or "")
                if path:
                    local["exists"] = os.path.isdir(path)
                if key:
                    exists[key] = bool(local.get("exists"))
            server_id = self.config.get().get("active_server")
            prefix = f"rom:{server_id}:"
            self._search_index = None
            for key, cached in self._cache.items():
                if not key.startswith(prefix):
                    continue
                data = cached[1]
                if not isinstance(data, dict):
                    continue
                mapping = data.get("mapping") if isinstance(data.get("mapping"), dict) else None
                same_platform = bool(
                    platform and mapping is not None
                    and str(mapping.get("platform") or "") == platform
                )
                if int(data.get("id") or 0) == rom_id:
                    data["installed"] = self.state.install_for(rom_id)
                if mapping is not None and same_platform:
                    pkey = str(mapping.get("platform") or "")
                    if pkey in exists:
                        mapping["exists"] = exists[pkey]

    def client(self, server: dict[str, Any] | None = None, url: str | None = None, auth: dict[str, Any] | None = None, timeout: float = 25.0) -> RomMClient:
        if server is None:
            server = self.config.active_server()
        if server:
            return RomMClient(
                url or server.get("url", ""),
                auth if auth is not None else server.get("auth") or {"mode": "none"},
                tls_verify=bool(server.get("tls_verify", True)),
                timeout=timeout,
            )
        if url:
            return RomMClient(url, auth or {"mode": "none"}, timeout=timeout)
        raise HttpError(409, "No RomM server is configured yet.")

    def active_server(self) -> dict[str, Any] | None:
        return self.config.active_server()


    def require_provider(self) -> None:
        """Installs and launches need EmuLibrary, the one provider there is."""
        self.require_emulibrary()

    # -- emulation -------------------------------------------------------
    def emulation_section(self) -> dict[str, Any]:
        cfg = self.config.get()
        section = cfg.get("emulation") or {}
        return section if isinstance(section, dict) else {}

    def emulator_choice(self, platform: Any) -> str:
        """The emulator this installation remembers for one platform.

        The table is keyed by EmuLibrary's platform id (`gc`, not RomM's `ngc`),
        so both spellings resolve.  An empty answer means the library picks.
        """
        section = self.emulation_section()
        table = section.get("platform_emulators")
        if not isinstance(table, dict):
            return ""
        key = ""
        try:
            key = str(self.emulibrary.platform_id(str(platform or "")) or "")
        except Exception:  # noqa: BLE001 - reading a setting must not need the provider
            key = ""
        for candidate in (key, str(platform or "").strip().lower()):
            if not candidate:
                continue
            value = table.get(candidate)
            if value:
                return str(value)
        return ""

    def emulation_status(self) -> dict[str, Any]:
        """EmuLibrary's state, and whether the app is allowed to use it.

        There is one provider.  A missing package is not a reason to fake a
        second one: the status says `unavailable` and the reason, and every
        route that needs a provider refuses with that sentence.
        """
        section = self.emulation_section()
        enabled = bool(section.get("enabled", True))
        library = self.emulibrary.status()
        reason = ""
        provider = "emulibrary"
        if not enabled:
            provider = "off"
            reason = "Emulator management is off."
        elif not library.get("available"):
            provider = "unavailable"
            reason = library.get("error") or "EmuLibrary is unavailable."
        return {
            "enabled": enabled,
            "provider": provider,
            "reason": reason,
            "emulibrary": library,
        }

    def require_emulation(self) -> dict[str, Any]:
        status = self.emulation_status()
        if not status["enabled"]:
            raise HttpError(
                409,
                "Emulator management is turned off. Turn it back on in Settings, Emulators.",
                # A cause the browser can act on: this one is our switch, not
                # RomM's API, and a 409 alone cannot tell them apart (#221).
                code="emulation_off",
            )
        if status["provider"] == "unavailable":
            raise HttpError(409, status.get("reason") or "EmuLibrary is unavailable.")
        return status

    def _cheevos_call(self, fn, *args, **kwargs):
        """Run one EmuLibrary call and keep its domain status on the way out."""
        try:
            return fn(*args, **kwargs)
        except EmuLibraryUnavailable as exc:
            raise HttpError(409, str(exc)) from None
        except Exception as exc:  # noqa: BLE001 - a domain error keeps its status
            status = int(getattr(exc, "http_status", 0) or 400)
            raise HttpError(status, str(exc)) from None

    def require_emulibrary(self) -> dict[str, Any]:
        return self.require_emulation()

    def emulation_bios_root(self) -> str:
        try:
            return str(self.emulibrary.layout().get("bios_root") or "")
        except Exception:  # noqa: BLE001 - fall back rather than hiding the panel
            return ""

    # -- updates ----------------------------------------------------------
    def downloads_busy(self) -> bool:
        return any(
            job.get("status") in ("queued", "downloading", "extracting") for job in self.downloads.list()
        )

    def _focus_window(self) -> None:
        """Bring the desktop window forward because a link just landed.

        The press came from a browser that is on top, so a navigation the user
        cannot see reads as a button that did nothing. A shell without a window
        (a service run, or a backend that cannot raise one) leaves this unset,
        and a raise that fails must not cost the target.
        """
        hook = self.focus_hook
        if hook is None:
            return
        try:
            hook()
        except Exception:  # noqa: BLE001 - the link still lands
            pass

    def request_exit(self) -> None:
        """Quit so a freshly installed copy can take over the port and the window."""
        hook = self.exit_hook
        if hook is None:
            self.log("an update is installed; restart RomMArcade to run it")
            return
        try:
            hook()
        except Exception as exc:  # noqa: BLE001 - a broken hook must not hide the update
            self.log(f"the desktop shell would not close for the update: {exc}")

    # -- RomM data --------------------------------------------------------
    def library_roms(self) -> list[dict[str, Any]]:
        """Every visible RomM entry that is actually a game.

        RomM happily scans whatever sits in a platform folder, so an emulator
        install (xenia.sh, cache/, LICENSE) can appear as a "rom".  The library
        only takes entries with a real game file; emulator management belongs
        to the emulator provider, not to the game shelf.
        """
        cached = self._cache_get("library", LIBRARY_TTL)
        if cached is not None and not self._library_moved():
            return cached
        with self._library_lock:
            cached = self._cache_get("library", LIBRARY_TTL)
            if cached is not None and not self._library_moved():
                return cached
            return self._build_library()

    def _library_moved(self) -> bool:
        """True when RomM's list no longer matches the cached library snapshot.

        The snapshot lives for ten minutes, and a scan this app did not queue -
        RomM's own web UI, another device, a watched folder - never tells it the
        library changed, so an uploaded game stayed invisible while the counts
        on the server had already moved.  Ask RomM how many entries it has (one
        cheap request, throttled to `LIBRARY_PROBE_INTERVAL`) and rebuild when
        the number no longer matches the one the snapshot was built from, so a
        new game shows up in about a minute instead of after the TTL.
        """
        if self._cache_get("library", LIBRARY_TTL) is None:
            return False
        built_total = self._cache_get("library-total", LIBRARY_TTL)
        if built_total is None:
            return False
        now = _now()
        with self._lock:
            if now - self._library_probe_at < LIBRARY_PROBE_INTERVAL:
                return False
            self._library_probe_at = now
        try:
            total = int(self.client().roms(limit=1).get("total") or 0)
        except (RomMError, HttpError, OSError):
            return False
        if total == int(built_total):
            return False
        with self._lock:
            self._cache.pop("library", None)
            self._cache.pop("library-total", None)
            # The platform rows carry the per-platform counts, so they moved too.
            self._cache.pop("platforms", None)
        self.log(f"library changed on RomM ({built_total} -> {total}); rebuilding")
        return True

    def _last_library_copy(self) -> list[dict[str, Any]]:
        """The last snapshot, whatever its age; [] when there is none.

        `_cache_get` hides an entry once the TTL passes, but a copy older than
        the TTL is exactly what a failed rebuild has to fall back on.
        """
        with self._lock:
            entry = self._cache.get("library")
            value = entry[1] if entry else None
        return list(value) if isinstance(value, list) else []

    def _build_library(self) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        try:
            # The shelf keeps covers, genres and the top-level file name; it
            # never uses the provider metadata blobs (RetroAchievements arrays
            # alone reach 100 KB per game).  Leaving them out makes each page a
            # fifth of the size and the parse noticeably cheaper.  Pages are
            # fetched a few at a time: RomM serves 500 rows per request, so a
            # 2,300-game library used to be five slow round trips in a row
            # before the home page could paint.
            first = self.client().roms(
                limit=500, offset=0, with_files=True, with_provider_metadata=False,
            )
            batches: dict[int, list[dict[str, Any]]] = {0: first.get("items") or []}
            total = int(first.get("total") or 0)
            step = len(batches[0])
            if step and total:
                offsets = list(range(step, min(total, MAX_LIBRARY), step))
                if len(offsets) == 1:
                    more = self.client().roms(
                        limit=500, offset=offsets[0], with_files=True,
                        with_provider_metadata=False,
                    )
                    batches[offsets[0]] = more.get("items") or []
                elif offsets:
                    from concurrent.futures import ThreadPoolExecutor

                    def page(offset: int) -> tuple[int, list[dict[str, Any]]]:
                        data = self.client().roms(
                            limit=500, offset=offset, with_files=True,
                            with_provider_metadata=False,
                        )
                        return offset, data.get("items") or []

                    with ThreadPoolExecutor(max_workers=min(4, len(offsets))) as pool:
                        for offset, batch in pool.map(page, offsets):
                            batches[offset] = batch
            for offset in sorted(batches):
                items.extend(_trim_rom(rom) for rom in batches[offset] if _is_game_rom(rom))
        except RomMError as exc:
            # The read failed.  Answering an empty list made "RomM would not
            # answer" look like "the library is empty" (and cached that lie for
            # ten minutes).  A previous copy is served and marked stale; with no
            # copy there is genuinely nothing to show, so the error surfaces.
            previous = self._last_library_copy()
            if not previous:
                raise
            with self._lock:
                self._library_stale = str(exc)
            self.log(f"library: serving the last copy, RomM did not answer: {exc}")
            return previous
        with self._lock:
            self._library_probe_at = _now()
            self._library_stale = ""
        self._cache_set("library-total", total)
        collapsed = collapse_sibling_roms(items)
        self._save_library_snapshot(collapsed, total)
        return self._cache_set("library", collapsed)

    def _library_snapshot_path(self) -> str:
        server = self.active_server() or {}
        ident = str(server.get("id") or "").strip()
        safe = "".join(ch for ch in ident if ch.isalnum() or ch in "-_")[:64]
        if not safe:
            return ""
        return os.path.join(cache_dir(), "libraries", f"{safe}.json")

    def _load_library_snapshot(self) -> None:
        path = self._library_snapshot_path()
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as handle:
                payload = json.load(handle)
            if not isinstance(payload, dict) or int(payload.get("schema") or 0) != 1:
                return
            items = payload.get("items")
            if not isinstance(items, list) or "total" not in payload:
                return
            total = int(payload.get("total") or 0)
        except (OSError, ValueError, TypeError):
            return
        now = _now()
        with self._lock:
            self._cache["library"] = (now, items)
            self._cache["library-total"] = (now, total)
            self._library_probe_at = 0.0

    def _save_library_snapshot(self, items: list[dict[str, Any]], total: int) -> None:
        path = self._library_snapshot_path()
        if not path:
            return
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            temp = f"{path}.{os.getpid()}.tmp"
            with open(temp, "w", encoding="utf-8") as handle:
                json.dump(
                    {"schema": 1, "saved_at": _now(), "total": int(total), "items": items},
                    handle, ensure_ascii=False, separators=(",", ":"),
                )
            os.replace(temp, path)
        except (OSError, TypeError, ValueError) as exc:
            self.log(f"library snapshot could not be saved: {exc}")

    def refresh_library(self) -> dict[str, Any]:
        """Forget the library and platform lists, then answer with what is there.

        The header's Refresh button only invalidated the browser's queries, so
        it re-read the same ten-minute-old snapshot and an upload RomM had
        already scanned stayed invisible.  Dropping the server-side caches is
        what makes that button mean what it says; rebuilding here (rather than
        leaving it to the next reader) also gives the toast a real count.
        """
        with self._lock:
            self._cache.pop("library", None)
            self._cache.pop("library-total", None)
            self._cache.pop("platforms", None)
            self._library_probe_at = 0.0
        games = len(self.library_roms())
        self._warm_platforms()
        return {"ok": True, "games": games}

    def _game_ids(self) -> set[int]:
        return {int(rom["id"]) for rom in self.library_roms() if rom.get("id") is not None}

    def game_installs(self) -> list[dict[str, Any]]:
        ids = self._game_ids()
        return [entry for entry in self.state.installs() if int(entry.get("rom_id") or 0) in ids]

    def game_history(self, limit: int = 30) -> list[dict[str, Any]]:
        ids = self._game_ids()
        history = [entry for entry in self.state.history(100) if int(entry.get("rom_id") or 0) in ids]
        return history[:limit]

    def uninstall(self, rom_id: int, remove_saves: bool = True) -> dict[str, Any]:
        """Remove an installed ROM.  Saves live in RomM and on the emulator's own
        tree, so nothing here deletes them; `remove_saves` is kept for the API
        shape and always reports zero."""
        entry = self.state.install_for(int(rom_id))
        if not entry:
            raise HttpError(404, "That game is not installed on this machine.")
        for job in self.downloads.list():
            if int(job.get("rom_id") or 0) == int(rom_id) and job.get("status") in (
                "queued",
                "downloading",
                "extracting",
            ):
                raise HttpError(409, "That game is still installing.")
        target = os.path.abspath(entry.get("path") or "")
        mapping: dict[str, Any] = {}
        try:
            platform = self.resolve_platform(entry.get("platform") or entry.get("platform_slug"))
            mapping = platform.get("local") or {}
        except HttpError:
            mapping = {}
        allowed = [mapping.get("path") or ""]
        safe = False
        for base in allowed:
            if not base:
                continue
            try:
                if os.path.commonpath([os.path.abspath(base), target]) == os.path.abspath(base):
                    safe = True
                    break
            except ValueError:
                continue
        if not target or not safe:
            raise HttpError(400, "Refusing to remove a path outside this machine's game folders.")
        target_is_file = os.path.isfile(target)
        stem = os.path.basename(target.rstrip(os.sep))
        if target_is_file:
            stem = os.path.splitext(stem)[0]
        if os.path.islink(target) or target_is_file:
            os.unlink(target)
        elif os.path.isdir(target):
            shutil.rmtree(target)
        elif os.path.exists(target):
            raise HttpError(409, "That install is not a file or folder RomMArcade can remove.")
        removed_saves: list[str] = []
        self.state.forget(int(rom_id))
        platform_key = str(mapping.get("platform") or entry.get("platform") or "")
        self._install_state_changed(int(rom_id), platform_key)
        self.log(
            f"uninstalled rom {rom_id} -> {entry.get('path')} "
            f"(saves removed: {len(removed_saves)})"
        )
        return {
            "removed": True,
            "rom_id": int(rom_id),
            "path": entry.get("path"),
            "saves_removed": len(removed_saves),
            "saves": removed_saves,
        }

    def platforms(self) -> list[dict[str, Any]]:
        cached = self._cache_get("platforms", PLATFORMS_TTL)
        if cached is not None:
            return cached
        with self._platforms_lock:
            cached = self._cache_get("platforms", PLATFORMS_TTL)
            if cached is not None:
                return cached
            return self._build_platforms()

    def _build_platforms(self) -> list[dict[str, Any]]:
        server = self.active_server()
        if not server:
            return []
        raw = self.client(server).platforms()
        provider_status = self.emulation_status()
        provider = provider_status.get("provider") or "off"
        enabled = bool(provider_status.get("enabled")) and provider not in ("off", "unavailable")
        installs = self.state.installs()
        counts: dict[str, int] = {}
        for entry in installs:
            counts[str(entry.get("platform") or "")] = counts.get(str(entry.get("platform") or ""), 0) + 1
        game_counts: dict[str, int] = {}
        library = self._cache_get("library", LIBRARY_TTL)
        if library is None:
            # Do not make the first paint wait for the full scan; RomM's own
            # count is close enough until the background build lands.
            self._warm_library()
        for game in library or []:
            if game.get("hidden_sibling"):
                continue
            key = str(game.get("platform_fs_slug") or game.get("platform_slug") or "")
            game_counts[key] = game_counts.get(key, 0) + 1
        out = []
        for platform in raw:
            fs_slug = str(platform.get("fs_slug") or platform.get("slug") or "")
            if enabled:
                try:
                    mapping = self.emulibrary.platform_mapping(
                        fs_slug, emulator=self.emulator_choice(fs_slug) or None,
                    )
                except Exception as exc:  # noqa: BLE001 - provider boundary
                    self.log(f"EmuLibrary mapping failed for {fs_slug}: {exc}")
                    mapping = None
                if mapping is None:
                    # EmuLibrary's catalogue is narrower than this library
                    # (no atari2600, gamegear, xbox360): the platform row says
                    # so plainly instead of offering a Play button that cannot work.
                    mapping = _empty_mapping(fs_slug, platform, "emulibrary")
            else:
                mapping = _empty_mapping(fs_slug, platform, "disabled")
            mapping["enabled"] = enabled
            item = dict(platform)
            item["logo_url"] = f"/api/platform-logo/{platform.get('id')}" if platform.get("url_logo") else ""
            item["logo_normalized"] = PIL_AVAILABLE
            item["game_count"] = game_counts.get(fs_slug, int(platform.get("rom_count") or 0))
            item["is_game_platform"] = fs_slug.lower() not in TOOL_PLATFORMS
            item["local"] = {
                **_public_mapping(mapping, enabled),
                "installed_count": counts.get(mapping.get("platform") or "", counts.get(fs_slug, 0)),
                "provider": provider,
                "launch_provider": provider,
                "fullscreen_flag": launching.supports(mapping.get("launcher")),
            }
            out.append(item)
        out.sort(key=lambda p: (str(p.get("display_name") or p.get("name") or "").lower()))
        return self._cache_set("platforms", out)

    def platform_index(self) -> dict[str, dict[str, Any]]:
        index: dict[str, dict[str, Any]] = {}
        for platform in self.platforms():
            for key in (
                str(platform.get("id") or ""),
                str(platform.get("slug") or "").lower(),
                str(platform.get("fs_slug") or "").lower(),
            ):
                if key:
                    index[key] = platform
        return index

    def resolve_platform(self, key: str | int | None) -> dict[str, Any]:
        index = self.platform_index()
        if key is None:
            raise HttpError(400, "A platform is required.")
        found = index.get(str(key)) or index.get(str(key).lower())
        if not found:
            raise HttpError(404, "No such platform in this RomM library.")
        return found

    # -- adding platforms --------------------------------------------------
    @staticmethod
    def _platform_choice(platform: dict[str, Any]) -> dict[str, Any]:
        """Trim a supported-platform row to what the picker needs."""
        fs_slug = str(platform.get("fs_slug") or platform.get("slug") or "").strip()
        name = str(platform.get("name") or fs_slug)
        return {
            "fs_slug": fs_slug,
            "slug": str(platform.get("slug") or fs_slug),
            "name": name,
            "display_name": str(platform.get("display_name") or name),
            "family_name": str(platform.get("family_name") or ""),
            "category": str(platform.get("category") or ""),
            "generation": platform.get("generation"),
            "url_logo": str(platform.get("url_logo") or ""),
        }

    @staticmethod
    def _platform_action_error(exc: RomMError, action: str, scope: str = "platforms.write") -> HttpError:
        if exc.status == 403:
            return HttpError(
                403,
                f"RomM refused to {action}: this client token needs the {scope} "
                "scope. Re-pair RomMArcade, or create a token with that scope in RomM.",
            )
        if exc.status == 404:
            return HttpError(
                409,
                "This RomM server does not offer adding platforms from the API. "
                "RomM 5.4 or newer is needed.",
            )
        return HttpError(exc.status or 502, str(exc))

    @staticmethod
    def _used_platform_keys(platforms: Any) -> set[str]:
        used: set[str] = set()
        for platform in platforms if isinstance(platforms, list) else []:
            if not isinstance(platform, dict):
                continue
            for key in (platform.get("fs_slug"), platform.get("slug")):
                if key:
                    used.add(str(key).lower())
        return used

    def supported_platforms(self) -> dict[str, Any]:
        """RomM's catalogue minus the platforms this library already uses.

        The catalogue is what RomM can recognise: a supported slug gets
        metadata and emulator support, while anything else is a custom folder
        without either. Used means either key RomM indexes a platform by, so a
        folder alias (`super_nintendo` for `snes`) cannot offer its canonical
        slug as new.
        """
        server = self.active_server()
        if not server:
            raise HttpError(400, "No RomM server is configured.")
        client = self.client(server)
        try:
            supported = client.supported_platforms()
            current = client.platforms()
        except RomMError as exc:
            raise self._platform_action_error(exc, "read the platform catalogue", "platforms.read") from None

        used = self._used_platform_keys(current)
        rows: list[dict[str, Any]] = []
        seen: set[str] = set()
        for platform in supported:
            if not isinstance(platform, dict):
                continue
            choice = self._platform_choice(platform)
            fs_slug = choice["fs_slug"]
            slug = choice["slug"]
            if not fs_slug or fs_slug.lower() in used or slug.lower() in used:
                continue
            if fs_slug.lower() in seen:
                continue
            seen.add(fs_slug.lower())
            rows.append(choice)
        rows.sort(key=lambda row: (
            str(row.get("display_name") or row.get("name") or "").casefold(),
            str(row.get("fs_slug") or ""),
        ))
        return {"platforms": rows, "available": len(rows), "supported": len(supported)}

    def add_platform(self, body: dict[str, Any]) -> dict[str, Any]:
        """Create a platform folder in RomM, then give it a display name.

        RomM creates the folder and scans it synchronously, so the platform is
        in `GET /api/platforms` before this returns. That is also why the UI
        can open it and upload the first game straight away.
        """
        server = self.active_server()
        if not server:
            raise HttpError(400, "No RomM server is configured.")
        fs_slug = str((body or {}).get("fs_slug") or "").strip()
        custom_name = str((body or {}).get("custom_name") or "").strip()
        if not fs_slug:
            raise HttpError(400, "A platform folder name is required.")
        if len(fs_slug) > PLATFORM_SLUG_MAX:
            raise HttpError(400, f"A platform folder name is {PLATFORM_SLUG_MAX} characters or fewer.")
        if not PLATFORM_SLUG_RE.fullmatch(fs_slug):
            raise HttpError(
                400,
                "Use lowercase letters, numbers and dashes for the folder name, "
                "like my-homebrew-console.",
            )
        if fs_slug.lower() in TOOL_PLATFORMS:
            raise HttpError(
                400,
                f"'{fs_slug}' is reserved by RomMArcade for its own tool folder.",
            )
        if len(custom_name) > PLATFORM_NAME_MAX:
            raise HttpError(400, f"A display name is {PLATFORM_NAME_MAX} characters or fewer.")

        client = self.client(server)
        try:
            current = client.platforms()
        except RomMError as exc:
            raise self._platform_action_error(exc, "read the platform list", "platforms.read") from None
        if fs_slug.lower() in self._used_platform_keys(current):
            raise HttpError(409, f"RomM already has a '{fs_slug}' platform.")

        try:
            created = client.add_platform(fs_slug)
        except RomMError as exc:
            raise self._platform_action_error(exc, "add the platform") from None
        if not isinstance(created, dict) or not created:
            raise HttpError(502, "RomM accepted the platform but did not return it.")

        warning = ""
        if custom_name:
            try:
                platform_id = int(created.get("id") or 0)
            except (TypeError, ValueError):
                platform_id = 0
            if platform_id > 0:
                try:
                    updated = client.update_platform(platform_id, custom_name=custom_name)
                    if updated:
                        created = updated
                except RomMError as exc:
                    # The folder exists; only the label did not stick. Say so
                    # rather than failing an action that already happened.
                    warning = (
                        "The platform was added, but RomM would not save its display name: "
                        f"{exc}"
                    )
            else:
                warning = "The platform was added, but RomM did not return an id to name it."

        self._cache_forget("platforms")
        self._cache_forget("library")
        item = dict(created)
        item["logo_url"] = (
            f"/api/platform-logo/{item.get('id')}" if item.get("url_logo") else ""
        )
        item["game_count"] = int(item.get("rom_count") or 0)
        item["is_game_platform"] = fs_slug.lower() not in TOOL_PLATFORMS
        return {"platform": item, "warning": warning}

    def emulibrary_emulators(self, platform: str | None = None) -> dict[str, Any]:
        self.require_emulation()
        try:
            return self.emulibrary.emulators(platform)
        except EmuLibraryUnavailable as exc:
            raise HttpError(409, str(exc)) from None
        except Exception as exc:  # noqa: BLE001 - optional backend boundary
            self.log("EmuLibrary emulator scan failed: " + "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
            raise HttpError(502, f"EmuLibrary could not scan emulators: {exc}") from None

    def emulibrary_platform(self, platform: str) -> dict[str, Any]:
        self.require_emulation()
        try:
            return self.emulibrary.platform_info(
                platform, emulator=self.emulator_choice(platform) or None,
            )
        except EmuLibraryUnavailable as exc:
            raise HttpError(409, str(exc)) from None
        except Exception as exc:  # noqa: BLE001
            self.log("EmuLibrary platform scan failed: " + "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
            raise HttpError(502, f"EmuLibrary could not inspect this platform: {exc}") from None

    def choose_platform_emulator(self, platform: str, body: dict[str, Any]) -> dict[str, Any]:
        """Remember one platform's emulator, or clear it back to the library's pick."""
        self.require_emulibrary()
        key = self.emulibrary.platform_id(platform) or str(platform or "").strip().lower()
        if not key:
            raise HttpError(400, "A platform is required.")
        try:
            mapping = self.emulibrary.platform_mapping(key)
        except EmuLibraryUnavailable as exc:
            raise HttpError(409, str(exc)) from None
        if mapping is None:
            raise HttpError(404, "EmuLibrary does not know that platform.")
        platform_id = str(mapping.get("platform") or key)
        requested = str(body.get("emulator") or "").strip()
        candidates = [
            str(row.get("id") or "") for row in mapping.get("emulators") or []
            if isinstance(row, dict)
        ]
        if requested and requested not in candidates:
            name = str(mapping.get("name") or platform_id)
            raise HttpError(400, f"{requested} is not an emulator EmuLibrary lists for {name}.")
        self.config.set_platform_emulator(platform_id, requested)
        self._cache_forget_mappings()
        updated: dict[str, Any] = self.emulibrary.platform_mapping(
            platform_id, emulator=requested or None,
        ) or mapping
        row = updated.get("emulator")
        chosen = row if isinstance(row, dict) else {}
        return {
            "platform": platform_id,
            "emulator": str(updated.get("launcher") or ""),
            "emulator_name": str(updated.get("launcher_name") or ""),
            "emulator_choice": requested,
            "emulator_installed": bool(chosen.get("installed")),
            "emulators": _public_mapping(updated, True)["emulators"],
            "mapping": _public_mapping(updated, True),
        }

    def emulation_input(self, platform: str) -> dict[str, Any]:
        """The platform's emulator, and whether a connected pad is bound to it."""
        info = self.emulibrary_platform(platform) if platform else {}
        chosen = info.get("emulator") or {}
        emulator_id = str(chosen.get("id") or "")
        payload: dict[str, Any] = {
            "platform": info.get("platform") or platform,
            "emulator": emulator_id,
            "emulator_name": str(chosen.get("name") or ""),
            "supported": emulator_id == "azahar",
            "pads": inputs.pads(),
        }
        if emulator_id == "azahar":
            payload["input"] = inputs.azahar_input_status()
        else:
            payload["input"] = {
                "ready": False,
                "reason": (f"{payload['emulator_name'] or 'This emulator'} keeps its own controller "
                           "settings; RomMArcade only binds Azahar's pad for you."),
                "config": "",
                "profile": "",
                "profiles": [],
            }
        return payload

    def emulation_prepare_input(self, body: dict[str, Any]) -> dict[str, Any]:
        """Write the pad profile now: the Emulator tab's button, and a repair."""
        platform = str(body.get("platform") or "")
        if platform:
            info = self.emulibrary_platform(platform)
            emulator_id = str((info.get("emulator") or {}).get("id") or "")
            if emulator_id and emulator_id != "azahar":
                name = (info.get("emulator") or {}).get("name") or emulator_id
                raise HttpError(
                    409,
                    f"{name} does not take a pad profile from RomMArcade.",
                )
        result = inputs.ensure_azahar_pad(force=True, data_root=data_dir())
        result["pads"] = inputs.pads()
        return {"input": result}

    def emulibrary_bios(self, platform: str, emulator: str | None = None) -> dict[str, Any]:
        self.require_emulation()
        if not emulator:
            emulator = self.emulator_choice(platform) or None
        try:
            return self.emulibrary.bios(platform, emulator)
        except EmuLibraryUnavailable as exc:
            raise HttpError(409, str(exc)) from None
        except Exception as exc:  # noqa: BLE001
            self.log("EmuLibrary BIOS scan failed: " + "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
            raise HttpError(502, f"EmuLibrary could not scan BIOS files: {exc}") from None

    def emulibrary_saves(self, platform: str, emulator: str | None = None,
                         checksum: bool = False, include_missing: bool = False) -> dict[str, Any]:
        self.require_emulation()
        try:
            return self.emulibrary.saves(
                platform, emulator, checksum=checksum, include_missing=include_missing,
            )
        except EmuLibraryUnavailable as exc:
            raise HttpError(409, str(exc)) from None
        except Exception as exc:  # noqa: BLE001
            self.log("EmuLibrary save scan failed: " + "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
            raise HttpError(502, f"EmuLibrary could not scan saves: {exc}") from None

    def emulibrary_configs(self, *, emulator: str | None = None, platform: str | None = None,
                           device: str | None = None, q: str | None = None,
                           limit: int = 50) -> dict[str, Any]:
        self.require_emulation()
        try:
            return self.emulibrary.configs(
                emulator=emulator, platform=platform, device=device, q=q, limit=limit,
            )
        except EmuLibraryUnavailable as exc:
            raise HttpError(409, str(exc)) from None
        except Exception as exc:  # noqa: BLE001
            self.log("EmuLibrary config list failed: " + "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
            raise HttpError(502, f"EmuLibrary could not list configs: {exc}") from None

    def emulibrary_config(self, id_or_slug: str) -> dict[str, Any]:
        self.require_emulation()
        try:
            return self.emulibrary.render_config(id_or_slug)
        except EmuLibraryUnavailable as exc:
            raise HttpError(409, str(exc)) from None
        except Exception as exc:  # noqa: BLE001
            self.log("EmuLibrary config render failed: " + "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
            raise HttpError(404, f"EmuLibrary could not render this config: {exc}") from None

    def emulibrary_layout(self) -> dict[str, Any]:
        self.require_emulation()
        try:
            return self.emulibrary.layout()
        except EmuLibraryUnavailable as exc:
            raise HttpError(409, str(exc)) from None
        except Exception as exc:  # noqa: BLE001
            self.log("EmuLibrary layout read failed: " + "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
            raise HttpError(502, f"EmuLibrary could not read the layout: {exc}") from None

    def emulibrary_set_layout(self, body: dict[str, Any]) -> dict[str, Any]:
        self.require_emulibrary()
        try:
            layout = self.emulibrary.set_layout(body or {}, create=bool((body or {}).get("create", False)))
        except EmuLibraryUnavailable as exc:
            raise HttpError(409, str(exc)) from None
        except Exception as exc:  # noqa: BLE001
            try:
                from emulibrary.core.errors import EmuError

                if isinstance(exc, EmuError):
                    raise HttpError(
                        exc.http_status or 400, str(exc), code=exc.code,
                        details=exc.details, remediation=exc.remediation,
                    ) from None
            except ImportError:
                pass
            self.log("EmuLibrary layout update failed: " + "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
            raise HttpError(409, f"EmuLibrary could not save the layout: {exc}") from None
        self._cache_clear()
        return layout

    def emulibrary_launch(self, platform: str, rom_path: str,
                          emulator: str | None = None, core: str | None = None) -> dict[str, Any]:
        self.require_emulibrary()
        try:
            return self.emulibrary.launch_plan(platform, rom_path, emulator=emulator, core=core)
        except EmuLibraryUnavailable as exc:
            raise HttpError(409, str(exc)) from None
        except Exception as exc:  # noqa: BLE001
            try:
                from emulibrary.core.errors import EmuError

                if isinstance(exc, EmuError):
                    raise HttpError(
                        exc.http_status or 400, str(exc), code=exc.code,
                        details=exc.details, remediation=exc.remediation,
                    ) from None
            except ImportError:
                pass
            self.log("EmuLibrary launch plan failed: " + "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
            raise HttpError(409, f"EmuLibrary could not build a launch plan: {exc}") from None

    def emulibrary_install(self, body: dict[str, Any]) -> dict[str, Any]:
        self.require_emulibrary()
        emulator = str(body.get("emulator") or "").strip()
        if not emulator:
            raise HttpError(400, "An emulator id is required.")
        method = str(body.get("method") or "").strip() or None
        dry_run = bool(body.get("dry_run", True))
        scope = str(body.get("scope") or "").strip() or None
        allow_sudo = bool(body.get("allow_sudo", False))
        try:
            return self.emulibrary.install(
                emulator, method=method, dry_run=dry_run, scope=scope, allow_sudo=allow_sudo,
            )
        except EmuLibraryUnavailable as exc:
            raise HttpError(409, str(exc)) from None
        except Exception as exc:  # noqa: BLE001
            self.log("EmuLibrary install failed: " + "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
            raise HttpError(409, f"EmuLibrary could not start the install: {exc}") from None

    def emulibrary_uninstall(self, body: dict[str, Any]) -> dict[str, Any]:
        self.require_emulibrary()
        emulator = str(body.get("emulator") or "").strip()
        if not emulator:
            raise HttpError(400, "An emulator id is required.")
        kind = str(body.get("kind") or "").strip() or None
        dry_run = bool(body.get("dry_run", False))
        try:
            result = self.emulibrary.uninstall(emulator, kind=kind, dry_run=dry_run)
        except EmuLibraryUnavailable as exc:
            raise HttpError(409, str(exc)) from None
        except Exception as exc:  # noqa: BLE001
            try:
                from emulibrary.core.errors import EmuError

                if isinstance(exc, EmuError):
                    raise HttpError(
                        exc.http_status or 400, str(exc), code=exc.code,
                        details=exc.details, remediation=exc.remediation,
                    ) from None
            except ImportError:
                pass
            self.log("EmuLibrary uninstall failed: " + "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
            raise HttpError(409, f"EmuLibrary could not uninstall the emulator: {exc}") from None
        self._cache_clear()
        return {"uninstall": result, "emulation": self.emulation_status()}

    def emulibrary_cores(self, platform: str, emulator: str = "retroarch") -> dict[str, Any]:
        self.require_emulation()
        try:
            return self.emulibrary.cores(platform, emulator)
        except EmuLibraryUnavailable as exc:
            raise HttpError(409, str(exc)) from None
        except Exception as exc:  # noqa: BLE001
            self.log("EmuLibrary core scan failed: " + "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
            raise HttpError(502, f"EmuLibrary could not inspect cores: {exc}") from None

    def emulibrary_core_install(self, body: dict[str, Any]) -> dict[str, Any]:
        self.require_emulibrary()
        platform = str(body.get("platform") or "").strip()
        core = str(body.get("core") or "").strip()
        emulator = str(body.get("emulator") or "retroarch").strip() or "retroarch"
        if not platform or not core:
            raise HttpError(400, "A platform and core are required.")
        try:
            result = self.emulibrary.install_core(
                platform, core, emulator,
                allow_download=bool(body.get("allow_download", False)),
                force=bool(body.get("force", False)),
            )
        except EmuLibraryUnavailable as exc:
            raise HttpError(409, str(exc)) from None
        except Exception as exc:  # noqa: BLE001
            try:
                from emulibrary.core.errors import EmuError

                if isinstance(exc, EmuError):
                    raise HttpError(
                        exc.http_status or 400, str(exc), code=exc.code,
                        details=exc.details, remediation=exc.remediation,
                    ) from None
            except ImportError:
                pass
            self.log("EmuLibrary core install failed: " + "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
            raise HttpError(409, f"EmuLibrary could not install the core: {exc}") from None
        self._cache_clear()
        return {"core": result, "cores": self.emulibrary.cores(platform, emulator)}

    def emulibrary_core_uninstall(self, body: dict[str, Any]) -> dict[str, Any]:
        self.require_emulibrary()
        platform = str(body.get("platform") or "").strip()
        core = str(body.get("core") or "").strip()
        emulator = str(body.get("emulator") or "retroarch").strip() or "retroarch"
        if not platform or not core:
            raise HttpError(400, "A platform and core are required.")
        try:
            result = self.emulibrary.uninstall_core(platform, core, emulator)
        except EmuLibraryUnavailable as exc:
            raise HttpError(409, str(exc)) from None
        except Exception as exc:  # noqa: BLE001
            try:
                from emulibrary.core.errors import EmuError

                if isinstance(exc, EmuError):
                    raise HttpError(
                        exc.http_status or 400, str(exc), code=exc.code,
                        details=exc.details, remediation=exc.remediation,
                    ) from None
            except ImportError:
                pass
            self.log("EmuLibrary core uninstall failed: " + "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
            raise HttpError(409, f"EmuLibrary could not uninstall the core: {exc}") from None
        self._cache_clear()
        return {"core": result, "cores": self.emulibrary.cores(platform, emulator)}

    def emulibrary_job(self, job_id: str) -> dict[str, Any]:
        self.require_emulibrary()
        try:
            job = self.emulibrary.job(job_id)
        except EmuLibraryUnavailable as exc:
            raise HttpError(409, str(exc)) from None
        except Exception as exc:  # noqa: BLE001
            raise HttpError(404, f"EmuLibrary install job not found: {exc}") from None
        self._note_emulation_job(job)
        return job

    def emulibrary_jobs(self, limit: int = 25) -> dict[str, Any]:
        self.require_emulibrary()
        try:
            jobs = self.emulibrary.jobs(limit=limit)
        except EmuLibraryUnavailable as exc:
            raise HttpError(409, str(exc)) from None
        except Exception as exc:  # noqa: BLE001
            raise HttpError(502, f"EmuLibrary could not list install jobs: {exc}") from None
        for job in jobs if isinstance(jobs, list) else []:
            if isinstance(job, dict):
                self._note_emulation_job(job)
        return jobs

    def _note_emulation_job(self, job: dict[str, Any]) -> None:
        """Drop cached mapping answers once an emulator job reaches a terminal state.

        `rom_detail` caches the whole enriched game for two minutes, mapping
        included, so a game page keeps answering "RetroArch is not installed"
        (and offers Install) long after the emulator landed: an emulator install
        is a background job and this poll is the only place its completion is
        seen.  The mapping is the part that changed, not RomM's metadata, so
        forget the mapping-bearing answers instead of the library.
        """
        state = str(job.get("state") or "")
        job_id = str(job.get("id") or "")
        if not job_id or state not in ("succeeded", "failed", "canceled"):
            return
        with self._lock:
            if job_id in self._emulation_done_seen:
                return
            self._emulation_done_seen.add(job_id)
        self._cache_forget_mappings()

    def emulibrary_snapshot(self) -> dict[str, Any]:
        return self.emulation_status()

    # -- search -----------------------------------------------------------
    def search_index(self) -> searchlib.SearchIndex:
        """The cached cross-type pool, built on first use per server."""
        with self._lock:
            if self._search_index is None:
                self._search_index = searchlib.SearchIndex(_AppSearchSources(self))
            return self._search_index

    def search(self, query: str, types: list[str] | None = None, limit: int = searchlib.DEFAULT_LIMIT,
               fresh: bool = False) -> dict[str, Any]:
        """One ranked result set over every kind of thing this app holds.

        An unknown `types` value is the caller's error (400); a source that
        fails is not (200, that type marked unavailable with a cause code).
        """
        try:
            searchlib.parse_types(types)
        except ValueError as exc:
            raise HttpError(400, str(exc)) from None
        return self.search_index().search(query, types=types, limit=int(limit), fresh=fresh)

    def library_snapshot(self) -> dict[str, Any]:
        """EmuLibrary's directory layout, with one row per platform worth creating.

        The library owns the layout (its config file, its presets, its folder
        naming); this is a read of that decision plus the live game counts, so
        the setup page and Settings show the same roots the installer uses.
        """
        try:
            layout = self.emulibrary.layout()
        except Exception as exc:  # noqa: BLE001 - the setup page must still draw
            return {
                "configured": False, "error": f"{type(exc).__name__}: {exc}",
                "root": "", "roms_root": "", "bios_root": "", "exists": False,
                "preset": "", "presets": [], "platforms": [], "mapped": 0,
            }
        rows: list[dict[str, Any]] = []
        if self.active_server():
            try:
                platforms = self.platforms()
            except (RomMError, HttpError):
                platforms = []
            # The setup preview decides which folders to create, so it wants the
            # exact game counts, not the fast approximation a cold platform list
            # carries for the rails.
            exact: dict[str, int] = {}
            try:
                for game in self.library_roms():
                    if game.get("hidden_sibling"):
                        continue
                    key = str(game.get("platform_fs_slug") or game.get("platform_slug") or "")
                    exact[key] = exact.get(key, 0) + 1
            except RomMError:
                exact = {}
            for platform in platforms:
                if platform.get("is_game_platform") is False:
                    continue
                slug = str(platform.get("fs_slug") or platform.get("slug") or "")
                games = int(exact.get(slug) or platform.get("game_count") or platform.get("rom_count") or 0)
                if games <= 0 or not slug:
                    continue
                local = platform.get("local") or {}
                rows.append({
                    "platform": slug,
                    "name": platform.get("display_name") or platform.get("name") or slug,
                    "games": games,
                    "folder": local.get("dir") or slug,
                    "dir": local.get("dir") or "",
                    "path": local.get("path") or "",
                    "exists": bool(local.get("exists")),
                })
        # The layout presets that describe a RomM library or a self-contained
        # folder; a provider-shaped tree is EmuLibrary's own business.
        presets = [
            preset for preset in layout.get("presets") or []
            if str(preset.get("id")) not in ("emudeck",)
        ]
        return {
            "preset": layout.get("preset") or "",
            "requested_preset": layout.get("requested_preset") or "",
            "naming": layout.get("naming") or "",
            "configured": bool(layout.get("configured")),
            "root": layout.get("root") or "",
            "roms_root": layout.get("roms_root") or "",
            "bios_root": layout.get("bios_root") or "",
            "exists": bool(layout.get("exists")),
            "presets": presets,
            "platforms": rows,
            "mapped": len([row for row in rows if row["exists"]]),
        }

    def save_library(self, body: dict[str, Any]) -> dict[str, Any]:
        """Create or change the game folder layout through EmuLibrary."""
        mode = str(body.get("mode") or body.get("preset") or "").strip().lower()
        if mode in ("", "none", "later", "skip"):
            return {"library": self.library_snapshot(), "created": []}
        root = str(body.get("root") or "").strip()
        payload: dict[str, Any] = {"preset": mode}
        if root:
            payload["root"] = root
        try:
            layout = self.emulibrary.set_layout(payload, create=bool(body.get("create", True)))
        except EmuLibraryUnavailable as exc:
            raise HttpError(409, str(exc)) from None
        except Exception as exc:  # noqa: BLE001 - domain errors keep their status
            status = int(getattr(exc, "http_status", 0) or 400)
            raise HttpError(status, str(exc)) from None
        created = [str(item) for item in layout.get("created") or []]
        # The setup preview promises one folder per platform in the RomM library;
        # EmuLibrary creates its roots, so the platform folders are made here.
        if bool(body.get("create", True)) and self.active_server():
            self._cache_clear()
            try:
                for platform in self.platforms():
                    if platform.get("is_game_platform") is False:
                        continue
                    directory = str((platform.get("local") or {}).get("path") or "")
                    if not directory:
                        continue
                    if os.path.isdir(directory):
                        continue
                    os.makedirs(directory, exist_ok=True)
                    created.append(os.path.basename(directory))
            except (RomMError, HttpError, OSError) as exc:
                self.log(f"could not create the platform folders: {exc}")
        self._cache_clear()
        self.log(
            f"game library {layout.get('preset')} -> {layout.get('roms_root')} "
            f"({len(created)} folders created)"
        )
        return {"library": self.library_snapshot(), "created": created}

    def rom_detail(self, rom_id: int, use_cache: bool = True) -> dict[str, Any]:
        key = f"rom:{self.config.get().get('active_server')}:{int(rom_id)}"
        if use_cache:
            cached = self._cache_get(key, 120)
            if cached is not None:
                if not self.rom_visible(cached):
                    raise HttpError(404, "That game is not on this device.")
                # Install state and the star change without touching the RomM
                # metadata, so refresh them even on a cached detail.
                cached["installed"] = self.state.install_for(int(rom_id))
                cached["favorite"] = int(rom_id) in self.favorite_ids()
                cached["play_next"] = int(rom_id) in self.play_next_ids()
                cached["has_playtime"] = _state_has_playtime(getattr(self, "state", None), int(rom_id))
                cached.update(self._highscore_fields(cached))
                return cached
        rom = self.client().rom(int(rom_id))
        if not rom.get("files"):
            data = self.client().roms(rom_ids=[int(rom_id)], with_files=True, limit=1)
            items = data.get("items") or []
            if items:
                rom = items[0]
        if not _is_game_rom(rom):
            raise HttpError(404, "That RomM entry is not a game.")
        if not self.rom_visible(rom):
            # A bookmark, a deep link or a stale page must not walk a cabinet
            # onto a platform the operator turned off.  404, not 403: saying
            # "hidden" confirms it exists.
            raise HttpError(404, "That game is not on this device.")
        # A hidden sibling still opens its own page; copy its version group from
        # the library so the picker is there too.
        library = next(
            (entry for entry in self.library_roms() if int(entry.get("id") or 0) == int(rom_id)),
            None,
        )
        if library:
            for field in ("version_count", "versions", "hidden_sibling", "version_of"):
                if library.get(field) is not None:
                    rom[field] = library[field]
        enriched = self.enrich_rom(rom, detail=True)
        enriched.update(self._highscore_fields(enriched))
        return self._cache_set(key, enriched)

    def enrich_rom(self, rom: dict[str, Any], detail: bool = False) -> dict[str, Any]:
        fs_slug = str(rom.get("platform_fs_slug") or rom.get("platform_slug") or "")
        mapping: dict[str, Any] = {}
        platform: dict[str, Any] = {}
        try:
            platform = self.resolve_platform(fs_slug or rom.get("platform_id"))
            mapping = platform.get("local") or {}
        except HttpError:
            mapping = {}
        installed = self.state.install_for(int(rom.get("id"))) if rom.get("id") else None
        target = ""
        try:
            if mapping:
                target = install_path(rom, mapping)
        except (InstallError, Exception):
            target = ""
        cover = rom.get("path_cover_large") or rom.get("url_cover") or ""
        game_file = rom_file(rom) or {}
        metadatum = rom.get("metadatum")
        if not isinstance(metadatum, dict):
            metadatum = {}
        hltb_metadata = rom.get("hltb_metadata")
        if not isinstance(hltb_metadata, dict):
            hltb_metadata = {}
        out = {
            "id": rom.get("id"),
            "name": rom.get("name") or rom.get("fs_name") or "",
            "platform_id": rom.get("platform_id"),
            "platform_slug": rom.get("platform_slug"),
            "platform_fs_slug": rom.get("platform_fs_slug") or fs_slug,
            "platform_name": rom.get("platform_display_name") or (mapping or {}).get("name") or "",
            # The company is the top crumb on every game page; RomM keeps it on
            # the platform row, not on the rom.
            "platform_company": str(platform.get("family_name") or platform.get("manufacturer") or ""),
            "size": int(rom.get("fs_size_bytes") or 0),
            "has_multiple_files": bool(rom.get("has_multiple_files")),
            "cover": cover,
            "cover_small": rom.get("path_cover_small") or "",
            "file_name": game_file.get("file_name") or rom.get("fs_name") or "",
            # The list view is a table of the same facts RomM's gallery lists:
            # the file's own name and the metadata columns, present even when
            # the detail page has never been opened.
            "fs_name": str(rom.get("fs_name") or ""),
            "created_at": str(rom.get("created_at") or ""),
            "first_release_date": _release_timestamp_ms(metadatum.get("first_release_date")),
            "average_rating": _positive_float(metadatum.get("average_rating")),
            "hltb_main_story": _positive_seconds(hltb_metadata.get("main_story")),
            "languages": _text_list(rom.get("languages")),
            "regions": _text_list(rom.get("regions")),
            "target": target,
            "installed": installed,
            "has_playtime": _state_has_playtime(getattr(self, "state", None), int(rom.get("id") or 0)),
            # RomM 5.5 classifies each file by release type (a `hacks/` folder
            # gives `hack`, `translations/` gives `translation`, and so on). The
            # shelf only needs the game file's own type.
            "release_type": str(game_file.get("category") or ""),
            "version": str(rom.get("version") or ""),
            # Steam-matched games get a launcher action; RomM fills this from
            # Steam's app list during a scan.
            "steam_id": int(rom.get("steam_id") or 0) or None,
            "mapping": _public_mapping(mapping, True),
            "version_count": int(rom.get("version_count") or 1),
            "versions": rom.get("versions") or [],
            # RomM stores favorites and the Play Next queue as collection
            # membership, so both flags come from the collections cache rather
            # than from the rom row.
            "favorite": int(rom.get("id") or 0) in self.favorite_ids(),
            "play_next": int(rom.get("id") or 0) in self.play_next_ids(),
            # Every shelf needs the genre labels, not only the detail page: the
            # filter pills are built from them and the home rows group by them.
            "genres": _rom_genres(rom),
        }
        if detail:
            igdb = rom.get("igdb_metadata")
            if not isinstance(igdb, dict):
                igdb = {}
            hltb = hltb_metadata
            screenshots = []
            for shot in rom.get("merged_screenshots") or []:
                path = shot.get("path") if isinstance(shot, dict) else shot
                if isinstance(path, str) and path:
                    screenshots.append(path)
            hero_candidates = _hero_candidates(rom)
            rom_id = int(rom.get("id") or 0)
            out.update(
                {
                    "summary": rom.get("summary") or "",
                    "players": metadatum.get("player_count") or "",
                    "release_year": _release_year(metadatum.get("first_release_date")),
                    "companies": metadatum.get("companies") or [],
                    "developers": metadatum.get("developers") or [],
                    "publishers": metadatum.get("publishers") or [],
                    "franchises": metadatum.get("franchises") or [],
                    "meta_collections": metadatum.get("collections") or [],
                    "game_modes": metadatum.get("game_modes") or [],
                    "age_ratings": _age_rating_rows(rom),
                    "hltb": {key: hltb.get(key) for key in (
                        "main_story", "main_story_count",
                        "main_plus_extra", "main_plus_extra_count",
                        "completionist", "completionist_count",
                        "all_styles", "all_styles_count",
                    ) if hltb.get(key) is not None},
                    "similar_igdb": _igdb_card_rows(igdb.get("similar_games")),
                    # The absolute game folder when the platform has one; the
                    # Patcher saves there instead of Downloads.
                    "patch_folder": _game_folder(mapping),
                    "screenshots": screenshots,
                    # The game page's wide art: a server hero/fanart slot
                    # first, then a screenshot; the cover aura is the page's
                    # own last fallback, so it is named but not proxied here.
                    "hero": f"/api/hero/{rom_id}" if hero_candidates and rom_id else "",
                    "hero_source": hero_candidates[0][0] if hero_candidates else (
                        "cover" if cover else ""
                    ),
                    "files": _detail_files(rom),
                    "target_name": rom_target_name(rom),
                    "media": _rom_media(rom),
                    "has_notes": bool(rom.get("has_notes")),
                    "has_soundtrack": bool(rom.get("has_soundtrack")),
                    "soundtrack_count": len([f for f in rom.get("files") or []
                                             if isinstance(f, dict)
                                             and str(f.get("category") or "").lower() == "soundtrack"]),
                    "notes_count": len(rom.get("all_user_notes") or []),
                    "ra_id": int(rom.get("ra_id") or 0),
                    "achievement_count": _achievement_count(rom),
                }
            )
        return out

    def _highscore_fields(self, rom: dict[str, Any]) -> dict[str, Any]:
        """Whether this game's page offers a Highscores tab.

        hi2txt has a description for 3,000-odd machines; a game it does not
        describe has no scores to read, so the tab is not offered at all rather
        than shown empty.  Asked on every read, like the install state, so
        installing hi2txt while the app is open is enough.
        """
        service = getattr(self, "highscores", None)
        if service is None:
            return {"highscore_supported": False, "highscore_game": ""}
        try:
            enabled = service.enabled()
            name = highscore_game_name(rom) if enabled else ""
            supported = bool(name) and highscore_supported(name, service.section(), service.decoder())
        except Exception:  # noqa: BLE001 - a missing tool is not a page error
            return {"highscore_supported": False, "highscore_game": ""}
        return {"highscore_supported": supported, "highscore_game": name}

    # -- media ------------------------------------------------------------
    def _forget_rom(self, rom_id: int) -> None:
        key = f"rom:{self.config.get().get('active_server')}:{int(rom_id)}"
        with self._lock:
            self._cache.pop(key, None)

    def rom_media(self, rom_id: int, fresh: bool = False) -> dict[str, Any]:
        detail = self.rom_detail(int(rom_id), use_cache=not fresh)
        media = detail.get("media")
        if not isinstance(media, dict):
            media = _rom_media(detail)
        return media

    def _media_action(self, action: str, scope: str, call):
        try:
            return call()
        except RomMError as exc:
            if exc.status == 403:
                raise ConfigError(
                    f"RomM refused the {action}: this client token needs the {scope} scope. "
                    f"Re-pair the server or create a token with {scope} in RomM."
                ) from None
            raise

    @staticmethod
    def _upload_body(body: dict[str, Any], limit: int, noun: str) -> tuple[str, bytes]:
        file_name = str(body.get("file_name") or "").strip()
        encoded = body.get("content") or ""
        if not file_name or not encoded:
            raise ConfigError(f"Choose a {noun} file to upload.")
        if "/" in file_name or "\\" in file_name or file_name in (".", ".."):
            raise ConfigError("That file name cannot be stored on the server.")
        try:
            content = base64.b64decode(str(encoded), validate=True)
        except (ValueError, TypeError):
            raise ConfigError(f"The {noun} file could not be decoded.") from None
        if not content:
            raise ConfigError(f"The {noun} file is empty.")
        if len(content) > limit:
            raise ConfigError(f"That {noun} file is larger than {limit // (1024 * 1024)} MB.")
        return file_name, content

    def _media_refresh(self, rom_id: int, result: Any = None) -> dict[str, Any]:
        self._forget_rom(rom_id)
        return {"ok": True, "result": result or {}, "media": self.rom_media(rom_id, fresh=True)}

    def upload_rom_doc(self, rom_id: int, category: str, body: dict[str, Any]) -> dict[str, Any]:
        noun = "manual" if category == "manual" else "walkthrough"
        if category not in ("manual", "walkthrough"):
            raise HttpError(400, "Unknown media category.")
        file_name, content = self._upload_body(body, 64 * 1024 * 1024, noun)
        result = self._media_action(
            f"{noun} upload",
            "roms.write",
            lambda: self.client().upload_rom_doc(int(rom_id), category, file_name, content),
        )
        return self._media_refresh(int(rom_id), result)

    def add_gamefaqs_walkthrough(self, rom_id: int, body: dict[str, Any]) -> dict[str, Any]:
        url = str(body.get("url") or "").strip()
        if not url.lower().startswith("https://gamefaqs.gamespot.com/"):
            raise ConfigError("Paste an https://gamefaqs.gamespot.com guide URL.")
        result = self._media_action(
            "GameFAQs fetch",
            "roms.write",
            lambda: self.client().add_gamefaqs_walkthrough(int(rom_id), url),
        )
        return self._media_refresh(int(rom_id), result)

    def delete_rom_doc(self, rom_id: int, body: dict[str, Any]) -> dict[str, Any]:
        category = str(body.get("category") or "")
        if category not in ("manual", "walkthrough"):
            raise ConfigError("Say whether the file is a manual or a walkthrough.")
        file_id = int(body.get("file_id") or 0)
        if file_id <= 0:
            raise ConfigError("A file id is required.")
        result = self._media_action(
            "document delete",
            "roms.write",
            lambda: self.client().delete_rom_doc(int(rom_id), category, file_id),
        )
        return self._media_refresh(int(rom_id), result)

    def redownload_manual(self, rom_id: int) -> dict[str, Any]:
        result = self._media_action(
            "manual download",
            "roms.write",
            lambda: self.client().redownload_manual(int(rom_id)),
        )
        return self._media_refresh(int(rom_id), result)

    def delete_scraped_manual(self, rom_id: int) -> dict[str, Any]:
        result = self._media_action(
            "manual delete",
            "roms.write",
            lambda: self.client().delete_manual(int(rom_id)),
        )
        return self._media_refresh(int(rom_id), result)

    def upload_rom_screenshot(self, rom_id: int, body: dict[str, Any]) -> dict[str, Any]:
        file_name, content = self._upload_body(body, 24 * 1024 * 1024, "screenshot")
        result = self._media_action(
            "screenshot upload",
            "assets.write",
            lambda: self.client().upload_screenshot(int(rom_id), file_name, content),
        )
        return self._media_refresh(int(rom_id), result)

    def delete_rom_screenshot(self, rom_id: int, screenshot_id: int) -> dict[str, Any]:
        result = self._media_action(
            "screenshot delete",
            "assets.write",
            lambda: self.client().delete_screenshot(int(screenshot_id)),
        )
        return self._media_refresh(int(rom_id), result)

    def delete_rom_file(self, rom_id: int, file_id: int) -> dict[str, Any]:
        """Remove one file from a game, or the game itself when it is the last ROM.

        RomM's file route drops one row and its bytes, and leaves a rom with no
        files behind for the next scan to clean up — so the last ROM file goes
        through the whole-rom route instead: that removes the row, the folder
        around it and the game's resources in one request.  The answer says
        which happened, so the page can either repaint its file list or leave a
        page for a game that no longer exists.
        """
        rom_id, file_id = int(rom_id), int(file_id)
        rom = self.rom_detail(rom_id)
        files = [row for row in rom.get("files") or [] if row.get("id") is not None]
        target = next((row for row in files if int(row["id"]) == file_id), None)
        if target is None:
            raise HttpError(404, "That file is no longer part of this game.")
        if not _is_rom_file(target):
            raise ConfigError(
                "That file is not a ROM. Remove it from its own tab: Media for a "
                "manual, a walkthrough or a screenshot, Soundtrack for a track."
            )
        last = len([row for row in files if _is_rom_file(row)]) <= 1
        try:
            if last:
                answer = self.client().delete_rom(rom_id)
                if int(answer.get("successful_items") or 0) < 1:
                    reason = "; ".join(str(err) for err in answer.get("errors") or [])
                    raise HttpError(409, reason or "RomM did not remove the game.")
            else:
                self.client().delete_rom_file(rom_id, file_id)
        except RomMError as exc:
            if exc.status == 403:
                raise ConfigError(
                    "RomM refused the removal: this client token needs the roms.write "
                    "scope, and its RomM account needs permission to delete ROMs. Pair "
                    "RomMArcade again, or add the scope to its token in RomM."
                ) from None
            raise HttpError(404 if exc.status == 404 else 502, str(exc)) from None
        # The game page, the shelf and the platform counts all mention this file;
        # a removed game also leaves the jukebox and the library short an entry.
        self._soundtrack_changed(rom_id)
        self._forget_key("library")
        self._forget_key("platforms")
        self._warm_platforms()
        self.log(f"files: removed {target.get('file_name')} from rom {rom_id}"
                 + (", and the game with it" if last else ""))
        return {
            "ok": True,
            "removed": {
                "file_id": file_id,
                "file_name": str(target.get("file_name") or ""),
                "category": str(target.get("category") or "game"),
            },
            "game_removed": last,
            "files_left": 0 if last else len(files) - 1,
        }

    def _read_media(self, opener, kind: str, file_name: str) -> tuple[int, dict[str, str], bytes]:
        response = opener()
        try:
            declared = response.headers.get("Content-Type") or ""
            data = response.read(MEDIA_LIMIT + 1)
        finally:
            response.close()
        if len(data) > MEDIA_LIMIT:
            raise HttpError(502, "That media file is larger than RomMArcade will serve.")
        content_type = _media_content_type(kind, declared, data)
        headers = {
            "Content-Type": content_type,
            "Content-Disposition": _content_disposition("inline", file_name),
            "Cache-Control": "private, max-age=300",
        }
        return 200, headers, data

    def media_manual(self, rom_id: int) -> tuple[int, dict[str, str], bytes]:
        media = self.rom_media(int(rom_id))
        item = next(
            (entry for entry in (media.get("manual") or {}).get("items") or [] if entry.get("scraped")),
            None,
        )
        if not item:
            raise HttpError(404, "This game has no scraped manual.")
        path = str(item.get("path") or "")
        if not path:
            raise HttpError(404, "RomM does not say where that manual is stored.")
        relative = path if path.startswith("/") else "/assets/romm/resources/" + path.lstrip("/")
        return self._read_media(
            lambda: self.client().open(relative, timeout=120),
            str(item.get("kind") or "pdf"),
            str(item.get("file_name") or "manual.pdf"),
        )

    def media_doc(self, rom_id: int, file_id: int) -> tuple[int, dict[str, str], bytes]:
        media = self.rom_media(int(rom_id))
        buckets = [
            (media.get("manual") or {}).get("items") or [],
            media.get("walkthroughs") or [],
            (media.get("screenshots") or {}).get("files") or [],
        ]
        item = next(
            (
                entry
                for bucket in buckets
                for entry in bucket
                if int(entry.get("file_id") or 0) == int(file_id)
            ),
            None,
        )
        if not item:
            raise HttpError(404, "That media file is not part of this game.")
        name = str(item.get("file_name") or "")
        return self._read_media(
            lambda: self.client().open_media_file(int(file_id), name),
            str(item.get("kind") or "file"),
            name or "document",
        )

    def media_asset(self, rom_id: int, path: str) -> tuple[int, dict[str, str], bytes]:
        path = str(path or "")
        if not path.startswith("/assets/romm/") or ".." in path:
            raise HttpError(400, "That URL is not a RomM media asset.")
        media = self.rom_media(int(rom_id))
        known = {
            str(shot.get("path") or "")
            for shot in (media.get("screenshots") or {}).get("scraped") or []
        }
        if path not in known:
            raise HttpError(404, "That screenshot is not part of this game.")
        return self._read_media(
            lambda: self.client().open(path, timeout=60),
            "image",
            os.path.basename(path),
        )

    def roms(self, platform_key: str | None, search: str, limit: int, offset: int, sort: str,
             fresh: bool = False, genres: list[str] | None = None) -> dict[str, Any]:
        if fresh:
            # A scan just registered a game: this list must not come from the cache
            # that was built before it ran, and the platform counts moved with it.
            self._cache_forget("library")
            self._cache_forget("platforms")
        platform = None
        if platform_key and platform_key not in ("all", "*"):
            platform = self.resolve_platform(platform_key)
        hidden, allow = self.visibility_sets()
        items = [
            rom for rom in self.library_roms()
            if not rom.get("hidden_sibling") and rom_platform_visible(rom, hidden, allow)
        ]
        if platform is not None:
            platform_id = int(platform.get("id") or 0)
            slugs = {str(platform.get("slug") or "").lower(), str(platform.get("fs_slug") or "").lower()}
            items = [
                rom for rom in items
                if int(rom.get("platform_id") or 0) == platform_id
                or str(rom.get("platform_slug") or "").lower() in slugs
                or str(rom.get("platform_fs_slug") or "").lower() in slugs
            ]
        wanted = _genre_keys(genres)
        if wanted:
            # Several genres are a union, like RomM's own filter: a game needs
            # one of the selected labels, not all of them.
            items = [rom for rom in items if wanted & _rom_genre_keys(rom)]
        term = (search or "").strip().casefold()
        if term:
            items = [
                rom for rom in items
                if term in str(rom.get("name") or "").casefold()
                or term in str(rom.get("fs_name") or "").casefold()
                or term in str(rom.get("platform_display_name") or "").casefold()
                or term in str(rom.get("platform_fs_slug") or "").casefold()
            ]
        _sort_roms(items, sort)
        total = len(items)
        page = items[offset : offset + limit]
        stale = bool(getattr(self, "_library_stale", ""))
        return {
            "items": [self.enrich_rom(rom) for rom in page],
            "total": total,
            "limit": limit,
            "offset": offset,
            # True when these rows are the last copy RomM sent and its rom list
            # could not be re-read; the shelf says so instead of claiming the
            # library is empty.
            "stale": stale,
        }

    def _shelf_roms(self, platform_key: str | None = None) -> list[dict[str, Any]]:
        """The visible games, optionally narrowed to one platform.

        `roms()` filters the same way for the grid; this is the shared start
        for the genre reads, which need the whole set rather than one page.
        """
        hidden, allow = self.visibility_sets()
        items = [
            rom for rom in self.library_roms()
            if not rom.get("hidden_sibling") and rom_platform_visible(rom, hidden, allow)
        ]
        key = str(platform_key or "").strip()
        if key and key not in ("all", "*"):
            platform = self.resolve_platform(key)
            platform_id = int(platform.get("id") or 0)
            slugs = {str(platform.get("slug") or "").lower(), str(platform.get("fs_slug") or "").lower()}
            items = [
                rom for rom in items
                if int(rom.get("platform_id") or 0) == platform_id
                or str(rom.get("platform_slug") or "").lower() in slugs
                or str(rom.get("platform_fs_slug") or "").lower() in slugs
            ]
        return items

    def genre_facet(self, platform_key: str | None = None) -> dict[str, Any]:
        """The genre labels in the library, with how many games carry each.

        The filter's dropdown is built from this: a label with no game behind
        it is a dead end, and the count says what picking it will leave on
        screen.  Labels are folded for counting so two spellings are one row,
        and the spelling RomM gave first is the one shown.
        """
        counts: dict[str, int] = {}
        spellings: dict[str, str] = {}
        for rom in self._shelf_roms(platform_key):
            for genre in _rom_genres(rom):
                key = genre.casefold()
                spellings.setdefault(key, genre)
                counts[key] = counts.get(key, 0) + 1
        rows = [
            {"name": spellings[key], "count": count}
            for key, count in sorted(counts.items(), key=lambda item: (-item[1], spellings[item[0]].casefold()))
        ]
        return {"genres": rows, "total": len(rows)}

    def genre_shelves(self, limit: int = 6, per: int = 18) -> dict[str, Any]:
        """Home rows of one genre each, ordered by what this machine plays.

        Netflix's shape, not the library's: the genres are counted from play
        history so a row answers "more of what I play", and a machine that has
        played nothing yet falls back to the library's largest genres instead
        of showing an empty shelf.  A genre with one or two games behind it is
        skipped while there are larger ones left — a two-card row reads as a
        bug — but the tail is used when it is all there is.
        """
        limit = max(1, min(12, int(limit or 6)))
        per = max(1, min(50, int(per or 18)))
        items = self._shelf_roms()
        by_id = {int(rom["id"]): rom for rom in items if rom.get("id") is not None}
        plays: dict[str, int] = {}
        spellings: dict[str, str] = {}
        freshness: dict[str, int] = {}
        played = 0
        for rank, entry in enumerate(self.state.history(300)):
            rom = by_id.get(int(entry.get("rom_id") or 0))
            if rom is None:
                continue
            played += 1
            for genre in _rom_genres(rom):
                key = genre.casefold()
                spellings.setdefault(key, genre)
                plays[key] = plays.get(key, 0) + 1
                freshness.setdefault(key, rank)
        counts: dict[str, int] = {}
        for rom in items:
            for genre in _rom_genres(rom):
                key = genre.casefold()
                spellings.setdefault(key, genre)
                counts[key] = counts.get(key, 0) + 1
        by_size = [key for key, _ in sorted(counts.items(), key=lambda item: (-item[1], item[0]))]
        if plays:
            # Played genres lead, then the library's biggest ones top the shelf
            # up to a full screen: one played genre should not shrink the home
            # page to a single row.
            ordered = sorted(plays, key=lambda key: (-plays[key], freshness.get(key, 10_000), key))
            ordered += [key for key in by_size if key not in plays]
            basis = "plays"
        else:
            ordered = by_size
            basis = "library"
        # One pass over the library rather than one per genre: a big library has
        # a few hundred labels and every game is checked once.
        by_genre: dict[str, list[dict[str, Any]]] = {}
        for rom in items:
            for key in _rom_genre_keys(rom):
                by_genre.setdefault(key, []).append(rom)
        rows: list[dict[str, Any]] = []
        # Prefer rows with something to scroll; a library of tiny genres still
        # gets shelves rather than nothing at all.
        for minimum in (3, 1):
            rows = []
            for key in ordered:
                found = by_genre.get(key) or []
                if len(found) < minimum:
                    continue
                found.sort(
                    key=lambda rom: str(rom.get("created_at") or rom.get("updated_at") or ""),
                    reverse=True,
                )
                genre = spellings.get(key) or key
                rows.append({
                    "genre": genre,
                    "title": f"{genre} games",
                    "plays": plays.get(key, 0),
                    "total": len(found),
                    "items": [self.enrich_rom(rom) for rom in found[:per]],
                })
                if len(rows) >= limit:
                    break
            if rows:
                break
        return {"rows": rows, "basis": basis, "played": played}

    def _bios_context(self, platform_id: int) -> dict[str, Any]:
        root = self.emulation_bios_root()
        platform = self.resolve_platform(platform_id)
        slug = str(platform.get("fs_slug") or platform.get("slug") or "")
        provider = self.emulation_status().get("provider")
        if provider == "emulibrary":
            mapping = self.emulibrary.platform_mapping(
                slug, emulator=self.emulator_choice(slug) or None,
            ) or _empty_mapping(slug, platform, "emulibrary")
            try:
                bios = self.emulibrary.bios(
                    slug, str(mapping.get("launcher") or "") or None,
                )
                statuses: list[dict[str, Any]] = []
                required: list[str] = []
                missing: list[str] = []
                for group in bios.get("groups") or []:
                    for entry in group.get("files") or []:
                        if entry.get("required"):
                            required.append(entry.get("name") or "")
                        found = entry.get("found") or {}
                        status = "present" if entry.get("status") in ("valid", "present_unverified") else entry.get("status") or "missing"
                        if entry.get("required") and status != "present":
                            missing.append(entry.get("name") or "")
                        statuses.append({
                            "name": entry.get("name") or "",
                            "status": status,
                            "path": found.get("path") or "",
                            "hash_status": entry.get("status"),
                        })
                mapping = dict(mapping)
                mapping.update({
                    "bios_required": required,
                    "bios_missing": missing,
                    "bios_status": statuses,
                    "bios_folder": root,
                })
            except Exception as exc:  # noqa: BLE001 - the panel still lists the folder
                self.log(f"EmuLibrary BIOS detail failed for {slug}: {exc}")
        else:
            mapping = _empty_mapping(slug, platform, "disabled")
        # A per-platform subfolder is where a BIOS tree puts this system's files;
        # the shared root is the fallback for emulators that read from the top.
        platform_folder = os.path.join(root, slug) if root and slug else ""
        folder = platform_folder if platform_folder and os.path.isdir(platform_folder) else (
            root if root and os.path.isdir(root) else ""
        )
        return {
            "root": root, "storage_root": "", "platform": platform,
            "slug": slug, "mapping": mapping, "folder": folder,
        }

    def bios_local(self, platform_id: int) -> dict[str, Any]:
        context = self._bios_context(platform_id)
        root = context["root"]
        slug = context["slug"]
        mapping = context["mapping"]
        folder = context["folder"]
        files: list[dict[str, Any]] = []
        seen: set[str] = set()
        if folder:
            for name in sorted(os.listdir(folder)):
                path = os.path.join(folder, name)
                if os.path.isfile(path):
                    files.append({"name": name, "path": path, "size": os.path.getsize(path)})
                    seen.add(path)
        for name in mapping.get("bios_required") or []:
            path = os.path.join(root, name) if root else ""
            if path and os.path.isfile(path) and path not in seen:
                files.append({"name": name, "path": path, "size": os.path.getsize(path)})
        return {
            "platform": slug,
            "folder": folder or root,
            "files": files,
            "bios_status": [dict(entry) for entry in (mapping.get("bios_status") or [])],
            "bios_required": list(mapping.get("bios_required") or []),
            "bios_missing": list(mapping.get("bios_missing") or []),
            "bios_folder": root,
        }

    def upload_bios_local(self, body: dict[str, Any]) -> dict[str, Any]:
        """Upload a BIOS file that is already in this machine's BIOS folder.

        The modal lists those files by name and does not need to read them in
        the browser first: the service owns the folder, so it can send the
        bytes to RomM directly.  The name is a single path component; the
        resolved path must still be inside the BIOS root.
        """
        platform_id = int(body.get("platform_id") or 0)
        name = str(body.get("name") or "").strip()
        requested_path = str(body.get("path") or "").strip()
        if platform_id <= 0 or not name:
            raise ConfigError("Choose a BIOS file to upload.")
        if os.path.basename(name) != name or name in (".", ".."):
            raise ConfigError("That is not a BIOS file name.")
        context = self._bios_context(platform_id)
        root = context["root"]
        if not root:
            raise InstallError("No BIOS folder is set.")
        mapping = context["mapping"]
        if requested_path:
            # A required file can live in the emulator's own directory (for
            # example Ryujinx's title.keys), outside the shared BIOS root.  Only
            # paths the platform's own BIOS scan reported may be read.
            path = os.path.realpath(requested_path)
            allowed = {
                os.path.realpath(str(entry.get("path") or ""))
                for entry in mapping.get("bios_status") or []
                if entry.get("path")
            }
            if path not in allowed:
                raise ConfigError("That file is not one of this platform's BIOS files.")
        else:
            folder = context["folder"] or root
            real_root = os.path.realpath(root)
            path = os.path.realpath(os.path.join(folder, name))
            try:
                inside = os.path.commonpath([real_root, path]) == real_root
            except ValueError:
                inside = False
            if not inside:
                raise ConfigError("That file is outside the BIOS folder.")
        if not os.path.isfile(path):
            raise HttpError(404, f"{name} is not in the BIOS folder.")
        result, firmware = self.upload_firmware_path(platform_id, name, path)
        return {
            "uploaded": result,
            "firmware": firmware,
            "local": self.bios_local(platform_id),
        }

    def delete_bios_local(self, body: dict[str, Any]) -> dict[str, Any]:
        platform_id = int(body.get("platform_id") or 0)
        name = str(body.get("name") or "").strip()
        if platform_id <= 0 or not name:
            raise ConfigError("Choose a BIOS file to delete.")
        if os.path.basename(name) != name or name in (".", ".."):
            raise ConfigError("That is not a BIOS file name.")
        context = self._bios_context(platform_id)
        root = context["root"]
        if not root:
            raise InstallError("No BIOS folder is set.")
        mapping = context["mapping"]
        folder = context["folder"] or root
        if folder == root and name not in (mapping.get("bios_required") or []):
            raise ConfigError(
                "Only this emulator's required BIOS files can be deleted from the shared BIOS folder."
            )
        real_root = os.path.realpath(root)
        path = os.path.realpath(os.path.join(folder, name))
        try:
            inside = os.path.commonpath([real_root, path]) == real_root
        except ValueError:
            inside = False
        if not inside:
            raise ConfigError("That file is outside the BIOS folder.")
        if not os.path.isfile(path):
            raise HttpError(404, f"{name} is not in the BIOS folder.")
        os.unlink(path)
        self._cache_clear()
        return self.bios_local(platform_id)

    def downloads_payload(self) -> dict[str, Any]:
        jobs = self.downloads.list()
        for job in jobs:
            if (job.get("kind") == "bios" and job.get("status") == "done"
                    and job.get("id") not in self._bios_done_seen):
                self._bios_done_seen.add(str(job.get("id")))
                self._cache_clear()
                break
        return {"downloads": jobs}

    def _firmware_action(self, action: str, call):
        try:
            return call()
        except RomMError as exc:
            if exc.status == 403:
                raise ConfigError(
                    f"RomM refused the {action}: this client token needs the firmware.write scope. "
                    "Re-pair the server or create a token with firmware.write in RomM."
                ) from None
            raise

    def upload_firmware_path(self, platform_id: int, name: str, path: str) -> tuple[Any, list[dict[str, Any]]]:
        """Send a BIOS file RomMArcade already has on disk to RomM.

        The bytes never enter this process: RomM takes one multipart part and
        the client streams it from the file.  Sony's PS3 update is 206 MB; the
        old code read the whole file into memory and refused anything over
        64 MB, which made the PS3 firmware impossible to upload from the UI.
        """
        if platform_id <= 0 or not name:
            raise ConfigError("Choose a BIOS file and a platform to upload it to.")
        try:
            size = os.path.getsize(path)
        except OSError:
            raise ConfigError("That BIOS file could not be read.") from None
        if size <= 0:
            raise ConfigError("That BIOS file is empty.")
        if size > FIRMWARE_UPLOAD_LIMIT:
            raise ConfigError("That BIOS file is larger than 2 GB.")
        result = self._firmware_action(
            "upload", lambda: self.client().upload_firmware_file(platform_id, name, path)
        )
        self._cache_clear()
        return result, self.firmware(platform_id)

    def upload_firmware(self, body: dict[str, Any]) -> dict[str, Any]:
        platform_id = int(body.get("platform_id") or 0)
        file_name = str(body.get("file_name") or "").strip()
        encoded = str(body.get("content") or "")
        if platform_id <= 0 or not file_name or not encoded:
            raise ConfigError("Choose a BIOS file and a platform to upload it to.")
        # Decode into a spool file instead of materialising the bytes twice: a
        # 460 MB PUP is 613 MB of base64 text, and RomM only needs the result.
        spool = tempfile.NamedTemporaryFile(
            prefix="firmware-", suffix=".upload", dir=data_dir(), delete=False
        )
        written = 0
        try:
            with spool:
                step = 4 * 1024 * 1024
                for offset in range(0, len(encoded), step):
                    try:
                        chunk = base64.b64decode(encoded[offset:offset + step], validate=True)
                    except (ValueError, TypeError):
                        raise ConfigError("The BIOS file could not be decoded.") from None
                    written += len(chunk)
                    if written > FIRMWARE_UPLOAD_LIMIT:
                        raise ConfigError("That BIOS file is larger than 2 GB.")
                    spool.write(chunk)
            if not written:
                raise ConfigError("The BIOS file is empty.")
            result, firmware = self.upload_firmware_path(platform_id, file_name, spool.name)
        finally:
            try:
                os.unlink(spool.name)
            except OSError:
                pass
        return {"uploaded": result, "firmware": firmware}

    def delete_firmware(self, firmware_id: int) -> dict[str, Any]:
        self._firmware_action("delete", lambda: self.client().delete_firmware(int(firmware_id)))
        return {"deleted": int(firmware_id)}

    def firmware(self, platform_id: int) -> list[dict[str, Any]]:
        try:
            platform = self.resolve_platform(platform_id)
        except HttpError:
            platform = {"id": platform_id, "fs_slug": "", "name": ""}
        try:
            items = self.client().firmware(int(platform_id))
        except RomMError:
            items = []
        bios_root = self.emulation_bios_root()
        out = []
        for item in items:
            target = bios_target(item, bios_root) if bios_root else ""
            out.append(
                {
                    **item,
                    "target": target,
                    "installed": bool(target and os.path.exists(target)),
                    "platform": platform.get("fs_slug") or platform.get("slug") or "",
                }
            )
        return out

    # -- reachability -----------------------------------------------------
    def server_status(self, fresh: bool = False) -> dict[str, Any]:
        server = self.active_server()
        if not server:
            return {"configured": False}
        server_id = str(server.get("id") or "")
        if (
            not fresh
            and self._reachability
            and self._reachability[1] == server_id
            and _now() - self._reachability[0] < 20
        ):
            return self._reachability[2]
        info: dict[str, Any] = {
            "configured": True,
            "id": server.get("id"),
            "name": server.get("name") or "",
            "url": server.get("url"),
            "reachable": False,
            "version": "",
            "user": None,
            "platforms": None,
            "error": "",
            # HTTP status when RomM answered with a refusal (401/403/404/5xx);
            # 0 when nothing answered at all.  The settings line, the boot state
            # and the server pill all word the failure from this, so a bad token
            # stops reading as a bad address.
            "error_code": 0,
            # The same vocabulary `search.cause_of` produces, so the sidebar,
            # the chip and the library card word one failure one way.  Empty
            # when the server answered.
            "cause": "",
        }
        try:
            probe = self.client(server, timeout=8.0).probe()
            info.update(
                {
                    "reachable": True,
                    "version": probe.get("version") or "",
                    "user": probe.get("user"),
                    "platforms": probe.get("platforms"),
                }
            )
        except RomMError as exc:
            info["error"] = str(exc)
            info["error_code"] = int(getattr(exc, "status", 0) or 0)
            info["cause"] = searchlib.cause_of(exc)
        except ConfigError as exc:
            # The stored profile itself cannot be used (a hand-edited or
            # pre-guard `config.json` with a space in the host).  That is a dead
            # server from here — report it like a refused connection, so the
            # boot call answers 200 and Settings stays reachable to fix it.
            info["error"] = str(exc)
            info["cause"] = searchlib.cause_of(exc)
        # A failure is never cached: the boot overlay's "Try again" has no other
        # way to re-probe, and a dead server that answers again must stop
        # reading as dead the moment someone retries.
        if info["reachable"]:
            self._reachability = (_now(), server_id, info)
        else:
            self._reachability = None
        return info

    # -- dispatch ---------------------------------------------------------
    def dispatch(self, method: str, path: str, query: dict[str, list[str]], body: Any, headers: Any = None) -> tuple[int, dict[str, str], Any]:
        if path == "/api/lock" or path.startswith("/api/lock/"):
            # The renamed route family, served by the same handlers for one
            # release so a bundle that reloads mid-update keeps its PIN prompt.
            # The boundary matters: `/api/locks` is not this family, and a path
            # that does not exist must answer 404, not ask for a PIN.
            path = "/api/kiosk" + path[len("/api/lock"):]
        try:
            if path.startswith("/api/"):
                return self._api(method, path, query, body, headers)
            return self._static(method, path)
        except HttpError as exc:
            return exc.status, {"Content-Type": "application/json"}, exc.payload()
        except ConfigError as exc:
            return 400, {"Content-Type": "application/json"}, {"error": str(exc)}
        except InstallError as exc:
            body = {"error": str(exc)}
            body.update(getattr(exc, "payload", None) or {})
            return 409, {"Content-Type": "application/json"}, body
        except RomMError as exc:
            status = 401 if exc.auth_failed else 502
            return status, {"Content-Type": "application/json"}, {"error": str(exc), "romm_status": exc.status}
        except DeepLinkError as exc:
            return 400, {"Content-Type": "application/json"}, {"error": str(exc)}
        except Exception as exc:  # noqa: BLE001 - the UI needs a JSON error, not a traceback page
            self.log("unhandled: " + "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
            # A UI-facing body is a code and a sentence, never the exception's
            # own words: `{exc}` once carried `'idna' codec can't encode …`, and
            # a file error would carry a local path to the browser (#200).
            return 500, {"Content-Type": "application/json"}, {
                "error": "RomMArcade hit an internal error.",
                "code": "internal_error",
            }

    def start_media_bridge(self) -> None:
        """Expose playback to the desktop's media widget, once per process."""
        if self.mpris is not None:
            return
        service = mpris_bridge.start(self.player)
        self.mpris = service
        if service is not None:
            self.log("player: MPRIS bridge is on the session bus")
        elif mpris_bridge.available():
            # The bus is there but the name is not: say so, rather than leave a
            # silent "no widget" that reads as a machine without D-Bus.
            self.log("player: the media widget could not claim its D-Bus name "
                     "(check DBUS_SESSION_BUS_ADDRESS); playback still works")

    def _api(self, method: str, path: str, query: dict[str, list[str]], body: Any, headers: Any = None) -> tuple[int, dict[str, str], Any]:
        self._sync_external_config()
        route = (method.upper(), path.rstrip("/") or "/")
        if route == ("GET", "/api/tasks/scan") or re.fullmatch(r"/api/tasks/[\w-]+", path or ""):
            match = re.fullmatch(r"/api/tasks/([\w-]+)", path or "")
            if method == "GET" and match:
                try:
                    return 200, JSON, {"task": self.client().task(match.group(1))}
                except RomMError as exc:
                    raise HttpError(exc.status or 502, str(exc)) from None

        # Kiosk: one gate in front of every mutating route.  The page hides the
        # controls too, but a hidden control is not a lock, and `curl` is not
        # JavaScript -- so the refusal lives here.
        self.refuse_kiosk_write(method, path, headers)

        if route == ("GET", "/api/kiosk"):
            return 200, JSON, {**_both_names(self.kiosk_status()), "authorized": self.kiosk_session(_operator_token(headers))}

        if route == ("POST", "/api/kiosk/unlock"):
            data = body if isinstance(body, dict) else {}
            result = self.kiosk_unlock(data.get("pin"))
            cookie = (
                f"{kiosk_policy.OPERATOR_COOKIE}={result['token']}; Path=/; "
                f"Max-Age={int(result['expires_in'])}; HttpOnly; SameSite=Strict"
            )
            # The route granted the session, so it answers with the fact it
            # produced: a client that reads a cache instead believes it is
            # locked whenever that refresh fails (#294).
            return 200, {**JSON, "Set-Cookie": cookie}, {
                **_both_names({**self.kiosk_status(), "authorized": True}),
                "expires_in": int(result["expires_in"]),
            }

        if route == ("POST", "/api/kiosk/lock"):
            self.operator.revoke(_operator_token(headers))
            return 200, {**JSON, "Set-Cookie": f"{kiosk_policy.OPERATOR_COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict"}, {
                **_both_names({**self.kiosk_status(), "authorized": False}),
            }

        if route == ("POST", "/api/kiosk/enable"):
            data = body if isinstance(body, dict) else {}
            self._require_operator(headers)
            return 200, JSON, self.kiosk_enable(data.get("pin"))

        if route == ("POST", "/api/kiosk/disable"):
            data = body if isinstance(body, dict) else {}
            return 200, JSON, self.kiosk_disable(data.get("pin"))

        if route == ("POST", "/api/kiosk/pin"):
            data = body if isinstance(body, dict) else {}
            self._require_operator(headers)
            return 200, JSON, self.kiosk_set_pin(data.get("current"), data.get("pin"))

        if route == ("GET", "/api/platforms/supported"):
            return 200, JSON, self.supported_platforms()

        if route == ("POST", "/api/platforms"):
            data = body if isinstance(body, dict) else {}
            return 201, JSON, self.add_platform(data)

        match = re.fullmatch(r"/api/platforms/([^/]+)/upload", path)
        if match and method == "GET":
            return 200, JSON, self.upload_check(
                str(match.group(1)), _q(query, "name"), _q(query, "size") or 0,
            )

        if route == ("GET", "/api/platforms"):
            if _q(query, "all") in ("1", "true", "yes"):
                self._require_operator(headers)
                return 200, JSON, {"platforms": self.platforms_with_hidden()}
            return 200, JSON, {"platforms": self.visible_platforms()}

        if route == ("GET", "/api/displays"):
            config = self.config.get()
            result = list_displays()
            result["current"] = str((config.get("launch") or {}).get("display") or "")
            return 200, JSON, result

        if route == ("POST", "/api/window/fullscreen"):
            wanted = (body or {}).get("fullscreen")
            # A player may press this in kiosk mode: it changes no setting.
            return 200, JSON, self.set_window_fullscreen(
                None if wanted is None else bool(wanted)
            )

        if route in (("POST", "/api/window/minimize"), ("POST", "/api/window/maximize"), ("POST", "/api/window/close")):
            return 200, JSON, self.set_window_action(route[1].rsplit("/", 1)[-1])

        if route == ("POST", "/api/window/drag"):
            # WebKitGTK ignores `-webkit-app-region`, so a press on the strip
            # asks the shell to start a native move.  Browsers answer 409.
            point = body or {}
            return 200, JSON, self.set_window_action(
                "drag", {"x": point.get("x"), "y": point.get("y")},
            )

        if route == ("GET", "/api/controllers"):
            fresh = (_q(query, "fresh") or "").lower() in ("1", "true", "yes")
            return 200, JSON, self.controller_status(fresh=fresh)

        if route == ("GET", "/api/game-session"):
            return 200, JSON, self.game_session_status()

        if route == ("POST", "/api/play/stop"):
            result = self.stop_game("requested")
            return 200, JSON, result

        if route == ("GET", "/api/pad/edges"):
            # The cabinet long-polls its controller edges here instead of the
            # shell pushing them into the page through `evaluate_js` (#375).
            # `since` is the cursor the page last applied and acknowledges
            # everything up to it; `wait` is milliseconds to hold the request
            # open; `readonly` reads without acknowledging.  A build with no
            # bridge answers with an empty edge list, so a browser page does
            # not have to guess from a 404.
            hook = getattr(self, "pad_edges", None)
            if hook is None:
                return 200, JSON, {"edges": [], "cursor": 0, "wait_ms": 0, "bridge": False}
            try:
                since = int(_q(query, "since") or 0)
                wait = int(_q(query, "wait") or 0)
            except ValueError:
                return 400, JSON, {"error": "since and wait must be integers."}
            readonly = _q(query, "readonly") in ("1", "true", "yes")
            visible = _q(query, "visible") not in ("0", "false", "no")
            try:
                result = hook(since, wait, client=_q(query, "client") or "",
                              readonly=readonly, visible=visible)
            except Exception:  # noqa: BLE001 - a dead reader is not a 500
                result = {"edges": [], "cursor": 0, "wait_ms": 0}
            return 200, JSON, {**result, "bridge": True}

        if route == ("GET", "/api/status"):
            cfg = self.config.get()
            fresh_jukebox = (_q(query, "fresh") or "").lower() in ("1", "true", "yes")
            return 200, JSON, {
                # Whether *this* window is frameless — the shell decides, since
                # only it knows the session type.  A browser has a frame, and a
                # Wayland toplevel cannot be moved, so both say false.
                "window": {
                    "frameless": bool(getattr(self, "window_frameless", False)),
                    # Separate from the frame: a frameless window that cannot be
                    # moved is a window nobody can move, and the strip should not
                    # offer a drag it cannot perform.
                    "movable": bool(getattr(self, "window_movable", False)),
                    # Whether the page's window controls can act at all.  The
                    # same predicate `set_window_action` refuses on, so the UI
                    # reads a fact instead of inferring one from the frame.
                    "controls": getattr(self, "window_control", None) is not None,
                    # The first-paint seed for the Maximize/Restore label: a
                    # home launched maximized must not draw Maximize first.
                    "maximized": bool((getattr(self, "window_maximized", None) or {}).get("maximized")),
                    # Whether the desktop window is fullscreen right now, so
                    # normal mode can hide its titlebar controls (#532).
                    "fullscreen": bool((getattr(self, "window_fullscreen", None) or {}).get("fullscreen")),
                },
                **version_fields(),
                # How this service was started.  The Tauri shell reports its own
                # `runtime: "tauri"` through `app_status`; the Python path is
                # `service`, and the About dialog splits its URL-handler copy
                # on that value instead of guessing from the browser.
                "runtime": "service",
                # The real per-platform data directory (LOCALAPPDATA on
                # Windows, XDG data home on Linux, or the ROMARCADE_HOME
                # scratch) so the About card shows the path the sidecar
                # actually uses instead of a hardcoded POSIX one (#472).
                "data_dir": data_dir(),
                # Whether a rommarcade:// handler is installed (#467).  The
                # Tauri shell publishes its own runtime registration result on
                # `app_status`; this is the file-based answer for the Python
                # service path.
                "deeplink": handler_status(),
                # Where the cabinet's pad edges come from.  WebKitGTK never
                # exposes a pad that was attached before the page loaded (#366),
                # so on Linux the shell reads it below the engine and pushes
                # edges in; `bridge: false` is a browser or a build without it,
                # where `navigator.getGamepads()` is the whole story.
                "pad": self.pad_status(),
                # The controller hardware/profile the cabinet reads its prompt
                # labels from; `/api/controllers` carries the device rows too.
                "controller": {
                    key: value for key, value in self.controller_status().items()
                    if key != "controllers"
                },
                "game_session": self.game_session_status(),
                "jukebox": self.jukebox_status(fresh=fresh_jukebox),
                "tagline": PRODUCT_TAGLINE,
                "rom_upload_limit": ROM_UPLOAD_LIMIT,
                "configured": bool(self.active_server()),
                "server": self.server_status(),
                "emulation": self.emulation_status(),
                "emulator_updates": self.emulator_updates.summary(),
                "patcher": self.patcher_capabilities(),
                "web_port": int(cfg.get("web", {}).get("port") or 8790),
                "device_identifier": self._device_identifier,
                "save_sync": _save_sync_status(self.save_sync, self.emulation_status()),
                "update": self.updates.snapshot(),
                # `authorized` is what lets the full app open on a machine whose
                # kiosk is on: an operator who unlocked it, not a player.
                **_both_names({**self.kiosk_status(), "authorized": self.kiosk_session(_operator_token(headers))}),
                # What the launch found, so the card can ask "did this launch
                # cross a version" rather than "is the stored value old".
                "previous_version": self.previous_version,
                "hardware": self.hardware_status(),
                "started": self.started,
                "downloads": len([j for j in self.downloads.list() if j["status"] in ("queued", "downloading", "extracting")]),
            }

        if route == ("GET", "/api/update"):
            return 200, JSON, {"update": self.updates.snapshot()}

        if route == ("POST", "/api/update/check"):
            # A click asks GitHub now; the startup check may reuse the cache.
            payload = body if isinstance(body, dict) else {}
            force = bool(payload["force"]) if "force" in payload else True
            return 200, JSON, {"update": self.updates.check(force=force)}

        if route == ("POST", "/api/update/install"):
            try:
                return 200, JSON, {"update": self.updates.install()}
            except UpdateError as exc:
                raise HttpError(409, str(exc)) from exc

        if route == ("POST", "/api/update/dismiss"):
            data = body or {}
            version = data.get("version") if isinstance(data, dict) else None
            return 200, JSON, {"update": self.updates.dismiss(str(version or ""))}

        if route == ("GET", "/api/config"):
            return 200, JSON, {"config": self.config.masked(), "status": self.server_status()}

        if route == ("GET", "/api/highscores/status"):
            # What the Highscores tab will decode with on this machine: the tool
            # it found, the runtime behind it, and how many machines it knows.
            return 200, JSON, self.highscores.status()

        if route == ("PUT", "/api/config"):
            return 200, JSON, self._apply_config(body or {}, headers)

        if route == ("POST", "/api/config/test"):
            return 200, JSON, self._test_server(body or {})

        if route == ("POST", "/api/config/pair/start"):
            return 200, JSON, self._pair_start(body or {})

        if route == ("POST", "/api/config/pair/poll"):
            return 200, JSON, self._pair_poll(body or {})

        if route == ("GET", "/api/servers"):
            return 200, JSON, {"servers": _masked_servers(self.config.masked()), "active": self.config.get().get("active_server")}

        if route == ("POST", "/api/servers"):
            data = body or {}
            server = self.config.add_server(
                str(data.get("url") or ""),
                data.get("auth"),
                str(data.get("name") or ""),
                make_active=bool(data.get("activate", True)),
            )
            self._cache_clear()
            return 200, JSON, {"server": _mask_one(server)}

        match = re.fullmatch(r"/api/servers/([A-Za-z0-9_-]+)/activate", path)
        if method == "POST" and match:
            server = self.config.activate_server(match.group(1))
            self._cache_clear()
            return 200, JSON, {"server": _mask_one(server), "status": self.server_status(fresh=True)}

        match = re.fullmatch(r"/api/servers/([A-Za-z0-9_-]+)", path)
        if method == "DELETE" and match:
            self.config.remove_server(match.group(1))
            self._cache_clear()
            return 200, JSON, {"ok": True}

        if route == ("GET", "/api/roms"):
            platform = _q(query, "platform") or _q(query, "platform_id")
            search = _q(query, "search") or _q(query, "search_term") or ""
            limit = _int(_q(query, "limit"), 60, 1, 500)
            offset = _int(_q(query, "offset"), 0, 0, 10_000_000)
            sort = _q(query, "sort") or "name"
            fresh = (_q(query, "fresh") or "").lower() in ("1", "true", "yes")
            return 200, JSON, self.roms(platform, search, limit, offset, sort, fresh=fresh,
                                        genres=_ql(query, "genre"))

        if route == ("GET", "/api/search"):
            types = _ql(query, "types")
            try:
                searchlib.parse_types(types)
            except ValueError as exc:
                raise HttpError(400, str(exc)) from None
            fresh = (_q(query, "fresh") or "").lower() in ("1", "true", "yes")
            return 200, JSON, self.search(
                _q(query, "q"),
                types=types,
                limit=_int(_q(query, "limit"), searchlib.DEFAULT_LIMIT, 1, searchlib.MAX_LIMIT),
                fresh=fresh,
            )

        if route == ("GET", "/api/genres"):
            return 200, JSON, self.genre_facet(_q(query, "platform") or None)

        if route == ("GET", "/api/genre-shelves"):
            return 200, JSON, self.genre_shelves(
                _int(_q(query, "limit"), 6, 1, 12),
                _int(_q(query, "per"), 18, 1, 50),
            )

        if route == ("GET", "/api/favorites"):
            fresh = (_q(query, "fresh") or "").lower() in ("1", "true", "yes")
            return 200, JSON, self.favorites(fresh=fresh)

        match = re.fullmatch(r"/api/roms/(\d+)/favorite", path)
        if match and method == "POST":
            favorite = (body or {}).get("favorite") if isinstance(body, dict) else None
            return 200, JSON, self.set_favorite(int(match.group(1)),
                                               True if favorite is None else bool(favorite))

        if route == ("GET", "/api/play-next"):
            fresh = (_q(query, "fresh") or "").lower() in ("1", "true", "yes")
            return 200, JSON, self.play_next(fresh=fresh)

        match = re.fullmatch(r"/api/roms/(\d+)/play-next", path)
        if match and method == "POST":
            queued = (body or {}).get("queued") if isinstance(body, dict) else None
            return 200, JSON, self.set_play_next(int(match.group(1)),
                                                 True if queued is None else bool(queued))

        match = re.fullmatch(r"/api/roms/(\d+)/saves", path)
        if method == "GET" and match:
            return 200, JSON, self.rom_saves(int(match.group(1)))

        match = re.fullmatch(r"/api/roms/(\d+)/saves/bind", path)
        if method == "POST" and match:
            return 200, JSON, self.bind_rom_saves(int(match.group(1)), body or {})

        match = re.fullmatch(r"/api/roms/(\d+)/saves/channels", path)
        if method == "GET" and match:
            return 200, JSON, self.rom_save_channels(
                int(match.group(1)),
                str(_q(query, "channel") or "").strip(),
                str(_q(query, "cursor") or "").strip(),
            )

        match = re.fullmatch(r"/api/roms/(\d+)/saves/snapshots", path)
        if method == "POST" and match:
            return 200, JSON, self.rom_snapshot_action(int(match.group(1)), body or {})

        if route == ("POST", "/api/player"):
            return 200, JSON, {"player": self.player.update(body or {})}

        if route == ("GET", "/api/player"):
            return 200, JSON, {"player": self.player.snapshot()}

        if route == ("GET", "/api/player/command"):
            # The command object goes out flat: the page reads `command` as the
            # action name and the rest as its argument.  Wrapping it as
            # `{"command": {"command": …}}` handed the page an object where it
            # switched on a string, and every media key was silently dropped.
            return 200, JSON, self.player.take_command() or {"command": None}

        if route == ("GET", "/api/music"):
            fresh = (_q(query, "fresh") or "").lower() in ("1", "true", "yes")
            return 200, JSON, self.music_home(fresh=fresh)

        if route == ("GET", "/api/music/tracks"):
            return 200, JSON, self.music_tracks(_query_dict(query))

        if route == ("GET", "/api/music/favorites"):
            return 200, JSON, self.music_favorites(_query_dict(query))

        if route == ("GET", "/api/music/games"):
            return 200, JSON, self.music_games(_query_dict(query))

        if route == ("GET", "/api/music/playlists"):
            return 200, JSON, self.music_playlists()

        match = re.fullmatch(r"/api/music/playlists/(\d+)/tracks", path)
        if method == "GET" and match:
            return 200, JSON, self.music_playlist_tracks(int(match.group(1)), _query_dict(query))

        match = re.fullmatch(r"/api/music/facets/([a-z-]+)", path)
        if method == "GET" and match:
            return 200, JSON, self.music_facets(match.group(1), _query_dict(query))

        if route == ("POST", "/api/music/favorite"):
            return 200, JSON, self.set_music_favorite(body or {})

        # -- collections ---------------------------------------------------
        if route == ("GET", "/api/collections"):
            fresh = (_q(query, "fresh") or "").lower() in ("1", "true", "yes")
            return 200, JSON, self.collections_snapshot(fresh=fresh)
        if route == ("POST", "/api/collections"):
            return 200, JSON, {"collection": self.create_collection(body or {})}
        if route == ("GET", "/api/collections/virtual"):
            return 200, JSON, self.virtual_collections(str(_q(query, "type") or VIRTUAL_KINDS[0]))
        if route == ("GET", "/api/collections/virtual/roms"):
            return 200, JSON, self.virtual_collection_roms(
                str(_q(query, "id") or ""), query)
        if route == ("GET", "/api/collections/virtual/cover"):
            raw_index = str(_q(query, "index") or "")
            return self.virtual_collection_cover(
                str(_q(query, "id") or ""), int(raw_index) if raw_index.isdigit() else None,
                str(_q(query, "type") or VIRTUAL_KINDS[0]))

        match = re.fullmatch(r"/api/collections/(\d+)/cover(?:/(\d+))?", path)
        if method == "GET" and match:
            smart = (_q(query, "smart") or "").lower() in ("1", "true", "yes")
            index = int(match.group(2)) if match.group(2) is not None else None
            return self.collection_cover(int(match.group(1)), index, smart)

        match = re.fullmatch(r"/api/collections/(\d+)/roms", path)
        if match:
            if method == "GET":
                return 200, JSON, self.collection_roms(int(match.group(1)), query)
            if method == "POST":
                return 200, JSON, {"collection": self.collection_membership(int(match.group(1)), body or {}, True)}
            if method == "DELETE":
                return 200, JSON, {"collection": self.collection_membership(int(match.group(1)), body or {}, False)}

        match = re.fullmatch(r"/api/collections/(\d+)", path)
        if match:
            if method == "PUT":
                return 200, JSON, {"collection": self.update_collection(int(match.group(1)), body or {})}
            if method == "DELETE":
                return 200, JSON, self.delete_collection(int(match.group(1)))
            if method == "GET":
                snapshot = self.collections_snapshot()
                wanted = next((item for item in snapshot["collections"] if item["id"] == int(match.group(1))), None)
                if not wanted:
                    raise HttpError(404, "No such collection.")
                return 200, JSON, {"collection": wanted}

        match = re.fullmatch(r"/api/music/stream/(\d+)", path)
        if method in ("GET", "HEAD") and match:
            return self.music_stream(int(match.group(1)), str(headers.get("Range") or "") if headers else "")

        match = re.fullmatch(r"/api/music/cover/(\d+)", path)
        if method == "GET" and match:
            return self.music_cover(int(match.group(1)))

        match = re.fullmatch(r"/api/roms/(\d+)/soundtracks", path)
        if method == "GET" and match:
            fresh = (_q(query, "fresh") or "").lower() in ("1", "true", "yes")
            return 200, JSON, self.rom_soundtracks(int(match.group(1)), fresh=fresh)
        if method == "POST" and match:
            return 200, JSON, self.upload_rom_soundtrack(int(match.group(1)), body or {})

        match = re.fullmatch(r"/api/roms/(\d+)/soundtracks/retag", path)
        if method == "POST" and match:
            return 200, JSON, self.retag_rom_soundtracks(int(match.group(1)), body or {})

        if route == ("POST", "/api/soundtracks/inspect"):
            return 200, JSON, self.inspect_soundtrack(body or {})

        match = re.fullmatch(r"/api/roms/(\d+)/soundtracks/(\d+)", path)
        if method == "DELETE" and match:
            return 200, JSON, self.delete_rom_soundtrack(int(match.group(1)), int(match.group(2)))

        match = re.fullmatch(r"/api/roms/(\d+)/rescan", path)
        if method == "POST" and match:
            return 200, JSON, self.rescan_rom(int(match.group(1)))

        match = re.fullmatch(r"/api/roms/(\d+)/notes", path)
        if method == "GET" and match:
            fresh = (_q(query, "fresh") or "").lower() in ("1", "true", "yes")
            return 200, JSON, self.rom_notes(int(match.group(1)), fresh=fresh)
        if method == "POST" and match:
            return 200, JSON, self.save_rom_note(int(match.group(1)), body or {})

        match = re.fullmatch(r"/api/roms/(\d+)/notes/(\d+)", path)
        if method == "PUT" and match:
            data = dict(body or {})
            data["note_id"] = int(match.group(2))
            return 200, JSON, self.save_rom_note(int(match.group(1)), data)
        if method == "DELETE" and match:
            return 200, JSON, self.delete_rom_note(int(match.group(1)), int(match.group(2)))

        match = re.fullmatch(r"/api/roms/(\d+)/achievements", path)
        if method == "GET" and match:
            fresh = (_q(query, "fresh") or "").lower() in ("1", "true", "yes")
            return 200, JSON, self.rom_achievements(int(match.group(1)), fresh=fresh)

        match = re.fullmatch(r"/api/roms/(\d+)/highscores", path)
        if method == "GET" and match:
            fresh = (_q(query, "fresh") or "").lower() in ("1", "true", "yes")
            return 200, JSON, self.rom_highscores(int(match.group(1)), fresh=fresh)

        match = re.fullmatch(r"/api/roms/(\d+)/playtime", path)
        if method == "GET" and match:
            return 200, JSON, {"playtime": self.state.playtime_summary(int(match.group(1)))}

        match = re.fullmatch(r"/api/roms/(\d+)/playtime/reset", path)
        if method == "POST" and match:
            rom_id = int(match.group(1))
            self.state.reset_playtime(rom_id)
            self.log(f"playtime: reset rom {rom_id}")
            return 200, JSON, {"playtime": self.state.playtime_summary(rom_id)}

        match = re.fullmatch(r"/api/roms/(\d+)/troubleshoot", path)
        if method == "GET" and match:
            return 200, JSON, self.rom_troubleshoot(int(match.group(1)))

        match = re.fullmatch(r"/api/roms/(\d+)/similar", path)
        if method == "GET" and match:
            fresh = (_q(query, "fresh") or "").lower() in ("1", "true", "yes")
            return 200, JSON, self.rom_similar(int(match.group(1)), fresh=fresh)

        match = re.fullmatch(r"/api/roms/by-igdb/(\d+)", path)
        if method == "GET" and match:
            found = self.rom_by_igdb(int(match.group(1)))
            if not found:
                raise HttpError(404, "That IGDB game is not in this library.")
            return 200, JSON, found

        match = re.fullmatch(r"/api/roms/(\d+)/patch", path)
        if method == "POST" and match:
            return 200, JSON, self.rom_patch(int(match.group(1)), body or {})

        match = re.fullmatch(r"/api/roms/(\d+)/states", path)
        if method == "GET" and match:
            fresh = (_q(query, "fresh") or "").lower() in ("1", "true", "yes")
            return 200, JSON, self.rom_states(int(match.group(1)), fresh=fresh)

        match = re.fullmatch(r"/api/roms/(\d+)/states/clear", path)
        if method == "POST" and match:
            return 200, JSON, self.clear_rom_states(int(match.group(1)))

        match = re.fullmatch(r"/api/roms/(\d+)/states/(\d+)/download", path)
        if method == "POST" and match:
            return 200, JSON, self.download_rom_state(
                int(match.group(1)), int(match.group(2))
            )

        match = re.fullmatch(r"/api/roms/(\d+)/states/(\d+)/play", path)
        if method == "POST" and match:
            return 200, JSON, self.play_rom_state(
                int(match.group(1)), int(match.group(2))
            )

        match = re.fullmatch(r"/api/roms/(\d+)/states/upload", path)
        if method == "POST" and match:
            data = body or {}
            return 200, JSON, self.upload_rom_state(
                int(match.group(1)), str(data.get("name") or "")
            )

        match = re.fullmatch(r"/api/roms/(\d+)/saves/restore", path)
        if method == "POST" and match:
            data = body or {}
            save_id = int(data.get("save_id") or 0)
            if save_id <= 0:
                raise HttpError(400, "A save_id is required.")
            return 200, JSON, self.restore_rom_save(
                int(match.group(1)), save_id, bool(data.get("play"))
            )

        match = re.fullmatch(r"/api/roms/(\d+)/saves/upload", path)
        if method == "POST" and match:
            data = body or {}
            return 200, JSON, self.upload_rom_save(int(match.group(1)), str(data.get("name") or ""))

        match = re.fullmatch(r"/api/roms/(\d+)/saves/slot", path)
        if method == "POST" and match:
            data = body or {}
            return 200, JSON, self.set_rom_save_slot(int(match.group(1)), str(data.get("slot") or ""))

        match = re.fullmatch(r"/api/roms/(\d+)/saves/slots", path)
        if method == "POST" and match:
            data = body or {}
            return 200, JSON, self.create_rom_save_slot(
                int(match.group(1)), str(data.get("slot") or ""), bool(data.get("seed", True))
            )

        match = re.fullmatch(r"/api/saves/(\d+)/download", path)
        if method == "GET" and match:
            return self.save_download(int(match.group(1)), str(_q(query, "core") or "").strip())

        if route == ("POST", "/api/saves/delete"):
            return 200, JSON, self.delete_assets("saves", body or {})

        if route == ("POST", "/api/states/delete"):
            return 200, JSON, self.delete_assets("states", body or {})

        match = re.fullmatch(r"/api/saves/(\d+)/(favorite|rename|visibility|delete|labels)", path)
        if method == "POST" and match:
            return 200, JSON, self.update_save(int(match.group(1)), match.group(2), body or {})

        match = re.fullmatch(r"/api/roms/(\d+)", path)
        if method == "GET" and match:
            return 200, JSON, {"rom": self.rom_detail(int(match.group(1)))}

        match = re.fullmatch(r"/api/hero/(\d+)", path)
        if method == "GET" and match:
            return self._hero(int(match.group(1)))

        match = re.fullmatch(r"/api/cover/(\d+)", path)
        if method == "GET" and match:
            size = _q(query, "size") or "large"
            return self._cover(int(match.group(1)), size)

        match = re.fullmatch(r"/api/badge/(\d+)/(\d+)", path)
        if method == "GET" and match:
            lock = (_q(query, "lock") or "").lower() in ("1", "true", "yes")
            return self._badge(int(match.group(1)), int(match.group(2)), lock)

        match = re.fullmatch(r"/api/platform-logo/(\d+)", path)
        if method == "GET" and match:
            return self._platform_logo(int(match.group(1)))

        match = re.fullmatch(r"/api/platform-icon/([A-Za-z0-9][A-Za-z0-9._-]{0,80})", path)
        if method == "GET" and match:
            return self._platform_icon(match.group(1), (query.get("alt") or [""])[0])

        match = re.fullmatch(r"/api/state-screenshot/(\d+)", path)
        if method == "GET" and match:
            return self._state_screenshot(int(match.group(1)))

        match = re.fullmatch(r"/api/screenshot/(\d+)", path)
        if method == "GET" and match:
            return self._state_screenshot(int(match.group(1)))

        # -- media (manual, walkthroughs, screenshots) ---------------------
        match = re.fullmatch(r"/api/roms/(\d+)/media", path)
        if method == "GET" and match:
            fresh = _q(query, "fresh") in ("1", "true", "yes")
            return 200, JSON, {"media": self.rom_media(int(match.group(1)), fresh)}

        match = re.fullmatch(r"/api/media/(\d+)/manual", path)
        if match:
            if method == "GET":
                return self.media_manual(int(match.group(1)))
            if method == "DELETE":
                return 200, JSON, self.delete_scraped_manual(int(match.group(1)))

        match = re.fullmatch(r"/api/media/(\d+)/doc/(\d+)", path)
        if method == "GET" and match:
            return self.media_doc(int(match.group(1)), int(match.group(2)))

        match = re.fullmatch(r"/api/media/(\d+)/asset", path)
        if method == "GET" and match:
            return self.media_asset(int(match.group(1)), _q(query, "path"))

        match = re.fullmatch(r"/api/roms/(\d+)/media/(manual|walkthrough)/upload", path)
        if method == "POST" and match:
            return 200, JSON, self.upload_rom_doc(
                int(match.group(1)), match.group(2), body or {}
            )

        match = re.fullmatch(r"/api/roms/(\d+)/media/walkthrough/gamefaqs", path)
        if method == "POST" and match:
            return 200, JSON, self.add_gamefaqs_walkthrough(int(match.group(1)), body or {})

        match = re.fullmatch(r"/api/roms/(\d+)/media/doc/delete", path)
        if method == "POST" and match:
            return 200, JSON, self.delete_rom_doc(int(match.group(1)), body or {})

        match = re.fullmatch(r"/api/roms/(\d+)/media/manual/redownload", path)
        if method == "POST" and match:
            return 200, JSON, self.redownload_manual(int(match.group(1)))

        match = re.fullmatch(r"/api/roms/(\d+)/media/screenshot/upload", path)
        if method == "POST" and match:
            return 200, JSON, self.upload_rom_screenshot(int(match.group(1)), body or {})

        match = re.fullmatch(r"/api/roms/(\d+)/media/screenshot/(\d+)", path)
        if method == "DELETE" and match:
            return 200, JSON, self.delete_rom_screenshot(
                int(match.group(1)), int(match.group(2))
            )

        # The game page's Files tab: one ROM at a time. The last one removes the
        # game, which is the answer's `game_removed` rather than a second route.
        match = re.fullmatch(r"/api/roms/(\d+)/files/(\d+)", path)
        if method == "DELETE" and match:
            return 200, JSON, self.delete_rom_file(
                int(match.group(1)), int(match.group(2))
            )

        if route == ("GET", "/api/emulation"):
            return 200, JSON, self.emulation_status()

        if route == ("GET", "/api/emulation/emulators"):
            return 200, JSON, self.emulibrary_emulators(_q(query, "platform") or None)

        if route == ("GET", "/api/emulation/layout"):
            return 200, JSON, self.emulibrary_layout()

        if route == ("PUT", "/api/emulation/layout"):
            return 200, JSON, self.emulibrary_set_layout(body or {})

        if route == ("GET", "/api/emulation/launch-plan"):
            platform = _q(query, "platform")
            rom_path = _q(query, "rom_path")
            if not platform or not rom_path:
                raise HttpError(400, "platform and rom_path are required.")
            return 200, JSON, self.emulibrary_launch(
                platform, rom_path,
                emulator=_q(query, "emulator") or self.emulator_choice(platform) or None,
                core=_q(query, "core") or None,
            )

        match = re.fullmatch(r"/api/emulation/platform/([^/]+)/emulator", path)
        if method == "POST" and match:
            return 200, JSON, self.choose_platform_emulator(
                urllib.parse.unquote(match.group(1)),
                body if isinstance(body, dict) else {},
            )

        match = re.fullmatch(r"/api/emulation/platform/([^/]+)", path)
        if method == "GET" and match:
            return 200, JSON, self.emulibrary_platform(urllib.parse.unquote(match.group(1)))

        if route == ("GET", "/api/emulation/input"):
            platform = _q(query, "platform")
            if not platform:
                raise HttpError(400, "A platform is required.")
            return 200, JSON, self.emulation_input(platform)

        if route == ("POST", "/api/emulation/input"):
            return 200, JSON, self.emulation_prepare_input(body if isinstance(body, dict) else {})

        if route == ("GET", "/api/emulation/bios"):
            platform = _q(query, "platform")
            if not platform:
                raise HttpError(400, "A platform is required.")
            return 200, JSON, self.emulibrary_bios(
                platform, _q(query, "emulator") or None,
            )

        if route == ("GET", "/api/emulation/saves"):
            platform = _q(query, "platform")
            if not platform:
                raise HttpError(400, "A platform is required.")
            return 200, JSON, self.emulibrary_saves(
                platform, _q(query, "emulator") or None,
                checksum=_q(query, "checksum") in ("1", "true", "yes"),
                include_missing=_q(query, "include_missing") in ("1", "true", "yes"),
            )

        if route == ("GET", "/api/emulation/configs"):
            return 200, JSON, self.emulibrary_configs(
                emulator=_q(query, "emulator") or None,
                platform=_q(query, "platform") or None,
                device=_q(query, "device") or None,
                q=_q(query, "q") or None,
                limit=_int(_q(query, "limit"), 50, 1, 200),
            )

        match = re.fullmatch(r"/api/emulation/configs/([^/]+)", path)
        if method == "GET" and match:
            return 200, JSON, self.emulibrary_config(urllib.parse.unquote(match.group(1)))

        if route == ("POST", "/api/emulation/uninstall"):
            return 200, JSON, self.emulibrary_uninstall(body if isinstance(body, dict) else {})

        if route == ("GET", "/api/emulation/cores"):
            platform = _q(query, "platform")
            if not platform:
                raise HttpError(400, "A platform is required.")
            return 200, JSON, self.emulibrary_cores(
                platform, _q(query, "emulator") or "retroarch",
            )

        if route == ("POST", "/api/emulation/cores/install"):
            return 200, JSON, self.emulibrary_core_install(body if isinstance(body, dict) else {})

        if route == ("POST", "/api/emulation/cores/uninstall"):
            return 200, JSON, self.emulibrary_core_uninstall(body if isinstance(body, dict) else {})

        if route == ("POST", "/api/emulation/install"):
            job = self.emulibrary_install(body or {})
            state = str(job.get("state") or "")
            code = 202 if state in ("queued", "running", "cancelling") else 200
            headers = dict(JSON)
            headers["Location"] = f"/api/emulation/jobs/{job.get('id')}"
            return code, headers, {"job": job, "emulation": self.emulation_status()}

        if route == ("GET", "/api/emulation/jobs"):
            return 200, JSON, self.emulibrary_jobs(_int(_q(query, "limit"), 25, 1, 100))

        match = re.fullmatch(r"/api/emulation/jobs/([A-Za-z0-9_-]+)", path)
        if method == "GET" and match:
            return 200, JSON, {"job": self.emulibrary_job(match.group(1))}

        if route == ("GET", "/api/emulation/updates"):
            force = _q(query, "force") in ("1", "true", "yes")
            return 200, JSON, {"updates": self.emulator_updates.check(force=force)}

        if route == ("POST", "/api/emulation/updates/check"):
            return 200, JSON, {"updates": self.emulator_updates.check(force=True)}

        if route == ("POST", "/api/emulation/update"):
            self.require_emulibrary()
            data = body if isinstance(body, dict) else {}
            try:
                job = self.emulator_updates.update(
                    str(data.get("emulator") or ""),
                    str(data.get("app_id") or ""),
                    dry_run=bool(data.get("dry_run")),
                )
            except AlreadyCurrent as exc:
                # The row the click came from is older than the disk.  A typed
                # answer lets the window refresh and say so instead of reporting
                # a failure for something that is already done.
                raise HttpError(409, str(exc), code="ALREADY_UP_TO_DATE") from None
            except LookupError as exc:
                raise HttpError(404, str(exc)) from None
            except PermissionError as exc:
                raise HttpError(409, str(exc)) from None
            except ValueError as exc:
                raise HttpError(400, str(exc)) from None
            state = str(job.get("state") or job.get("status") or "")
            headers = dict(JSON)
            headers["Location"] = f"/api/emulation/jobs/{job.get('id')}"
            return (202 if state in ("queued", "running", "cancelling") else 200), headers, {
                "job": job,
                "emulation": self.emulation_status(),
            }

        if route == ("GET", "/api/emulation/cheevos"):
            payload = self._cheevos_call(self.emulibrary.cheevos_accounts)
            payload["account"] = self.cheevos_accounts.summary()
            return 200, JSON, payload

        if route == ("POST", "/api/emulation/cheevos/login"):
            data = body if isinstance(body, dict) else {}
            stored = self.cheevos_accounts.account()
            username = str(data.get("username") or stored["username"]).strip()
            password = str(data.get("password") or "")
            token = str(data.get("token") or "").strip() or stored["token"]
            if not username or not (password or token):
                raise HttpError(400, "A RetroAchievements username and password are required.")
            hardcore = data.get("hardcore")
            check = bool(data.get("verify", True))
            if password:
                # The emulators keep a login token, not the password: exchange it
                # once here and save only the token that comes back.
                account = self._cheevos_call(self.emulibrary.cheevos_connect, username, password)
                username, token = account["username"], account["token"]
            elif check and token:
                try:
                    account = self._cheevos_call(self.emulibrary.cheevos_verify, username, token)
                except HttpError as exc:
                    if exc.status in (401, 403):
                        raise HttpError(
                            401,
                            "The saved RetroAchievements login token is no longer valid "
                            f"({exc.message}). Enter your password to sign in again.",
                        ) from None
                    raise
                username, token = account["username"], account["token"]
            emulator = str(data.get("emulator") or "").strip()
            if emulator:
                result = self._cheevos_call(
                    self.emulibrary.cheevos_login, emulator, username, token,
                    hardcore=hardcore, dry_run=bool(data.get("dry_run")),
                )
            else:
                result = self._cheevos_call(
                    self.emulibrary.cheevos_login_all, username, token,
                    hardcore=hardcore, dry_run=bool(data.get("dry_run")),
                )
            if not bool(data.get("dry_run")):
                result["account"] = self.cheevos_accounts.save(username, token)
            else:
                result["account"] = {"username": username, "token_set": bool(token), "legacy": False}
            result.pop("login_token", None)
            return 200, JSON, result

        if route == ("POST", "/api/emulation/cheevos/logout"):
            data = body if isinstance(body, dict) else {}
            emulator = str(data.get("emulator") or "").strip()
            forget = bool(data.get("forget"))
            if not emulator:
                # Forgetting the app's saved account is not the same as signing
                # an emulator out: the credentials copied into it stay there.
                if not forget:
                    raise HttpError(400, "An emulator is required.")
                if not bool(data.get("dry_run")):
                    self.cheevos_accounts.clear()
                return 200, JSON, {"emulators": [], "account": self.cheevos_accounts.summary()}
            result = self._cheevos_call(self.emulibrary.cheevos_logout, emulator,
                                        dry_run=bool(data.get("dry_run")))
            if forget and not bool(data.get("dry_run")):
                self.cheevos_accounts.clear()
            result["account"] = self.cheevos_accounts.summary()
            return 200, JSON, result

        if route == ("GET", "/api/library"):
            return 200, JSON, self.library_snapshot()

        if route == ("POST", "/api/library"):
            return 200, JSON, self.save_library(body if isinstance(body, dict) else {})

        if route == ("POST", "/api/library/refresh"):
            return 200, JSON, self.refresh_library()

        if route == ("GET", "/api/installs"):
            hidden, allow = self.visibility_sets()
            installs = [e for e in self.game_installs() if platform_keys_visible((e.get("platform"),), hidden, allow)]
            history = [e for e in self.game_history(20) if platform_keys_visible((e.get("platform"),), hidden, allow)]
            # The Installed page filters by genre without another round trip, and
            # an install recorded before genres existed still gets one here.
            genres = {
                int(rom["id"]): _rom_genres(rom)
                for rom in self.library_roms() if rom.get("id") is not None
            }
            for entry in installs:
                entry["genres"] = genres.get(int(entry.get("rom_id") or 0), [])
            return 200, JSON, {"installs": installs, "history": history}

        if route == ("POST", "/api/installs/repair"):
            removed = self.state.repair()
            self._cache_clear()
            return 200, JSON, {"removed": removed, "installs": self.game_installs()}

        match = re.fullmatch(r"/api/installs/(\d+)/uninstall", path)
        if method == "POST" and match:
            data = body if isinstance(body, dict) else {}
            return 200, JSON, self.uninstall(
                int(match.group(1)),
                bool(data.get("remove_saves", True)),
            )

        if route == ("GET", "/api/pulse"):
            # One poll for everything the UI watches between actions: download
            # jobs and the deep-link queue.  The client hits this instead of two
            # endpoints every second.
            payload = self.downloads_payload()
            target = self.deeplinks.take()
            if target:
                self._focus_window()
            payload["deeplink"] = target
            return 200, JSON, payload

        if route == ("GET", "/api/achievements"):
            fresh = (_q(query, "fresh") or "").lower() in ("1", "true", "yes")
            return 200, JSON, self.achievements_overview(fresh=fresh)

        if route == ("GET", "/api/downloads"):
            return 200, JSON, self.downloads_payload()

        if route == ("POST", "/api/downloads/clear"):
            removed = self.downloads.clear_finished()
            payload = self.downloads_payload()
            payload["cleared"] = len(removed)
            return 200, JSON, payload

        match = re.fullmatch(r"/api/downloads/([A-Za-z0-9_-]+)/cancel", path)
        if method == "POST" and match:
            job = self.downloads.cancel(match.group(1))
            if job is None:
                raise HttpError(404, "No such download.")
            return 200, JSON, {"download": job}

        if route == ("POST", "/api/install"):
            self.require_provider()
            data = body or {}
            rom_id = int(data.get("rom_id") or 0)
            if rom_id <= 0:
                raise HttpError(400, "A rom_id is required.")
            rom = self.rom_detail(rom_id)
            mapping = rom.get("mapping") or {}
            if not mapping.get("path"):
                raise HttpError(
                    409,
                    f"No game folder is set for {rom.get('platform_name') or 'this platform'}. "
                    "Choose where games should be stored in Settings, Emulators.",
                )
            job = self.downloads.enqueue_rom(rom, mapping, self.client())
            return 200, JSON, {"download": job}

        if route == ("POST", "/api/bios"):
            self.require_provider()
            data = body or {}
            platform_id = int(data.get("platform_id") or 0)
            if platform_id <= 0:
                raise HttpError(400, "A platform_id is required.")
            platform = self.resolve_platform(platform_id)
            firmware = self.firmware(platform_id)
            firmware_id = int(data.get("firmware_id") or 0)
            if firmware_id:
                firmware = [item for item in firmware if int(item.get("id") or 0) == firmware_id]
                if not firmware:
                    raise HttpError(404, "No such BIOS file in RomM for this platform.")
            jobs = self.downloads.enqueue_bios(platform, firmware, self.emulation_bios_root(), self.client())
            return 200, JSON, {
                "downloads": jobs,
                "platform": platform.get("fs_slug"),
                "total": len(firmware),
                "skipped": len(firmware) - len(jobs),
            }

        match = re.fullmatch(r"/api/bios/local/(\d+)", path)
        if method == "GET" and match:
            return 200, JSON, self.bios_local(int(match.group(1)))

        if route == ("POST", "/api/bios/local/upload"):
            return 200, JSON, self.upload_bios_local(body or {})

        if route == ("POST", "/api/bios/local/delete"):
            return 200, JSON, self.delete_bios_local(body or {})

        if route == ("POST", "/api/bios/repair"):
            data = body or {}
            platform_id = int(data.get("platform_id") or 0)
            if platform_id <= 0:
                raise HttpError(400, "A platform_id is required.")
            context = self._bios_context(platform_id)
            slug = str(context.get("slug") or "")
            launcher = str(context["mapping"].get("launcher") or "") or None
            if not slug:
                raise HttpError(400, "That platform has no library slug.")
            # The EmuLibrary scan is the only BIOS authority: it knows both the
            # library folder and the folder the emulator's own config names, which
            # is where a core actually looks.
            try:
                result = self.emulibrary.repair_bios(slug, launcher)
            except EmuLibraryUnavailable as exc:
                raise HttpError(409, str(exc)) from None
            except Exception as exc:  # noqa: BLE001
                raise HttpError(502, f"BIOS repair failed: {exc}") from None
            self._cache_clear()
            return 200, JSON, result

        if route == ("POST", "/api/storage/download"):
            data = body or {}
            platform_id = int(data.get("platform_id") or 0)
            if platform_id <= 0:
                raise HttpError(400, "A platform_id is required.")
            kind = str(data.get("kind") or "hdd").strip().lower()
            context = self._bios_context(platform_id)
            try:
                result = download_emulator_storage(
                    context["mapping"].get("launcher") or "",
                    context["storage_root"],
                    kind,
                )
            except InstallError as exc:
                raise HttpError(502, str(exc)) from exc
            except NameError:
                # The EmuDeck-era storage downloader went with the provider; say so
                # instead of letting a missing name surface as a 500.
                raise HttpError(
                    501,
                    "Downloading an emulator storage image is not implemented in this "
                    "build; copy the Xbox HDD or memory-card image into "
                    f"{context.get('storage_root') or 'the emulator storage folder'} yourself.",
                ) from None
            self._cache_clear()
            return 200, JSON, result

        if route == ("POST", "/api/firmware/upload"):
            result = self.upload_firmware(body or {})
            self._cache_clear()
            return 200, JSON, result

        match = re.fullmatch(r"/api/firmware/(\d+)/delete", path)
        if method == "POST" and match:
            result = self.delete_firmware(int(match.group(1)))
            self._cache_clear()
            return 200, JSON, result

        match = re.fullmatch(r"/api/firmware/(\d+)", path)
        if method == "GET" and match:
            return 200, JSON, {"firmware": self.firmware(int(match.group(1)))}

        if route == ("POST", "/api/play"):
            data = body or {}
            rom_id = int(data.get("rom_id") or 0)
            if rom_id <= 0:
                raise HttpError(400, "A rom_id is required.")
            return 200, JSON, self._play(
                rom_id, bool(data.get("dry_run")),
                allow_outdated=bool(data.get("allow_outdated")),
                game_mode=bool(data.get("game_mode")),
            )

        if route == ("GET", "/api/history"):
            return 200, JSON, {"history": self.game_history(30)}

        if route == ("GET", "/api/deeplink"):
            target = self.deeplinks.take()
            if target:
                self._focus_window()
            return 200, JSON, {"target": target}

        if route == ("POST", "/api/deeplink"):
            data = body or {}
            raw = data.get("url") if isinstance(data, dict) else None
            if raw:
                target = parse_deeplink(str(raw))
            elif isinstance(data, dict) and data.get("rom"):
                target = {
                    "rom": int(data["rom"]),
                    "platform": str(data.get("platform") or ""),
                    "name": str(data.get("name") or ""),
                    "play": bool(data.get("play")),
                    "server": str(data.get("server") or ""),
                    "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                }
            else:
                raise HttpError(400, "A RomMArcade URL is required.")
            if target.get("server"):
                try:
                    self.config.activate_server(str(target["server"]))
                    self._cache_clear()
                except ConfigError:
                    pass
            return 200, JSON, {"target": self.deeplinks.push(target)}

        if route == ("GET", "/api/log"):
            lines = _int(_q(query, "lines"), 200, 10, 2000)
            return 200, JSON, {"lines": _tail(self.log_file, lines)}

        if route == ("GET", "/api/debug"):
            cfg = self.config.masked()
            return 200, JSON, {
                "product": PRODUCT,
                "version": __version__,
                "user_agent": USER_AGENT,
                "config": cfg,
                "python": os.sys.version,
                "pid": os.getpid(),
                "data_dir": data_dir(),
                "config_dir": config_dir(),
            }

        raise HttpError(404, "No such RomMArcade route.")

    # -- actions ----------------------------------------------------------
    def _apply_config(self, body: dict[str, Any], headers: Any = None) -> dict[str, Any]:
        cfg = self.config.get()
        if "server" in body and body.get("server"):
            incoming = dict(body["server"] or {})
            active = self.config.active_server() or {}
            auth = incoming.get("auth")
            if auth is None:
                auth = active.get("auth") or {"mode": "none"}
            else:
                auth = _unmask_auth(auth, active.get("auth") or {})
            if incoming.get("url"):
                server = self.config.add_server(
                    str(incoming["url"]),
                    auth,
                    str(incoming.get("name") or ""),
                    make_active=True,
                    server_id=active.get("id"),
                )
            elif auth is not None and active:
                server = self.config.update_server(active["id"], {"auth": auth})
            else:
                server = active
            self._cache_clear()
        if "kiosk" in body and isinstance(body.get("kiosk"), dict):
            # 0.20.x callers (and a cached frontend bundle) still send the old
            # section name.  It lands in `lock` rather than being dropped: a
            # silently ignored allowlist is a cabinet that shows everything.
            body = {**body, "lock": {**(body.get("lock") or {}), **body.pop("kiosk")}}
        for key in CONFIG_SECTIONS:
            if key in body and isinstance(body[key], dict):
                if key == "lock":
                    incoming = body[key]
                    if incoming.get("enabled") and not (cfg.get("lock") or {}).get("pin_hash"):
                        # A kiosk with no PIN is a kiosk a child can leave.
                        raise ConfigError("Set a PIN before turning Big Picture on.")
                self.config.update({key: body[key]})
                if key == "lock":
                    self.sync_operator_window()
                    cfg = self.config.get()
        if body.get("active_server"):
            self.config.activate_server(str(body["active_server"]))
            self._cache_clear()
        if "emulation" in body or "library" in body:
            self.emulibrary.refresh()
            self._cache_clear()
        elif "platforms" in body or "lock" in body:
            # The visible set changed: the library and platform caches still
            # hold answers for the old one.
            self._cache_clear()
        if "highscores" in body:
            # A new decoder path is used on the next page, not half a minute later.
            self.highscores.invalidate()
            self._cache_clear()
        # The lock state the write produced, in the same shape `/api/status`
        # carries it: a lowering save revokes the caller's own token, so the
        # answer has to say `authorized: false` or the card paints an editable
        # form over a dead session (#291).
        token = _operator_token(headers)
        lock_answer = _both_names({
            **self.kiosk_status(),
            "authorized": self.kiosk_session(token),
        })
        return {
            "config": self.config.masked(),
            "status": self.server_status(fresh=True),
            "emulation": self.emulation_status(),
            **lock_answer,
        }

    def _test_server(self, body: dict[str, Any]) -> dict[str, Any]:
        url = str(body.get("url") or "").strip()
        auth = body.get("auth")
        active = self.config.active_server() or {}
        if url and (not auth):
            if active and _same_url(active.get("url"), url):
                auth = active.get("auth")
        if not url and active:
            url = active.get("url", "")
            auth = auth or active.get("auth")
        if not url:
            raise HttpError(400, "A server URL is required.")
        client = RomMClient(url, auth or {"mode": "none"})
        probe = client.probe()
        return {"ok": True, "server": probe}

    def _pair_start(self, body: dict[str, Any]) -> dict[str, Any]:
        url = str(body.get("url") or "").strip()
        if not url:
            raise HttpError(400, "A server URL is required.")
        client = RomMClient(url, {"mode": "none"})
        payload = {
            "client_device_identifier": self._device_identifier,
            "name": str(body.get("name") or socket.gethostname() or "RomMArcade"),
            "client": CLIENT_ID,
            "platform": "linux",
            "client_version": __version__,
            "requested_scopes": REQUESTED_SCOPES,
        }
        data = client.json("POST", "/api/auth/device/init", body=payload)
        if not isinstance(data, dict) or not data.get("device_code"):
            raise HttpError(502, "The server did not start a device pairing.")
        self._pairings[data["device_code"]] = {"url": url, "created": _now()}
        base = client.base_url
        verification = str(data.get("verification_path") or "/pair/device")
        complete = str(data.get("verification_path_complete") or "")
        return {
            "device_code": data["device_code"],
            "user_code": data.get("user_code"),
            "verification_path": verification,
            "verification_url": base + (complete or verification),
            "expires_in": data.get("expires_in"),
            "interval": data.get("interval") or 5,
            "server": base,
        }

    def _pair_poll(self, body: dict[str, Any]) -> dict[str, Any]:
        device_code = str(body.get("device_code") or "").strip()
        if not device_code:
            raise HttpError(400, "A device_code is required.")
        pending = self._pairings.get(device_code)
        url = str(body.get("url") or (pending or {}).get("url") or "")
        if not url:
            raise HttpError(400, "The pairing session expired. Start again.")
        client = RomMClient(url, {"mode": "none"})
        try:
            data = client.json("POST", "/api/auth/device/token", body={"device_code": device_code})
        except RomMError as exc:
            detail = ""
            if isinstance(exc.detail, dict):
                detail = str(exc.detail.get("detail") or "")
            elif isinstance(exc.detail, str):
                detail = exc.detail
            if not detail and exc.status == 400:
                detail = str(exc)
            if detail in ("authorization_pending", "slow_down"):
                return {"status": "pending", "detail": detail}
            if detail == "access_denied":
                return {"status": "denied"}
            if detail == "expired_token":
                self._pairings.pop(device_code, None)
                return {"status": "expired"}
            raise
        if not isinstance(data, dict) or not data.get("access_token"):
            return {"status": "pending"}
        token = str(data["access_token"])
        auth_client = RomMClient(url, {"mode": "token", "token": token})
        me = auth_client.me()
        name = str(me.get("username") or "") or socket.gethostname()
        server = self.config.add_server(url, {"mode": "token", "token": token}, name, make_active=True)
        self._pairings.pop(device_code, None)
        self._cache_clear()
        return {
            "status": "approved",
            "server": _mask_one(server),
            "user": {"id": me.get("id"), "username": me.get("username"), "role": me.get("role")},
            "scopes": data.get("scopes") or [],
        }

    def bind_rom_saves(self, rom_id: int, body: dict[str, Any]) -> dict[str, Any]:
        """Say which of this machine's saves belong to one game.

        The catalogue can name a RetroArch save after the ROM, but not a Dreamcast
        VMU (a product code), a PSP save (a disc id) or a 3DS save (a title id).
        Guessing there would pair the wrong data; a binding is one click and is
        remembered per game, per installation.
        """
        rom_id = int(rom_id)
        artifacts = body.get("artifacts")
        if artifacts is None:
            artifacts = body.get("artifact")
        if isinstance(artifacts, (str, int)):
            artifacts = [artifacts]
        if not isinstance(artifacts, list):
            raise HttpError(400, "Send the save ids to bind, or [] to unbind.")
        ids = [str(item) for item in artifacts if str(item).strip()]
        known = {str(item.get("id")) for item in self.save_sync.library.artifacts(
            str(self.rom_detail(rom_id).get("platform_fs_slug") or "")
        )} if self.save_sync.library is not None else set()
        if known:
            unknown = [item for item in ids if item not in known]
            if unknown:
                raise HttpError(400, f"Not a save this machine has: {', '.join(unknown[:3])}.")
        library = self.save_sync.library
        before = set(library.bindings(rom_id)) if library is not None else set()
        self.config.set_save_bindings(rom_id, ids)
        if library is not None:
            # Taking a save off a game must survive a reload: the panel claims a
            # save whose own name is certain, and would put it straight back.
            removed = before - set(ids)
            if removed:
                library.refuse(rom_id, removed)
            library.accept(rom_id, set(ids) - before)
            library.invalidate()
        # A binding changes what every other game on this platform is offered, not
        # just this one, so no panel's cached answer survives the click.
        self._saves_changed(None)
        self.log(f"save sync: rom {rom_id} bound to {len(ids)} save(s)"
                 + (f", {len(before - set(ids))} left off" if before - set(ids) else ""))
        return self.rom_saves(rom_id)

    # -- saves ------------------------------------------------------------
    def _saves_context(self, rom_id: int) -> tuple[dict[str, Any], dict[str, Any]]:
        provider = self.emulation_status().get("provider")
        if provider != "emulibrary":
            raise HttpError(
                409,
                "Save sync needs EmuLibrary. Turn emulator management on in "
                "Settings, Emulators.",
                code="SAVE_SYNC_PROVIDER_UNAVAILABLE",
                provider=provider,
            )
        rom = self.rom_detail(int(rom_id))
        mapping = rom.get("mapping") or {}
        return rom, mapping

    def rom_saves(self, rom_id: int) -> dict[str, Any]:
        # The panel is opened, left and reopened constantly; a short cache keeps
        # that from costing a RomM round trip each time.  Every save action drops
        # the entry.
        key = f"saves:{self.config.get().get('active_server')}:{int(rom_id)}"
        cached = self._cache_get(key, 15)
        if cached is not None:
            return cached
        rom, mapping = self._saves_context(rom_id)
        data = self.save_sync.saves_for(rom, mapping, self.client(), self.active_server())
        if data.get("claimed"):
            # A claim made here changes other games' panels too (their picker no
            # longer offers that save), so no cached answer survives it.
            self._saves_changed(None)
        return self._cache_set(key, data)

    def rom_save_channels(self, rom_id: int, channel_id: str = "",
                          cursor: str = "") -> dict[str, Any]:
        """Channels on this game's file, or one channel's snapshot history.

        RomM 5.5 replaced per-file saves with channels: one playthrough of one
        ROM file holding a current save and a versioned snapshot history. The
        panel lists every channel; opening one asks for its history.
        """
        rom, mapping = self._saves_context(rom_id)
        client = self.client()
        server = self.active_server()
        server_key = self.save_sync._server_key(server)
        if channel_id:
            return self.save_sync.snapshots_for(
                rom, client, server_key, channel_id, cursor=cursor or None
            )
        data = self.save_sync.channels_for(rom, client, server_key)
        data["limits"] = self.save_sync.sync_limits(client, server_key)
        return data

    def rom_snapshot_action(self, rom_id: int, body: dict[str, Any]) -> dict[str, Any]:
        """Restore, fork or pin a snapshot, then hand back the moved channel."""
        rom, mapping = self._saves_context(rom_id)
        try:
            result = self.save_sync.snapshot_action(
                rom, mapping, self.client(), self.active_server(), body or {}
            )
        except SaveSyncError as exc:
            summary = dict(exc.summary or {})
            status = str(summary.pop("status", "error"))
            raise HttpError(
                409 if status == "branch" else 502,
                str(exc),
                code="SAVE_SNAPSHOT_" + status.upper(),
                snapshot_status=status,
                **summary,
            ) from None
        except RomMError as exc:
            raise HttpError(409 if exc.status == 409 else 502, str(exc)) from None
        self._saves_changed(int(rom_id))
        return result

    def _saves_changed(self, rom_id: int | None = None) -> None:
        with self._lock:
            for key in [name for name in self._cache if name.startswith(("saves:", "states:"))]:
                if rom_id is None or key.endswith(f":{int(rom_id)}"):
                    self._cache.pop(key, None)
        # The library's artifact scan is cached too: a save just written or
        # restored must show in the panel, not five seconds later.
        library = getattr(self.save_sync, "library", None)
        if library is not None:
            library.invalidate()

    def rom_states(self, rom_id: int, fresh: bool = False) -> dict[str, Any]:
        key = f"states:{self.config.get().get('active_server')}:{int(rom_id)}"
        if not fresh:
            cached = self._cache_get(key, 30)
            if cached is not None:
                return cached
        rom, mapping = self._saves_context(rom_id)
        data = list_states(rom, mapping, self.client(), self.active_server())
        return self._cache_set(key, data)

    def clear_rom_states(self, rom_id: int) -> dict[str, Any]:
        self.require_provider()
        rom, mapping = self._saves_context(rom_id)
        try:
            data = clear_local_states(rom, mapping)
        except StateError as exc:
            raise HttpError(409, str(exc)) from None
        self._saves_changed(int(rom_id))
        return data

    def download_rom_state(self, rom_id: int, state_id: int) -> dict[str, Any]:
        self.require_provider()
        rom, mapping = self._saves_context(rom_id)
        try:
            data = download_state(
                rom, mapping, self.client(), self.active_server(), state_id
            )
        except StateError as exc:
            raise HttpError(409, str(exc)) from None
        except RomMError as exc:
            raise HttpError(409 if exc.status == 409 else 502, str(exc)) from None
        self._saves_changed(int(rom_id))
        return data

    def play_rom_state(self, rom_id: int, state_id: int) -> dict[str, Any]:
        self.require_provider()
        rom, mapping = self._saves_context(rom_id)
        try:
            staged = stage_state(rom, mapping, self.client(), state_id)
        except StateError as exc:
            raise HttpError(409, str(exc)) from None
        except RomMError as exc:
            raise HttpError(409 if exc.status == 409 else 502, str(exc)) from None
        result = self._play(int(rom_id), False, state=staged)
        self._saves_changed(int(rom_id))
        self.log(
            f"play state {state_id} for rom {rom_id} with {staged.get('core')} "
            f"entry slot {staged.get('entry_slot')}"
        )
        result["state"] = {
            "id": int(state_id),
            "file": staged.get("file"),
            "path": staged.get("path"),
            "entry": staged.get("entry"),
            "entry_slot": staged.get("entry_slot"),
        }
        return result

    def upload_rom_state(self, rom_id: int, name: str) -> dict[str, Any]:
        self.require_provider()
        rom, mapping = self._saves_context(rom_id)
        try:
            data = upload_state(
                rom, mapping, self.client(), self.active_server(), name
            )
        except StateError as exc:
            raise HttpError(409, str(exc)) from None
        except RomMError as exc:
            raise HttpError(409 if exc.status == 409 else 502, str(exc)) from None
        self._saves_changed(int(rom_id))
        return data

    def restore_rom_save(self, rom_id: int, save_id: int, play: bool) -> dict[str, Any]:
        self.require_provider()
        rom, mapping = self._saves_context(rom_id)
        try:
            result = self.save_sync.restore_save(
                rom, mapping, self.client(), self.active_server(), save_id
            )
        except SaveSyncError as exc:
            raise HttpError(409, str(exc), save_sync=exc.summary) from None
        except RomMError as exc:
            raise HttpError(409 if exc.status == 409 else 502, str(exc)) from None
        if play:
            result["play"] = self._play(int(rom_id), False)
        self._saves_changed(int(rom_id))
        return result

    def upload_rom_save(self, rom_id: int, name: str) -> dict[str, Any]:
        self.require_provider()
        rom, mapping = self._saves_context(rom_id)
        try:
            data = self.save_sync.upload_local(
                rom, mapping, self.client(), self.active_server(), name
            )
        except SaveSyncError as exc:
            raise HttpError(409, str(exc), save_sync=exc.summary) from None
        except RomMError as exc:
            raise HttpError(409 if exc.status == 409 else 502, str(exc)) from None
        self._saves_changed(int(rom_id))
        return data

    def set_rom_save_slot(self, rom_id: int, slot: str) -> dict[str, Any]:
        rom, mapping = self._saves_context(rom_id)
        try:
            self.save_sync.set_active_slot(self.active_server(), int(rom_id), slot)
        except SaveSyncError as exc:
            raise HttpError(400, str(exc)) from None
        data = self.save_sync.saves_for(rom, mapping, self.client(), self.active_server())
        self._saves_changed(int(rom_id))
        return data

    def create_rom_save_slot(self, rom_id: int, slot: str, seed: bool = True) -> dict[str, Any]:
        rom, mapping = self._saves_context(rom_id)
        try:
            created = self.save_sync.create_slot(
                rom, mapping, self.client(), self.active_server(), slot, seed
            )
        except SaveSyncError as exc:
            raise HttpError(400, str(exc)) from None
        except RomMError as exc:
            raise HttpError(409 if exc.status == 409 else 502, str(exc)) from None
        snapshot = self.save_sync.saves_for(rom, mapping, self.client(), self.active_server())
        snapshot["created"] = created
        self._saves_changed(int(rom_id))
        return snapshot

    def save_download(self, save_id: int, core: str = "") -> tuple[int, dict[str, str], bytes]:
        try:
            data, content_type, name, converted = self.save_sync.download_save(
                self.client(), save_id, core
            )
        except SaveSyncError as exc:
            raise HttpError(409, str(exc)) from None
        quoted = urllib.parse.quote(name)
        headers = {
            "Content-Type": content_type or "application/octet-stream",
            "Content-Disposition": f"attachment; filename*=UTF-8''{quoted}",
            "Cache-Control": "no-store",
            # The page can say whether RomM converted the file for this
            # machine's emulator or handed back the stored one.
            "X-RomMArcade-Converted": "1" if converted else "0",
        }
        if converted and core:
            headers["X-RomMArcade-Core"] = core
        return 200, headers, data

    def delete_assets(self, kind: str, body: dict[str, Any]) -> dict[str, Any]:
        """Delete one or more saves or states from RomM, never local files."""
        raw = body.get(kind) if kind in ("saves", "states") else None
        if raw is None:
            raw = body.get("ids")
        if not isinstance(raw, list):
            raise HttpError(400, "A list of IDs is required.")
        ids: list[int] = []
        for value in raw:
            try:
                item = int(value)
            except (TypeError, ValueError):
                raise HttpError(400, "Every ID must be a number.") from None
            if item > 0 and item not in ids:
                ids.append(item)
        if not ids:
            raise HttpError(400, "Choose at least one item to delete.")
        try:
            if kind == "saves":
                self.client().delete_saves(ids)
            else:
                self.client().delete_states(ids)
        except RomMError as exc:
            raise HttpError(409 if exc.status == 409 else 502, str(exc)) from None
        self._saves_changed()
        self.log(f"deleted {len(ids)} RomM {kind}: {', '.join(map(str, ids))}")
        return {"deleted": ids, "kind": kind}

    def update_save(self, save_id: int, action: str, body: dict[str, Any]) -> dict[str, Any]:
        client = self.client()
        if action == "favorite":
            save = client.update_save_favorite(save_id, bool(body.get("is_favorite")))
        elif action == "visibility":
            save = client.update_save_visibility(save_id, bool(body.get("is_public")))
        elif action == "labels":
            labels = [str(label) for label in (body.get("labels") or []) if str(label).strip()]
            save = client.update_save_labels(save_id, labels)
        elif action == "rename":
            name = str(body.get("file_name") or "").strip()
            if not name:
                raise HttpError(400, "A file name is required.")
            save = client.rename_save(save_id, name)
        else:  # delete
            client.delete_saves([int(save_id)])
            self.log(f"deleted RomM save {save_id}")
            self._saves_changed()
            return {"deleted": True, "id": int(save_id)}
        self._saves_changed()
        return {"save": save}

    def _play(self, rom_id: int, dry_run: bool, state: dict[str, Any] | None = None,
              allow_outdated: bool = False, game_mode: bool = False) -> dict[str, Any]:
        self.require_emulibrary()
        rom = self.rom_detail(rom_id)
        mapping = rom.get("mapping") or {}
        if state and state.get("core"):
            mapping = dict(mapping)
            mapping["core"] = state["core"]
        installed = rom.get("installed")
        if not installed:
            raise HttpError(
                409,
                f"{rom.get('name') or 'This game'} is not installed yet.",
                needs_install=True,
                rom_id=rom_id,
            )
        # A disc game installed as one archive (a cue plus its tracks) cannot be
        # played from inside the archive: the core opens no disc and the console
        # BIOS shows an empty drive.  Unpack it and launch the entry inside.
        installed_path = installed.get("path") or ""
        play_path = media.playable_path(installed_path, log=self.log)
        if play_path != installed_path:
            self.log(f"play rom {rom_id}: launching {play_path} (installed {installed_path})")
        platform_key = str(mapping.get("platform") or rom.get("platform_fs_slug") or "")
        # An arcade romset installed by an older build sits in a folder of its
        # own loose ROM files, and the core cannot boot a folder.  Rebuild the
        # archive once and repair the install record, so the game plays from
        # then on without a reinstall.
        if platform_key in media.ROMSET_PLATFORMS and play_path and os.path.isdir(play_path):
            repaired = media.repack_romset(play_path, log=self.log)
            if repaired:
                self.state.record_install(
                    rom, repaired,
                    int(rom.get("fs_size_bytes") or rom.get("size") or 0),
                    platform_key,
                )
                self._cache_clear()
                installed["path"] = repaired
                play_path = repaired
        # A never-configured emulator opens its own setup wizard and shows nothing;
        # give it the catalogue's first-run configuration before the launch plan is
        # built, so Play reaches the game instead of a wizard.
        launcher_id = str(mapping.get("launcher") or "")
        if launcher_id:
            try:
                self.emulibrary.ensure_first_run_config(launcher_id, platform_key)
            except Exception as exc:  # noqa: BLE001 - configuration is best effort
                self.log(f"first-run configuration for {launcher_id} failed: {exc}")
            # Dolphin stops an NKit disc image on a modal warning the user did not
            # ask for; with the flag set the game boots instead of waiting on it.
            if launcher_id == "dolphin" and _is_nkit_image(play_path):
                try:
                    applied = self.emulibrary.ensure_emulator_setting(
                        "dolphin", "dolphin-main", {"Interface": {"SkipNKitWarning": "True"}},
                    )
                    detail = applied.get("detail") or {}
                    written = [f"{row.get('path')} changed={row.get('changed')}"
                               for row in (detail.get("files") or [])]
                    self.log(f"dolphin NKit image: SkipNKitWarning applied={applied.get('applied')} "
                             f"files={written}")
                except Exception as exc:  # noqa: BLE001
                    self.log(f"dolphin NKit setting failed: {exc}")
            # Firmware in the library is not firmware the emulator reads: PCSX2
            # wants Documents\PCSX2\bios, RPCS3 and the portable installs want the
            # files beside their own executable, and a BIOS the emulator cannot
            # see means Play opens a setup wizard that asks for the file again.
            # Copy what the scan already found into the folder the emulator
            # reads before the plan is built; a missing file is left for the scan
            # to report rather than invented here.
            try:
                staged = self.emulibrary.repair_bios(platform_key, launcher_id)
                copied = [row.get("name") for row in (staged.get("copied") or [])]
                if copied:
                    self.log(f"play rom {rom_id}: staged BIOS {copied} into {staged.get('target')}")
                for failure in staged.get("failed") or []:
                    self.log(f"play rom {rom_id}: BIOS copy failed for {failure.get('name')}: "
                             f"{failure.get('reason')}")
            except Exception as exc:  # noqa: BLE001 - a BIOS copy is best effort, never a blocker
                self.log(f"play rom {rom_id}: BIOS staging failed: {exc}")
        launch: dict[str, Any] | None = None
        plan_error = ""
        try:
            launch = self.emulibrary.launch_plan(
                platform_key, play_path,
                emulator=mapping.get("launcher") or None,
                core=(state or {}).get("core") or mapping.get("core") or None,
            )
            if not launch.get("available"):
                plan_error = str(launch.get("message") or "EmuLibrary could not build a launch plan.")
        except Exception as exc:  # noqa: BLE001 - one platform must not 500 the Play button
            plan_error = str(exc) or type(exc).__name__
            launch = None
        if plan_error or launch is None:
            raise HttpError(
                409,
                f"{mapping.get('name') or platform_key}: {plan_error}",
                rom_id=rom_id,
                provider="emulibrary",
            )
        command = list(launch["command"])
        extra_env: dict[str, str] = dict(launch.get("env") or {})
        # A state played from RomM is handed to RetroArch's entry slot, which is
        # an argument the plan does not know about.  It goes before the ROM.
        if state and state.get("entry_slot") is not None and str(mapping.get("launcher") or "") == "retroarch":
            command[-1:-1] = ["-e", str(int(state["entry_slot"]))]
        # Fullscreen is per emulator and on by default: a cabinet asked for a
        # game, not for a desktop with a game window on it.
        emulator_id = str(mapping.get("launcher") or "")
        command = launching.apply_fullscreen(
            command, emulator_id, self.fullscreen_for(emulator_id)
        )
        # A chosen display is a request to the emulator, not a guarantee: the
        # desktop compositor can still place the window itself.
        display = str((self.config.get().get("launch") or {}).get("display") or "").strip()
        if display:
            command, display_env = apply_display(
                command, display, os.path.join(data_dir(), "launch-display.cfg"),
                emulator=emulator_id, write=not dry_run,
            )
            extra_env.update(display_env)
        if dry_run:
            return {
                "dry_run": True, "command": command, "rom": rom_id,
                "path": installed["path"], "play_path": play_path,
                "provider": "emulibrary", "launch": launch,
            }
        # An emulator with a pending upstream update is worth one question before
        # a save is synced and a process is spawned: the answer can change the
        # binary that reads the save.  "Play anyway" passes allow_outdated.
        if not allow_outdated and not os.environ.get("ROMMARCADE_SKIP_UPDATE_GATE"):
            pending = self.emulator_updates.for_emulator(emulator_id, allow_check=False)
            if pending and pending.get("can_update"):
                raise HttpError(
                    409,
                    f"{pending.get('name') or emulator_id} "
                    f"{pending.get('current_version') or ''} can be updated to "
                    f"{pending.get('latest_version') or 'a newer version'}.",
                    rom_id=rom_id,
                    needs_emulator_update=pending,
                )
        if not os.path.exists(command[0]) and not shutil.which(command[0]):
            raise HttpError(409, f"The {mapping.get('launcher_name') or 'emulator'} launcher is missing.")
        # A pad bound to another controller is the same as no pad: Azahar binds
        # by SDL GUID, so a profile written for a different pad matches nothing.
        # Bind the one that is connected before the window opens, and never fail
        # a launch over it.
        pad = inputs.prepare_for_launch(emulator_id, data_root=data_dir())
        if pad.get("changed"):
            self.log(f"play rom {rom_id}: bound {pad.get('profile')} in {pad.get('config')}")
        elif pad.get("reason"):
            self.log(f"play rom {rom_id}: controller check: {pad.get('reason')}")
        # A launch must not start on a stale save: the game's saves are brought
        # in step with RomM first, and a save that cannot be restored or that
        # changed on both sides stops the launch instead of picking a winner.
        sync: dict[str, Any] | None = None
        if self.active_server() and not self.save_sync.unsupported(mapping):
            try:
                sync = self.save_sync.before_play(rom, mapping, self.client(), self.active_server())
            except SaveSyncError as exc:
                raise HttpError(
                    409,
                    str(exc),
                    rom_id=rom_id,
                    save_sync=exc.summary,
                    save_conflict=exc.summary.get("status") == "conflict",
                ) from None
        log = os.path.join(data_dir(), "launcher.log")
        started_at = time.time()
        process = spawn_process(
            command, log, extra_env or None,
            cwd=launch.get("cwd") or None,
        )
        failure = self._launch_failure(
            process, log, str(mapping.get("launcher_name") or mapping.get("launcher") or "The emulator"),
            emulator=str(mapping.get("launcher") or command[0]),
        )
        if failure:
            raise HttpError(
                409,
                failure["message"],
                rom_id=rom_id,
                launch_log=failure["tail"],
                provider="emulibrary",
            )
        self.state.mark_played(rom, rom.get("platform_fs_slug") or mapping.get("platform") or "")
        self._begin_game_session(process, rom, mapping, emulator_id, started_at, game_mode)
        self._watch_game_session(process)
        self._start_start_watcher()
        self.watch_playtime_after_play(process, rom, started_at)
        note = f" after save sync ({sync.get('status')})" if sync else ""
        self.log(f"play rom {rom_id} with {command[0]} pid={process.pid}{note}")
        if sync and sync.get("enabled"):
            self.save_sync.watch_exit(process, rom, mapping, self.client(), self.active_server())
        # RetroAchievements keeps the award; only RomM can say it was earned
        # here, and it does not know this session happened.  Ask it once the
        # emulator closes, so the game page and the RomM site agree.
        self.watch_achievements_after_play(process, rom)
        self._saves_changed(int(rom_id))
        return {
            "launched": True,
            "pid": process.pid,
            "command": command,
            "path": installed["path"],
            "play_path": play_path,
            "launcher": mapping.get("launcher"),
            "core": launch.get("core") or mapping.get("core"),
            "provider": "emulibrary",
            "fullscreen": self.fullscreen_for(str(mapping.get("launcher") or "")),
            "launch": launch,
            "log": log,
            "saves": sync,
            "input": pad or None,
        }

    # -- jukebox -----------------------------------------------------------
    #
    # RomM keeps a game's music in a `soundtrack/` subfolder and serves it from
    # /api/music/*.  The browser cannot send the server token, so every track's
    # bytes and album art come back through these routes, and the stream route
    # forwards `Range` so seeking costs a partial read instead of the whole file.

    def _music_index_tracks(self, rows: list[dict[str, Any]]) -> None:
        """Remember where RomM keeps each track: the stream route is by file id."""
        with self._lock:
            for row in rows:
                ident = int(row.get("id") or 0)
                if not ident:
                    continue
                self._music_index[ident] = {
                    "stream": str(row.get("_stream_url") or ""),
                    "cover": str(row.get("_cover_url") or ""),
                }
            if len(self._music_index) > 40000:
                # A long browsing session should not grow without bound; the next
                # listing fills whatever it needs again.
                self._music_index.clear()

    def _music_entry(self, rom_file_id: int) -> dict[str, str] | None:
        with self._lock:
            entry = self._music_index.get(int(rom_file_id))
        return dict(entry) if entry else None

    def _music_server(self) -> str:
        server = self.active_server()
        return str(server.get("id") if server else "")

    def music_home(self, fresh: bool = False) -> dict[str, Any]:
        """What the jukebox opens on: totals, the albums (games) and playlists."""
        key = f"music:home:{self._music_server()}"
        if not fresh:
            cached = self._cache_get(key, 45)
            if cached is not None:
                return cached
        stats: dict[str, Any] = {}
        games: dict[str, Any] = {"items": [], "total": 0}
        playlists: list[dict[str, Any]] = []
        errors: list[str] = []
        client = self.client()
        try:
            stats = client.music_stats()
        except RomMError as exc:
            errors.append(str(exc))
        try:
            games = game_page(client.music_facet("games", limit=60, order_by="value"))
        except RomMError as exc:
            errors.append(str(exc))
        try:
            playlists = [playlist_row(row) for row in client.music_playlists()]
        except RomMError as exc:
            errors.append(str(exc))
        data = {
            "tracks": int(stats.get("total_tracks") or 0),
            "duration": float(stats.get("total_duration_seconds") or 0),
            "games": games.get("items") or [],
            "games_total": int(games.get("total") or 0),
            "playlists": playlists,
            "error": errors[0] if errors and not stats else "",
        }
        return self._cache_set(key, data)

    def music_tracks(self, raw: dict[str, Any], fresh: bool = False) -> dict[str, Any]:
        params = music_params(raw)
        key = f"music:tracks:{self._music_server()}:{_fingerprint(params)}"
        if not fresh:
            cached = self._cache_get(key, 25)
            if cached is not None:
                return cached
        try:
            page = track_page(self.client().music_tracks(**params))
        except RomMError as exc:
            raise HttpError(502, str(exc)) from None
        self._music_index_tracks(page["items"])
        return self._cache_set(key, page)

    def music_favorites(self, raw: dict[str, Any]) -> dict[str, Any]:
        params = music_params(raw)
        try:
            page = track_page(self.client().music_favorites(**params))
        except RomMError as exc:
            raise HttpError(502, str(exc)) from None
        self._music_index_tracks(page["items"])
        return page

    def music_games(self, raw: dict[str, Any]) -> dict[str, Any]:
        params = music_params(raw)
        try:
            return game_page(self.client().music_facet("games", **params))
        except RomMError as exc:
            raise HttpError(502, str(exc)) from None

    def music_facets(self, kind: str, raw: dict[str, Any]) -> dict[str, Any]:
        """`albums`, `artists`, `genres`, `years`, `platforms`, `game-genres`."""
        kind = str(kind or "").strip().lower()
        if kind not in ("albums", "artists", "genres", "years", "platforms", "game-genres"):
            raise HttpError(404, "No such jukebox list.")
        params = music_params(raw)
        try:
            data = self.client().music_facet(kind, **params)
        except RomMError as exc:
            raise HttpError(502, str(exc)) from None
        if kind == "platforms":
            rows = data.get("items") if isinstance(data, dict) else data
            items = [platform_facet(row) for row in rows or [] if isinstance(row, dict)]
            return {"items": items, "total": len(items), "limit": len(items), "offset": 0}
        return facet_page(data if isinstance(data, dict) else {})

    def music_playlists(self) -> dict[str, Any]:
        try:
            rows = self.client().music_playlists()
        except RomMError as exc:
            raise HttpError(502, str(exc)) from None
        return {"items": [playlist_row(row) for row in rows]}

    def music_playlist_tracks(self, playlist_id: int, raw: dict[str, Any]) -> dict[str, Any]:
        params = music_params(raw)
        try:
            page = track_page(self.client().music_playlist_tracks(int(playlist_id), **params))
        except RomMError as exc:
            raise HttpError(404 if exc.status == 404 else 502, str(exc)) from None
        self._music_index_tracks(page["items"])
        return page

    def set_music_favorite(self, body: dict[str, Any]) -> dict[str, Any]:
        data = body if isinstance(body, dict) else {}
        ids = []
        for value in data.get("rom_file_ids") or []:
            try:
                ident = int(value)
            except (TypeError, ValueError):
                continue
            if ident > 0:
                ids.append(ident)
        if not ids:
            raise HttpError(400, "Send the track ids to star.")
        favorite = bool(data.get("favorite", True))
        try:
            self.client().set_music_favorite(ids, favorite)
        except RomMError as exc:
            if exc.status == 403:
                raise ConfigError(
                    "RomM refused the star: this client token needs the roms.user.write scope."
                ) from None
            raise HttpError(502, str(exc)) from None
        return {"ok": True, "rom_file_ids": ids, "favorite": favorite}

    def music_stream(self, rom_file_id: int, range_header: str = ""):
        """One track's bytes, with the browser's Range forwarded to RomM."""
        entry = self._music_entry(rom_file_id)
        if not entry or not entry.get("stream"):
            raise HttpError(404, "That track is not loaded any more: open the album again.")
        headers = {"Range": range_header} if range_header else None
        try:
            response = self.client().open(entry["stream"], timeout=120, headers=headers)
        except RomMError as exc:
            raise HttpError(404 if exc.status == 404 else 502, str(exc)) from None
        length = response.headers.get("Content-Length")
        out: dict[str, str] = {
            "Content-Type": response.headers.get("Content-Type") or "audio/mpeg",
            "Accept-Ranges": "bytes",
            "Cache-Control": "private, max-age=3600",
        }
        content_range = response.headers.get("Content-Range")
        if content_range:
            out["Content-Range"] = content_range
        status = int(getattr(response, "status", 200) or 200)
        if status not in (200, 206):
            status = 200
        try:
            size = int(length) if length is not None else None
        except (TypeError, ValueError):
            size = None
        return status, out, StreamBody(response, size)

    def music_cover(self, rom_file_id: int) -> tuple[int, dict[str, str], bytes]:
        """Album art for one track, cached: RomM holds the cover it read from it."""
        entry = self._music_entry(rom_file_id)
        relative = str((entry or {}).get("cover") or "")
        if not relative:
            raise HttpError(404, "That track has no album art.")
        return self._image_cache("music", str(int(rom_file_id)), relative)

    # -- per-game soundtracks ---------------------------------------------
    def rom_soundtracks(self, rom_id: int, fresh: bool = False) -> dict[str, Any]:
        """The soundtrack files of one game, with the tags RomM read from them."""
        rom_id = int(rom_id)
        key = f"music:rom:{self._music_server()}:{rom_id}"
        if not fresh:
            cached = self._cache_get(key, 25)
            if cached is not None:
                return cached
        try:
            rows = self.client().rom_soundtracks(rom_id)
        except RomMError as exc:
            raise HttpError(404 if exc.status == 404 else 502, str(exc)) from None
        files = [soundtrack_file(row) for row in rows]
        with self._lock:
            for item in files:
                if item["file_id"]:
                    # A game's files are addressable without listing the jukebox.
                    # The cover has to be indexed here too: the soundtrack tab is
                    # how most tracks are played, and a track with no entry has no
                    # art in the player bar or the desktop media widget.
                    name = urllib.parse.quote(item["file_name"])
                    self._music_index[item["file_id"]] = {
                        "stream": f"/api/roms/{item['file_id']}/files/content/{name}",
                        "cover": str(item.get("_cover_url") or ""),
                    }
        for item in files:
            # RomM's own resource path is for the cover proxy, not the browser.
            item.pop("_cover_url", None)
        server_id = self._music_server()
        data = {
            "rom_id": rom_id,
            "count": len(files),
            "files": files,
            "bytes": sum(item["size"] for item in files),
            "folder": "soundtrack/",
            "can_write": self._soundtrack_writable.get(server_id),
        }
        if data["can_write"] is False:
            data["reason"] = ("RomM only lets a token with roms.write add or remove soundtrack "
                              "files. Pair RomMArcade again (Settings → Server → Pair) to write "
                              "them here; the jukebox still plays what is already there.")
        return self._cache_set(key, data)

    # -- uploading a game --------------------------------------------------
    def _upload_target(self, platform_key: str, file_name: Any,
                       total_size: Any) -> tuple[int, str, int, int, int]:
        """Resolve the platform, and the name/size/chunking RomM will be asked for."""
        platform = self.resolve_platform(platform_key)
        platform_id = int(platform.get("id") or 0)
        if not platform_id:
            raise HttpError(400, "That platform has no RomM id.")
        name = os.path.basename(str(file_name or "").replace("\\", "/")).strip()
        if not name or name in (".", ".."):
            raise HttpError(400, "A file name is required.")
        size = max(0, int(total_size or 0))
        chunk = min(getattr(self.client(), "UPLOAD_CHUNK", 16 * 1024 * 1024), 32 * 1024 * 1024)
        chunks = (size + chunk - 1) // chunk if size else 0
        return platform_id, name, size, chunk, chunks

    def upload_check(self, platform_key: str, file_name: Any,
                     total_size: Any) -> dict[str, Any]:
        """Whether RomM already holds this name, before the browser sends a byte.

        RomM refuses `upload/start` for a name that is already in the platform
        folder, and that refusal costs no bytes.  Asking first is what keeps a
        retry of a file that already landed from opening a transfer at all: the
        service would answer the duplicate while the browser was still writing
        the body, and closing that connection is what Chrome reports as "the
        upload connection dropped" — an error for an upload that succeeded.
        """
        platform_id, name, size, _chunk, chunks = self._upload_target(
            platform_key, file_name, total_size)
        client = self.client()
        try:
            session = client.upload_start(platform_id, name, size, chunks)
        except RomMError as exc:
            if exc.status == 400 and "already exists" in str(exc).lower():
                self.log(f"upload check: {name!r} exists on platform {platform_id}; scanning")
                scan_task, scan_error = self._scan_after_upload(client, platform_id)
                return {
                    "file": name,
                    "exists": True,
                    "scanned": not scan_error,
                    "scan_error": scan_error,
                    "scan_task": scan_task,
                }
            raise HttpError(exc.status or 502, str(exc)) from None
        upload_id = str(session.get("upload_id") or "")
        if upload_id:
            try:
                client.upload_cancel(upload_id)
            except RomMError:
                pass  # a probe that cannot be closed costs a stale session, not an upload
        return {"file": name, "exists": False}

    def upload_rom(self, platform_key: str, file_name: str, total_size: int, reader: Any,
                   folder: str = "") -> dict[str, Any]:
        """Stream one file into RomM's platform folder, then register it.

        The bytes go straight through: RomM's chunked upload lets the app put the
        chunk it just read on the wire, so a 4 GB disc never sits in memory or in a
        temp file. RomM writes the file but does not create the game row, so a quick
        scan of the platform is what makes it appear.
        """
        platform_id, name, size, chunk, chunks = self._upload_target(
            platform_key, file_name, total_size)
        client = self.client()
        try:
            session = client.upload_start(platform_id, name, size, chunks)
        except RomMError as exc:
            # The file survived an earlier upload whose answer timed out, or the
            # person picked it twice. RomM refuses a duplicate by name; that is
            # not a failed upload — scan it and report it as already there.
            if exc.status == 400 and "already exists" in str(exc).lower():
                self.log(f"upload join: start refused {name!r} on platform {platform_id}: "
                         f"{exc}; treating as already landed")
                return self._upload_result(platform_key, platform_id, name, folder, 0,
                                           already_present=True)
            raise HttpError(exc.status or 502, str(exc)) from None
        upload_id = str(session.get("upload_id") or "")
        if not upload_id:
            raise HttpError(502, "RomM did not return an upload id.")
        sent = 0
        try:
            for index in range(chunks):
                wanted = min(chunk, size - sent)
                data = _read_exactly(reader, wanted)
                if len(data) != wanted:
                    client.upload_cancel(upload_id)
                    raise HttpError(400, "The upload ended before the whole file arrived.")
                client.upload_chunk(upload_id, index, data)
                sent += len(data)
        except RomMError as exc:
            client.upload_cancel(upload_id)
            raise HttpError(exc.status or 502, str(exc)) from None
        except HttpError:
            raise
        except OSError as exc:
            # `http.client` describes the socket, not the situation: "Remote end
            # closed connection without response" tells a person nothing they can
            # act on, and it was the whole visible error. The sentence says what
            # happened and what to do; the cause rides in the payload, where a
            # bug report can carry it without it becoming UI copy.
            client.upload_cancel(upload_id)
            raise HttpError(
                400,
                "The connection to RomM dropped before the file finished uploading. "
                "Nothing was saved - try again.",
                stage="chunk", chunks_sent=sent, chunks_total=chunks,
                cause=type(exc).__name__,
            ) from None
        try:
            client.upload_complete(upload_id)
        except RomMError as exc:
            # /complete assembles every chunk in the backend. A big file can
            # outlive the proxy's read timeout while the assembly is still
            # running, and the old code both reported a failure and cancelled a
            # job that was about to finish. Ask whether the file landed; only a
            # real failure is cancelled and reported.
            landed = self._upload_landed(client, platform_id, name, size, chunks)
            self.log(f"upload complete failed {name!r} on platform {platform_id}: {exc}; "
                     f"landed probe -> {landed}")
            if landed:
                return self._upload_result(platform_key, platform_id, name, folder, sent,
                                           already_present=True)
            client.upload_cancel(upload_id)
            raise HttpError(exc.status or 502, str(exc)) from None
        return self._upload_result(platform_key, platform_id, name, folder, sent)

    def _upload_landed(self, client: Any, platform_id: int, name: str, size: int,
                       chunks: int) -> bool:
        """Whether RomM already holds this file, asked the only way it answers.

        `upload/start` refuses a name that exists in the platform folder, which
        is exactly the state a timed-out /complete leaves behind when the
        backend finished assembling anyway.
        """
        try:
            probe = client.upload_start(platform_id, name, size, chunks)
        except RomMError as exc:
            landed = exc.status == 400 and "already exists" in str(exc).lower()
            self.log(f"upload landed probe {name!r} platform {platform_id}: "
                     f"start refused ({exc}) -> {landed}")
            return landed
        probe_id = str(probe.get("upload_id") or "")
        self.log(f"upload landed probe {name!r} platform {platform_id}: "
                 f"start accepted probe {probe_id!r} -> False")
        if probe_id:
            client.upload_cancel(probe_id)
        return False

    def _upload_result(self, platform_key: str, platform_id: int, name: str, folder: str,
                       sent: int, *, already_present: bool = False) -> dict[str, Any]:
        """Register the file with RomM and report what happened to the caller."""
        client = self.client()
        scan_task, scan_error = self._scan_after_upload(client, platform_id)
        self.log(f"upload registered {name!r} platform {platform_id}: "
                 f"already_present={already_present} scan_task={scan_task or '-'!r}"
                 + (f" scan_error={scan_error}" if scan_error else ""))
        self._cache_clear()
        return {
            "file": name,
            "bytes": sent,
            "platform": platform_key,
            "platform_id": platform_id,
            "folder": folder,
            "already_present": already_present,
            "scanned": not scan_error,
            "scan_error": scan_error,
            "scan_task": scan_task,
            "version": __version__,
        }

    # -- collections ------------------------------------------------------
    def collections_snapshot(self, fresh: bool = False) -> dict[str, Any]:
        """Every collection this account may see, with the covers RomM holds."""
        key = f"collections:{self._music_server()}"
        if not fresh:
            cached = self._cache_get(key, 40)
            if cached is not None:
                return cached
        client = self.client()
        try:
            rows = client.collections()
            writable = True
        except RomMError as exc:
            if exc.status == 403:
                # A token paired before collections existed cannot read them.
                rows, writable = [], False
            else:
                raise HttpError(502, str(exc)) from None
        try:
            smart = client.smart_collections() if writable else []
        except RomMError:
            smart = []
        items = [self._collection_row(row, smart=False) for row in rows]
        items += [self._collection_row(row, smart=True) for row in smart]
        data = {
            "collections": items,
            "count": len(items),
            "can_write": writable,
            "reason": ("" if writable else
                       "This RomM token was paired before collections were allowed. Pair "
                       "RomMArcade again (Settings → Server → Pair) to browse and edit them."),
        }
        return self._cache_set(key, data)

    def _collection_row(self, row: dict[str, Any], smart: bool = False,
                        virtual: bool = False) -> dict[str, Any]:
        # Virtual collections are named by RomM with an opaque string, not a
        # row id, so they keep it as-is and are addressed through the query
        # string rather than a path segment.
        ident: Any = str(row.get("id") or "") if virtual else int(row.get("id") or 0)
        quoted = urllib.parse.quote(ident, safe="") if virtual else ""
        kind = str(row.get("type") or VIRTUAL_KINDS[0]) if virtual else ""
        covers = []
        for index, path in enumerate(row.get("path_covers_small") or []):
            if path and index < 6:
                covers.append(
                    f"/api/collections/virtual/cover?id={quoted}&index={index}&type={kind}"
                    if virtual
                    else f"/api/collections/{ident}/cover/{index}?smart={1 if smart else 0}")
        own_cover = f"/api/collections/virtual/cover?id={quoted}&type={kind}" if virtual \
            else f"/api/collections/{ident}/cover?smart={1 if smart else 0}"
        return {
            "id": ident,
            "name": str(row.get("name") or ""),
            "description": str(row.get("description") or ""),
            "count": int(row.get("rom_count") or len(row.get("rom_ids") or [])),
            "is_favorite": bool(row.get("is_favorite")),
            "is_public": bool(row.get("is_public")),
            "is_smart": bool(smart or row.get("is_smart")),
            "is_virtual": bool(virtual or row.get("is_virtual")),
            # The Play Next queue reads in the order things were added, not
            # A-Z: a queue sorted by name is not a queue.
            "is_play_next": (not smart and not virtual
                             and str(row.get("name") or "").strip().casefold()
                             == PLAY_NEXT_NAME.casefold()),
            "owner": str(row.get("owner_username") or ""),
            "created_at": str(row.get("created_at") or ""),
            "updated_at": str(row.get("updated_at") or ""),
            "cover": own_cover if (row.get("path_cover_small") or row.get("url_cover")
                                   or row.get("path_cover_large")) else "",
            "covers": covers,
            "rom_ids": [int(value) for value in (row.get("rom_ids") or [])][:500],
            "user_id": int(row.get("user_id") or 0),
        }

    def collection_roms(self, collection_id: int, query: dict[str, Any]) -> dict[str, Any]:
        """The games in one collection, as the library grid expects them.

        RomM already told us which roms belong to the collection, so this filters
        the library index instead of asking for them again: the cards then carry
        the same install state, size and platform the rest of the app shows.
        """
        collection_id = int(collection_id)
        sort = str(_q(query, "sort") or "name")
        smart = str(_q(query, "smart") or "").lower() in ("1", "true", "yes")
        snapshot = self.collections_snapshot()
        wanted = next((item for item in snapshot["collections"]
                       if item["id"] == collection_id and bool(item["is_smart"]) == smart), None)
        if not wanted:
            raise HttpError(404, "No such collection.")
        return self._collection_grid(wanted, sort, _ql(query, "genre"))

    def virtual_collections(self, kind: str) -> dict[str, Any]:
        """RomM's metadata-derived groupings, one kind at a time.

        RomM derives one collection per distinct value (genre, developer, year),
        so a library has hundreds of them: the page asks for one kind, the same
        way RomM's own screen does.
        """
        kind = kind if kind in VIRTUAL_KINDS else VIRTUAL_KINDS[0]
        key = f"virtual:{kind}:{self._music_server()}"
        cached = self._cache_get(key, 40)
        if cached is not None:
            return cached
        try:
            rows = self.client().virtual_collections(kind)
        except RomMError as exc:
            if exc.status in (404, 422):
                # A RomM build that predates virtual collections: the section
                # simply has nothing to show.
                rows = []
            else:
                raise HttpError(502, str(exc)) from None
        data = {
            "type": kind,
            "types": list(VIRTUAL_KINDS),
            "collections": [self._collection_row(row, virtual=True) for row in rows],
        }
        data["count"] = len(data["collections"])
        return self._cache_set(key, data)

    def _virtual_row(self, ident: str, kind: str) -> dict[str, Any] | None:
        """The row for one virtual collection, searching the kinds it may be in."""
        kinds = [kind] if kind in VIRTUAL_KINDS else []
        if "all" not in kinds:
            kinds.append("all")
        for candidate in kinds:
            for item in self.virtual_collections(candidate)["collections"]:
                if str(item["id"]) == str(ident):
                    return item
        return None

    def virtual_collection_roms(self, ident: str, query: dict[str, Any]) -> dict[str, Any]:
        """The games in a virtual collection, found by RomM's own string id."""
        ident = str(ident or "")
        kind = str(_q(query, "type") or VIRTUAL_KINDS[0])
        wanted = self._virtual_row(ident, kind)
        if not wanted:
            raise HttpError(404, "No such collection.")
        return self._collection_grid(wanted, str(_q(query, "sort") or "name"), _ql(query, "genre"))

    def _collection_grid(self, wanted: dict[str, Any], sort: str,
                         genres: list[str] | None = None) -> dict[str, Any]:
        """One collection's members, filtered against the library index."""
        members = set(wanted["rom_ids"])
        hidden, allow = self.visibility_sets()
        items = [
            rom for rom in self.library_roms()
            if int(rom.get("id") or 0) in members
            and not rom.get("hidden_sibling")
            and rom_platform_visible(rom, hidden, allow)
        ]
        wanted_genres = _genre_keys(genres)
        if wanted_genres:
            items = [rom for rom in items if wanted_genres & _rom_genre_keys(rom)]
        if sort == "added":
            # The order the collection was built in, which is the only order a
            # queue or a hand-made list means.  RomM keeps the ids in that order.
            order = {int(value): index for index, value in enumerate(wanted["rom_ids"])}
            items.sort(key=lambda rom: order.get(int(rom.get("id") or 0), len(order)))
            return {
                "items": [self.enrich_rom(rom) for rom in items],
                "total": len(items),
                "name": wanted["name"],
                "collection": wanted,
            }
        _sort_roms(items, sort)
        return {
            "items": [self.enrich_rom(rom) for rom in items],
            "total": len(items),
            "name": wanted["name"],
            "collection": wanted,
        }

    def collection_cover(self, collection_id: int, index: int | None, smart: bool) -> tuple[int, dict[str, str], bytes]:
        """One cover of a collection: its own, or the nth rom cover for a collage."""
        key = f"{collection_id}-{index if index is not None else 'own'}-{'smart' if smart else 'plain'}"

        def row_of() -> dict[str, Any] | None:
            rows = self.client().smart_collections() if smart else self.client().collections()
            return next((item for item in rows if int(item.get("id") or 0) == int(collection_id)), None)

        return self._collection_cover(key, row_of, index)

    def virtual_collection_cover(self, ident: str, index: int | None,
                                 kind: str) -> tuple[int, dict[str, str], bytes]:
        """One cover of a metadata-built collection, addressed by RomM's string id."""
        ident = str(ident or "")
        key = f"virtual-{ident}-{index if index is not None else 'own'}"

        def row_of() -> dict[str, Any] | None:
            # The cover is proxied from RomM's own path, which the snapshot row
            # does not keep, so this asks the client for the raw row.
            for candidate in [kind, "all"]:
                try:
                    rows = self.client().virtual_collections(candidate)
                except RomMError:
                    continue
                row = next((item for item in rows if str(item.get("id") or "") == ident), None)
                if row:
                    return row
            return None

        return self._collection_cover(key, row_of, index)

    def _collection_cover(self, key: str, row_of: Any, index: int | None) -> tuple[int, dict[str, str], bytes]:
        """Serve a collection cover from the cache, or fetch it from RomM once."""
        server = self.active_server()
        if not server:
            raise HttpError(404, "No server configured.")
        # The key carries a virtual collection's opaque id, which is base64 and
        # long: hash it so the cache file name is always a plain file name.
        name = hashlib.sha1(key.encode("utf-8")).hexdigest()
        directory = os.path.join(cache_dir(), "collection-covers", str(server.get("id")))
        path = os.path.join(directory, name + ".img")
        meta_path = path + ".json"
        if os.path.exists(path) and os.path.exists(meta_path):
            try:
                with open(meta_path, "r", encoding="utf-8") as handle:
                    meta = json.load(handle)
                with open(path, "rb") as handle:
                    return 200, {"Content-Type": meta.get("type") or "image/png",
                                 "Cache-Control": "max-age=86400"}, handle.read()
            except (OSError, json.JSONDecodeError):
                pass
        row = row_of()
        if not row:
            raise HttpError(404, "No such collection.")
        relative = ""
        if index is None:
            relative = str(row.get("path_cover_small") or row.get("path_cover_large") or "")
            if not relative and (row.get("url_cover") or ""):
                relative = urllib.parse.urlsplit(str(row.get("url_cover"))).path
        else:
            covers = row.get("path_covers_small") or []
            relative = str(covers[index]) if 0 <= index < len(covers) else ""
        if not relative:
            raise HttpError(404, "That collection has no cover art.")
        if relative.startswith("http://") or relative.startswith("https://"):
            relative = urllib.parse.urlsplit(relative).path
        response = self.client(server).open(relative, timeout=30)
        try:
            declared = response.headers.get("Content-Type") or "image/png"
            data = response.read(COVER_LIMIT + 1)
        finally:
            response.close()
        content_type = _image_type(data, declared)
        os.makedirs(directory, exist_ok=True)
        temp = path + ".tmp"
        with open(temp, "wb") as handle:
            handle.write(data)
        os.replace(temp, path)
        with open(meta_path, "w", encoding="utf-8") as handle:
            json.dump({"type": content_type}, handle)
        self._cache_forget(f"collections:{self._music_server()}")
        return 200, {"Content-Type": content_type, "Cache-Control": "max-age=86400"}, data

    def create_collection(self, body: dict[str, Any]) -> dict[str, Any]:
        payload = body if isinstance(body, dict) else {}
        name = str(payload.get("name") or "").strip()
        if not name:
            raise HttpError(400, "A collection needs a name.")
        rom_ids = [int(value) for value in (payload.get("rom_ids") or []) if int(value) > 0]
        try:
            created = self.client().create_collection(
                name, str(payload.get("description") or ""), rom_ids,
                bool(payload.get("is_public")))
        except RomMError as exc:
            raise HttpError(exc.status or 502, str(exc)) from None
        self._cache_forget(f"collections:{self._music_server()}")
        return self._collection_row(created)

    def update_collection(self, collection_id: int, body: dict[str, Any]) -> dict[str, Any]:
        payload = body if isinstance(body, dict) else {}
        rom_ids = payload.get("rom_ids")
        if rom_ids is None:
            # RomM's update replaces the membership, so a rename must say which
            # games to keep — an empty list here would empty the collection.
            snapshot = self.collections_snapshot()
            current = next((item for item in snapshot["collections"]
                            if item["id"] == int(collection_id)), None)
            rom_ids = list(current["rom_ids"]) if current else []
        try:
            updated = self.client().update_collection(
                int(collection_id),
                name=None if payload.get("name") is None else str(payload.get("name")),
                description=None if payload.get("description") is None else str(payload.get("description")),
                rom_ids=None if rom_ids is None else [int(value) for value in rom_ids],
                is_public=None if payload.get("is_public") is None else bool(payload.get("is_public")),
            )
        except RomMError as exc:
            raise HttpError(exc.status or 502, str(exc)) from None
        self._cache_forget(f"collections:{self._music_server()}")
        return self._collection_row(updated)

    def collection_membership(self, collection_id: int, body: dict[str, Any], add: bool) -> dict[str, Any]:
        payload = body if isinstance(body, dict) else {}
        rom_ids = [int(value) for value in (payload.get("rom_ids") or []) if int(value) > 0]
        if not rom_ids:
            raise HttpError(400, "No games were named.")
        try:
            client = self.client()
            if add:
                client.add_collection_roms(int(collection_id), rom_ids)
            else:
                client.remove_collection_roms(int(collection_id), rom_ids)
            rows = client.collections()
        except RomMError as exc:
            raise HttpError(exc.status or 502, str(exc)) from None
        self._cache_forget(f"collections:{self._music_server()}")
        row = next((item for item in rows if int(item.get("id") or 0) == int(collection_id)), None)
        return self._collection_row(row) if row else {}

    # -- favorites ---------------------------------------------------------
    def favorites(self, fresh: bool = False) -> dict[str, Any]:
        """The caller's Favorites collection, the one a star toggles.

        RomM has no per-rom favorite flag: a favorite is membership of the
        user's collection marked `is_favorite`.  Another account's public
        favorites collection also arrives in `GET /api/collections`, so match
        on the owner (id, then username) before trusting one, and fall back to
        the only candidate when this token cannot read `/api/users/me`.
        """
        key = f"favorites:{self._music_server()}"
        if not fresh:
            cached = self._cache_get(key, 40)
            if cached is not None:
                return cached
        snapshot = self.collections_snapshot(fresh=fresh)
        rows = [row for row in snapshot.get("collections") or [] if row.get("is_favorite")]
        me = self._me()
        me_id = int(me.get("id") or 0)
        me_name = str(me.get("username") or "")
        row = next(
            (item for item in rows
             if (me_id and int(item.get("user_id") or 0) == me_id)
             or (me_name and str(item.get("owner") or "") == me_name)),
            None,
        )
        if row is None and len(rows) == 1:
            row = rows[0]
        data = {
            "id": int(row.get("id") or 0) if row else 0,
            "name": str(row.get("name") or "") if row else "",
            "count": int(row.get("count") or 0) if row else 0,
            "ids": [int(value) for value in (row.get("rom_ids") or [])] if row else [],
            "can_write": bool(snapshot.get("can_write")),
        }
        return self._cache_set(key, data)

    def favorite_ids(self) -> set[int]:
        try:
            return set(self.favorites().get("ids") or [])
        except (HttpError, RomMError):
            # A shelf must still paint when collections cannot be read; the
            # stars then simply read as not-favorite until RomM answers again.
            return set()

    # -- play next ---------------------------------------------------------
    def play_next(self, fresh: bool = False) -> dict[str, Any]:
        """The caller's Play Next queue, a plain collection RomM stores.

        Keeping the queue in RomM rather than in this app's own state means it
        is the same list on every machine the account pairs, and it shows up on
        RomM's own Collections page.  A collection of the same name owned by
        someone else is ignored; the row is matched on the owner like Favorites
        is, with the single-candidate fallback for a token that cannot read
        `/api/users/me`.
        """
        key = f"playnext:{self._music_server()}"
        if not fresh:
            cached = self._cache_get(key, 40)
            if cached is not None:
                return cached
        snapshot = self.collections_snapshot(fresh=fresh)
        rows = [
            row for row in snapshot.get("collections") or []
            if not row.get("is_smart") and not row.get("is_virtual")
            and str(row.get("name") or "").strip().casefold() == PLAY_NEXT_NAME.casefold()
        ]
        me = self._me()
        me_id = int(me.get("id") or 0)
        me_name = str(me.get("username") or "")
        row = next(
            (item for item in rows
             if (me_id and int(item.get("user_id") or 0) == me_id)
             or (me_name and str(item.get("owner") or "") == me_name)),
            None,
        )
        # Only guess when the token cannot say who it is.  With a known owner,
        # another account's public collection of that name is not this queue,
        # and adding games to it would write into someone else's list.
        if row is None and len(rows) == 1 and not me_id and not me_name:
            row = rows[0]
        data = {
            "id": int(row.get("id") or 0) if row else 0,
            "name": str(row.get("name") or PLAY_NEXT_NAME) if row else PLAY_NEXT_NAME,
            "count": int(row.get("count") or 0) if row else 0,
            "ids": [int(value) for value in (row.get("rom_ids") or [])] if row else [],
            "can_write": bool(snapshot.get("can_write")),
        }
        return self._cache_set(key, data)

    def play_next_ids(self) -> set[int]:
        try:
            return set(self.play_next().get("ids") or [])
        except (HttpError, RomMError):
            return set()

    def set_play_next(self, rom_id: int, queued: bool = True) -> dict[str, Any]:
        """Put one game in the Play Next queue, creating the queue if needed."""
        client = self.client()
        current = self.play_next(fresh=True)
        if not current.get("can_write"):
            raise HttpError(
                403,
                "This RomM token cannot change collections. Play Next needs the "
                "collections.write scope: pair RomMArcade again, or use a token "
                "that has it.",
            )
        collection_id = int(current.get("id") or 0)
        created_now = False
        if not collection_id and not queued:
            # Nothing to take out of: creating the queue just to leave it empty
            # would put a stray collection on the person's RomM.
            return {"rom_id": int(rom_id), "queued": False, "created": False,
                    "play_next": current}
        if not collection_id:
            try:
                created = client.create_collection(
                    PLAY_NEXT_NAME,
                    description="Queued from RomMArcade",
                )
            except RomMError as exc:
                # Another account's collection owns the name, or the list moved
                # under us.  Re-read once: an existing queue is the answer, and
                # a real refusal gets its own sentence.
                current = self.play_next(fresh=True)
                collection_id = int(current.get("id") or 0)
                if not collection_id:
                    if exc.status == 409:
                        raise HttpError(
                            409,
                            "RomM already has a collection named Play Next that this "
                            "account cannot change. Rename it in RomM, then try again.",
                        ) from None
                    raise HttpError(exc.status or 502, str(exc)) from None
            else:
                collection_id = int(created.get("id") or 0)
                created_now = True
                if not collection_id:
                    raise HttpError(502, "RomM did not return the new Play Next collection.")
        try:
            if queued:
                client.add_collection_roms(collection_id, [int(rom_id)])
            else:
                client.remove_collection_roms(collection_id, [int(rom_id)])
        except RomMError as exc:
            if exc.status == 403:
                raise HttpError(
                    403,
                    "RomM refused the change: this token needs collections.write.",
                ) from None
            raise HttpError(exc.status or 502, str(exc)) from None
        self._cache_forget(f"playnext:{self._music_server()}")
        self._cache_forget(f"collections:{self._music_server()}")
        self._forget_rom(int(rom_id))
        after = self.play_next(fresh=True)
        self.log(
            f"play next rom {rom_id} -> {bool(queued)}"
            + (" (queue created)" if created_now else "")
        )
        return {
            "rom_id": int(rom_id),
            "queued": bool(queued),
            "created": created_now,
            "play_next": after,
        }

    def set_favorite(self, rom_id: int, favorite: bool) -> dict[str, Any]:
        """Star or unstar one game by moving it in or out of Favorites."""
        client = self.client()
        current = self.favorites(fresh=True)
        if not current.get("can_write"):
            raise HttpError(
                403,
                "This RomM token cannot change collections. Favorites need the "
                "collections.write scope: pair RomMArcade again, or use a token "
                "that has it.",
            )
        collection_id = int(current.get("id") or 0)
        if not collection_id:
            try:
                created = client.create_collection("Favorites", is_favorite=True)
            except RomMError as exc:
                if exc.status == 409:
                    # A collection named Favorites exists without the flag;
                    # saying so beats a bare conflict from RomM.
                    raise HttpError(
                        409,
                        "RomM already has a collection named Favorites that is not the "
                        "favorites collection. Rename or delete it in RomM, then try again.",
                    ) from None
                raise HttpError(exc.status or 502, str(exc)) from None
            collection_id = int(created.get("id") or 0)
            if not collection_id:
                raise HttpError(502, "RomM did not return the new Favorites collection.")
        try:
            if favorite:
                client.add_collection_roms(collection_id, [int(rom_id)])
            else:
                client.remove_collection_roms(collection_id, [int(rom_id)])
        except RomMError as exc:
            if exc.status == 403:
                raise HttpError(
                    403,
                    "RomM refused the change: this token needs collections.write.",
                ) from None
            raise HttpError(exc.status or 502, str(exc)) from None
        self._cache_forget(f"favorites:{self._music_server()}")
        self._cache_forget(f"collections:{self._music_server()}")
        self._forget_rom(int(rom_id))
        after = self.favorites(fresh=True)
        self.log(f"favorite rom {rom_id} -> {bool(favorite)}")
        return {
            "rom_id": int(rom_id),
            "favorite": bool(favorite),
            "favorites": after,
        }

    def delete_collection(self, collection_id: int) -> dict[str, Any]:
        try:
            self.client().delete_collection(int(collection_id))
        except RomMError as exc:
            raise HttpError(exc.status or 502, str(exc)) from None
        self._cache_forget(f"collections:{self._music_server()}")
        return {"deleted": int(collection_id)}

    @staticmethod
    def _soundtrack_body(body: dict[str, Any]) -> tuple[str, bytes]:
        """The file name and bytes of an upload request, validated."""
        data = body if isinstance(body, dict) else {}
        file_name = str(data.get("file_name") or "").strip()
        encoded = str(data.get("content") or "")
        if not file_name or not encoded:
            raise ConfigError("Choose an audio file to upload.")
        if "/" in file_name or "\\" in file_name or file_name in (".", ".."):
            raise ConfigError("That file name cannot be stored on the server.")
        if not audio_name(file_name):
            raise ConfigError("RomM plays mp3, ogg, opus, m4a, aac, wav, flac, spc, vgm and gym.")
        try:
            content = base64.b64decode(encoded, validate=True)
        except (ValueError, TypeError):
            raise ConfigError("That file did not arrive intact. Try again.") from None
        if not content:
            raise ConfigError("That file is empty.")
        if len(content) > SOUNDTRACK_LIMIT:
            raise ConfigError("Soundtrack files are limited to 200 MB each.")
        return file_name, content

    def inspect_soundtrack(self, body: dict[str, Any]) -> dict[str, Any]:
        """What a file says about itself, before it is uploaded.

        RomM reads tags at scan time, so a file with the wrong album stays wrong.
        The dialog shows these values and can send corrected ones back with the
        upload, which is where the tags get rewritten.
        """
        file_name, content = self._soundtrack_body(body)
        tags = audiotags.read_tags(file_name, content)
        return {
            "file_name": file_name,
            "format": audiotags.format_of(file_name) or "",
            "size": len(content),
            "tags": tags,
            # Only the formats this can rewrite; others are uploaded untouched.
            "rewritable": audiotags.looks_like(file_name, content),
        }

    def upload_rom_soundtrack(self, rom_id: int, body: dict[str, Any]) -> dict[str, Any]:
        rom_id = int(rom_id)
        data = body if isinstance(body, dict) else {}
        file_name, content = self._soundtrack_body(data)
        tags = data.get("tags") if isinstance(data.get("tags"), dict) else {}
        rename = bool(data.get("rename", bool(tags)))
        if tags:
            # Fill in what the caller left out from what the file already says, so
            # setting the album does not blank the artist.
            merged = {**audiotags.read_tags(file_name, content), **{
                key: str(value).strip() for key, value in tags.items()
                if key in audiotags.TEXT_FIELDS and str(value).strip()
            }}
            content = audiotags.write_tags(file_name, content, merged)
            if rename and (merged.get("title") or merged.get("track")):
                file_name = audiotags.cleaned_name(file_name, merged.get("track"),
                                                   merged.get("title"), merged.get("disc"))
        elif rename:
            tags_read = audiotags.read_tags(file_name, content)
            if tags_read.get("title") or tags_read.get("track"):
                file_name = audiotags.cleaned_name(file_name, tags_read.get("track"),
                                                   tags_read.get("title"),
                                                   tags_read.get("disc"))
        if not audio_name(file_name):
            raise ConfigError("That rename would lose the audio extension.")
        try:
            self.client().upload_rom_soundtrack(rom_id, file_name, content)
        except RomMError as exc:
            if exc.status == 403:
                self._soundtrack_capability(False)
                raise ConfigError(
                    "RomM refused the upload: this client token needs the roms.write scope. "
                    "Pair RomMArcade again, or add the scope to its token in RomM."
                ) from None
            raise HttpError(409 if exc.status in (400, 404, 409, 413, 422) else 502, str(exc)) from None
        self._soundtrack_capability(True)
        self._soundtrack_changed(rom_id)
        # RomM stores the file; a scan is what reads its tags and lists it in the
        # jukebox, and a token without tasks.run simply skips that part.
        scanned = self._rescan(rom_id, quiet=True)
        self.log(f"soundtrack: uploaded {file_name} to rom {rom_id}"
                 + (" and rescanned" if scanned else ""))
        return {**self.rom_soundtracks(rom_id, fresh=True), "scanned": scanned}

    def retag_rom_soundtracks(self, rom_id: int, body: dict[str, Any]) -> dict[str, Any]:
        """Rewrite the tags of files already on RomM, in place.

        A rip often carries the game's internal stream name as its title ("Bgm_01",
        "FILE1") with no artist, album or track number, and RomM shows exactly what
        the file says. The file name is usually the only good source, so that is
        what the tags are rebuilt from, with the game's own name as the album.
        RomM replaces a soundtrack of the same name on upload, so the file is
        rewritten where it already is rather than duplicated.
        """
        rom_id = int(rom_id)
        data = body if isinstance(body, dict) else {}
        wanted = [int(value) for value in data.get("file_ids") or [] if str(value).isdigit()]
        rom = self.rom_detail(rom_id) if not data.get("album") else {}
        listing = self.rom_soundtracks(rom_id)
        targets = [item for item in listing["files"]
                   if not wanted or int(item["file_id"]) in wanted]
        if not targets:
            raise HttpError(404, "This game has no soundtrack file to retag.")
        artist = str(data.get("artist") or "").strip()
        album = str(data.get("album") or rom.get("name") or "").strip()
        year = str(data.get("year") or rom.get("release_year") or "").strip()
        rename = bool(data.get("rename"))
        client = self.client()
        done, failed = [], []
        # A set can be two discs: group by what the file already says, then number
        # each group in file-name order, because that is the order the rip lists.
        discs: dict[int, list[dict[str, Any]]] = {}
        for item in targets:
            try:
                disc_no = int(str(item.get("disc") or 1).split("/")[0])
            except (TypeError, ValueError):
                disc_no = 1
            discs.setdefault(disc_no, []).append(item)
        multiple = len(discs) > 1
        for disc_no, group in sorted(discs.items()):
            group.sort(key=lambda entry: (
                int(soundtrack_tags_from_name(str(entry["file_name"])).get("track") or 999),
                str(entry["file_name"]).lower()))
        for item in targets:
            name = str(item["file_name"])
            try:
                disc_no = int(str(item.get("disc") or 1).split("/")[0])
            except (TypeError, ValueError):
                disc_no = 1
            position = [str(entry["file_id"]) for entry in discs.get(disc_no, [])].index(
                str(item["file_id"])) + 1
            fields = soundtrack_tags_from_name(
                name, album=album, artist=artist, year=year,
                disc=disc_no if multiple or disc_no > 1 else None)
            if not fields.get("track") and multiple:
                # Only a name with no number of its own falls back to the order.
                fields["track"] = str(position)
            if not audiotags.format_of(name):
                failed.append({"file_name": name, "reason": "RomMArcade cannot rewrite this format."})
                continue
            try:
                response = client.open(
                    f"/api/roms/{int(item['file_id'])}/files/content/{urllib.parse.quote(name)}",
                    timeout=120,
                )
                try:
                    content = response.read(SOUNDTRACK_LIMIT + 1)
                finally:
                    response.close()
            except RomMError as exc:
                failed.append({"file_name": name, "reason": str(exc)})
                continue
            if len(content) > SOUNDTRACK_LIMIT:
                failed.append({"file_name": name, "reason": "That file is too large to rewrite."})
                continue
            if not audiotags.looks_like(name, content):
                failed.append({"file_name": name, "reason": "These bytes are not the format the name says."})
                continue
            updated = audiotags.write_tags(name, content, fields)
            target_name = (audiotags.cleaned_name(name, fields.get("track"), fields.get("title"),
                                                  fields.get("disc"))
                           if rename else name)
            try:
                if updated != content or target_name != name:
                    client.upload_rom_soundtrack(rom_id, target_name, updated)
                if target_name != name:
                    # A rename is a new file in RomM; the old name must go.
                    client.delete_rom_soundtrack(rom_id, int(item["file_id"]))
            except RomMError as exc:
                failed.append({"file_name": name, "reason": str(exc)})
                continue
            done.append({"file_name": name, "tags": fields})
        if done:
            self._soundtrack_changed(rom_id)
            self._rescan(rom_id, quiet=True)
        self.log(f"soundtrack: rewrote tags on {len(done)} file(s) of rom {rom_id}"
                 + (f", {len(failed)} failed" if failed else ""))
        return {**self.rom_soundtracks(rom_id, fresh=True), "retagged": done, "failed": failed}

    def delete_rom_soundtrack(self, rom_id: int, file_id: int) -> dict[str, Any]:
        rom_id, file_id = int(rom_id), int(file_id)
        try:
            self.client().delete_rom_soundtrack(rom_id, file_id)
        except RomMError as exc:
            if exc.status == 403:
                self._soundtrack_capability(False)
                raise ConfigError(
                    "RomM refused to delete the file: this client token needs the roms.write scope."
                ) from None
            raise HttpError(404 if exc.status == 404 else 502, str(exc)) from None
        self._soundtrack_capability(True)
        self._soundtrack_changed(rom_id)
        with self._lock:
            self._music_index.pop(file_id, None)
        self.log(f"soundtrack: deleted file {file_id} from rom {rom_id}")
        return self.rom_soundtracks(rom_id, fresh=True)

    def rescan_rom(self, rom_id: int) -> dict[str, Any]:
        """Ask RomM to look at one game again: how a file dropped in a folder appears."""
        queued = self._rescan(int(rom_id), quiet=False)
        self._soundtrack_changed(int(rom_id))
        return {"ok": True, "queued": queued, "rom_id": int(rom_id)}

    def _rescan(self, rom_id: int, quiet: bool = True) -> bool:
        try:
            self.client().scan(rom_ids=[int(rom_id)])
        except RomMError as exc:
            if exc.status == 403:
                if not quiet:
                    raise ConfigError(
                        "RomM refused the scan: this client token needs the tasks.run scope."
                    ) from None
                return False
            if not quiet:
                raise HttpError(409 if exc.status == 409 else 502, str(exc)) from None
            return False
        return True

    def _soundtrack_capability(self, value: bool) -> None:
        self._soundtrack_writable[self._music_server()] = bool(value)
        self._forget_key("music:rom:")

    def _soundtrack_changed(self, rom_id: int) -> None:
        self._forget_key("music:rom:", int(rom_id))
        self._forget_key("music:home:")
        self._forget_key("music:tracks:")
        self._forget_rom(int(rom_id))

    def _image_cache(self, kind: str, name: str,
                     relative: str) -> tuple[int, dict[str, str], bytes]:
        """Fetch and cache one image RomM holds under `relative`."""
        server = self.active_server()
        if not server:
            raise HttpError(404, "No server configured.")
        directory = os.path.join(cache_dir(), kind, str(server.get("id")))
        path = os.path.join(directory, f"{name}.img")
        meta_path = path + ".json"
        if os.path.exists(path) and os.path.exists(meta_path):
            try:
                with open(meta_path, "r", encoding="utf-8") as handle:
                    meta = json.load(handle)
                with open(path, "rb") as handle:
                    return 200, {"Content-Type": meta.get("type") or "image/jpeg",
                                 "Cache-Control": "max-age=604800"}, handle.read()
            except (OSError, json.JSONDecodeError):
                pass
        response = self.client(server).open(relative, timeout=30)
        try:
            declared = response.headers.get("Content-Type") or "image/jpeg"
            data = response.read(COVER_LIMIT + 1)
        finally:
            response.close()
        if len(data) > COVER_LIMIT:
            raise HttpError(502, "That image is larger than RomMArcade will cache.")
        content_type = _image_type(data, declared)
        os.makedirs(directory, exist_ok=True)
        temp = path + ".tmp"
        with open(temp, "wb") as handle:
            handle.write(data)
        os.replace(temp, path)
        with open(meta_path, "w", encoding="utf-8") as handle:
            json.dump({"type": content_type}, handle)
        return 200, {"Content-Type": content_type, "Cache-Control": "max-age=604800"}, data
    # -- notes and achievements -------------------------------------------
    def _me(self) -> dict[str, Any]:
        """The signed-in RomM user, cached: notes are per user, not per token."""
        server = self.active_server()
        key = f"me:{server.get('id') if server else ''}"
        cached = self._cache_get(key, 300)
        if cached is not None:
            return cached
        try:
            me = self.client().me()
        except RomMError:
            me = {}
        return self._cache_set(key, me if isinstance(me, dict) else {})

    def _note_capability(self, value: bool) -> None:
        """Remember what a note write just proved about this server's token."""
        server = self.active_server()
        self._notes_writable[str(server.get("id") if server else "")] = bool(value)
        # The panel that just tried to write must see the answer on its next load.
        self._forget_key("notes:")

    def _forget_key(self, prefix: str, rom_id: int | None = None) -> None:
        with self._lock:
            for key in [name for name in self._cache if name.startswith(prefix)]:
                if rom_id is None or key.endswith(f":{int(rom_id)}"):
                    self._cache.pop(key, None)

    def rom_notes(self, rom_id: int, fresh: bool = False) -> dict[str, Any]:
        """This game's notes as RomM holds them for the account behind the token."""
        rom_id = int(rom_id)
        key = f"notes:{self.config.get().get('active_server')}:{rom_id}"
        if not fresh:
            cached = self._cache_get(key, 30)
            if cached is not None:
                return cached
        me = self._me()
        mine = int(me.get("id") or 0)
        notes = []
        try:
            for note in self.client().notes(rom_id):
                author = int(note.get("user_id") or 0)
                notes.append({
                    "id": int(note.get("id") or 0),
                    "title": str(note.get("title") or ""),
                    "content": str(note.get("content") or ""),
                    "is_public": bool(note.get("is_public")),
                    "tags": [str(tag) for tag in note.get("tags") or [] if str(tag)],
                    "created_at": str(note.get("created_at") or ""),
                    "updated_at": str(note.get("updated_at") or ""),
                    "username": str(note.get("username") or ""),
                    "user_id": author,
                    # Writing needs roms.user.write, a scope a read-only pairing
                    # does not have; the panel offers reading instead of failing.
                    "mine": bool(mine) and author == mine,
                })
        except RomMError as exc:
            raise HttpError(502, str(exc)) from None
        notes.sort(key=lambda item: item["updated_at"] or item["created_at"], reverse=True)
        server_id = str(self.active_server().get("id") if self.active_server() else "")
        data = {
            "rom_id": rom_id,
            "count": len(notes),
            "notes": notes,
            "user": {"id": mine, "username": str(me.get("username") or "")},
            # None until a write answers: RomM reports the account's scopes, not the
            # token's, so a token without roms.user.write only shows up on a 403.
            "can_write": self._notes_writable.get(server_id),
        }
        if data["can_write"] is False:
            data["reason"] = ("RomM only lets a token with roms.user.write change notes. This "
                              "pairing cannot write them: pair RomMArcade again (Settings → "
                              "Server → Pair) or add the scope to its token in RomM.")
        return self._cache_set(key, data)

    def save_rom_note(self, rom_id: int, body: dict[str, Any]) -> dict[str, Any]:
        rom_id = int(rom_id)
        data = body if isinstance(body, dict) else {}
        title = str(data.get("title") or "").strip()
        content = str(data.get("content") or "")
        note_id = int(data.get("note_id") or 0)
        tags = [str(tag).strip() for tag in data.get("tags") or [] if str(tag).strip()]
        if not title:
            raise HttpError(400, "Give the note a title.")
        if len(title) > 200:
            raise HttpError(400, "Keep the note title under 200 characters.")
        if len(content) > 20000:
            raise HttpError(400, "That note is too long for RomM (20,000 characters).")
        client = self.client()
        try:
            if note_id:
                note = client.update_note(rom_id, note_id, title, content,
                                          bool(data.get("is_public")), tags)
            else:
                note = client.create_note(rom_id, title, content,
                                          bool(data.get("is_public")), tags)
        except RomMError as exc:
            if exc.status == 403:
                self._note_capability(False)
                raise ConfigError(
                    "RomM refused the note: this client token needs the roms.user.write "
                    "scope. Pair RomMArcade again, or add the scope to its token in RomM."
                ) from None
            raise HttpError(409 if exc.status in (400, 404, 409, 422) else 502, str(exc)) from None
        self._note_capability(True)
        self._note_written(rom_id)
        self.log(f"note: {'updated' if note_id else 'wrote'} “{title}” on rom {rom_id}")
        return {"note": note, **self.rom_notes(rom_id, fresh=True)}

    def delete_rom_note(self, rom_id: int, note_id: int) -> dict[str, Any]:
        rom_id, note_id = int(rom_id), int(note_id)
        try:
            self.client().delete_note(rom_id, note_id)
        except RomMError as exc:
            if exc.status == 403:
                self._note_capability(False)
                raise ConfigError(
                    "RomM refused to delete the note: this client token needs the "
                    "roms.user.write scope."
                ) from None
            raise HttpError(404 if exc.status == 404 else 502, str(exc)) from None
        self._note_written(rom_id)
        self.log(f"note: deleted note {note_id} on rom {rom_id}")
        return self.rom_notes(rom_id, fresh=True)

    def _note_written(self, rom_id: int) -> None:
        # `has_notes` rides on the game detail, and the notes list is short-lived.
        self._forget_rom(rom_id)
        self._forget_key("notes:", rom_id)

    def rom_achievements(self, rom_id: int, fresh: bool = False) -> dict[str, Any]:
        """RetroAchievements for this game, with what the account has earned."""
        rom_id = int(rom_id)
        key = f"ach:{self.config.get().get('active_server')}:{rom_id}"
        if not fresh:
            cached = self._cache_get(key, 300)
            if cached is not None:
                return cached
        try:
            rom = self.client().rom(rom_id)
        except RomMError as exc:
            raise HttpError(404 if exc.status == 404 else 502, str(exc)) from None
        meta = rom.get("merged_ra_metadata") if isinstance(rom.get("merged_ra_metadata"), dict) else {}
        ra_id = int(rom.get("ra_id") or 0)
        me = self._me()
        earned = _earned_achievements(me.get("ra_progression"), ra_id)
        rows = []
        for row in meta.get("achievements") or []:
            if not isinstance(row, dict):
                continue
            ident = int(row.get("ra_id") or 0)
            got = earned.get(ident) or {}
            rows.append({
                "ra_id": ident,
                "title": str(row.get("title") or ""),
                "description": str(row.get("description") or ""),
                "points": int(row.get("points") or 0),
                "rarity": int(row.get("num_awarded") or 0),
                "rarity_hardcore": int(row.get("num_awarded_hardcore") or 0),
                "badge": f"/api/badge/{rom_id}/{ident}" if ident and (row.get("badge_path") or row.get("badge_url")) else "",
                # RetroAchievements ships a separate greyscale badge for an achievement
                # nobody has earned here yet; RomM's own list uses it, so do we.
                "badge_lock": (f"/api/badge/{rom_id}/{ident}?lock=1"
                               if ident and (row.get("badge_path_lock") or row.get("badge_url_lock"))
                               else ""),
                "badge_path": str(row.get("badge_path") or ""),
                "badge_url": str(row.get("badge_url") or ""),
                "badge_path_lock": str(row.get("badge_path_lock") or ""),
                "badge_url_lock": str(row.get("badge_url_lock") or ""),
                # "progression", "missable", "win_condition" — whatever RA says.
                "type": str(row.get("type") or ""),
                "earned": str(got.get("date") or ""),
                "earned_hardcore": str(got.get("date_hardcore") or ""),
            })
        earned_rows = [row for row in rows if row["earned"]]
        data = {
            "rom_id": rom_id,
            "ra_id": ra_id,
            "ra_username": str(me.get("ra_username") or ""),
            "linked": bool(me.get("ra_username")),
            "count": len(rows),
            "earned": len(earned_rows),
            "hardcore": len([row for row in earned_rows if row["earned_hardcore"]]),
            "points": sum(row["points"] for row in rows),
            "points_earned": sum(row["points"] for row in earned_rows),
            "locked": len(rows) - len(earned_rows),
            # The list filters RomM offers: a type, and whether it was earned.
            "types": {name: len([row for row in rows if row["type"] == name])
                      for name in ("progression", "missable", "win_condition")},
            "achievements": rows,
        }
        return self._cache_set(key, data)

    def achievements_overview(self, fresh: bool = False) -> dict[str, Any]:
        """RetroAchievements progress across the library, for the Achievements page.

        RomM already holds both halves: the library rows carry each game's
        RetroAchievements set (``ra_id`` and ``merged_ra_metadata``) and
        ``/api/users/me`` carries the account's earned progress.  Matching the two
        on ``ra_id`` gives the trophy-case totals and one row per game without
        asking RomM for a single game detail.
        """
        server_id = self.config.get().get('active_server')
        key = f"achoverview:{server_id}:overview"
        if not fresh:
            cached = self._cache_get(key, 120)
            if cached is not None:
                return cached
        try:
            library = self.library_roms()
        except RomMError as exc:
            raise HttpError(502, str(exc)) from None
        me = self._me()
        by_ra = {row['rom_ra_id']: row for row in _progression_results(me.get('ra_progression'))}
        games: list[dict[str, Any]] = []
        for rom in library:
            if rom.get('hidden_sibling'):
                continue
            ra_id = int(rom.get('ra_id') or 0)
            prog = by_ra.get(ra_id) if ra_id else None
            total = _achievement_count(rom)
            if prog:
                total = max(total, int(prog.get('max_possible') or 0))
            if not total and not prog:
                continue
            earned_ids: dict[int, dict[str, Any]] = {}
            if prog:
                for got in prog.get('earned_achievements') or []:
                    if not isinstance(got, dict):
                        continue
                    try:
                        ident = int(got.get('ra_id') or got.get('id') or 0)
                    except (TypeError, ValueError):
                        continue
                    if ident:
                        earned_ids[ident] = got
            earned = int(prog.get('num_awarded') or 0) if prog else 0
            if prog and not earned:
                earned = len(earned_ids)
            earned = max(0, min(earned, total) if total else earned)
            hardcore = int(prog.get('num_awarded_hardcore') or 0) if prog else 0
            meta = rom.get('merged_ra_metadata') if isinstance(rom.get('merged_ra_metadata'), dict) else {}
            rows = [row for row in meta.get('achievements') or [] if isinstance(row, dict)]
            points = sum(int(row.get('points') or 0) for row in rows)
            points_earned = sum(
                int(row.get('points') or 0) for row in rows
                if int(row.get('ra_id') or 0) in earned_ids
            )
            games.append({
                'id': int(rom.get('id') or 0),
                'name': str(rom.get('name') or rom.get('fs_name') or ''),
                'platform_name': str(rom.get('platform_display_name') or rom.get('platform_name') or ''),
                'platform_fs_slug': str(rom.get('platform_fs_slug') or ''),
                'cover': bool(rom.get('path_cover_large') or rom.get('url_cover')),
                'ra_id': ra_id,
                'earned': earned,
                'total': total,
                'hardcore': max(0, min(hardcore, total) if total else hardcore),
                'points': points,
                'points_earned': points_earned,
                'percent': int(earned * 100 / total + 0.5) if total else 0,
                'completed': bool(total) and earned >= total,
                'last_awarded': str(prog.get('most_recent_awarded_date') or '') if prog else '',
            })
        games.sort(key=lambda row: (
            0 if row['earned'] > 0 else 1,
            -row['percent'],
            row['name'].casefold(),
            row['id'],
        ))
        earned_total = sum(row['earned'] for row in games)
        total_all = sum(row['total'] for row in games)
        points_total = sum(row['points'] for row in games)
        points_earned_total = sum(row['points_earned'] for row in games)
        data = {
            'ra_username': str(me.get('ra_username') or ''),
            'linked': bool(me.get('ra_username')),
            'totals': {
                'games': len(games),
                'played': len([row for row in games if row['earned'] > 0]),
                'completed': len([row for row in games if row['completed']]),
                'earned': earned_total,
                'total': total_all,
                'hardcore': sum(row['hardcore'] for row in games),
                'points': points_total,
                'points_earned': points_earned_total,
                'percent': int(earned_total * 100 / total_all + 0.5) if total_all else 0,
                'points_percent': int(points_earned_total * 100 / points_total + 0.5) if points_total else 0,
            },
            'games': games,
        }
        return self._cache_set(key, data)

    def watch_playtime_after_play(self, process, rom: dict[str, Any], started_at: float) -> None:
        """Record how long the emulator ran once it closes.

        The watcher lives beside the save and achievement watchers because all
        three wait on the same process handle.  Sessions are stored by the
        StateStore, so the play-time card survives restarts and uninstalls.
        """
        rom_id = int(rom.get("id") or 0)
        if not rom_id:
            return

        def run() -> None:
            try:
                process.wait()
            except Exception:  # noqa: BLE001 - the wait itself must never raise
                return
            ended = time.time()
            elapsed = max(0.0, ended - started_at)
            try:
                entry = self.state.record_playtime(rom, started_at, elapsed, ended)
                self.log(
                    f"playtime: rom {rom_id} {int(round(elapsed))}s, "
                    f"total {entry.get('played_secs', 0)}s"
                )
            except Exception as exc:  # noqa: BLE001 - a daemon thread must not die loudly
                self.log(f"playtime: could not record rom {rom_id}: {exc}")

        threading.Thread(
            target=run, name=f"rommarcade-playtime-{rom_id}", daemon=True
        ).start()

    def watch_achievements_after_play(self, process, rom: dict[str, Any]) -> None:
        """Ask RomM to re-read RetroAchievements once the emulator has closed.

        RomM is the only place either surface reads progress from, and it
        refreshes an account's progression on its own daily schedule, when a
        play session it recorded itself ends, or when asked.  A native launch
        is invisible to it, so a session's awards stayed unclaimed — 0 earned
        on the game page and on the RomM site — until the sync ran by hand.
        """
        rom_id = int(rom.get("id") or 0)
        ra_id = int(rom.get("ra_id") or 0)
        if not rom_id or not ra_id:
            return
        me = self._me()
        user_id = int(me.get("id") or 0)
        if not user_id or not str(me.get("ra_username") or ""):
            return

        def run() -> None:
            try:
                process.wait()
            except Exception:  # noqa: BLE001 - the wait itself must never raise
                return
            before = _earned_achievements(me.get("ra_progression"), ra_id)
            try:
                if not self.client().refresh_achievements(user_id):
                    self.log(
                        f"achievements: RomM has no sync route, leaving rom {rom_id} "
                        "to its own task"
                    )
                    return
                self.log(f"achievements: asked RomM to sync rom {rom_id} (ra {ra_id})")
                after = before
                deadline = time.monotonic() + ACHIEVEMENTS_SYNC_TIMEOUT
                while time.monotonic() < deadline:
                    time.sleep(ACHIEVEMENTS_SYNC_POLL)
                    fresh = self.client().me()
                    after = _earned_achievements(fresh.get("ra_progression"), ra_id)
                    if after != before:
                        break
                if after != before:
                    self.log(f"achievements: rom {rom_id} (ra {ra_id}) "
                             f"earned {len(before)} -> {len(after)}")
                else:
                    self.log(f"achievements: no new awards for rom {rom_id} (ra {ra_id})")
            except Exception as exc:  # noqa: BLE001 - a daemon thread must not die loudly
                self.log(f"achievements: post-play sync failed for rom {rom_id}: {exc}")
            finally:
                # Both surfaces read what RomM stored; drop this app's copies so
                # the next look shows the awards the session earned.
                self._forget_key("ach:", rom_id)
                self._forget_key("me:")

        threading.Thread(
            target=run, name=f"rommarcade-achievements-{rom_id}", daemon=True
        ).start()

    def rom_troubleshoot(self, rom_id: int) -> dict[str, Any]:
        """What could keep this installed game from starting, and the last launch log."""
        rom = self.rom_detail(int(rom_id))
        return {"checks": troubleshoot.collect(rom, os.path.join(data_dir(), "launcher.log"))}

    def rom_highscores(self, rom_id: int, fresh: bool = False) -> dict[str, Any]:
        """This machine's high scores for a game, decoded from MAME's own file.

        The game's name on disk is the MAME machine name, so the answer starts
        with the rom RomM knows and no request to the server's catalogue: the
        file lives on this machine, not on RomM.
        """
        rom_id = int(rom_id)
        key = f"highscores:{self.config.get().get('active_server')}:{rom_id}"
        if not fresh:
            cached = self._cache_get(key, 30)
            if cached is not None:
                return cached
        try:
            rom = self.client().rom(rom_id)
        except RomMError as exc:
            raise HttpError(404 if exc.status == 404 else 502, str(exc)) from None
        return self._cache_set(key, self.highscores.read(rom, fresh=fresh))

    def rom_similar(self, rom_id: int, fresh: bool = False) -> dict[str, Any]:
        """Games in this library RomM's similarity index puts next to this one."""
        rom_id = int(rom_id)
        key = f"similar:{self.config.get().get('active_server')}:{rom_id}"
        if not fresh:
            cached = self._cache_get(key, 300)
            if cached is not None:
                return cached
        try:
            rows = self.client().similar_roms(rom_id, 12)
        except RomMError as exc:
            if exc.status in (404, 405):
                # Stock RomM has no similarity index; the IGDB source still works.
                return self._cache_set(key, {"rom_id": rom_id, "items": [], "unsupported": True})
            raise HttpError(401 if exc.auth_failed else 502, str(exc)) from None
        items: list[dict[str, Any]] = []
        seen: set[int] = set()
        # RomM indexes every entry it scanned, including a save or a tool file
        # that sits in a platform folder.  The shelf refuses those, so a row
        # naming one would paint a tile whose cover and page both 404.  Resolve
        # each row onto the entry the shelf actually shows; drop it when the
        # game has no playable file at all.
        games = {int(entry["id"]): entry for entry in self.library_roms()
                 if entry.get("id") is not None}
        for row in rows:
            rom = row.get("rom") if isinstance(row, dict) else None
            if not isinstance(rom, dict) or not rom.get("id"):
                continue
            game = (_playable_similar(rom, games) if games else rom)
            if game is None or not game.get("id"):
                continue
            ident = int(game["id"])
            if ident in seen:
                continue
            seen.add(ident)
            items.append({
                "id": ident,
                "name": game.get("name") or game.get("fs_name") or "",
                "platform_name": game.get("platform_display_name") or game.get("platform_slug") or "",
                "platform_slug": game.get("platform_slug") or "",
                "cover": bool(game.get("path_cover_large") or game.get("url_cover")),
                "score": round(float(row.get("score") or 0), 4),
                "reasons": [
                    {"facet": str(reason.get("facet") or ""), "value": str(reason.get("value") or "")}
                    for reason in row.get("reasons") or []
                    if isinstance(reason, dict)
                ],
            })
        return self._cache_set(key, {"rom_id": rom_id, "items": items, "unsupported": False})

    def rom_by_igdb(self, igdb_id: int) -> dict[str, Any] | None:
        """Resolve an IGDB id to a local game, or None when it is not here."""
        ident = int(igdb_id)
        key = f"igdb:rom:{self.config.get().get('active_server')}:{ident}"
        cached = self._cache_get(key, 600)
        if cached is not None:
            return cached
        try:
            rom = self.client().rom_by_igdb(ident)
        except RomMError as exc:
            raise HttpError(401 if exc.auth_failed else 502, str(exc)) from None
        if not rom or not rom.get("id"):
            return None
        return self._cache_set(key, {"id": int(rom["id"]), "name": rom.get("name") or ""})

    def patcher_capabilities(self) -> dict[str, Any]:
        """The patch formats this RomM's patcher actually supports."""
        if not self.active_server():
            return {"extensions": []}
        key = f"patcher:{self.config.get().get('active_server')}"
        cached = self._cache_get(key, 3600)
        if cached is not None:
            return cached
        try:
            block = self.client().heartbeat().get("ROM_PATCHER") or {}
        except (RomMError, ConfigError):
            # A stored URL this build cannot use is an unreachable server for
            # every consumer, not a route-killing error: /api/status asks here.
            block = {}
        extensions = sorted({
            str(value) for value in block.get("SUPPORTED_EXTENSIONS") or [] if str(value)
        })
        return self._cache_set(key, {"extensions": extensions})

    def _patch_folder(self, rom: dict[str, Any]) -> str:
        """Where a patched file lands: the platform's games, else Downloads."""
        mapping = rom.get("mapping")
        if not isinstance(mapping, dict):
            mapping = {}
        folder = _game_folder(mapping)
        if folder:
            return folder
        fallback = os.path.join(os.path.expanduser("~"), "Downloads")
        try:
            os.makedirs(fallback, exist_ok=True)
        except OSError as exc:
            raise HttpError(409, f"There is no writable folder for the patched file: {exc}") from None
        return fallback

    def rom_patch(self, rom_id: int, body: dict[str, Any]) -> dict[str, Any]:
        """Apply a patch on RomM and stream the result onto this machine.

        RomM is not modified unless `add_to_romm` is set; the bytes go to the
        platform's game folder when it exists, otherwise to ~/Downloads.
        """
        rom = self.rom_detail(int(rom_id))
        files = [row for row in rom.get("files") or [] if row.get("id") is not None]
        try:
            wanted_file = int(body.get("file_id") or 0)
        except (TypeError, ValueError):
            wanted_file = 0
        base = next((row for row in files if int(row["id"]) == wanted_file
                     and (row.get("category") or "game") == "game"), None)
        if not base:
            raise HttpError(400, "Choose a game file that belongs to this title.")

        patch_id_raw = body.get("patch_file_id")
        uploaded = body.get("patch")
        if not isinstance(uploaded, dict):
            uploaded = {}
        if (patch_id_raw is None) == (not uploaded):
            raise HttpError(400, "Send exactly one patch: a library patch file or an uploaded file.")

        patch_id: int | None = None
        patch_name: str | None = None
        patch_content: bytes | None = None
        if patch_id_raw is not None:
            try:
                patch_id = int(patch_id_raw)
            except (TypeError, ValueError):
                raise HttpError(400, "That patch file id is not a number.") from None
            patch = next((row for row in files if int(row["id"]) == patch_id
                          and (row.get("category") or "") == "patch"), None)
            if not patch:
                raise HttpError(400, "That patch file is not one of this game's patch files.")
            patch_label = str(patch.get("file_name") or "patch")
        else:
            patch_name, patch_content = self._upload_body(uploaded, PATCH_UPLOAD_LIMIT, "patch")
            patch_label = str(patch_name)
            patch_name = str(patch_name)

        base_name = str(base.get("file_name") or "game")
        stem, ext = os.path.splitext(base_name)
        member = str(body.get("archive_member") or "").strip()
        if not member:
            # A one-member archive is unambiguous; RomM still needs its name.
            names = [str(name) for name in base.get("archive_members") or [] if str(name)]
            if len(names) == 1:
                member = names[0]
        requested = os.path.basename(str(body.get("output_name") or "").replace("\\", "/")).strip()
        if requested:
            output = os.path.splitext(requested)[0] + ext
        else:
            patch_stem = os.path.splitext(os.path.basename(patch_label))[0]
            output = f"{stem} (patched-{patch_stem}){ext}"
        folder = self._patch_folder(rom)
        final = os.path.join(folder, output)
        if os.path.exists(final):
            raise HttpError(409, f"{output} already exists in {folder}; choose another name.")
        part = os.path.join(folder, f".{output}.part")

        try:
            response = self.client().patch_rom(
                int(base["id"]),
                patch_file_id=patch_id,
                patch_file=(patch_name, patch_content) if patch_content is not None else None,
                output_file_name=(os.path.splitext(output)[0] if requested else None),
                archive_member=member or None,
            )
        except RomMError as exc:
            status = 401 if exc.auth_failed else (exc.status if 400 <= exc.status < 500 else 502)
            raise HttpError(status, str(exc)) from None

        try:
            expected = int(response.headers.get("Content-Length") or 0)
            if expected:
                free = shutil.disk_usage(folder).free
                if free < expected + PATCH_DISK_RESERVE:
                    raise HttpError(
                        409,
                        f"Not enough free space in {folder} for {expected // (1024 * 1024)} MB.",
                    )
            validated = (response.headers.get("X-Patch-Validated") or "").lower() != "false"
            written = 0
            try:
                with open(part, "wb") as handle:
                    while True:
                        chunk = response.read(1024 * 1024)
                        if not chunk:
                            break
                        written += len(chunk)
                        if expected and written > expected:
                            raise HttpError(502, "RomM sent more bytes than it announced.")
                        handle.write(chunk)
            except OSError as exc:
                raise HttpError(502, f"The patched file could not be written: {exc}") from None
            if not written:
                raise HttpError(502, "RomM returned an empty patched file.")
            os.replace(part, final)
        except Exception:
            try:
                os.unlink(part)
            except OSError:
                pass
            raise
        finally:
            response.close()

        result: dict[str, Any] = {
            "file": final,
            "folder": folder,
            "bytes": written,
            "validated": validated,
            "rom_id": int(rom_id),
            "patch": patch_label,
            "romm": None,
        }
        self.log(f"patched rom {rom_id} with {patch_label}: {written} bytes -> {final}")
        if body.get("add_to_romm"):
            with open(final, "rb") as handle:
                result["romm"] = self.upload_rom(
                    str(rom.get("platform_fs_slug") or ""),
                    os.path.basename(final),
                    written,
                    handle,
                )
        return result

    def _badge(self, rom_id: int, ra_id: int, lock: bool = False) -> tuple[int, dict[str, str], bytes]:
        """One achievement badge, cached: RomM holds the artwork it downloaded."""
        server = self.active_server()
        if not server:
            raise HttpError(404, "No server configured.")
        directory = os.path.join(cache_dir(), "badges", str(server.get("id")))
        suffix = "-lock" if lock else ""
        path = os.path.join(directory, f"{int(rom_id)}-{int(ra_id)}{suffix}.img")
        meta_path = path + ".json"
        if os.path.exists(path) and os.path.exists(meta_path):
            try:
                with open(meta_path, "r", encoding="utf-8") as handle:
                    meta = json.load(handle)
                with open(path, "rb") as handle:
                    return 200, {"Content-Type": meta.get("type") or "image/png",
                                 "Cache-Control": "max-age=604800"}, handle.read()
            except (OSError, json.JSONDecodeError):
                pass
        data = self.rom_achievements(int(rom_id))
        row = next((item for item in data.get("achievements") or []
                    if int(item.get("ra_id") or 0) == int(ra_id)), None)
        if not row:
            raise HttpError(404, "That game has no such achievement.")
        relative = str(row.get("badge_path_lock" if lock else "badge_path") or "")
        declared, body = "image/png", b""
        if relative:
            response = self.client(server).open(relative, timeout=30)
            try:
                declared = response.headers.get("Content-Type") or declared
                body = response.read(BADGE_LIMIT + 1)
            finally:
                response.close()
        else:
            absolute = str(row.get("badge_url_lock" if lock else "badge_url") or "")
            if not absolute:
                raise HttpError(404, "That achievement has no badge.")
            request = urllib.request.Request(absolute, headers={"User-Agent": USER_AGENT})
            try:
                with urllib.request.urlopen(request, timeout=25, context=tls.verified_context()) as response:
                    declared = response.headers.get("Content-Type") or declared
                    body = response.read(BADGE_LIMIT + 1)
            except (urllib.error.URLError, TimeoutError) as exc:
                raise HttpError(502, f"That badge could not be fetched: {exc}") from None
        if len(body) > BADGE_LIMIT:
            raise HttpError(502, "That badge is larger than RomMArcade will cache.")
        content_type = _image_type(body, declared)
        os.makedirs(directory, exist_ok=True)
        temp = path + ".tmp"
        with open(temp, "wb") as handle:
            handle.write(body)
        os.replace(temp, path)
        with open(meta_path, "w", encoding="utf-8") as handle:
            json.dump({"type": content_type}, handle)
        return 200, {"Content-Type": content_type, "Cache-Control": "max-age=604800"}, body

    # -- covers -----------------------------------------------------------
    def _cover(self, rom_id: int, size: str) -> tuple[int, dict[str, str], bytes]:
        size = "small" if str(size).lower().startswith("s") else "large"
        server = self.active_server()
        if not server:
            raise HttpError(404, "No server configured.")
        key = f"{server.get('id')}-{rom_id}-{size}"
        directory = os.path.join(cache_dir(), "covers", str(server.get("id")))
        path = os.path.join(directory, key + ".img")
        meta_path = path + ".json"
        if os.path.exists(path) and os.path.exists(meta_path):
            try:
                with open(meta_path, "r", encoding="utf-8") as handle:
                    meta = json.load(handle)
                with open(path, "rb") as handle:
                    return 200, {"Content-Type": meta.get("type") or "image/png", "Cache-Control": "max-age=86400"}, handle.read()
            except (OSError, json.JSONDecodeError):
                pass
        rom = self.rom_detail(rom_id)
        relative = rom.get("cover") if size == "large" else (rom.get("cover_small") or rom.get("cover"))
        if not relative:
            raise HttpError(404, "This game has no cover art.")
        if relative.startswith("http://") or relative.startswith("https://"):
            relative = urllib.parse.urlsplit(relative).path
        response = self.client(server).open(relative, timeout=30)
        try:
            declared = response.headers.get("Content-Type") or "image/png"
            data = response.read(COVER_LIMIT + 1)
        finally:
            response.close()
        if len(data) > COVER_LIMIT:
            raise HttpError(502, "That cover is larger than RomMArcade will cache.")
        content_type = _image_type(data, declared)
        os.makedirs(directory, exist_ok=True)
        temp = path + ".tmp"
        with open(temp, "wb") as handle:
            handle.write(data)
        os.replace(temp, path)
        with open(meta_path, "w", encoding="utf-8") as handle:
            json.dump({"type": content_type}, handle)
        return 200, {"Content-Type": content_type, "Cache-Control": "max-age=86400"}, data

    # -- hero banners -----------------------------------------------------
    def _hero(self, rom_id: int) -> tuple[int, dict[str, str], bytes]:
        """Stream the wide art behind a game page, cached like a cover.

        Candidates come from RomM's own metadata (a hero/fanart artwork slot,
        ScreenScraper's fanart, then a screenshot); a candidate that answers
        nothing usable falls through to the next instead of leaving a hole.
        """
        server = self.active_server()
        if not server:
            raise HttpError(404, "No server configured.")
        rom = self.rom_detail(int(rom_id))
        candidates = _hero_candidates(rom)
        if not candidates:
            raise HttpError(404, "This game has no banner artwork.")
        directory = os.path.join(cache_dir(), "heroes", str(server.get("id")))
        for source, reference in candidates:
            digest = hashlib.sha256(reference.encode("utf-8")).hexdigest()[:20]
            path = os.path.join(directory, f"{int(rom_id)}-{digest}.img")
            meta_path = path + ".json"
            if os.path.exists(path) and os.path.exists(meta_path):
                try:
                    with open(meta_path, "r", encoding="utf-8") as handle:
                        meta = json.load(handle)
                    with open(path, "rb") as handle:
                        return 200, {
                            "Content-Type": meta.get("type") or "image/jpeg",
                            "Cache-Control": "private, max-age=86400",
                        }, handle.read()
                except (OSError, json.JSONDecodeError):
                    pass
            declared, data = "", b""
            try:
                if reference.startswith(("http://", "https://")):
                    # ScreenScraper's fanart URL carries the server's dev
                    # credentials in its query; fetch it here, never in the page.
                    request = urllib.request.Request(reference, headers={"User-Agent": USER_AGENT})
                    with urllib.request.urlopen(request, timeout=25, context=tls.verified_context()) as response:
                        declared = response.headers.get("Content-Type") or ""
                        data = response.read(HERO_LIMIT + 1)
                else:
                    response = self.client(server).open(reference, timeout=30)
                    try:
                        declared = response.headers.get("Content-Type") or ""
                        data = response.read(HERO_LIMIT + 1)
                    finally:
                        response.close()
            except (RomMError, OSError, ValueError):
                continue
            if not data or len(data) > HERO_LIMIT:
                continue
            content_type = _image_type(data, declared)
            if not content_type.startswith("image/"):
                continue
            os.makedirs(directory, exist_ok=True)
            temp = path + ".tmp"
            with open(temp, "wb") as handle:
                handle.write(data)
            os.replace(temp, path)
            with open(meta_path, "w", encoding="utf-8") as handle:
                json.dump({"type": content_type, "source": source}, handle)
            for name in os.listdir(directory):
                if name.startswith(f"{int(rom_id)}-") and name not in (
                    os.path.basename(path), os.path.basename(meta_path)
                ) and (name.endswith(".img") or name.endswith(".img.json")):
                    try:
                        os.remove(os.path.join(directory, name))
                    except OSError:
                        pass
            return 200, {
                "Content-Type": content_type,
                "Cache-Control": "private, max-age=86400",
            }, data
        raise HttpError(502, "That game's banner artwork could not be loaded.")

    def _platform_logo(self, platform_id: int) -> tuple[int, dict[str, str], bytes]:
        server = self.active_server()
        if not server:
            raise HttpError(404, "No server configured.")
        platform = self.resolve_platform(platform_id)
        relative = platform.get("url_logo") or ""
        if not relative:
            raise HttpError(404, "This platform has no logo.")
        directory = os.path.join(cache_dir(), "logos", str(server.get("id")))
        path = os.path.join(directory, f"{platform_id}.img")
        meta_path = path + ".json"
        if os.path.exists(path) and os.path.exists(meta_path):
            try:
                with open(meta_path, "r", encoding="utf-8") as handle:
                    meta = json.load(handle)
                with open(path, "rb") as handle:
                    return 200, {"Content-Type": meta.get("type") or "image/png", "Cache-Control": "max-age=604800"}, handle.read()
            except (OSError, json.JSONDecodeError):
                pass
        if relative.startswith("http://") or relative.startswith("https://"):
            # Platform artwork points at the metadata provider (IGDB), not at
            # the RomM host; fetch the absolute URL instead of its path.
            request = urllib.request.Request(relative, headers={"User-Agent": USER_AGENT})
            try:
                with urllib.request.urlopen(request, timeout=25, context=tls.verified_context()) as response:
                    declared = response.headers.get("Content-Type") or "image/jpeg"
                    data = response.read(2 * 1024 * 1024)
            except (urllib.error.URLError, TimeoutError) as exc:
                raise HttpError(502, f"That platform logo could not be fetched: {exc}") from None
        else:
            response = self.client(server).open(relative, timeout=20)
            try:
                declared = response.headers.get("Content-Type") or "image/png"
                data = response.read(2 * 1024 * 1024)
            finally:
                response.close()
        content_type = _image_type(data, declared)
        if PIL_AVAILABLE:
            normalized = _normalize_logo_tile(data)
            if normalized:
                data, content_type = normalized, "image/png"
        os.makedirs(directory, exist_ok=True)
        temp = path + ".tmp"
        with open(temp, "wb") as handle:
            handle.write(data)
        os.replace(temp, path)
        with open(meta_path, "w", encoding="utf-8") as handle:
            json.dump({"type": content_type}, handle)
        return 200, {"Content-Type": content_type, "Cache-Control": "max-age=604800"}, data

    def _platform_icon(self, key: str, alt: str = "") -> tuple[int, dict[str, str], bytes]:
        """Serve the icon RomM itself ships for a platform, not a scraped logo."""
        server = self.active_server()
        if not server:
            raise HttpError(404, "No server configured.")
        key = str(key or "").strip().lower()
        alt = str(alt or "").strip().lower()
        if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,80}", key):
            raise HttpError(400, "That is not a platform icon name.")
        if alt and not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,80}", alt):
            alt = ""
        directory = os.path.join(cache_dir(), "platform-icons", str(server.get("id")))
        cache_key = f"{key}--{alt or 'none'}"
        path = os.path.join(directory, cache_key + ".img")
        meta_path = path + ".json"
        if os.path.exists(path) and os.path.exists(meta_path):
            try:
                with open(meta_path, "r", encoding="utf-8") as handle:
                    meta = json.load(handle)
                with open(path, "rb") as handle:
                    return 200, {
                        "Content-Type": meta.get("type") or "image/svg+xml",
                        "Cache-Control": "public, max-age=604800",
                    }, handle.read()
            except (OSError, json.JSONDecodeError):
                pass
        names: list[str] = []
        for name in (key, alt):
            if name and name not in names:
                names.append(name)
        files = [f"{name}.svg" for name in names] + [f"{name}.ico" for name in names]
        files.append("default.svg")
        client = self.client(server)
        data = b""
        content_type = ""
        for file_name in files:
            try:
                response = client.open(
                    f"/assets/platforms/{urllib.parse.quote(file_name, safe='')}", timeout=15
                )
            except RomMError:
                continue
            try:
                declared = (response.headers.get("Content-Type") or "").lower()
                data = response.read(2 * 1024 * 1024)
            finally:
                response.close()
            if not data:
                continue
            if declared.startswith("image/"):
                content_type = declared.split(";", 1)[0]
            else:
                content_type = "image/svg+xml" if file_name.endswith(".svg") else "image/x-icon"
            break
        if not data:
            raise HttpError(404, "RomM has no icon for that platform.")
        os.makedirs(directory, exist_ok=True)
        temp = path + ".tmp"
        with open(temp, "wb") as handle:
            handle.write(data)
        os.replace(temp, path)
        with open(meta_path, "w", encoding="utf-8") as handle:
            json.dump({"type": content_type}, handle)
        return 200, {"Content-Type": content_type, "Cache-Control": "public, max-age=604800"}, data

    def _state_screenshot(self, screenshot_id: int) -> tuple[int, dict[str, str], bytes]:
        """Stream a save state's RomM thumbnail without exposing the token."""
        server = self.active_server()
        if not server:
            raise HttpError(404, "No server configured.")
        relative = f"/api/screenshots/{int(screenshot_id)}/content"
        response = self.client(server).open(relative, timeout=30)
        try:
            declared = response.headers.get("Content-Type") or "image/png"
            data = response.read(SCREENSHOT_LIMIT + 1)
        finally:
            response.close()
        if len(data) > SCREENSHOT_LIMIT:
            raise HttpError(502, "That save-state screenshot is larger than RomMArcade will serve.")
        content_type = _image_type(data, declared)
        if not content_type.startswith("image/"):
            raise HttpError(502, "RomM did not answer with an image for that save-state screenshot.")
        return 200, {"Content-Type": content_type, "Cache-Control": "private, max-age=86400"}, data

    # -- static -----------------------------------------------------------
    def _static(self, method: str, path: str) -> tuple[int, dict[str, str], Any]:
        if method not in ("GET", "HEAD"):
            raise HttpError(405, "Only GET is supported for files.")
        clean = urllib.parse.unquote(path)
        clean = posixpath.normpath(clean).lstrip("/")
        if clean in ("", "."):
            clean = "index.html"
        # A cabinet boots on its own page, and `/kiosk` is what the app redirects
        # to; without this it would fall through to the SPA below.
        elif clean in ("kiosk", "kiosk/", "bigpicture", "bigpicture/"):
            # `/bigpicture` is the name the screen has now; `/kiosk` stays for
            # pinned shortcuts and autostart entries for one release.
            clean = "kiosk.html"
        candidate = os.path.join(WEB_ROOT, *clean.split("/"))
        if not os.path.abspath(candidate).startswith(os.path.abspath(WEB_ROOT)):
            raise HttpError(404, "Not found.")
        if not os.path.isfile(candidate):
            if "." in os.path.basename(clean):
                raise HttpError(404, "Not found.")
            candidate = os.path.join(WEB_ROOT, "index.html")
        with open(candidate, "rb") as handle:
            data = handle.read()
        content_type = mimetypes.guess_type(candidate)[0] or "application/octet-stream"
        # A local app updates by copying files; always revalidate so a fix is
        # visible on the next reload instead of an hour later.
        cache = "no-cache"
        return 200, {"Content-Type": content_type + ("; charset=utf-8" if content_type.startswith("text/") or content_type.endswith("javascript") else ""), "Cache-Control": cache}, data


JSON = {"Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store"}

# The library scan costs seconds, not milliseconds.  These caches are dropped
# explicitly on install, rescan, server switch and library changes, so a long
# TTL only means "ask RomM again when something happened", not "serve stale".
LIBRARY_TTL = 600.0
PLATFORMS_TTL = 300.0
# How many tracks one pool build asks the jukebox for.  RomM pages this
# endpoint; the cold-build row pins the single read, and a library bigger than
# this needs paging decided by the scale fixture, not by a guess here.
TRACK_POOL_LIMIT = 1000


class _AppSearchSources:
    """This app's own endpoints, read once per pool build.

    Games, tracks and installs are one read each.  BIOS, saves and states go
    through the per-platform routes that already exist, because those routes
    refuse a request without a platform; the calls this class makes are what
    `tests/test_search.py` counts in its cold-build row.
    """

    def local_setup_cause(self) -> str:
        """Why the local types cannot be read, when it is our own setup.

        Empty means "ask the routes", which keeps each route's own cause.
        A disabled manager is `emulation_off` and wins over this: it is the
        blocker in front of the folder, and two causes in one panel is two
        buttons for one fix.
        """
        try:
            if not self.app.emulation_status().get("enabled", True):
                return ""
            layout = self.app.emulibrary.layout()
        except Exception:  # noqa: BLE001 - the routes report their own cause
            return ""
        return "" if layout.get("configured") else "emulation_not_configured"

    def __init__(self, app: "App") -> None:
        self.app = app
        self._roms: list[dict[str, Any]] | None = None
        self._by_platform: dict[str, list[dict[str, Any]]] = {}
        self._stems: dict[str, dict[str, dict[str, Any]]] = {}

    def _shelf(self) -> list[dict[str, Any]]:
        if self._roms is None:
            roms = self.app._shelf_roms(None)
            for rom in roms:
                slug = str(rom.get("platform_fs_slug") or rom.get("platform_slug") or "").lower()
                self._by_platform.setdefault(slug, []).append(rom)
                stem = rom_stem(rom).casefold()
                if stem:
                    self._stems.setdefault(slug, {}).setdefault(stem, rom)
            self._roms = roms
        return self._roms

    def games(self) -> list[dict[str, Any]]:
        return self._shelf()

    def tracks(self) -> list[dict[str, Any]]:
        # Straight at the client, not `App.music_tracks`: that method turns a
        # RomM 404 into a 502, and the 404 is the fact #183 needs (this server
        # has no music API), not "the server broke".
        page = track_page(self.app.client().music_tracks(limit=TRACK_POOL_LIMIT))
        return list(page.get("items") or [])

    def installs(self) -> list[tuple[dict[str, Any], dict[str, Any] | None]]:
        roms = {rom.get("id"): rom for rom in self._shelf()}
        out: list[tuple[dict[str, Any], dict[str, Any] | None]] = []
        for entry in self.app.game_installs():
            try:
                rom_id = int(entry.get("rom_id") or 0)
            except (TypeError, ValueError):
                rom_id = 0
            out.append((entry, roms.get(rom_id)))
        return out

    def platforms(self) -> list[dict[str, str]]:
        hidden, allow = self.app.visibility_sets()
        out: list[dict[str, str]] = []
        for row in self.app.platforms():
            if row.get("is_game_platform") is False:
                continue
            keys = (row.get("fs_slug"), row.get("slug"), row.get("id"))
            if not platform_keys_visible(keys, hidden, allow):
                continue
            try:
                count = int(row.get("game_count") or 0)
            except (TypeError, ValueError):
                count = 0
            # A platform with no visible game has nothing to join a save, state
            # or BIOS row to, and scanning all of them is the fan-out this pool
            # exists to keep honest.
            if count <= 0:
                continue
            slug = str(row.get("fs_slug") or row.get("slug") or "").lower()
            if slug:
                out.append({"slug": slug, "name": str(row.get("name") or slug)})
        return out

    def bios(self, platform: str) -> list[dict[str, Any]]:
        data = self.app.emulibrary_bios(platform) or {}
        rows: list[dict[str, Any]] = []
        for group in data.get("groups") or []:
            for entry in group.get("files") or []:
                if isinstance(entry, dict):
                    rows.append(entry)
        return rows

    def saves(self, platform: str) -> list[tuple[dict[str, Any], dict[str, Any] | None]]:
        data = self.app.emulibrary_saves(platform) or {}
        return [
            (save, self._rom_for(save.get("rom_key"), platform))
            for save in data.get("saves") or [] if isinstance(save, dict)
        ]

    def states(self, platform: str) -> list[tuple[dict[str, Any], dict[str, Any] | None]]:
        # The same guard its neighbours use: without it, a disabled manager
        # reported a confident zero instead of "turned off" (#221).
        self.app.require_emulation()
        root = self.app.emulibrary.state_dir(platform) or ""
        if not root or not os.path.isdir(root):
            return []
        out: list[tuple[dict[str, Any], dict[str, Any] | None]] = []
        for name, path, size in _state_files(root):
            out.append((
                {"name": name, "path": path, "size": size},
                self._rom_for(os.path.splitext(name)[0], platform),
            ))
        return out

    def _rom_for(self, key: Any, platform: str) -> dict[str, Any] | None:
        """The game a save/state file belongs to, by the emulator's naming rule."""
        folded = str(key or "").strip().casefold()
        if not folded:
            return None
        slug = str(platform or "").lower()
        self._shelf()
        exact = (self._stems.get(slug) or {}).get(folded)
        if exact is not None:
            return exact
        for rom in self._by_platform.get(slug) or []:
            if matches_rom_stem(folded, rom_stem(rom)):
                return rom
        return None


def _state_files(root: str) -> list[tuple[str, str, int]]:
    """Every file under a state folder, with the walk rules the States tab uses."""
    out: list[tuple[str, str, int]] = []
    root_depth = str(root).rstrip("\\/").count(os.sep)
    for base, dirs, files in os.walk(root):
        if str(base).rstrip("\\/").count(os.sep) - root_depth >= STATE_SUBDIR_DEPTH:
            dirs[:] = []
            continue
        dirs[:] = sorted(child for child in dirs if not child.startswith("."))
        for name in sorted(files):
            lowered = name.lower()
            if name.startswith(".") or lowered.endswith((".part", ".tmp", "~", ".entry")):
                continue
            if os.path.splitext(name)[1].lower() in STATE_IMAGE_EXTENSIONS:
                continue
            path = os.path.join(base, name)
            try:
                size = int(os.stat(path).st_size)
            except OSError:
                continue
            out.append((name, path, size))
    return out


# How often a cached library may ask RomM for its entry count, so a scan this
# app did not queue (RomM's own UI, another device) is noticed while the TTL
# still has minutes to run.
LIBRARY_PROBE_INTERVAL = 30.0
# How often the upload path checks the scan task it queued, before dropping the
# library cache.  RomM registers the uploaded file during that scan.
SCAN_WATCH_INTERVAL = 3.0
# Longest an upload scan is considered in flight for joining uploaders; the
# watcher clears the entry when the task reports a terminal status.
SCAN_LEASE_SECONDS = 900.0
# A session's awards are on RetroAchievements the moment they are earned, but
# they only reach RomM's stored progression when its sync job runs.  After a
# launch exits the app asks for that sync and watches for it this often, for at
# most this long; whatever has not landed by then is left to RomM's own task.
ACHIEVEMENTS_SYNC_POLL = 5.0
ACHIEVEMENTS_SYNC_TIMEOUT = 120.0


def _read_exactly(reader: Any, size: int) -> bytes:
    """Read `size` bytes from a socket, unless the body ends first."""
    chunks: list[bytes] = []
    left = int(size)
    while left > 0:
        piece = reader.read(left)
        if not piece:
            break
        chunks.append(piece)
        left -= len(piece)
    return b"".join(chunks)


class StreamBody:
    """A response body that is copied from an upstream stream in chunks.

    Audio needs `Range`: the browser seeks in a track that is tens of megabytes,
    and reading it all into memory to answer `bytes=0-` would be wasteful.  The
    upstream length is passed through as `Content-Length`, so keep-alive stays
    honest and the client knows when the body ends.
    """

    def __init__(self, response: Any, length: int | None = None):
        self.response = response
        self.length = length

    def close(self) -> None:
        try:
            self.response.close()
        except Exception:  # noqa: BLE001 - closing a dead socket is not an error
            pass


def _fingerprint(params: dict[str, Any]) -> str:
    """A short, stable key for one query, so cached pages do not collide."""
    raw = json.dumps(params, sort_keys=True, default=str)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


#: Routes whose body is a file the handler relays, not JSON.
_STREAMED_ROUTE = re.compile(r"/api/platforms/[^/]+/upload|/api/firmware/upload-stream")


class Handler(BaseHTTPRequestHandler):
    server_version = "RomMArcade/" + __version__
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args) -> None:  # route access logs to our file
        try:
            line = fmt % args
            # The UI polls between actions; logging every 200 would bury the
            # lines that matter (and grew this file into the tens of megabytes).
            if "/api/pulse" in line or "/api/downloads" in line or "/api/deeplink" in line:
                return
            if "/api/status" in line and " 200 " in line:
                return
            self.server.app.log("%s %s" % (self.address_string(), line))  # type: ignore[attr-defined]
        except Exception:
            pass

    def do_GET(self) -> None:
        self._handle("GET")

    def do_HEAD(self) -> None:
        self._handle("HEAD")

    def do_POST(self) -> None:
        self._handle("POST")

    def do_PUT(self) -> None:
        self._handle("PUT")

    def do_DELETE(self) -> None:
        self._handle("DELETE")

    def _handle(self, method: str) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        query = urllib.parse.parse_qs(parsed.query)
        body = None
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if not self._request_allowed(method, parsed.path, length):
            return
        # A game upload is not JSON and can be a whole disc: stream it.
        if method == "POST" and re.fullmatch(r"/api/platforms/[^/]+/upload", parsed.path):
            if not self._stream_write_allowed(method, parsed.path):
                return
            self._receive_rom_upload(parsed, query, length)
            return
        # A BIOS file can be 206 MB (PS3) or ~460 MB (PS4) of binary: the browser
        # streams it and this relays it to RomM without base64 or a JSON body.
        if method == "POST" and parsed.path == "/api/firmware/upload-stream":
            if not self._stream_write_allowed(method, parsed.path):
                return
            self._receive_firmware_upload(query, length)
            return
        limit = MAX_BODY
        if parsed.path == "/api/firmware/upload":
            limit = FIRMWARE_JSON_LIMIT
        elif re.fullmatch(
            r"/api/roms/\d+/(media/(manual|walkthrough|screenshot)/upload|soundtracks)", parsed.path
        ):
            limit = 96 * 1024 * 1024
        if length > limit:
            self._send(413, {"Content-Type": "application/json"}, {"error": "Request body too large."}, head=method == "HEAD")
            return
        if length:
            raw = self.rfile.read(length)
            if raw:
                try:
                    body = json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    self._send(400, {"Content-Type": "application/json"}, {"error": "The request body is not JSON."}, head=method == "HEAD")
                    return
        try:
            status, headers, payload = self.server.app.dispatch(method, parsed.path, query, body, self.headers)  # type: ignore[attr-defined]
        except Exception as exc:  # dispatch already catches, this is a last resort
            status, headers, payload = 500, {"Content-Type": "application/json"}, {"error": str(exc)}
        self._send(status, headers, payload, head=method == "HEAD")

    def _request_allowed(self, method: str, path: str, length: int) -> bool:
        """Refuse a request another web page sent, before anything is read.

        See `request_guard`: a foreign `Host` is DNS rebinding, a foreign
        `Origin` is a cross-site request, and a JSON route reached with a form
        or `text/plain` body is a cross-site request from a browser that left
        `Origin` out.  Returns False after answering 403 itself.
        """
        host = self.headers.get("Host")
        reason = ""
        # IP literals and localhost need no config read; only a DNS name does.
        if not (request_guard.host_allowed(host) or request_guard.host_allowed(host, self._trusted_hosts())):
            reason = "forbidden_host"
        elif not request_guard.origin_allowed(self.headers.get("Origin"), host):
            reason = "forbidden_origin"
        elif (
            length
            and method in ("POST", "PUT", "DELETE")
            and path.startswith("/api/")
            and not _STREAMED_ROUTE.fullmatch(path)
            and request_guard.simple_content_type(self.headers.get("Content-Type"))
        ):
            reason = "forbidden_content_type"
        if not reason:
            return True
        try:
            self.server.app.log(  # type: ignore[attr-defined]
                f"refused {method} {path}: {reason} (Host={host!r}, Origin={self.headers.get('Origin')!r})"
            )
        except Exception:  # noqa: BLE001 - logging must not change the answer
            pass
        # The body, if any, is still on the wire: close with the answer.
        self.close_connection = True
        self._send(
            403,
            {"Content-Type": "application/json", "Connection": "close"},
            {"error": "RomMArcade only answers its own window.", "code": reason},
            head=method == "HEAD",
        )
        return False

    def _trusted_hosts(self) -> set[str]:
        # A test double for the server may not have the method; the empty set
        # still answers IP literals and localhost, and nothing else.
        names = getattr(self.server, "trusted_hosts", None)
        return names() if callable(names) else set()

    def _stream_write_allowed(self, method: str, path: str) -> bool:
        """Ask the kiosk gate before a streamed upload reads one byte.

        Returns False after answering 403 itself.  The body is still on the
        wire, so the connection closes with the answer: otherwise the browser
        keeps pushing a game or a 460 MB BIOS into a socket nobody reads, and
        the refusal looks like a hang.
        """
        app = getattr(self.server, "app")
        try:
            app.refuse_kiosk_write(method, path, self.headers)
        except HttpError as exc:
            self.close_connection = True
            self._send(
                exc.status or 403,
                {"Content-Type": "application/json", "Connection": "close"},
                exc.payload(),
            )
            return False
        return True

    def _receive_rom_upload(self, parsed: Any, query: dict[str, Any], length: int) -> None:
        """Relay a game file from the browser straight into RomM."""
        name = (_q(query, "name") or "").strip()
        if not name:
            self._send(400, {"Content-Type": "application/json"},
                       {"error": "A file name (?name=) is required."})
            return
        if length <= 0:
            self._send(411, {"Content-Type": "application/json"},
                       {"error": "The upload must be sent with a Content-Length."})
            return
        if length > ROM_UPLOAD_LIMIT:
            self._send(413, {"Content-Type": "application/json"},
                       {"error": "That file is larger than RomMArcade will upload."})
            return
        slug = urllib.parse.unquote(parsed.path.rsplit("/", 2)[-2])
        app = self.server.app  # type: ignore[attr-defined]
        try:
            result = app.upload_rom(slug, name, length, self.rfile, (_q(query, "folder") or ""))
        except HttpError as exc:
            # The body is still on the wire: close the connection with the answer.
            self.close_connection = True
            self._send(exc.status or 500, {"Content-Type": "application/json"}, {"error": exc.message})
            return
        except Exception as exc:  # noqa: BLE001 - never leave the browser hanging
            self.close_connection = True
            self._send(500, {"Content-Type": "application/json"}, {"error": str(exc)})
            return
        self.close_connection = True
        self._send(200, {"Content-Type": "application/json"}, result)

    def _receive_firmware_upload(self, query: dict[str, list[str]], length: int) -> None:
        """Relay a BIOS file from the browser straight into RomM.

        A PS3 system update is 206 MB and a PS4 one is ~460 MB.  Sending either
        as base64 inside JSON meant a body (and a decode) several times the size
        of the file, so the browser streams the bytes and this stages them in a
        temporary file before RomM reads them as one multipart part.
        """
        name = (_q(query, "name") or "").strip()
        try:
            platform_id = int(_q(query, "platform_id") or 0)
        except ValueError:
            platform_id = 0
        if not name or platform_id <= 0:
            self._send(400, {"Content-Type": "application/json"},
                       {"error": "A file name (?name=) and platform (?platform_id=) are required."})
            return
        if length <= 0:
            self._send(411, {"Content-Type": "application/json"},
                       {"error": "The upload must be sent with a Content-Length."})
            return
        if length > FIRMWARE_UPLOAD_LIMIT:
            self._send(413, {"Content-Type": "application/json"},
                       {"error": "That BIOS file is larger than 2 GB."})
            return
        app = self.server.app  # type: ignore[attr-defined]
        staging = ""
        try:
            handle = tempfile.NamedTemporaryFile(
                prefix="firmware-", suffix=".upload", dir=data_dir(), delete=False
            )
            staging = handle.name
            remaining = length
            with handle:
                while remaining > 0:
                    chunk = self.rfile.read(min(1024 * 1024, remaining))
                    if not chunk:
                        break
                    handle.write(chunk)
                    remaining -= len(chunk)
            if remaining:
                self.close_connection = True
                self._send(400, {"Content-Type": "application/json"},
                           {"error": "The upload ended before the whole file arrived."})
                return
            result, firmware = app.upload_firmware_path(platform_id, name, staging)
        except HttpError as exc:
            self.close_connection = True
            self._send(exc.status or 500, {"Content-Type": "application/json"}, {"error": exc.message})
            return
        except ConfigError as exc:
            self.close_connection = True
            self._send(400, {"Content-Type": "application/json"}, {"error": str(exc)})
            return
        except Exception as exc:  # noqa: BLE001 - never leave the browser hanging
            self.close_connection = True
            self._send(500, {"Content-Type": "application/json"}, {"error": str(exc)})
            return
        finally:
            if staging:
                try:
                    os.unlink(staging)
                except OSError:
                    pass
        self.close_connection = True
        self._send(200, {"Content-Type": "application/json"},
                   {"uploaded": result, "firmware": firmware})

    def _send(self, status: int, headers: dict[str, str], payload: Any, head: bool = False) -> None:
        if isinstance(payload, StreamBody):
            self.send_response(status)
            for key, value in headers.items():
                self.send_header(key, value)
            if payload.length is not None:
                self.send_header("Content-Length", str(payload.length))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            if head:
                payload.close()
                return
            try:
                while True:
                    chunk = payload.response.read(64 * 1024)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
            except (BrokenPipeError, ConnectionResetError):
                # The player closed the tab or skipped the track: not an error.
                pass
            finally:
                payload.close()
            return
        if isinstance(payload, (dict, list)):
            data = _json_bytes(payload)
            headers = {**headers, "Content-Type": headers.get("Content-Type", "application/json; charset=utf-8")}
        elif isinstance(payload, bytes):
            data = payload
        else:
            data = str(payload).encode("utf-8")
        self.send_response(status)
        for key, value in headers.items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        if not head:
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, handler, app: App):
        super().__init__(address, handler)
        self.app = app
        self._local_names = request_guard.local_names(str(address[0] or ""))

    def trusted_hosts(self) -> set[str]:
        """Host names answered besides IP literals and localhost.

        This machine's own name, plus `web.allowed_hosts` for a headless
        service reached through some other DNS name (a reverse proxy, a NAS
        alias).  Read per request so a settings change needs no restart.
        """
        names = set(self._local_names)
        try:
            extra = (self.app.config.get().get("web") or {}).get("allowed_hosts") or []
        except Exception:  # noqa: BLE001 - a bad config must not open the gate
            extra = []
        if isinstance(extra, str):
            extra = [extra]
        if isinstance(extra, (list, tuple)):
            names.update(str(item).strip().lower().rstrip(".") for item in extra if str(item).strip())
        return names


def run(host: str = "127.0.0.1", port: int = 8790, config: ConfigStore | None = None) -> None:
    app = App(config)
    httpd = Server((host, int(port)), Handler, app)
    app.start_media_bridge()
    app.log(f"RomMArcade {__version__} listening on http://{host}:{port}")
    app.updates.start()
    try:
        httpd.serve_forever()
    finally:
        app.updates.stop()
        app.downloads.shutdown()
        app.emulibrary.close()
        httpd.server_close()
        app.log("RomMArcade stopped")


# -- small utilities -----------------------------------------------------
DOC_KINDS = {
    ".pdf": "pdf",
    ".md": "md",
    ".markdown": "md",
    ".txt": "text",
    ".text": "text",
    ".htm": "text",
    ".html": "text",
    ".png": "image",
    ".jpg": "image",
    ".jpeg": "image",
    ".webp": "image",
    ".gif": "image",
}


def _doc_kind(name: str) -> str:
    return DOC_KINDS.get(os.path.splitext(str(name or ""))[1].lower(), "file")


def _media_content_type(kind: str, declared: str, data: bytes) -> str:
    if kind == "pdf":
        return "application/pdf"
    if kind == "md":
        return "text/markdown; charset=utf-8"
    if kind == "text":
        # Uploaded HTML is shown as text: media documents never run scripts here.
        return "text/plain; charset=utf-8"
    if kind == "image":
        return _image_type(data, declared or "image/png")
    if declared.startswith(("image/", "text/", "application/pdf")):
        return declared
    return "application/octet-stream"


def _content_disposition(disposition: str, file_name: str) -> str:
    ascii_name = str(file_name or "").encode("ascii", "replace").decode("ascii").replace('"', "_")
    return f'{disposition}; filename="{ascii_name}"' if ascii_name else disposition


def _hero_candidates(rom: dict[str, Any]) -> list[tuple[str, str]]:
    """Wide artwork for a game's banner, best first.

    A RomM that exposes a hero artwork slot comes first, then ScreenScraper's
    fanart (RomM's stored file, or the provider URL when only that was kept),
    and a screenshot last.  The cover is the game page's own fallback and is
    not a candidate here.
    """
    out: list[tuple[str, str]] = []
    seen: set[str] = set()

    def add(source: str, reference: Any) -> None:
        ref = str(reference or "").strip()
        if not ref:
            return
        if ref.startswith(("http://", "https://")):
            normalised = ref
        elif ref.startswith("/assets/romm/"):
            normalised = ref
        else:
            normalised = "/assets/romm/resources/" + ref.lstrip("/")
        if normalised in seen:
            return
        seen.add(normalised)
        out.append((source, normalised))

    artwork = rom.get("resolved_artwork")
    if isinstance(artwork, list):
        for slot in ("hero", "fanart"):
            for item in artwork:
                if not isinstance(item, dict) or item.get("is_video"):
                    continue
                if str(item.get("slot") or "").lower() == slot:
                    add(slot, item.get("url"))
                    break

    ss = rom.get("ss_metadata")
    if isinstance(ss, dict):
        add("fanart", ss.get("fanart_path"))
        fanart_url = str(ss.get("fanart_url") or "").strip()
        if fanart_url.startswith(("http://", "https://")):
            add("fanart", fanart_url)

    for key in ("merged_screenshots", "screenshots"):
        shots = rom.get(key)
        if not isinstance(shots, list):
            continue
        for shot in shots:
            path = shot.get("path") if isinstance(shot, dict) else shot
            if isinstance(path, str) and path.strip():
                add("screenshot", path)
                break

    rows = rom.get("all_user_screenshots")
    if not isinstance(rows, list):
        rows = [
            shot
            for shot in rom.get("user_screenshots") or []
            if isinstance(shot, dict) and shot.get("is_gallery", True)
        ]
    for shot in rows:
        if isinstance(shot, dict) and shot.get("id"):
            add("screenshot", f"/api/screenshots/{int(shot['id'])}/content")
            break

    return out


def _rom_media(rom: dict[str, Any]) -> dict[str, Any]:
    """Shape the ROM's manuals, walkthroughs and screenshots for the browser.

    RomM stores manuals and walkthroughs as ordinary RomFile rows whose
    `category` says what they are; the scraped manual is not a file row at all
    but `has_manual` plus a `path_manual` under the server's resources.
    """
    rom_id = int(rom.get("id") or 0)
    manual_items: list[dict[str, Any]] = []
    path_manual = str(rom.get("path_manual") or "")
    if rom.get("has_manual") and path_manual:
        meta = rom.get("manual_metadata") if isinstance(rom.get("manual_metadata"), dict) else {}
        manual_items.append(
            {
                "id": "scraped",
                "file_id": None,
                "file_name": os.path.basename(path_manual),
                "path": path_manual,
                "label": str(meta.get("title") or os.path.basename(path_manual) or "Scraped manual"),
                "kind": _doc_kind(path_manual),
                "size": 0,
                "scraped": True,
                "source": str(meta.get("source") or "scraper"),
                "title": str(meta.get("title") or ""),
                "author": "",
                "source_url": str(rom.get("url_manual") or ""),
                "url": f"/api/media/{rom_id}/manual",
            }
        )
    walkthroughs: list[dict[str, Any]] = []
    screenshot_files: list[dict[str, Any]] = []
    for entry in rom.get("files") or []:
        if not isinstance(entry, dict):
            continue
        category = str(entry.get("category") or "")
        if category not in ("manual", "walkthrough", "screenshot"):
            continue
        file_id = int(entry.get("id") or 0)
        if file_id <= 0:
            continue
        meta = entry.get("doc_meta") if isinstance(entry.get("doc_meta"), dict) else {}
        name = str(entry.get("file_name") or "")
        item = {
            "id": f"file-{file_id}",
            "file_id": file_id,
            "file_name": name,
            "label": str(meta.get("title") or name or "document"),
            "kind": _doc_kind(name),
            "size": int(entry.get("file_size_bytes") or 0),
            "scraped": False,
            "source": str(meta.get("source") or ""),
            "title": str(meta.get("title") or ""),
            "author": str(meta.get("author") or ""),
            "source_url": str(meta.get("source_url") or ""),
            "url": f"/api/media/{rom_id}/doc/{file_id}",
        }
        if category == "manual":
            manual_items.append(item)
        elif category == "walkthrough":
            walkthroughs.append(item)
        else:
            screenshot_files.append(item)

    scraped: list[dict[str, Any]] = []
    for shot in rom.get("merged_screenshots") or []:
        path = shot.get("path") if isinstance(shot, dict) else shot
        if not isinstance(path, str) or not path.startswith("/assets/"):
            continue
        scraped.append(
            {
                "path": path,
                "url": f"/api/media/{rom_id}/asset?path=" + urllib.parse.quote(path, safe=""),
            }
        )

    rows = rom.get("all_user_screenshots")
    if not isinstance(rows, list):
        rows = [
            shot
            for shot in rom.get("user_screenshots") or []
            if isinstance(shot, dict) and shot.get("is_gallery", True)
        ]
    user: list[dict[str, Any]] = []
    for shot in rows:
        if not isinstance(shot, dict) or not shot.get("id"):
            continue
        shot_id = int(shot["id"])
        updated = str(shot.get("updated_at") or "")
        user.append(
            {
                "id": shot_id,
                "file_name": str(shot.get("file_name") or ""),
                "size": int(shot.get("file_size_bytes") or 0),
                "is_public": bool(shot.get("is_public")),
                "user_id": shot.get("user_id"),
                "username": str(shot.get("username") or ""),
                "updated_at": updated,
                "url": f"/api/screenshot/{shot_id}?v=" + urllib.parse.quote(updated, safe=""),
            }
        )

    return {
        "supported": ("has_manual" in rom) or ("path_manual" in rom) or bool(
            manual_items or walkthroughs or scraped or user
        ),
        "manual": {
            "items": manual_items,
            "can_redownload": bool(rom.get("url_manual")),
            "scrape_url": str(rom.get("url_manual") or ""),
        },
        "walkthroughs": walkthroughs,
        "screenshots": {"scraped": scraped, "files": screenshot_files, "user": user},
    }


def _save_sync_status(service: Any, emulation: dict[str, Any]) -> dict[str, Any]:
    snapshot = dict(service.snapshot())
    provider = emulation.get("provider") or "off"
    snapshot["provider"] = provider
    if provider == "emulibrary":
        snapshot["supported"] = True
        return snapshot
    snapshot["supported"] = False
    snapshot["enabled"] = False
    snapshot["reason"] = (
        emulation.get("reason")
        or "Save sync reads EmuLibrary's inventory, so it needs EmuLibrary."
    )
    return snapshot


NKIT_SUFFIXES = (".nkit.iso", ".nkit.gcz", ".nkit.rvz")


def _is_nkit_image(path: str) -> bool:
    """True for a disc image Dolphin only opens after its NKit warning dialog."""
    return str(path or "").lower().endswith(NKIT_SUFFIXES)


def _empty_mapping(fs_slug: str, platform: dict[str, Any], source: str) -> dict[str, Any]:
    return {
        "platform": fs_slug,
        "slug": platform.get("slug"),
        "name": platform.get("display_name") or platform.get("name") or fs_slug,
        "dir": "",
        "path": "",
        "exists": False,
        "launcher": "",
        "launcher_name": "",
        "launcher_path": "",
        "launcher_ready": False,
        "launcher_url": "",
        "core": "",
        "core_ready": True,
        "core_missing": [],
        "core_required": False,
        "emulator_choice": "",
        "emulators": [],
        "source": source,
        "bios_required": [],
        "bios_missing": [],
        "bios_status": [],
        "bios_folder": "",
        "storage_status": [],
        "storage_missing": [],
        "storage_folder": "",
    }


def _game_folder(mapping: dict[str, Any]) -> str:
    """The platform's absolute game folder when it exists and is writable."""
    for key in ("path", "dir"):
        folder = str(mapping.get(key) or "")
        if os.path.isabs(folder) and os.path.isdir(folder) and os.access(folder, os.W_OK):
            return folder
    return ""


def _state_has_playtime(state: Any, rom_id: int) -> bool:
    """Whether the state store has play time for the game, safe for thin fakes."""
    probe = getattr(state, "has_playtime", None)
    if not callable(probe):
        return False
    try:
        return bool(probe(int(rom_id or 0)))
    except Exception:  # noqa: BLE001 - a read for an action item never fails the page
        return False


def _public_mapping(mapping: dict[str, Any], enabled: bool = True) -> dict[str, Any]:
    """The mapping fields the browser may rely on; add new keys here once."""
    return {
        "platform": mapping.get("platform") or "",
        "enabled": bool(mapping.get("enabled", enabled)),
        "dir": mapping.get("dir") or "",
        "path": mapping.get("path") or "",
        "exists": bool(mapping.get("exists")),
        "launcher": mapping.get("launcher") or "",
        "launcher_name": mapping.get("launcher_name") or "",
        "launcher_path": mapping.get("launcher_path") or "",
        "launcher_ready": bool(mapping.get("launcher_ready")),
        "launcher_url": mapping.get("launcher_url") or "",
        "bios_required": list(mapping.get("bios_required") or []),
        "bios_missing": list(mapping.get("bios_missing") or []),
        "bios_status": [dict(entry) for entry in (mapping.get("bios_status") or [])],
        "bios_folder": mapping.get("bios_folder") or "",
        "storage_status": [dict(entry) for entry in (mapping.get("storage_status") or [])],
        "storage_missing": list(mapping.get("storage_missing") or []),
        "storage_folder": mapping.get("storage_folder") or "",
        "core": mapping.get("core") or "",
        # RetroArch is one app with a per-platform core: `launcher_ready` alone
        # promised Play on a machine that had the app and not the core.  These
        # three say whether the launch can actually start, and name what is
        # missing when it cannot.
        "core_ready": bool(mapping.get("core_ready", True)),
        "core_missing": [str(name) for name in mapping.get("core_missing") or [] if name],
        "core_required": bool(mapping.get("core_required")),
        # Every emulator this platform offers on this machine, and the one the
        # person picked.  The game page's picker reads this list; an empty
        # `emulator_choice` means EmuLibrary's own default is in use.
        "emulator_choice": mapping.get("emulator_choice") or "",
        "emulators": [
            {
                "id": str(row.get("id") or ""),
                "name": str(row.get("name") or row.get("id") or ""),
                "installed": bool(row.get("installed")),
                "install_state": str(row.get("install_state") or ""),
                "homepage": str(row.get("homepage") or ""),
                "fullscreen_flag": launching.supports(row.get("id")),
            }
            for row in mapping.get("emulators") or []
            if isinstance(row, dict) and row.get("id")
        ],
        # The provider's own answer for where save states live: EmuLibrary's folder
        # shape cannot describe a machine that keeps them beside the emulator.
        "states_root": mapping.get("states_root") or "",
        "source": mapping.get("source") or "",
        "ready": bool(mapping.get("exists") and mapping.get("launcher")),
    }


def _rom_genres(rom: dict[str, Any]) -> list[str]:
    """The genre names RomM scraped for a game, deduped, in RomM's order.

    `metadatum.genres` is a list of strings on every build seen so far, but a
    row shaped as `{name: …}` costs nothing to accept and one bad shape must
    not take a whole shelf down.
    """
    metadatum = rom.get("metadatum")
    if not isinstance(metadatum, dict):
        return []
    out: list[str] = []
    for value in metadatum.get("genres") or []:
        name = value.get("name") if isinstance(value, dict) else value
        name = str(name or "").strip()
        if name and name not in out:
            out.append(name)
    return out


def _rom_genre_keys(rom: dict[str, Any]) -> set[str]:
    """Genre names folded for comparison, so `RPG` and `rpg` are one label."""
    return {value.casefold() for value in _rom_genres(rom)}


def _genre_keys(values: list[str] | None) -> set[str]:
    return {str(value).strip().casefold() for value in values or [] if str(value).strip()}


def _trim_rom(rom: dict[str, Any]) -> dict[str, Any]:
    """Keep the fields the shelf needs and drop nested file trees.

    The RomM list endpoint with files enabled can return every patch and
    sidecar for a game; the shelf only needs the name of the top-level file,
    so trimming here keeps a 300-game library small in memory.
    """
    out = dict(rom)
    files = rom.get("files") or []
    top = [f for f in files if f.get("is_top_level")]
    out["files"] = [
        {key: entry.get(key) for key in ("file_name", "file_size", "is_top_level", "category")}
        for entry in top
    ]
    return out


_ROM_FORMAT_SCORES = {
    ".chd": 6, ".iso": 6, ".rvz": 6, ".gcm": 6, ".wbfs": 6, ".wia": 6,
    ".3ds": 6, ".cci": 6, ".cia": 5, ".nsp": 6, ".xci": 6, ".nca": 5,
    ".7z": 2, ".zip": 2, ".rar": 1,
}


def _rom_extension(rom: dict[str, Any]) -> str:
    files = rom.get("files") or []
    top = [f for f in files if f.get("is_top_level")] or files
    for entry in top:
        name = str(entry.get("file_name") or "")
        extension = os.path.splitext(name)[1].lower()
        if extension:
            return extension
    return ""


def _rom_name_key(rom: dict[str, Any]) -> str:
    """Match sibling files by title, ignoring punctuation and region tags."""
    name = str(rom.get("name") or rom.get("fs_name_no_ext") or rom.get("fs_name") or "")
    name = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", name)
    return re.sub(r"[^a-z0-9]+", " ", name.casefold()).strip()


def _rom_preference(rom: dict[str, Any]) -> tuple[int, int, int, int]:
    """Lower wins: a main sibling first, then a directly launchable image, then size/id."""
    return (
        0 if rom.get("is_main_sibling") else 1,
        -_ROM_FORMAT_SCORES.get(_rom_extension(rom), 3),
        -int(rom.get("fs_size_bytes") or 0),
        -int(rom.get("id") or 0),
    )


def _playable_similar(
    rom: dict[str, Any], games: dict[int, dict[str, Any]]
) -> dict[str, Any] | None:
    """The shelf entry a similarity row can open, following a version group.

    A row that is itself on the shelf is answered as-is.  Otherwise the row
    names an entry the shelf refused (a save, a tool, a stray file); RomM still
    links it to the same game's siblings, so answer with the playable sibling
    the shelf picked.  Only siblings whose title normalises the same count —
    RomM's sibling links can pair different games.
    """
    ident = int(rom.get("id") or 0)
    if ident in games:
        return games[ident]
    name = _rom_name_key(rom)
    siblings = []
    for sibling in rom.get("sibling_roms") or []:
        entry = games.get(int(sibling.get("id") or 0))
        if entry is not None and _rom_name_key(entry) == name:
            siblings.append(entry)
    if not siblings:
        return None
    return min(siblings, key=_rom_preference)


_SERIAL_RE = re.compile(
    r"\b(S[CL]US|S[CL]PS|SLES|S[CL]PM|S[CL]KA|NUS|DOL|GALE|RVL|CTR)[-_ ]?\d{3,5}\b",
    re.IGNORECASE,
)


def _file_stem(rom: dict[str, Any]) -> str:
    files = rom.get("files") or []
    top = [f for f in files if f.get("is_top_level")] or files
    if not top:
        return ""
    stem = os.path.splitext(os.path.basename(str(top[0].get("file_name") or "")))[0]
    return re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", stem).strip()


def _stems_compatible(left: dict[str, Any], right: dict[str, Any]) -> bool:
    """Whether two sibling files look like the same game, not a bad IGDB match.

    A serial filename (SCUS-97101) counts as the same game as its title.  Otherwise
    compare the filename words: remake/metadata mis-matches such as
    "Super Mario All-Stars" vs "Super Mario RPG" share too few words to merge.
    """
    left_stem = _file_stem(left)
    right_stem = _file_stem(right)
    if not left_stem or not right_stem:
        return False
    if _SERIAL_RE.search(left_stem) or _SERIAL_RE.search(right_stem):
        return True
    left_words = set(re.findall(r"[a-z0-9]+", left_stem.casefold()))
    right_words = set(re.findall(r"[a-z0-9]+", right_stem.casefold()))
    if not left_words or not right_words:
        return False
    return len(left_words & right_words) / len(left_words | right_words) >= 0.5


def collapse_sibling_roms(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Mark alternate files of the same game and pick one visible representative.

    RomM links files that matched the same IGDB entry as siblings, but that match
    can be wrong (Super Mario All-Stars is a sibling of Super Mario RPG).  Only
    files whose titles normalise to the same key collapse; the rest stay separate.
    Hidden siblings remain in the list so installs and detail pages still resolve.
    """
    by_id = {int(rom["id"]): rom for rom in items if rom.get("id") is not None}
    parent = {rom_id: rom_id for rom_id in by_id}

    def find(value: int) -> int:
        while parent[value] != value:
            parent[value] = parent[parent[value]]
            value = parent[value]
        return value

    def union(left: int, right: int) -> None:
        left, right = find(left), find(right)
        if left != right:
            parent[right] = left

    for rom_id, rom in by_id.items():
        for sibling in rom.get("sibling_roms") or []:
            sibling_id = int(sibling.get("id") or 0)
            if sibling_id in by_id:
                union(rom_id, sibling_id)

    groups: dict[int, list[dict[str, Any]]] = {}
    for rom_id, rom in by_id.items():
        groups.setdefault(find(rom_id), []).append(rom)

    for group in groups.values():
        buckets: dict[str, list[dict[str, Any]]] = {}
        for rom in group:
            buckets.setdefault(_rom_name_key(rom), []).append(rom)
        for same_name in buckets.values():
            clusters: list[list[dict[str, Any]]] = []
            for rom in same_name:
                for cluster in clusters:
                    if any(_stems_compatible(rom, other) for other in cluster):
                        cluster.append(rom)
                        break
                else:
                    clusters.append([rom])
            for cluster in clusters:
                if len(cluster) < 2:
                    continue
                representative = min(cluster, key=_rom_preference)
                versions = [
                    {
                        "id": rom.get("id"),
                        "name": rom.get("name"),
                        "file_name": (rom.get("files") or [{}])[0].get("file_name") or "",
                        "size": int(rom.get("fs_size_bytes") or 0),
                    }
                    for rom in sorted(cluster, key=_rom_preference)
                ]
                for rom in cluster:
                    rom["version_count"] = len(cluster)
                    rom["versions"] = versions
                    if rom is not representative:
                        rom["hidden_sibling"] = True
                        rom["version_of"] = representative.get("id")
    return items


# Files that are the game itself rather than material about it: what a person
# means by "this ROM".  Manuals, walkthroughs, screenshots and soundtrack
# tracks are managed from their own tabs; a patch or an update is applied over a
# game rather than being one (the same split `naming.ADDENDA_CATEGORIES` makes),
# and a cheat file is not game data.
ROM_FILE_CATEGORIES = frozenset({
    "game", "dlc", "hack", "mod", "demo", "translation", "prototype",
})

# The dump databases RomM's verified badge speaks for, and the Hasheous flag a
# match sets for each.  Copied from RomM's own frontend
# (`utils/romVerification.ts`) so both UIs name the same database for the same
# game; MAME and Redump each report two flags and either one counts.
VERIFIED_DATABASES = (
    ("TOSEC", ("tosec_match",)),
    ("No-Intro", ("nointro_match",)),
    ("Redump", ("redump_match", "mame_redump_match")),
    ("MAME", ("mame_arcade_match", "mame_mess_match")),
    ("FBNeo", ("fbneo_match",)),
    ("WHDLoad", ("whdload_match",)),
    ("PureDOS", ("puredos_match",)),
)


def _is_rom_file(file: dict[str, Any]) -> bool:
    """Whether a RomFile row is game content, not a manual, track or cheat."""
    return str(file.get("category") or "game").lower() in ROM_FILE_CATEGORIES


def _rom_verified_by(rom: dict[str, Any]) -> list[str]:
    """The ROM databases RomM's scan matched this game's hashes against.

    RomM stores the answer on the game (`hasheous_metadata` flags, plus
    `merged_ra_metadata.hash_match` for the RetroAchievements list), not on a
    file: one lookup per game, whichever bytes supplied the hashes.  An empty
    list means no database recognised it, which is RomM's own "not verified".
    """
    flags = rom.get("hasheous_metadata")
    flags = flags if isinstance(flags, dict) else {}
    matched = [
        label for label, keys in VERIFIED_DATABASES
        if any(bool(flags.get(key)) for key in keys)
    ]
    retro = rom.get("merged_ra_metadata") or rom.get("ra_metadata") or {}
    if bool(flags.get("ra_match")) or (
        isinstance(retro, dict) and bool(retro.get("hash_match"))
    ):
        matched.append("RetroAchievements")
    return matched


def _file_hashes(file: dict[str, Any]) -> dict[str, str]:
    """The digests RomM keeps for one file, keyed by algorithm."""
    out: dict[str, str] = {}
    for key, field in (
        ("crc", "crc_hash"), ("md5", "md5_hash"), ("sha1", "sha1_hash"),
        ("ra", "ra_hash"), ("chd_sha1", "chd_sha1_hash"),
    ):
        value = str(file.get(field) or "").strip().lower()
        if value:
            out[key] = value
    return out


def _lookup_hashes(file: dict[str, Any]) -> dict[str, str]:
    """The digests RomM identifies a file by against a ROM database.

    Mirrors `RomFile.lookup_hashes`: a CHD is indexed by the disc data in its
    header, an archive by its largest member, anything else by its own bytes —
    the container's own hash is one no database holds.
    """
    chd = str(file.get("chd_sha1_hash") or "").strip().lower()
    if chd:
        return {"sha1": chd}
    members = [m for m in file.get("archive_members") or [] if isinstance(m, dict)]
    if members:
        biggest = max(members, key=lambda m: int(m.get("size") or 0))
        return {
            kind: str(biggest.get(f"{kind}_hash") or "").strip().lower()
            for kind in ("crc", "md5", "sha1")
        }
    return {
        kind: str(file.get(f"{kind}_hash") or "").strip().lower()
        for kind in ("crc", "md5", "sha1")
    }


def _detail_files(rom: dict[str, Any]) -> list[dict[str, Any]]:
    """The game page's file rows, each carrying RomM's database check.

    RomM verifies a game, not a file: the scan looks its hashes up in Hasheous
    (No-Intro, Redump, MAME, …) and in the RetroAchievements list, and records
    which databases matched.  A row claims that answer when its own lookup
    hashes are the ones that matched — that names the file exactly — and when
    nothing can be attributed (one archive holding the whole game, or a folder
    whose hashes are its files' put together) the game's own files all carry it,
    because the game as a whole is what matched.  Media rows are never
    database-checked, and say nothing rather than "unverified".
    """
    files = [f for f in rom.get("files") or [] if isinstance(f, dict)]
    databases = _rom_verified_by(rom)
    game_hashes = {
        str(rom.get(f"{kind}_hash") or "").strip().lower()
        for kind in ("crc", "md5", "sha1", "ra")
    } - {""}
    rom_files = [f for f in files if _is_rom_file(f)]
    matched = {
        id(f) for f in rom_files
        if game_hashes.intersection(_lookup_hashes(f).values())
    }
    if databases and not matched:
        matched = {id(f) for f in rom_files}
    rows: list[dict[str, Any]] = []
    for file in files:
        is_rom = _is_rom_file(file)
        verified = bool(databases) and is_rom and id(file) in matched
        rows.append({
            "id": file.get("id"),
            "file_name": file.get("file_name"),
            "size": file.get("file_size_bytes"),
            "is_top_level": file.get("is_top_level"),
            "category": file.get("category") or "game",
            "missing_from_fs": bool(file.get("missing_from_fs")),
            "archive_members": [
                str(member.get("name") or "") if isinstance(member, dict) else str(member)
                for member in (file.get("archive_members") or [])
                if (member.get("name") if isinstance(member, dict) else member)
            ],
            "hashes": _file_hashes(file),
            "is_rom": is_rom,
            "verified": verified,
            "verified_by": list(databases) if verified else [],
            # Removing this file removes the game: it is the only ROM left.
            "last_rom": is_rom and len(rom_files) <= 1,
        })
    return rows


def _is_game_rom(rom: dict[str, Any]) -> bool:
    """Whether a RomM entry is a game rather than an emulator/tool artefact."""
    platform = str(rom.get("platform_fs_slug") or rom.get("platform_slug") or "").lower()
    if platform in TOOL_PLATFORMS:
        return False
    files = rom.get("files") or []
    if not files:
        return False
    top = [f for f in files if f.get("is_top_level")]
    if not top:
        return False
    tool_files = TOOL_EXTENSIONS - PLATFORM_ROM_EXTENSIONS.get(platform, set())
    for entry in top:
        name = str(entry.get("file_name") or "")
        extension = os.path.splitext(name)[1].lower()
        if os.path.splitext(os.path.basename(name))[0].strip().lower() in DOCUMENT_STEMS:
            continue
        if extension in SAVE_FILE_EXTENSIONS:
            continue
        if extension and extension not in tool_files:
            return True
    return False


def _query_dict(query: dict[str, list[str]]) -> dict[str, Any]:
    """A parsed query as one value per key, the last one winning.

    `music_params` decides what is worth forwarding, so this stays dumb: repeated
    `platform_ids` are the only multi-valued key the jukebox sends.
    """
    out: dict[str, Any] = {}
    for key, values in (query or {}).items():
        out[key] = list(values) if key == "platform_ids" else (values[-1] if values else "")
    return out


def _q(query: dict[str, list[str]], key: str) -> str:
    values = query.get(key) or []
    return values[0].strip() if values else ""


def _ql(query: dict[str, list[str]], key: str) -> list[str]:
    """Every value of a repeated key, in the order the client sent them."""
    out: list[str] = []
    for value in query.get(key) or []:
        for part in str(value).split(","):
            part = part.strip()
            if part and part not in out:
                out.append(part)
    return out


def _int(value: str, default: int, minimum: int, maximum: int) -> int:
    try:
        return max(minimum, min(maximum, int(value)))
    except (TypeError, ValueError):
        return default


def _sort_params(sort: str) -> tuple[str | None, str]:
    table = {
        "name": ("name", "asc"),
        "title": ("name", "asc"),
        "name_desc": ("name", "desc"),
        "title_desc": ("name", "desc"),
        "newest": ("added", "desc"),
        "added": ("added", "desc"),
        "oldest": ("added", "asc"),
        "added_asc": ("added", "asc"),
        "size": ("size", "desc"),
        "size_asc": ("size", "asc"),
        "platform": ("platform", "asc"),
        "platform_desc": ("platform", "desc"),
        "released": ("released", "desc"),
        "released_asc": ("released", "asc"),
        "rating": ("rating", "desc"),
        "rating_asc": ("rating", "asc"),
        "length": ("length", "desc"),
        "length_asc": ("length", "asc"),
    }
    return table.get((sort or "").lower(), ("name", "asc"))


def _platform_name(rom: dict[str, Any]) -> str:
    """The platform's display name, whichever of the two shapes the row has."""
    return str(rom.get("platform_display_name") or rom.get("platform_name") or "").strip()


def _rom_sort_number(rom: dict[str, Any], key: str) -> float | None:
    """The numeric key a list-mode column sorts by, None when RomM has no value."""
    if key == "released":
        raw_meta = rom.get("metadatum")
        meta: dict[str, Any] = raw_meta if isinstance(raw_meta, dict) else {}
        return _release_timestamp_ms(meta.get("first_release_date"))
    if key == "rating":
        raw_meta = rom.get("metadatum")
        meta = raw_meta if isinstance(raw_meta, dict) else {}
        return _positive_float(meta.get("average_rating"))
    if key == "length":
        raw_hltb = rom.get("hltb_metadata")
        hltb: dict[str, Any] = raw_hltb if isinstance(raw_hltb, dict) else {}
        return _positive_seconds(hltb.get("main_story"))
    return None


def _sort_roms(items: list[dict[str, Any]], sort: str) -> None:
    """Order one page of games with the vocabulary the whole app shares.

    One function for both call sites on purpose: the library list and a
    collection's rows were copies of the same three-way branch, and a page
    fetched at `offset=50` has to start exactly where page one stopped.  A copy
    that drifted would repeat or skip a game at the seam.
    """
    order_by, order_dir = _sort_params(sort)
    desc = order_dir == "desc"
    if order_by == "platform":
        # Platform A-Z, then the game's name inside it. Two stable passes: the
        # second reorders whole platforms and leaves the name order the first
        # one produced untouched inside each. A game with no platform name gets
        # its own bucket at the end, never at the front where an empty string
        # would otherwise sort it.
        items.sort(key=lambda rom: str(rom.get("name") or "").casefold())
        if desc:
            present = [rom for rom in items if _platform_name(rom)]
            missing = [rom for rom in items if not _platform_name(rom)]
            present.sort(key=lambda rom: _platform_name(rom).casefold(), reverse=True)
            items[:] = present + missing
        else:
            items.sort(key=lambda rom: (not _platform_name(rom), _platform_name(rom).casefold()))
        return
    if order_by == "name":
        items.sort(key=lambda rom: str(rom.get("name") or "").casefold(), reverse=desc)
    elif order_by == "size":
        items.sort(key=lambda rom: int(rom.get("fs_size_bytes") or 0), reverse=desc)
    elif order_by in ("released", "rating", "length"):
        key = order_by
        def value(rom: dict[str, Any]) -> float:
            return _rom_sort_number(rom, key) or 0.0
        present = [rom for rom in items if _rom_sort_number(rom, key) is not None]
        missing = [rom for rom in items if _rom_sort_number(rom, key) is None]
        present.sort(key=lambda rom: str(rom.get("name") or "").casefold())
        present.sort(key=value, reverse=desc)
        missing.sort(key=lambda rom: str(rom.get("name") or "").casefold())
        items[:] = present + missing
    else:
        items.sort(
            key=lambda rom: str(rom.get("created_at") or rom.get("updated_at") or rom.get("id") or ""),
            reverse=desc,
        )


def _same_url(left: str, right: str) -> bool:
    from .config import normalize_url

    try:
        return normalize_url(left) == normalize_url(right)
    except ConfigError:
        return False


def _unmask_auth(auth: dict[str, Any], existing: dict[str, Any]) -> dict[str, Any]:
    out = dict(auth)
    for key in ("token", "password"):
        value = str(out.get(key) or "")
        if value and "•" in value:
            out[key] = existing.get(key) or ""
    return out


def _masked_servers(masked: dict[str, Any]) -> list[dict[str, Any]]:
    return [_mask_one(server) for server in masked.get("servers", [])]


def _mask_one(server: dict[str, Any]) -> dict[str, Any]:
    out = dict(server)
    auth = dict(out.get("auth") or {})
    for key in ("token", "password"):
        if key in auth and auth[key]:
            auth[key] = "•" * 8
            auth["has_secret"] = True
    out["auth"] = auth
    return out


def _tail(path: str, lines: int) -> list[str]:
    try:
        with open(path, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - 256 * 1024))
            data = handle.read().decode("utf-8", "replace")
        return data.splitlines()[-lines:]
    except OSError:
        return []


def _achievement_count(rom: dict[str, Any]) -> int:
    """How many achievements RomM listed for this game (0 when it knows none)."""
    meta = rom.get("merged_ra_metadata")
    if not isinstance(meta, dict):
        return 0
    return len([row for row in meta.get("achievements") or [] if isinstance(row, dict)])


def soundtrack_tags_from_name(file_name: str, *, album: str = "", artist: str = "",
                               year: str = "", disc: Any = None,
                               track: Any = None) -> dict[str, str]:
    """Track, disc and title from a file name, the way a soundtrack folder reads.

    Names come as "01 - Title.flac", "1-01 - Title.flac" (disc-track), "CD2/03 -
    Title.flac" or "02. Title.flac". A title that has already been numbered — "1 -
    Let Mom Sleep" — loses that number: otherwise a rename writes "01 - 1 - Let Mom
    Sleep", which is what a two-disc rip looked like once.
    """
    raw = str(file_name or "").replace("\\", "/")
    folder, _, leaf = raw.rpartition("/")
    stem = os.path.splitext(leaf)[0]
    found_disc, found_track, title = "", "", stem
    # "CD2/03 - Slow.flac": the disc is in the folder, the track in the name.
    folder_disc = re.search(r"(?:disc|cd|d)\s*([0-9]{1,2})\b", folder, re.I) if folder else None
    if folder_disc:
        found_disc = folder_disc.group(1)

    disc_track = re.match(r"^\s*(?:disc|cd|d)\s*([0-9]{1,2})\s*[-._)\]]+\s*"
                          r"(?:track\s*)?([0-9]{1,3})\s*[-._)\]]+\s*(.+)$", stem, re.I)
    name_disc = re.match(r"^\s*([0-9]{1,2})\s*-\s*([0-9]{1,3})\s*[-._)]+\s*(.+)$", stem)
    plain = re.match(r"^\s*([0-9]{1,3})\s*[-._)\]]*\s*(.+)$", stem)
    if disc_track:
        found_disc, found_track, title = (disc_track.group(1), disc_track.group(2),
                                          disc_track.group(3))
    elif name_disc:
        found_disc, found_track, title = (name_disc.group(1), name_disc.group(2),
                                          name_disc.group(3))
    elif plain and (plain.group(2) or "").strip():
        found_track, title = plain.group(1), plain.group(2)

    # The same title read from a tag may still start with its own number, which is
    # then the real track: "01 - 10 - Sweet Soul Brother" is track 10 of disc 1.
    embedded = re.match(r"^\s*(?:track\s*)?([0-9]{1,3})\s*[-._)]+\s+", title)
    if embedded:
        found_track = embedded.group(1)
        title = title[embedded.end():]
    fields = {"title": " ".join(title.replace("_", " ").split())}
    track_value = str(track).split("/")[0].strip() if track not in (None, "") else ""
    disc_value = str(disc).split("/")[0].strip() if disc not in (None, "") else ""
    if track_value.isdigit():
        fields["track"] = str(int(track_value))
    elif found_track:
        fields["track"] = str(int(found_track))
    if disc_value.isdigit():
        fields["disc"] = str(int(disc_value))
    elif found_disc:
        fields["disc"] = str(int(found_disc))
    if album:
        fields["album"] = album
    if artist:
        fields["artist"] = artist
    if year:
        fields["year"] = str(year)
    return fields


def _progression_results(progression: Any) -> list[dict[str, Any]]:
    """Normalise RomM's RetroAchievements progression into one row per RA game.

    RomM stores `{total, results: [...]}` and older rows hold that list as a
    mapping keyed by RA id, so both shapes are read here.  Each returned row is
    a dict with an integer `rom_ra_id`; rows without one are dropped.
    """
    results = progression.get("results") if isinstance(progression, dict) else progression
    if isinstance(results, dict):
        results = list(results.values())
    if not isinstance(results, list):
        return []
    rows: list[dict[str, Any]] = []
    for entry in results:
        if not isinstance(entry, dict):
            continue
        try:
            ra_id = int(entry.get("rom_ra_id") or entry.get("ra_id") or 0)
        except (TypeError, ValueError):
            continue
        if ra_id:
            rows.append({**entry, "rom_ra_id": ra_id})
    return rows


def _earned_achievements(progression: Any, ra_id: int) -> dict[int, dict[str, Any]]:
    """The achievements this account has earned on one game, by achievement id.

    RomM stores the RetroAchievements sync as `{total, results: [{rom_ra_id, …}]}`,
    and older rows hold that list as a mapping keyed the same way, so both shapes
    are read here.  Nothing is guessed: a game with no synced progress earns none.
    """
    if not ra_id:
        return {}
    results = progression.get("results") if isinstance(progression, dict) else progression
    if isinstance(results, dict):
        results = list(results.values())
    if not isinstance(results, list):
        return {}
    for entry in results:
        if not isinstance(entry, dict):
            continue
        try:
            if int(entry.get("rom_ra_id") or 0) != int(ra_id):
                continue
        except (TypeError, ValueError):
            continue
        earned: dict[int, dict[str, Any]] = {}
        for got in entry.get("earned_achievements") or []:
            if not isinstance(got, dict) or got.get("ra_id") is None:
                continue
            try:
                earned[int(got["ra_id"])] = got
            except (TypeError, ValueError):
                continue
        return earned
    return {}


def _release_timestamp_ms(value: Any) -> int | None:
    """A RomM release date as epoch milliseconds, or None when unset."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        text = value.strip()
        if text and re.fullmatch(r"\d+(?:\.\d+)?", text):
            number = float(text)
        else:
            try:
                stamp = datetime.fromisoformat(text.replace("Z", "+00:00"))
            except (TypeError, ValueError):
                return None
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            return int(stamp.timestamp() * 1000)
    else:
        return None
    if number <= 0:
        return None
    if number < 1e11:  # seconds, not milliseconds
        number *= 1000.0
    return int(number)


def _positive_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _positive_seconds(value: Any) -> int | None:
    number = _positive_float(value)
    return int(number) if number is not None else None


def _text_list(value: Any) -> list[str]:
    """A list of labels from whichever shape RomM sent, deduped in order."""
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        return []
    out: list[str] = []
    for entry in value:
        if isinstance(entry, dict):
            entry = entry.get("name") or entry.get("value") or ""
        text = str(entry or "").strip()
        if text and text not in out:
            out.append(text)
    return out


def _release_year(value: Any) -> int | None:
    """RomM stores first_release_date as epoch milliseconds; the chip wants a year."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        seconds = float(value) / 1000.0 if float(value) > 1e11 else float(value)
        try:
            return datetime.fromtimestamp(seconds, timezone.utc).year
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, str):
        match = re.match(r"\s*(\d{4})", value)
        if match:
            return int(match.group(1))
    return None


def _age_rating_rows(rom: dict[str, Any]) -> list[dict[str, str]]:
    """The flat rating strings, labelled with the provider's category.

    RomM merges every provider into `metadatum.age_ratings`; the category only
    exists on `igdb_metadata.age_ratings` / `ss_metadata.age_ratings`.  Manual
    entries are stored as "CATEGORY:RATING", split the way RomM's own
    AgeRatingBadges does it.
    """
    meta = rom.get("metadatum") if isinstance(rom.get("metadatum"), dict) else {}
    raw = [str(value).strip() for value in (meta.get("age_ratings") or [])
           if str(value).strip()]

    def queues(rows: Any) -> dict[str, list[dict[str, Any]]]:
        out: dict[str, list[dict[str, Any]]] = {}
        for row in rows or []:
            if not isinstance(row, dict):
                continue
            rating = str(row.get("rating") or "").strip()
            if rating:
                out.setdefault(rating, []).append(row)
        return out

    igdb = queues((rom.get("igdb_metadata") or {}).get("age_ratings"))
    ss = queues((rom.get("ss_metadata") or {}).get("age_ratings"))
    result: list[dict[str, str]] = []
    for entry in raw:
        category = ""
        rating = entry
        if ":" in entry:
            category, _, rating = (part.strip() for part in entry.partition(":"))
        else:
            row = None
            if igdb.get(entry):
                row = igdb[entry].pop(0)
            elif ss.get(entry):
                row = ss[entry].pop(0)
            if row:
                category = str(row.get("category") or "").strip()
                rating = str(row.get("rating") or entry).strip()
        result.append({"rating": rating, "category": category,
                       "label": f"{category}: {rating}" if category else rating})
    return result


def _igdb_card_rows(rows: Any) -> list[dict[str, Any]]:
    """A bounded card shape for IGDB's related/similar game lists."""
    out: list[dict[str, Any]] = []
    for item in rows or []:
        if not isinstance(item, dict):
            continue
        out.append({
            "igdb_id": int(item.get("id") or 0),
            "name": str(item.get("name") or ""),
            "slug": str(item.get("slug") or ""),
            "cover_url": str(item.get("cover_url") or ""),
        })
    return out


def _normalize_logo_tile(data: bytes) -> bytes | None:
    """Trim a platform logo's backing and fit it on a transparent 320x120 tile.

    IGDB's platform images are a mix of black-backed boxes, white-backed
    labels and wide wordmarks.  Flood-filling the corner colour turns those
    into one consistent, readable mark; dark logos are lifted so they do not
    disappear on the dark card.
    """
    if not PIL_AVAILABLE:
        return None
    try:
        image = Image.open(io.BytesIO(data)).convert("RGB")
    except Exception:
        return None
    # Work at card size: 1900px-wide IGDB art gains nothing at 288px output and
    # makes the flood fill an order of magnitude slower.
    image.thumbnail((520, 520), Image.LANCZOS)
    width, height = image.size
    if width < 8 or height < 8:
        return None
    patch = max(4, min(width, height) // 16)
    corners = [
        image.crop((0, 0, patch, patch)),
        image.crop((width - patch, 0, width, patch)),
        image.crop((0, height - patch, patch, height)),
        image.crop((width - patch, height - patch, width, height)),
    ]
    medians = [ImageStat.Stat(part).median for part in corners]
    background = tuple(int(sum(m[i] for m in medians) / len(medians)) for i in range(3))
    neutral = max(background) - min(background) <= 12
    dark = max(background) < 60
    light = min(background) > 195
    mid = 90 <= max(background) <= 175
    if not (neutral and (dark or light or mid)):
        # A coloured backdrop is part of the artwork; leave it alone.
        return None
    marker = (255, 0, 255)
    work = image.copy()
    seeds = [
        (0, 0), (width - 1, 0), (0, height - 1), (width - 1, height - 1),
        (width // 2, 0), (width // 2, height - 1), (0, height // 2), (width - 1, height // 2),
    ]
    for point in seeds:
        try:
            ImageDraw.floodfill(work, point, marker, thresh=16)
        except Exception:
            continue
    marker_img = Image.new("RGB", image.size, marker)
    difference = ImageChops.difference(work, marker_img).convert("L")
    background_mask = difference.point(lambda value: 255 if value == 0 else 0)
    alpha = ImageOps.invert(background_mask)
    if alpha.getbbox() is None or ImageStat.Stat(alpha).sum[0] < width * height * 8:
        return None
    rgba = image.convert("RGBA")
    rgba.putalpha(alpha)
    # A large interior white plate (the Arcade badge) reads as a hot square on
    # a dark card; drop it when the outside was not already white.
    if not light:
        near_white = image.convert("L").point(lambda value: 255 if value >= 228 else 0)
        white_ratio = ImageStat.Stat(near_white).sum[0] / (width * height * 255)
        if white_ratio > (0.30 if mid else 0.55):
            rgba.putalpha(ImageChops.multiply(rgba.getchannel("A"), ImageOps.invert(near_white)))
    bbox = rgba.getbbox()
    if bbox:
        rgba = rgba.crop(bbox)
    grey = rgba.convert("L")
    stats = ImageStat.Stat(grey, mask=rgba.getchannel("A"))
    mean = (stats.mean[0] / 255) if stats.count[0] else 0
    if mean and mean < 0.44:
        rgba = ImageEnhance.Brightness(rgba).enhance(min(3.4, 0.58 / mean))
    rgba.thumbnail((288, 96), Image.LANCZOS)
    tile = Image.new("RGBA", (320, 120), (0, 0, 0, 0))
    tile.alpha_composite(rgba, ((320 - rgba.width) // 2, (120 - rgba.height) // 2))
    out = io.BytesIO()
    tile.save(out, format="PNG", optimize=True)
    return out.getvalue()


def _image_type(data: bytes, declared: str = "") -> str:
    """Trust the bytes over the header: RomM serves JPEGs from .png covers."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"GIF8"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data.lstrip()[:5] in (b"<?xml", b"<svg "):
        return "image/svg+xml"
    return declared if declared.startswith("image/") else "application/octet-stream"





