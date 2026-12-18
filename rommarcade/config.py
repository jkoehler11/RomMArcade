"""Configuration, paths and server-profile handling for RomMArcade.

The config is a single JSON document written atomically.  Secrets (tokens and
passwords) live in that file with 0600 permissions and are never returned to
the browser unmasked.
"""

from __future__ import annotations

import base64
import copy
import json
import os
import re
import sys
import threading
import uuid
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit, urlunsplit

DEFAULT_PORT = 8790
CONFIG_VERSION = 2


class ConfigError(ValueError):
    """A configuration value the user can fix."""


def _xdg(env: str, fallback: str) -> str:
    value = os.environ.get(env, "").strip()
    return value or fallback


def _config_base() -> str:
    if sys.platform == "win32":
        root = os.environ.get("APPDATA") or os.path.expanduser("~")
        return os.path.join(root, "RomMArcade")
    if sys.platform == "darwin":
        return os.path.join(os.path.expanduser("~"), "Library", "Application Support", "RomMArcade")
    return os.path.join(_xdg("XDG_CONFIG_HOME", os.path.expanduser("~/.config")), "rommarcade")


def _data_base() -> str:
    if sys.platform == "win32":
        root = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or os.path.expanduser("~")
        return os.path.join(root, "RomMArcade")
    if sys.platform == "darwin":
        return os.path.join(os.path.expanduser("~"), "Library", "Application Support", "RomMArcade")
    return os.path.join(_xdg("XDG_DATA_HOME", os.path.expanduser("~/.local/share")), "rommarcade")


def config_dir() -> str:
    override = os.environ.get("ROMARCADE_HOME", "").strip()
    if override:
        return os.path.abspath(override)
    return _config_base()


def data_dir() -> str:
    override = os.environ.get("ROMARCADE_HOME", "").strip()
    if override:
        return os.path.abspath(override)
    return _data_base()


def config_path() -> str:
    return os.path.join(config_dir(), "config.json")


def state_path() -> str:
    return os.path.join(data_dir(), "state.json")


def cache_dir() -> str:
    return os.path.join(data_dir(), "cache")


def log_path() -> str:
    return os.path.join(data_dir(), "rommarcade.log")


def normalize_url(raw: str) -> str:
    """Turn anything a person might paste into a RomM base URL."""
    text = (raw or "").strip()
    if not text:
        raise ConfigError("A RomM server URL is required.")
    # `urlsplit` silently deletes tabs and newlines rather than rejecting them,
    # which would paste `http://my` and `nas:8080` into one host name.
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in text):
        raise ConfigError("The server URL can't contain control characters.")
    if not re.match(r"^[a-z][a-z0-9+.-]*://", text, re.IGNORECASE):
        host_part = text.split("/", 1)[0]
        local = (
            host_part.startswith(("localhost", "127.", "[::1]"))
            or re.match(r"^\d{1,3}(\.\d{1,3}){3}(:\d+)?$", host_part) is not None
            or host_part.endswith(".local")
        )
        text = ("http://" if local else "https://") + text
    try:
        parts = urlsplit(text)
        parts.port  # reading it is what validates a malformed or non-numeric port
    except ValueError:
        raise ConfigError("The server URL is not a valid web address.") from None
    if parts.scheme.lower() not in ("http", "https"):
        raise ConfigError("The server URL must start with http:// or https://.")
    if not parts.netloc:
        raise ConfigError("The server URL is missing a host name.")
    # Python 3.14's `urlsplit` accepts a space in the host, and the failure only
    # surfaces later as `http.client.InvalidURL` — which is not an OSError, so
    # `RomMClient` did not turn it into "server unreachable" and the route 500'd.
    # Refuse it here, where the answer is a sentence the person can act on.
    if any(ch.isspace() for ch in parts.netloc):
        raise ConfigError("The server URL can't contain spaces. Replace each space with %20.")
    # A path is concatenated onto the base URL as-is (`RomMClient.url` quotes the
    # path it is given, not the base), so a raw space there fails at request time
    # with the same untyped error.  `%20` is the working spelling.
    if any(ch.isspace() for ch in parts.path + parts.query):
        raise ConfigError("The server URL can't contain spaces. Replace each space with %20.")
    # An empty label (`http://romm..local:7676`, an everyday typo) passes
    # `urlsplit` and dies inside `idna` as `UnicodeEncodeError` before a socket
    # exists — not an OSError, so the boot route 500'd with the codec's words.
    # Refuse it here, in the same voice as the other address sentences.
    try:
        host = parts.hostname or ""
    except ValueError:
        raise ConfigError("The server URL is not a valid web address.") from None
    if any(not label for label in host.rstrip(".").split(".")):
        raise ConfigError("The server URL has an empty part in its host name.")
    path = parts.path.rstrip("/")
    if path.lower().endswith("/api"):
        path = path[:-4].rstrip("/")
    clean = urlunsplit((parts.scheme.lower(), parts.netloc, path, parts.query, ""))
    return clean.rstrip("/")


def _comparable_url(raw: str) -> str:
    """The normalised form of a stored URL, or "" when it cannot be parsed.

    A profile written before the guard existed can hold an address
    `normalize_url` refuses (`http://romm..local:7676`).  Comparing profiles
    must not raise on it: the one thing the comparison needs is that an
    unparseable address never equals a valid one (#200).
    """
    try:
        return normalize_url(raw)
    except ConfigError:
        return ""


def validate_auth(auth: Any) -> dict[str, Any]:
    if auth is None:
        return {"mode": "none"}
    if not isinstance(auth, dict):
        raise ConfigError("Authentication must be an object.")
    mode = str(auth.get("mode") or "none").strip().lower()
    if mode in ("token", "bearer", "api", "api-token"):
        token = str(auth.get("token") or "").strip()
        if not token:
            raise ConfigError("A client token is required.")
        return {"mode": "token", "token": token}
    if mode in ("password", "basic"):
        username = str(auth.get("username") or "").strip()
        password = str(auth.get("password") or "")
        if not username:
            raise ConfigError("A username is required.")
        if not password:
            raise ConfigError("A password is required.")
        return {"mode": "password", "username": username, "password": password}
    if mode == "none":
        return {"mode": "none"}
    raise ConfigError(f"Unsupported authentication mode: {mode}")


def auth_headers(auth: dict[str, Any]) -> dict[str, str]:
    mode = (auth or {}).get("mode", "none")
    if mode == "token":
        return {"Authorization": f"Bearer {auth['token']}"}
    if mode == "password":
        raw = f"{auth['username']}:{auth['password']}".encode("utf-8")
        return {"Authorization": "Basic " + base64.b64encode(raw).decode("ascii")}
    return {}


def new_server_id() -> str:
    return uuid.uuid4().hex[:12]


def _slug_list(value: Any) -> list[str]:
    """A list of platform slugs from whatever the browser sent."""
    if isinstance(value, str):
        value = [part for part in re.split(r"[,\s]+", value) if part]
    if not isinstance(value, (list, tuple)):
        return []
    out: list[str] = []
    for item in value:
        slug = str(item or "").strip().lower()
        if slug and re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", slug) and slug not in out:
            out.append(slug)
    return out


# Sections a config write may touch.  `servers`/`active_server` go through their
# own methods, and the kiosk PIN is written by the kiosk endpoints only, never by
# a plain config PUT (a write route that can set the PIN can also clear it).
CONFIG_SECTIONS = (
    "web",
    "emulation",
    "library",
    "ui",
    "launch",
    "downloads",
    "save_sync",
    "highscores",
    "lock",
    "platforms",
    "hardware",
    "controller",
)
KIOSK_SECRET_FIELDS = ("pin_salt", "pin_hash", "pin_set_at")


def default_config() -> dict[str, Any]:
    return {
        "version": CONFIG_VERSION,
        "active_server": "",
        "servers": [],
        "web": {"port": DEFAULT_PORT, "bind": "127.0.0.1", "window": {}, "pad": {"bridge": True}},
        # `platform_emulators` remembers the emulator picked for a platform
        # (`psx` -> `retroarch`).  Empty means the library's own choice.
        "emulation": {"enabled": True, "platform_emulators": {}},
        "library": {
            "mode": "",
            "root": "",
            "bios_root": "",
        },
        # `last_seen_version` is written by the boot, not by the what's-new
        # card's dismissal: a cabinet never draws the card, so a dismissal-only
        # write would leave it stale and show the changelog weeks later when the
        # operator turns Big Picture off.
        "ui": {"theme": "arcade", "sort": "name", "view": "grid", "last_seen_version": ""},
        "launch": {
            "detach": True,
            "keep_open": False,
            "display": "",
            # Per emulator, by launcher id. An emulator not named here runs
            # fullscreen: a cabinet asked for a game, not for a desktop.
            "fullscreen": {},
        },
        "downloads": {"concurrency": 2},
        "save_sync": {
            "enabled": True,
            "play_gate": True,
            "conflicts": "block",
            "states_enabled": True,
            "devices": {},
        },
        # Reading MAME's own high scores needs hi2txt; `decoder` points at the
        # operator's copy (a jar, an executable, or the folder holding either).
        # Nothing is bundled: the definitions are GPL and belong to the user.
        "highscores": {
            "enabled": True,
            "decoder": "",
            "definitions": "",
            "java": "",
            "hiscore_dat": "",
        },
        # The operator lock. `pin_salt`/`pin_hash` are written by POST
        # /api/kiosk/* only: a config PUT that could set them could also clear
        # them (the field guard in `_sanitize` enforces that).  `platforms` is a
        # visibility boundary, not a layout preference — an allowlist that is
        # *lost* reads as "everything", so it lives with the lock that owns it.
        "lock": {
            "enabled": False,
            "pin_salt": "",
            "pin_hash": "",
            "pin_set_at": "",
            "failed_attempts": 0,
            "locked_until": 0,
            "unlock_minutes": 10,
            # Go back to the platform wall after this long with no input; 0 keeps
            # the cabinet wherever it was left.
            "idle_seconds": 120,
            "platforms": [],
        },
        # Platforms this installation does not show: the device cannot run them,
        # or the operator does not want them on this screen.
        "platforms": {"hidden": []},
        "hardware": {"tier": "auto"},
        # Controller hardware profile and whether Start ends a running game.
        # `profile: auto` follows whatever pad/encoder is attached.
        "controller": {"profile": "auto", "start_exits_game": True},
    }


# Every field of the operator lock, in one place: the downgrade mirror and any
# future move enumerate from this rather than from what a person remembers.
LOCK_FIELDS = tuple(default_config()["lock"])

# What `ui.last_seen_version` becomes when a config predates the field.  A real
# version rather than a marker like "<0.20.6", because the next reader compares
# it: the what's-new card selects the entries newer than this value, and a
# string whose first component parses as NaN would silently select none for
# exactly the migrating home the card exists for.
#
# 0.20.5 is the newest release that wrote config version 1 — 0.20.6 introduced
# version 2 and this field — so it is a fact the schema records rather than a
# guess.  The cost, stated rather than hidden: a v1 file from an older 0.20.x
# build is treated as 0.20.5, so any future entry keyed to 0.20.2-0.20.5 would
# be skipped for it.  The table starts at 0.20.6, so the error is invisible
# today and stays bounded rather than compounding.
MIGRATED_SEEN_VERSION = "0.20.5"


def _migrate(data: dict[str, Any]) -> dict[str, Any]:
    """Drop sections a previous version owned and this one does not.

    A config written before EmuDeck was removed still carries its section and
    the provider choice.  Leaving them in place means the next save writes dead
    keys back to disk and a later reader mistakes them for settings that matter.
    """
    # 0.20.x called the operator lock `kiosk`; it is `lock` from version 2, and
    # the allowlist moves with it.  The stored values win over the defaults the
    # merge just laid down, so a curated cabinet stays curated: an allowlist
    # that goes missing reads as "show everything".
    legacy = data.pop("kiosk", None)
    if isinstance(legacy, dict):
        # A file that still calls the lock `kiosk` was written by a build that
        # predates `ui.last_seen_version`, and this person was here before:
        # leaving the key empty reads as "fresh install" and suppresses the
        # card the upgrade exists to show (#323).  A sentinel rather than a
        # version, because only its inequality with the running version
        # matters and a guessed number could be wrong.
        ui = data.setdefault("ui", {})
        if isinstance(ui, dict) and not ui.get("last_seen_version"):
            ui["last_seen_version"] = MIGRATED_SEEN_VERSION
        lock = data.setdefault("lock", {})
        if isinstance(lock, dict):
            # A `lock` that already holds a PIN is this version's own record: a
            # downgrade wrote its defaults into `kiosk`, and letting them win
            # would ratify an unlock on the way back up.  Fill only what the
            # lock is missing; a v1 file cannot have `lock.pin_hash`, so the
            # rule has one reading.
            established = bool(lock.get("pin_hash"))
            for key, value in legacy.items():
                if value in ("", None):
                    continue
                # A stored empty allowlist means "everything", so an empty one
                # must not overwrite a default; non-empty always wins.
                if key == "platforms" and not value:
                    continue
                if established and lock.get(key) not in ("", None, [], 0, False):
                    continue
                lock[key] = value
    data["version"] = CONFIG_VERSION
    data.pop("emudeck", None)
    emulation = data.get("emulation")
    if isinstance(emulation, dict):
        emulation.pop("provider", None)
        emulation.pop("fallback_to_emudeck", None)
    return data


def _merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for key, value in (patch or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


HARDWARE_TIERS = ("auto", "pi4", "pi5", "desktop")
WINDOW_KEYS = ("x", "y", "width", "height", "maximized", "frameless")


def _sanitize(section: str, value: dict[str, Any]) -> dict[str, Any]:
    """Keep a browser-supplied section to the shape its readers expect."""
    clean: dict[str, Any] = dict(value)
    # A config PUT may never write or clear the PIN, whatever the section is
    # called: the guard belongs to the fields, not to a name a rename can
    # change.  Without this, `PUT {"lock": {"pin_hash": …}}` lifts the lock.
    for field in KIOSK_SECRET_FIELDS:
        clean.pop(field, None)
    if section == "emulation":
        # One provider: a browser that still sends a provider choice writes a
        # dead key, and a later reader would mistake it for a setting.  The
        # per-platform emulator choices survive any other emulation save.
        clean = {"enabled": bool(clean.get("enabled", True))}
        table = value.get("platform_emulators")
        if isinstance(table, dict):
            choices: dict[str, str] = {}
            for platform, emulator in table.items():
                key = str(platform or "").strip().lower()
                chosen = str(emulator or "").strip()
                if (re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", key)
                        and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,63}", chosen)):
                    choices[key] = chosen
            if choices:
                clean["platform_emulators"] = choices
    elif section == "platforms":
        clean["hidden"] = _slug_list(clean.get("hidden"))
    elif section == "lock":
        # The secret fields are already gone: the guard above is keyed on the
        # field so a renamed section cannot carry them through.
        if "platforms" in clean:
            clean["platforms"] = _slug_list(clean.get("platforms"))
        if "enabled" in clean:
            clean["enabled"] = bool(clean.get("enabled"))
        for field, low, high in (
            ("unlock_minutes", 1, 240),
            ("failed_attempts", 0, 1000),
            ("idle_seconds", 0, 3600),
        ):
            if field in clean:
                try:
                    clean[field] = max(low, min(high, int(clean[field] or 0)))
                except (TypeError, ValueError):
                    clean.pop(field, None)
    elif section == "highscores":
        # Paths only: a decoder is a file this machine owns, and the browser
        # edits the same field an operator would.
        source = value if isinstance(value, dict) else {}
        clean = {"enabled": bool(source.get("enabled", True))}
        for field in ("decoder", "definitions", "java", "hiscore_dat"):
            clean[field] = str(source.get(field) or "").strip()[:1024]
    elif section == "hardware":
        tier = str(clean.get("tier") or "auto").strip().lower()
        clean["tier"] = tier if tier in HARDWARE_TIERS else "auto"
    elif section == "controller":
        from . import controllers as controller_profiles
        profile = str(clean.get("profile") or "auto").strip().lower()
        clean["profile"] = profile if profile in controller_profiles.PROFILE_IDS else "auto"
        clean["start_exits_game"] = bool(clean.get("start_exits_game", True))
    elif section == "launch":
        table = clean.get("fullscreen")
        if isinstance(table, dict):
            clean["fullscreen"] = {
                str(name).strip().lower(): bool(value)
                for name, value in table.items()
                if str(name).strip()
            }
    elif section == "web":
        pad = clean.get("pad")
        if isinstance(pad, dict):
            # One switch, and it defaults on: the DOM path is known-empty on the
            # engine the AppImage ships (#366), so a cabinet with the bridge off
            # has no controller at all.
            clean["pad"] = {"bridge": bool(pad.get("bridge", True))}
        window = clean.get("window")
        if isinstance(window, dict):
            kept: dict[str, Any] = {}
            for key in WINDOW_KEYS:
                if key not in window:
                    continue
                if key in ("maximized", "fullscreen", "frameless"):
                    kept[key] = bool(window[key])
                    continue
                try:
                    number = int(window[key])
                except (TypeError, ValueError):
                    continue
                if key in ("width", "height"):
                    if 480 <= number <= 10000:
                        kept[key] = number
                else:
                    kept[key] = number
            clean["window"] = kept
    return clean


class ConfigStore:
    """Thread-safe JSON configuration store.

    While the Tauri rewrite is in flight the Rust core also reads and writes
    `config.json`.  `_sync` reloads when another writer replaced the file so
    the Python sidecar does not answer from a stale copy, and `save` stamps
    what it wrote so our own write is not read back.  This bridge goes away
    with the sidecar in Phase 7 (#272).
    """

    def __init__(self, path: str | None = None):
        self._path = path or config_path()
        self._lock = threading.RLock()
        self._stamp: tuple[int, int, int] | None = None
        self._data: dict[str, Any] = {}
        self.load()

    # -- disk -------------------------------------------------------------
    def _disk_stamp(self) -> tuple[int, int, int] | None:
        try:
            info = os.stat(self._path)
        except OSError:
            return None
        return (info.st_ino, info.st_mtime_ns, info.st_size)

    def _sync(self) -> None:
        with self._lock:
            if self._disk_stamp() != self._stamp:
                self.load()

    def load(self) -> dict[str, Any]:
        with self._lock:
            stamp = self._disk_stamp()
            data = default_config()
            if os.path.exists(self._path):
                try:
                    with open(self._path, "r", encoding="utf-8") as handle:
                        stored = json.load(handle)
                    if isinstance(stored, dict):
                        data = _migrate(_merge(data, stored))
                except (OSError, json.JSONDecodeError):
                    # A corrupt file must not brick the app; keep a copy.
                    try:
                        os.replace(self._path, self._path + ".broken")
                    except OSError:
                        pass
            self._data = data
            self._stamp = stamp
            return copy.deepcopy(self._data)

    def save(self) -> None:
        with self._lock:
            directory = os.path.dirname(self._path) or "."
            os.makedirs(directory, exist_ok=True)
            os.makedirs(data_dir(), exist_ok=True)
            temp = self._path + ".tmp"
            document = dict(self._data)
            lock = document.get("lock")
            if isinstance(lock, dict):
                # Mirror the whole section under the old name for one release:
                # a downgrade reads `kiosk`, and if it finds nothing it writes
                # its defaults beside `lock`, which unlocks the cabinet while it
                # runs.  The PIN and the backoff travel too — a mirror of the
                # obvious three comes back with a clear failure counter.
                document["kiosk"] = {field: copy.deepcopy(lock.get(field)) for field in LOCK_FIELDS}
            with open(temp, "w", encoding="utf-8") as handle:
                json.dump(document, handle, indent=2, sort_keys=True)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(temp, 0o600)
            os.replace(temp, self._path)
            self._stamp = self._disk_stamp()

    # -- reads ------------------------------------------------------------
    def get(self) -> dict[str, Any]:
        with self._lock:
            self._sync()
            return copy.deepcopy(self._data)

    def active_server(self) -> dict[str, Any] | None:
        with self._lock:
            self._sync()
            active = self._data.get("active_server") or ""
            for server in self._data.get("servers", []):
                if server.get("id") == active:
                    return copy.deepcopy(server)
            return None

    def masked(self) -> dict[str, Any]:
        """The config as the browser may see it."""
        with self._lock:
            self._sync()
            data = copy.deepcopy(self._data)
        for server in data.get("servers", []):
            auth = server.get("auth") or {}
            if auth.get("mode") == "token":
                auth["token"] = _mask(auth.get("token", ""))
                auth["has_secret"] = bool((self._server_by_id(server.get("id")) or {}).get("auth", {}).get("token"))
            elif auth.get("mode") == "password":
                auth["password"] = _mask(auth.get("password", ""))
                auth["has_secret"] = bool((self._server_by_id(server.get("id")) or {}).get("auth", {}).get("password"))
            else:
                auth["has_secret"] = False
        # Keyed on the field, not on the section: a section rename must not be
        # able to disclose the PIN, and `kiosk` is about to be renamed (#278).
        for section in data.values():
            if not isinstance(section, dict):
                continue
            if not any(field in section for field in KIOSK_SECRET_FIELDS):
                continue
            # The PIN never leaves the service, not even as a mask.
            has_pin = bool(section.get("pin_hash"))
            for field in KIOSK_SECRET_FIELDS:
                section.pop(field, None)
            section["has_pin"] = has_pin
        # Both names on the wire for one release, same expiry as the save-time
        # mirror: an older bundle reads `config.kiosk`, and an absent section is
        # not an error to it.  Removed with the mirror.
        if isinstance(data.get("lock"), dict):
            data["kiosk"] = copy.deepcopy(data["lock"])
        return data

    def _server_by_id(self, server_id: str | None) -> dict[str, Any] | None:
        for server in self._data.get("servers", []):
            if server.get("id") == server_id:
                return server
        return None

    # -- writes -----------------------------------------------------------
    def add_server(
        self,
        url: str,
        auth: dict[str, Any] | None = None,
        name: str = "",
        make_active: bool = True,
        server_id: str | None = None,
    ) -> dict[str, Any]:
        clean_url = normalize_url(url)
        clean_auth = validate_auth(auth)
        with self._lock:
            self._sync()
            existing = None
            for server in self._data["servers"]:
                # A profile written before the guard existed can hold an address
                # `normalize_url` refuses; it must not make adding a working
                # server fail with the same sentence that sent the reader to
                # settings (#200).  Unparseable never equals valid.
                stored = _comparable_url(server.get("url", ""))
                if server.get("id") == server_id or (stored and stored == clean_url):
                    existing = server
                    break
            if existing is None:
                existing = {"id": server_id or new_server_id()}
                self._data["servers"].append(existing)
            existing["url"] = clean_url
            existing["auth"] = clean_auth
            existing["name"] = (name or existing.get("name") or _pretty_host(clean_url)).strip()
            existing.setdefault("added_at", _now())
            if make_active or not self._data.get("active_server"):
                self._data["active_server"] = existing["id"]
            self.save()
            return copy.deepcopy(existing)

    def update_server(self, server_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._sync()
            server = self._server_by_id(server_id)
            if server is None:
                raise ConfigError("No such server profile.")
            if "url" in patch and patch["url"] is not None:
                server["url"] = normalize_url(str(patch["url"]))
            if "name" in patch and patch["name"] is not None:
                server["name"] = str(patch["name"]).strip() or _pretty_host(server["url"])
            if patch.get("auth") is not None:
                server["auth"] = validate_auth(patch["auth"])
            if "tls_verify" in patch:
                server["tls_verify"] = bool(patch["tls_verify"])
            self.save()
            return copy.deepcopy(server)

    def remove_server(self, server_id: str) -> None:
        with self._lock:
            self._sync()
            self._data["servers"] = [s for s in self._data["servers"] if s.get("id") != server_id]
            if self._data.get("active_server") == server_id:
                self._data["active_server"] = self._data["servers"][0]["id"] if self._data["servers"] else ""
            self.save()

    def activate_server(self, server_id: str) -> dict[str, Any]:
        with self._lock:
            self._sync()
            server = self._server_by_id(server_id)
            if server is None:
                raise ConfigError("No such server profile.")
            self._data["active_server"] = server_id
            self.save()
            return copy.deepcopy(server)

    def update(self, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._sync()
            for key, value in (patch or {}).items():
                if key in CONFIG_SECTIONS and isinstance(value, dict):
                    self._data[key] = _merge(self._data.get(key, {}), _sanitize(key, value))
            self.save()
            return self.get()

    def set_save_bindings(self, rom_id: int, ids: list[str]) -> None:
        """Replace one game's save binding.

        `update()` merges sections, so it cannot remove the last entry of a table:
        an empty patch leaves the old binding in place.  Removing a binding is the
        whole point of unbinding, so it is written here instead.
        """
        with self._lock:
            self._sync()
            section = self._data.setdefault("save_sync", {})
            table = section.get("bindings")
            if not isinstance(table, dict):
                table = {}
            key = str(int(rom_id))
            values = [str(item).strip() for item in (ids or []) if str(item).strip()]
            if values:
                table[key] = values
            else:
                table.pop(key, None)
            section["bindings"] = table
            self.save()

    def set_save_refusals(self, rom_id: int, ids: list[str]) -> None:
        """Remember saves the operator took off a game, so nothing claims them again.

        An automatic claim that finds a card's own game name would otherwise undo
        the unbinding on the next panel open, which makes the button a lie.
        """
        with self._lock:
            self._sync()
            section = self._data.setdefault("save_sync", {})
            table = section.get("refused")
            if not isinstance(table, dict):
                table = {}
            key = str(int(rom_id))
            values = [str(item).strip() for item in (ids or []) if str(item).strip()]
            if values:
                table[key] = values
            else:
                table.pop(key, None)
            section["refused"] = table
            self.save()

    def set_platform_emulator(self, platform: str, emulator: str) -> dict[str, Any]:
        """Remember which emulator plays one platform.

        `update()` merges sections, so it cannot remove the last choice; the
        empty emulator here is the "automatic" answer and has to delete the key.
        """
        with self._lock:
            self._sync()
            section = self._data.setdefault("emulation", {})
            table = section.get("platform_emulators")
            if not isinstance(table, dict):
                table = {}
            key = str(platform or "").strip().lower()
            chosen = str(emulator or "").strip()
            if key:
                if chosen:
                    table[key] = chosen
                else:
                    table.pop(key, None)
            section["platform_emulators"] = table
            self.save()
            return self.get()

    def set_kiosk_secret(self, salt: str, digest: str) -> dict[str, Any]:
        """Write the PIN hash.  Only the kiosk endpoints call this."""
        with self._lock:
            self._sync()
            kiosk = self._data.setdefault("lock", {})
            kiosk["pin_salt"] = salt
            kiosk["pin_hash"] = digest
            kiosk["pin_set_at"] = _now()
            kiosk["failed_attempts"] = 0
            kiosk["locked_until"] = 0
            self.save()
            return self.get()


def _mask(secret: str) -> str:
    if not secret:
        return ""
    return "•" * min(12, max(4, len(secret) // 3))


def _pretty_host(url: str) -> str:
    parts = urlsplit(url)
    return parts.netloc or url


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class Paths:
    config: str
    state: str
    cache: str
    log: str
