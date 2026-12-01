"""Keep EmuDeck saves in step with RomM around a launch.

RomM pairs saves on ``(rom_id, slot)``: a client that sends the same slot name
for a game keeps one save in sync across machines.  RomMArcade uses
``autosave`` for the game's own save and ``autosave-<ext>`` for sidecars such
as an N64 ``.rtc`` clock file, the same convention RommDeck uses, so the two
clients meet on the same slot rather than fighting over separate ones.

Before a launch the service pulls whatever the server holds that this machine
does not, and pushes local progress that the server is missing; the emulator
is not started until the pull is in place.  After the emulator exits the save
it wrote is pushed back.  A save that changed on both sides is a conflict:
the launch stops and says so, because silently picking a winner is how a
save gets lost.

Everything here is stdlib; the HTTP shapes live in ``romm.RomMClient``.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import socket
import sys
import threading
import unicodedata
import urllib.parse
import time
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from . import CLIENT_ID, __version__
from .config import data_dir
from .emudeck import matches_rom_stem, rom_target_name
from .romm import RomMError

SLOT = "autosave"
SIDECAR_PREFIX = "autosave-"
# Extensions an emulator writes as its battery save.  When several files belong
# to one game the one from this list is the shared slot; the rest travel as
# sidecars so a clock file cannot overwrite the save itself.
MAIN_SAVE_EXTENSIONS = {
    ".srm", ".sav", ".sra", ".fla", ".eep", ".nv", ".mpk", ".mcd", ".ps2",
    ".bcr", ".bks", ".crv", ".dci", ".gci", ".raw", ".rtc.dat",
}
MAX_UPLOAD = 64 * 1024 * 1024
CLOCK_SKEW_FLUSH = 2.0


class SaveSyncError(Exception):
    """A sync that must stop the launch, with the summary the UI can show."""

    def __init__(self, message: str, summary: dict[str, Any]):
        super().__init__(message)
        self.summary = summary


class SaveSyncUnsupported(Exception):
    """The server has no save-sync API; playing stays possible."""


@dataclass
class LocalSave:
    """One local save unit: a file, or a folder the emulator writes as a save."""

    path: str
    name: str
    slot: str = ""
    is_dir: bool = False
    size: int = 0
    mtime: float = 0.0
    hash: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class SaveContext:
    """Where one game's saves live on this machine.

    ``flat`` is an EmuDeck saves folder scanned by ROM stem.  ``cemu`` is a Wii U
    title folder under Cemu's MLC: the save unit is the title directory, addressed
    by the 16-hex title id, and the server file is named after that id.
    """

    kind: str = "flat"
    root: str = ""
    stem: str = ""
    saves: list[LocalSave] = field(default_factory=list)
    reason: str = ""
    title_id: str = ""
    provider: str = "emudeck"
    # Saves this machine has for the platform that no game has claimed.  The
    # operator binds one to a game once; guessing a pairing is how a sync moves
    # the wrong file.
    bindable: list[dict[str, Any]] = field(default_factory=list)

    @property
    def supported(self) -> bool:
        return not self.reason and bool(self.root)


def _md5_bytes(data: bytes) -> str:
    return hashlib.md5(data, usedforsecurity=False).hexdigest()


def _md5_file(path: str) -> str | None:
    try:
        digest = hashlib.md5(usedforsecurity=False)
        with open(path, "rb") as handle:
            while chunk := handle.read(1024 * 1024):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def folder_hash(path: str) -> str | None:
    """Hash a save folder the way RomM hashes a save zip.

    RomM stores a folder save as a zip and hashes it as md5 of the sorted
    ``name:entry-md5`` lines, so the same folder hashes identically here and on
    the server and an unchanged upload stays a no-op.
    """
    lines: list[str] = []
    try:
        for base, _dirs, files in os.walk(path):
            for name in files:
                full = os.path.join(base, name)
                relative = os.path.relpath(full, path).replace(os.sep, "/")
                digest = _md5_file(full)
                if digest is None:
                    return None
                lines.append(f"{relative}:{digest}")
    except OSError:
        return None
    if not lines:
        return None
    lines.sort()
    return _md5_bytes("\n".join(lines).encode())


def _newest_mtime(path: str) -> float:
    try:
        if os.path.isfile(path):
            return os.path.getmtime(path)
        newest = 0.0
        for base, _dirs, files in os.walk(path):
            for name in files:
                newest = max(newest, os.path.getmtime(os.path.join(base, name)))
        return newest or os.path.getmtime(path)
    except OSError:
        return 0.0


def _size_of(path: str) -> int:
    try:
        if os.path.isfile(path):
            return os.path.getsize(path)
        total = 0
        for base, _dirs, files in os.walk(path):
            for name in files:
                total += os.path.getsize(os.path.join(base, name))
        return total
    except OSError:
        return 0


def _slot_for_extension(extension: str, slot: str = SLOT) -> str:
    cleaned = "".join(ch for ch in extension.lower().lstrip(".") if ch.isalnum() or ch in "-_")
    return f"{slot}-{cleaned or 'extra'}"


def rom_stem(rom: dict[str, Any]) -> str:
    """The name the emulator gives this game's save, without its extension."""
    return os.path.splitext(rom_target_name(rom))[0]


# EmuDeck points these emulators at their own save folders.  The per-platform
# folders beside them are not what the emulator reads, so syncing there changes
# the UI while the game still opens the old save.
FLAT_SAVE_DIRS = {
    "retroarch": os.path.join("retroarch", "saves"),
    "melonds": os.path.join("melonds", "saves"),
}
UNSUPPORTED_SAVE_LAUNCHERS = {
    "dolphin", "dolphin-emu", "primehack",
    "ryujinx", "azahar", "xenia", "xenia-emu",
    "xemu", "xemu-emu", "flycast", "duckstation", "pcsx2", "pcsx2-qt",
    "ppsspp", "rpcs3", "shadps4", "vita3k",
}


def save_root(emulation_root: str, platform_dir: str, launcher: str = "") -> str:
    if not emulation_root:
        return ""
    emulator_dir = FLAT_SAVE_DIRS.get((launcher or "").casefold())
    if emulator_dir:
        return os.path.join(emulation_root, "saves", emulator_dir)
    if not platform_dir:
        return ""
    return os.path.join(emulation_root, "saves", platform_dir)


def save_root_for(emulation_root: str, mapping: dict[str, Any]) -> str:
    return save_root(
        emulation_root,
        str(mapping.get("dir") or mapping.get("platform") or ""),
        str(mapping.get("launcher") or ""),
    )


def save_unsupported_reason(mapping: dict[str, Any]) -> str:
    launcher = str(mapping.get("launcher") or "").casefold()
    if launcher in FLAT_SAVE_DIRS or not launcher:
        return ""
    if launcher == "cemu":
        # Resolved per title by build_save_context; it has its own 'no save yet'
        # reason instead of an unsupported one.
        return ""
    if launcher in UNSUPPORTED_SAVE_LAUNCHERS:
        name = mapping.get("launcher_name") or mapping.get("launcher") or "this emulator"
        return f"Save management is not implemented for {name} yet; use the emulator's own save menu."
    return "Save management is not available for this emulator yet."


def local_saves(root: str, stem: str, slot: str = SLOT) -> list[LocalSave]:
    """Every save belonging to one game in EmuDeck's saves folder.

    Only immediate children named after the ROM are taken: memory cards and
    shared folders that serve a whole system are not this game's to sync.
    """
    if not root or not stem or not os.path.isdir(root):
        return []
    files: list[LocalSave] = []
    folders: list[LocalSave] = []
    for name in sorted(os.listdir(root)):
        lowered = name.lower()
        # Our own backups and half-written downloads are not the emulator's saves.
        if name.startswith(".") or ".pre-restore-" in lowered or lowered.endswith((".part", ".tmp", "~")):
            continue
        if not matches_rom_stem(name, stem):
            continue
        path = os.path.join(root, name)
        if os.path.isdir(path):
            folders.append(LocalSave(path=path, name=name, slot=slot, is_dir=True,
                                     size=_size_of(path), mtime=_newest_mtime(path),
                                     hash=folder_hash(path)))
        elif os.path.isfile(path):
            files.append(LocalSave(path=path, name=name, size=_size_of(path),
                                   mtime=_newest_mtime(path), hash=_md5_file(path)))
    out: list[LocalSave] = []
    main: LocalSave | None = None
    if folders and not files:
        main = folders[0]
        out.extend(folders[1:])
    elif files:
        preferred = [f for f in files if os.path.splitext(f.name)[1].lower() in MAIN_SAVE_EXTENSIONS]
        main = max(preferred or files, key=lambda f: (f.size, f.name))
        for extra in files:
            if extra is main:
                continue
            extra.slot = _slot_for_extension(os.path.splitext(extra.name)[1], slot)
            out.append(extra)
    if main is not None:
        main.slot = slot
        out.insert(0, main)
    for save in out:
        save.extra["mtime_iso"] = datetime.fromtimestamp(save.mtime, timezone.utc).isoformat()
    return out


# -- Cemu (Wii U saves) ---------------------------------------------------
#
# Cemu keeps a game's save under <mlc>/usr/save/<title-high>/<title-low>/, with
# the actual progress in its user/ subtree and a meta/ folder that names the
# title.  There is no ROM-stem filename to scan for, so the title id is resolved
# from (in order) the sync state, RomM's title_id, the names in the save metas,
# and Cemu's own launch log.

def _normalize_title(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.casefold().replace("&apos;", "'")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return " ".join(text.split())


def _normalize_title_id(value: Any) -> str:
    raw = re.sub(r"[^0-9a-fA-F]", "", str(value or "")).lower()
    if len(raw) == 16:
        return raw
    if len(raw) == 8:
        # A bare low id is the base title's save; updates and DLC have their own
        # high ids but share the base game's save data.
        return "00050000" + raw
    return ""


def _cemu_name_keys(rom: dict[str, Any]) -> set[str]:
    keys: set[str] = set()
    for value in (rom.get("name"), rom.get("fs_name_no_ext"), rom.get("fs_name"), rom.get("target_name")):
        text = str(value or "").strip()
        if not text:
            continue
        keys.add(_normalize_title(text))
        keys.add(_normalize_title(os.path.splitext(text)[0]))
    keys.discard("")
    return keys


def cemu_config_and_mlc() -> tuple[str, str]:
    """Cemu's config folder and the MLC tree that actually holds saves."""
    home = os.path.expanduser("~")
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.join(home, "AppData", "Roaming")
        local = os.environ.get("LOCALAPPDATA") or os.path.join(home, "AppData", "Local")
        config = os.path.join(base, "Cemu")
        candidates = [os.path.join(config, "mlc01"), os.path.join(local, "Cemu", "mlc01")]
    elif sys.platform == "darwin":
        config = os.path.join(home, "Library", "Application Support", "Cemu")
        candidates = [os.path.join(config, "mlc01")]
    else:
        config = os.path.join(home, ".config", "Cemu")
        candidates = [os.path.join(home, ".local", "share", "Cemu", "mlc01")]
    storage = os.path.join(home, "Emulation", "storage", "cemu")
    candidates += [os.path.join(storage, "mlc01"), storage]
    settings = os.path.join(config, "settings.xml")
    if os.path.isfile(settings):
        try:
            root = ET.parse(settings).getroot()
            node = root.find(".//mlc_path")
            value = (node.text or "").strip() if node is not None else ""
            if value:
                value = os.path.expanduser(value)
                candidates.insert(
                    0,
                    value if os.path.isdir(os.path.join(value, "usr")) else os.path.join(value, "mlc01"),
                )
        except (ET.ParseError, OSError):
            pass
    for candidate in candidates:
        if os.path.isdir(os.path.join(candidate, "usr", "save")):
            return config, candidate
    for candidate in candidates:
        if os.path.isdir(candidate):
            return config, candidate
    return config, candidates[0] if candidates else ""


def _cemu_meta(path: str) -> tuple[str, list[str]]:
    """The title id and display names from a save's meta/meta.xml."""
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError):
        return "", []
    title_id = _normalize_title_id(root.findtext("title_id") or "")
    names = []
    for tag in ("longname_en", "shortname_en", "longname_ja", "shortname_ja"):
        value = (root.findtext(tag) or "").strip()
        if value:
            names.append(value)
    return title_id, names


def cemu_save_titles(mlc: str) -> list[tuple[str, list[str]]]:
    """Every save title Cemu has a folder for: (title id, display names)."""
    base = os.path.join(mlc, "usr", "save")
    out: list[tuple[str, list[str]]] = []
    try:
        highs = sorted(os.listdir(base))
    except OSError:
        return out
    for high in highs:
        if not re.fullmatch(r"[0-9a-fA-F]{8}", high):
            continue
        high_dir = os.path.join(base, high)
        try:
            lows = sorted(os.listdir(high_dir))
        except OSError:
            continue
        for low in lows:
            if not re.fullmatch(r"[0-9a-fA-F]{8}", low):
                continue
            meta = os.path.join(high_dir, low, "meta", "meta.xml")
            if not os.path.isfile(meta):
                continue
            title_id, names = _cemu_meta(meta)
            out.append((title_id or (high + low).lower(), names))
    return out


def _cemu_log_title(config: str, mlc: str, rom: dict[str, Any]) -> str:
    """Recover the title id Cemu logged for this ROM on an earlier launch."""
    keys = _cemu_name_keys(rom)
    if not keys:
        return ""
    candidates = [
        os.path.join(os.path.dirname(mlc), "log.txt"),
        os.path.join(config, "log.txt"),
        os.path.join(os.path.expanduser("~"), ".local", "share", "Cemu", "log.txt"),
    ]
    path = next((entry for entry in candidates if os.path.isfile(entry)), "")
    if not path:
        return ""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            lines = handle.readlines()[-500:]
    except OSError:
        return ""
    base = ""
    for line in lines:
        match = re.search(r"Base:\s*(.+?)(?:\s*\[[A-Z0-9]+\])?\s*$", line)
        if match:
            base = match.group(1).strip()
            continue
        match = re.search(r"TitleId:\s*([0-9a-fA-F]{8}-[0-9a-fA-F]{8})", line)
        if match and base:
            stem = os.path.splitext(os.path.basename(base))[0]
            if _normalize_title(stem) in keys:
                return _normalize_title_id(match.group(1))
            base = ""
    return ""


def _cemu_context(rom: dict[str, Any], slot: str, title_hint: str = "") -> SaveContext:
    config, mlc = cemu_config_and_mlc()
    if not mlc or not os.path.isdir(os.path.join(mlc, "usr", "save")):
        return SaveContext(kind="cemu", reason="Cemu's MLC save folder was not found on this machine.")
    title_id = _normalize_title_id(title_hint) or _normalize_title_id(rom.get("title_id"))
    if not title_id:
        keys = _cemu_name_keys(rom)
        for candidate, names in cemu_save_titles(mlc):
            if any(_normalize_title(name) in keys for name in names):
                title_id = candidate
                break
    if not title_id:
        title_id = _cemu_log_title(config, mlc, rom)
    if not title_id:
        return SaveContext(
            kind="cemu",
            reason=(
                "Cemu has not created a save for this game yet. Play it once and "
                "save sync will follow the folder Cemu writes."
            ),
        )
    high, low = title_id[:8], title_id[8:]
    # The progress lives in the title's user/ subtree; meta/ describes the title
    # and is not part of the save, so syncing user/ keeps the folder hash equal to
    # the zip RomM stores.
    title_dir = os.path.join(mlc, "usr", "save", high, low)
    saves = [save for save in local_saves(title_dir, "user", slot) if save.hash]
    for save in saves:
        if save.is_dir:
            # Server versions and the Saves panel name the unit after the title.
            save.name = f"{high}-{low}"
    return SaveContext(kind="cemu", root=title_dir, stem="user", saves=saves, title_id=title_id)


def build_save_context(rom: dict[str, Any], mapping: dict[str, Any], emulation_root: str,
                       slot: str = SLOT, title_hint: str = "") -> SaveContext:
    launcher = str(mapping.get("launcher") or "").casefold()
    if launcher == "cemu":
        return _cemu_context(rom, slot, title_hint)
    unsupported = save_unsupported_reason(mapping)
    if unsupported:
        return SaveContext(reason=unsupported)
    root = save_root_for(emulation_root, mapping)
    stem = rom_stem(rom)
    if not root or not stem:
        return SaveContext(root=root, stem=stem,
                           reason="No save folder is known for this platform.")
    return SaveContext(root=root, stem=stem, saves=local_saves(root, stem, slot))


# Kinds EmuLibrary reports that hold save data for a game. `state` is a save
# state, `config` is emulator configuration and neither belongs in RomM's saves.
LIBRARY_SAVE_KINDS = ("save", "memory_card")


def _artifact_mtime(artifact: dict[str, Any]) -> float:
    raw = str(artifact.get("mtime") or "")
    if not raw:
        return 0.0
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _artifact_local_save(artifact: dict[str, Any], slot: str) -> LocalSave:
    path = str(artifact.get("path") or "")
    name = str(artifact.get("filename") or os.path.basename(path))
    return LocalSave(
        path=path,
        name=name,
        slot=_slot_for_extension(name, slot),
        is_dir=bool(artifact.get("is_dir")),
        size=int(artifact.get("size_bytes") or 0),
        mtime=_artifact_mtime(artifact),
        hash=artifact.get("sha256") or None,
        extra={
            "artifact_id": artifact.get("id"),
            "emulator": artifact.get("emulator"),
            "format": artifact.get("format"),
            "rom_key": artifact.get("rom_key"),
        },
    )


def build_library_save_context(rom: dict[str, Any], artifacts: list[dict[str, Any]],
                               slot: str = SLOT, binding: list[str] | tuple[str, ...] = ()) -> SaveContext:
    """This game's saves as the catalogue describes them, not as EmuDeck names them.

    Two ways to decide which artifacts are this game's:

    * an explicit binding, written by an operator once ("this VMU is that game");
    * the name stem, which is exactly how a RetroArch-family save is named
      (`Breath of Fire (USA).srm`).

    Anything else is offered back as `bindable` rather than guessed: a Dreamcast
    VMU is named after a product code, a PSP save after a disc id, and pairing the
    wrong one silently would move save data between games.
    """
    stem = rom_stem(rom)
    usable = [item for item in artifacts if item.get("kind") in LIBRARY_SAVE_KINDS]
    wanted = {str(value) for value in (binding or []) if str(value)}
    if wanted:
        chosen = [item for item in usable if str(item.get("id")) in wanted]
        claimed = set(wanted)
    else:
        chosen = [item for item in usable if matches_rom_stem(str(item.get("rom_key") or ""), stem)]
        claimed = {str(item.get("id")) for item in chosen}
    saves = [_artifact_local_save(item, slot) for item in chosen]
    # One save is the game's own (the shared slot); the rest are sidecars, exactly
    # as the EmuDeck path decides it: a known save extension wins, the biggest among
    # equals, and a folder beats files when it is the only unit.
    if saves:
        preferred = [save for save in saves
                     if os.path.splitext(save.name)[1].lower() in MAIN_SAVE_EXTENSIONS]
        directories = [save for save in saves if save.is_dir]
        if directories and not [save for save in saves if not save.is_dir]:
            main = directories[0]
        else:
            main = max(preferred or [save for save in saves if not save.is_dir] or saves,
                       key=lambda save: (save.size, save.name))
        for save in saves:
            if save is main:
                save.slot = slot
            elif save.slot == slot:
                save.slot = _slot_for_extension(os.path.splitext(save.name)[1], slot)
        saves.remove(main)
        saves.insert(0, main)
        for save in saves:
            save.extra["mtime_iso"] = datetime.fromtimestamp(
                save.mtime, timezone.utc).isoformat() if save.mtime else ""
    root = os.path.dirname(saves[0].path) if saves else ""
    if not root:
        # Prefer a folder that belongs to this platform over one shared by every
        # platform: "where this game's saves live" is not RetroArch's global folder.
        ordered = sorted(usable, key=lambda item: item.get("platform_scope") != "specific")
        for item in ordered:
            path = str(item.get("path") or "")
            if path:
                root = path if item.get("is_dir") else os.path.dirname(path)
                break
    reason = "" if usable else "The catalogue knows no save folder for this platform."
    bindable = [
        {
            "id": item.get("id"),
            "name": item.get("filename") or os.path.basename(str(item.get("path") or "")),
            "emulator": item.get("emulator_name") or item.get("emulator") or "",
            "format": item.get("format") or "",
            "size": int(item.get("size_bytes") or 0),
            "path": item.get("path") or "",
            "title_id": item.get("title_id") or "",
        }
        for item in usable
        if str(item.get("id")) not in claimed
        # RetroArch keeps every system's save in one directory, so a file there
        # cannot be offered as "this platform's save" — it would list the NES
        # saves under Dreamcast. Those still match by name.
        and item.get("platform_scope") != "shared"
    ]
    title_id = ""
    for item in chosen:
        if item.get("title_id"):
            title_id = str(item["title_id"])
            break
    return SaveContext(kind="library", root=root, stem=stem, saves=saves, reason=reason,
                       title_id=title_id, provider="emulibrary", bindable=bindable)


def _never_library() -> bool:
    return False


class LibrarySaves:
    """EmuLibrary's saves for a platform, with this installation's bindings applied."""

    def __init__(self, service, config, log, ttl: float = 5.0):
        self.service = service
        self.config = config
        self.log = log
        self.ttl = ttl
        self._cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}
        self._lock = threading.RLock()

    def invalidate(self) -> None:
        with self._lock:
            self._cache.clear()

    def artifacts(self, platform: str) -> list[dict[str, Any]]:
        platform = str(platform or "").strip().lower()
        if not platform:
            return []
        now = time.time()
        with self._lock:
            hit = self._cache.get(platform)
            if hit and now - hit[0] < self.ttl:
                return hit[1]
        try:
            payload = self.service.saves(platform, checksum=True) or {}
            items = [item for item in (payload.get("saves") or []) if isinstance(item, dict)]
        except Exception as exc:  # noqa: BLE001 - a library miss is not a crash
            self.log(f"save sync: EmuLibrary saves for {platform} failed: {exc}")
            items = []
        with self._lock:
            self._cache[platform] = (now, items)
        return items

    def bindings(self, rom_id: int) -> list[str]:
        section = (self.config.get().get("save_sync") or {})
        table = section.get("bindings") if isinstance(section.get("bindings"), dict) else {}
        value = table.get(str(int(rom_id))) or []
        return [str(item) for item in value if str(item)] if isinstance(value, list) else []

    def context(self, rom: dict[str, Any], slot: str = SLOT) -> SaveContext:
        platform = str(rom.get("platform_fs_slug") or rom.get("platform_slug") or "")
        return build_library_save_context(
            rom, self.artifacts(platform), slot=slot, binding=self.bindings(int(rom["id"])),
        )


class SyncState:
    """What this machine last agreed with the server, per server/ROM/slot."""

    def __init__(self, path: str | None = None):
        self._path = path or os.path.join(data_dir(), "save-sync.json")
        self._lock = threading.RLock()
        self._data: dict[str, Any] = {"version": 1, "saves": {}, "slots": {}, "titles": {}}
        self._load()

    def _load(self) -> None:
        try:
            with open(self._path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
            if isinstance(data, dict) and isinstance(data.get("saves"), dict):
                self._data = {
                    "version": 1,
                    "saves": data["saves"],
                    "slots": data.get("slots") if isinstance(data.get("slots"), dict) else {},
                    "titles": data.get("titles") if isinstance(data.get("titles"), dict) else {},
                }
        except (OSError, json.JSONDecodeError):
            pass

    def _save(self) -> None:
        os.makedirs(os.path.dirname(self._path) or ".", exist_ok=True)
        temp = self._path + ".tmp"
        with open(temp, "w", encoding="utf-8") as handle:
            json.dump(self._data, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(temp, self._path)

    def get(self, key: str) -> dict[str, Any] | None:
        with self._lock:
            entry = self._data["saves"].get(key)
            return dict(entry) if isinstance(entry, dict) else None

    def put(self, key: str, record: dict[str, Any]) -> None:
        with self._lock:
            self._data["saves"][key] = record
            self._save()

    def drop(self, key: str) -> None:
        with self._lock:
            if self._data["saves"].pop(key, None) is not None:
                self._save()

    def title_for(self, key: str) -> str:
        with self._lock:
            return str(self._data.get("titles", {}).get(key) or "")

    def set_title(self, key: str, title_id: str) -> None:
        with self._lock:
            titles = self._data.setdefault("titles", {})
            if title_id:
                titles[key] = title_id
            else:
                titles.pop(key, None)
            self._save()

    def slot_for(self, key: str) -> str:
        with self._lock:
            return str(self._data["slots"].get(key) or "")

    def set_slot(self, key: str, slot: str) -> None:
        with self._lock:
            if slot:
                self._data["slots"][key] = slot
            else:
                self._data["slots"].pop(key, None)
            self._save()


class SaveSyncService:
    """RomM save sync for one RomMArcade installation."""

    def __init__(self, config, log, client_device_identifier: str = ""):
        self.config = config
        self.log = log
        self.client_device_identifier = client_device_identifier or ""
        self.state = SyncState()
        # Set by the server when EmuLibrary is the provider: it knows where each
        # emulator keeps its saves, which EmuDeck's folders cannot say.
        self.library: "LibrarySaves | None" = None
        self.library_active: "Callable[[], bool]" = _never_library
        self._lock = threading.RLock()
        self._last: dict[str, Any] = {}
        self._unsupported: set[str] = set()

    # -- settings ---------------------------------------------------------
    def settings(self) -> dict[str, Any]:
        section = self.config.get().get("save_sync") or {}
        return {
            "enabled": bool(section.get("enabled", True)),
            "play_gate": bool(section.get("play_gate", True)),
            "conflicts": str(section.get("conflicts") or "block").lower(),
            "devices": section.get("devices") or {},
        }

    def snapshot(self) -> dict[str, Any]:
        settings = self.settings()
        return {
            "enabled": settings["enabled"],
            "play_gate": settings["play_gate"],
            "conflicts": settings["conflicts"],
            "last": dict(self._last),
        }

    # -- identity ---------------------------------------------------------
    def _server_key(self, server: dict[str, Any] | None) -> str:
        return str((server or {}).get("id") or (server or {}).get("url") or "")

    def _store_identity(self, server: dict[str, Any] | None, record: dict[str, Any]) -> None:
        key = self._server_key(server)
        if not key:
            return
        self.config.update({"save_sync": {"devices": {key: record}}})

    def identity(self, client, server: dict[str, Any] | None) -> dict[str, Any]:
        """The device this install syncs as.

        A paired (device-bound) token needs no id: the server infers the device
        from the token.  A personal token answers 400 and gets a device of its
        own, remembered in config so later launches stay cheap.
        """
        settings = self.settings()
        key = self._server_key(server)
        record = (settings.get("devices") or {}).get(key)
        if isinstance(record, dict) and (record.get("mode") == "token" or record.get("device_id")):
            return record
        try:
            client.sync_negotiate({"saves": [], "rom_ids": []})
        except RomMError as exc:
            detail = _detail_text(exc)
            if exc.status == 400 and "device_id" in detail:
                device_id = self._register_device(client)
                record = {"mode": "explicit", "device_id": device_id}
            elif _unsupported_error(exc):
                raise SaveSyncUnsupported() from None
            else:
                raise
        else:
            record = {"mode": "token", "device_id": ""}
        self._store_identity(server, record)
        return record

    def _register_device(self, client) -> str:
        payload = {
            "name": socket.gethostname(),
            "platform": _platform_name(),
            "client": CLIENT_ID,
            "client_version": __version__,
            "sync_mode": "api",
            "allow_existing": True,
        }
        if self.client_device_identifier:
            payload["client_device_identifier"] = self.client_device_identifier
        data = client.register_device(payload)
        device_id = str((data or {}).get("device_id") or (data or {}).get("id") or "")
        if not device_id:
            raise SaveSyncError(
                "The RomM server did not name the device it registered for save sync.",
                {"enabled": True, "status": "error"},
            )
        self.log(f"save sync: registered device {device_id} on RomM")
        return device_id

    # -- sync -------------------------------------------------------------
    def before_play(self, rom: dict[str, Any], mapping: dict[str, Any],
                    emulation_root: str, client, server: dict[str, Any] | None) -> dict[str, Any]:
        """Bring the game's saves in step before the emulator starts."""
        settings = self.settings()
        summary: dict[str, Any] = {
            "enabled": settings["enabled"],
            "status": "skipped",
            "downloaded": 0,
            "uploaded": 0,
            "conflicts": 0,
            "failed": 0,
            "skipped": 0,
            "items": [],
        }
        if not settings["enabled"]:
            return summary
        server_key = self._server_key(server)
        if server_key in self._unsupported:
            summary["status"] = "unsupported"
            summary["reason"] = "This RomM server has no save-sync API."
            return summary
        active_slot = self.active_slot(server_key, int(rom["id"]))
        summary["slot"] = active_slot
        context = self.save_context(server_key, rom, mapping, emulation_root, active_slot)
        if context.reason:
            summary["status"] = "unsupported"
            summary["reason"] = context.reason
            return summary
        root = context.root
        stem = context.stem
        if not root:
            summary["reason"] = "No save folder is known for this platform."
            return summary
        with self._lock:
            try:
                saves = context.saves
                summary["root"] = root
                try:
                    identity = self.identity(client, server)
                except SaveSyncUnsupported:
                    self._unsupported.add(server_key)
                    summary["status"] = "unsupported"
                    summary["reason"] = "This RomM server has no save-sync API."
                    return summary
                summary["device"] = identity.get("device_id") or "token"
                payload: dict[str, Any] = {
                    "saves": [_client_state(rom, save) for save in saves],
                    "rom_ids": [int(rom["id"])],
                }
                if identity.get("device_id"):
                    payload["device_id"] = identity["device_id"]
                try:
                    negotiated = client.sync_negotiate(payload)
                except RomMError as exc:
                    if _unsupported_error(exc):
                        self._unsupported.add(server_key)
                        summary["status"] = "unsupported"
                        summary["reason"] = "This RomM server has no save-sync API."
                        return summary
                    raise
                operations = [
                    op for op in (negotiated or {}).get("operations") or []
                    if int(op.get("rom_id") or 0) == int(rom["id"])
                ]
                os.makedirs(root, exist_ok=True)
                plan = self._plan(saves, operations, server_key, int(rom["id"]), active_slot)
                downloads = [item for item in plan if item["do"] == "download"]
                uploads = [item for item in plan if item["do"] == "upload"]
                conflicts = [item for item in plan if item["do"] == "conflict"]

                if conflicts:
                    summary["conflicts"] = len(conflicts)
                    summary["items"] = [_item_public(item) for item in plan]
                    summary["status"] = "conflict"
                    summary["reason"] = conflicts[0].get("reason") or ""
                    message = (
                        f"Your save for {rom.get('name') or 'this game'} changed here and on the server. "
                        "Open RomM to choose which copy to keep, then play again."
                    )
                    self.log(f"save sync: conflict for rom {rom['id']} ({conflicts[0].get('slot')})")
                    if settings["play_gate"]:
                        raise SaveSyncError(message, summary)

                for item in downloads:
                    try:
                        self._download(client, server_key, int(rom["id"]), item, identity, root, stem)
                        summary["downloaded"] += 1
                        summary["items"].append(_item_public(item))
                    except (RomMError, OSError, zipfile.BadZipFile) as exc:
                        summary["failed"] += 1
                        summary["status"] = "error"
                        summary["reason"] = f"Could not restore the server save: {exc}"
                        self.log(f"save sync: download failed for rom {rom['id']}: {exc}")
                        if settings["play_gate"]:
                            raise SaveSyncError(
                                f"{rom.get('name') or 'This game'}'s save could not be restored from RomM ({exc}). "
                                "The emulator was not started.",
                                summary,
                            ) from None
                for item in uploads:
                    try:
                        self._upload(client, server_key, int(rom["id"]), item, identity, mapping,
                                     overwrite=bool(item.get("overwrite")))
                        summary["uploaded"] += 1
                        summary["items"].append(_item_public(item))
                    except RomMError as exc:
                        if exc.status == 409:
                            summary["conflicts"] += 1
                            summary["status"] = "conflict"
                            summary["reason"] = "The server copy changed while syncing."
                            self.log(f"save sync: upload conflict for rom {rom['id']}")
                            if settings["play_gate"]:
                                raise SaveSyncError(
                                    f"{rom.get('name') or 'This game'}'s save changed on the server while syncing. "
                                    "Open RomM to choose which copy to keep, then play again.",
                                    summary,
                                ) from None
                        else:
                            summary["failed"] += 1
                            summary["reason"] = f"The local save could not be uploaded: {exc}"
                            self.log(f"save sync: upload failed for rom {rom['id']}: {exc}")
                summary["skipped"] = sum(1 for item in plan if item["do"] in ("skip", "noop"))
                if summary["status"] not in ("conflict", "error"):
                    summary["status"] = "synced"
                self._last = summary
                return summary
            except SaveSyncError:
                raise
            except RomMError as exc:
                summary["status"] = "error"
                summary["reason"] = str(exc)
                self._last = summary
                self.log(f"save sync: rom {rom.get('id')} failed: {exc}")
                if settings["play_gate"]:
                    raise SaveSyncError(
                        f"Saves did not sync ({exc}). The emulator was not started.",
                        summary,
                    ) from None
                return summary

    def after_play(self, rom: dict[str, Any], mapping: dict[str, Any],
                   emulation_root: str, client, server: dict[str, Any] | None) -> dict[str, Any]:
        """Push what the emulator wrote once it has exited."""
        settings = self.settings()
        summary: dict[str, Any] = {"enabled": settings["enabled"], "status": "skipped",
                                   "uploaded": 0, "failed": 0, "items": []}
        if not settings["enabled"]:
            return summary
        server_key = self._server_key(server)
        if server_key in self._unsupported:
            return summary
        active_slot = self.active_slot(server_key, int(rom["id"]))
        context = self.save_context(server_key, rom, mapping, emulation_root, active_slot)
        if context.reason or not context.root:
            summary["status"] = "unsupported"
            summary["reason"] = context.reason
            return summary
        with self._lock:
            try:
                try:
                    identity = self.identity(client, server)
                except SaveSyncUnsupported:
                    self._unsupported.add(server_key)
                    summary["status"] = "unsupported"
                    return summary
                summary["device"] = identity.get("device_id") or "token"
                for save in context.saves:
                    record = self.state.get(f"{server_key}|{int(rom['id'])}|{save.slot}")
                    if save.hash and record and (record.get("local_hash") or "") == save.hash:
                        # The emulator closed without touching this save.
                        summary["skipped"] = summary.get("skipped", 0) + 1
                        continue
                    item = {"do": "upload", "slot": save.slot, "local": save, "reason": "played"}
                    try:
                        self._push(client, server_key, int(rom["id"]), item, identity, mapping)
                        summary["uploaded"] += 1
                        summary["items"].append(_item_public(item))
                    except RomMError as exc:
                        if exc.status == 413:
                            summary["skipped"] = summary.get("skipped", 0) + 1
                            continue
                        summary["failed"] += 1
                        self.log(f"save sync: post-play upload failed for rom {rom['id']}: {exc}")
                summary["status"] = "synced"
            except RomMError as exc:
                summary["status"] = "error"
                summary["reason"] = str(exc)
                self.log(f"save sync: post-play sync for rom {rom.get('id')} failed: {exc}")
            self._last = summary
            return summary

    # -- management -------------------------------------------------------
    def active_slot(self, server_key: str, rom_id: int) -> str:
        slot = self.state.slot_for(f"{server_key}|{rom_id}")
        return slot or SLOT

    def _bound(self, rom: dict[str, Any]) -> list[dict[str, Any]]:
        """The artifacts an operator bound to this game, if the library is active."""
        if self.library is None or not self.library_active():
            return []
        ids = set(self.library.bindings(int(rom["id"])))
        if not ids:
            return []
        platform = str(rom.get("platform_fs_slug") or rom.get("platform_slug") or "")
        return [item for item in self.library.artifacts(platform) if str(item.get("id")) in ids]

    def unsupported(self, mapping: dict[str, Any]) -> str:
        """Why this game cannot sync, or "" when it can.

        `save_unsupported_reason` is EmuDeck's rule about EmuDeck's folders; it has
        nothing to say about a catalogue that knows each emulator's save path.
        """
        if self.library is not None and self.library_active():
            return ""
        return save_unsupported_reason(mapping)

    def save_context(self, server_key: str, rom: dict[str, Any], mapping: dict[str, Any],
                     emulation_root: str, slot: str = SLOT) -> SaveContext:
        """Where this game's saves live, remembering a resolved Cemu title id."""
        rom_id = int(rom["id"])
        key = f"{server_key}|{rom_id}"
        if self.library is not None and self.library_active():
            return self.library.context(rom, slot)
        hint = self.state.title_for(key)
        context = build_save_context(rom, mapping, emulation_root, slot, title_hint=hint)
        if context.title_id and context.title_id != hint:
            self.state.set_title(key, context.title_id)
        return context

    def set_active_slot(self, server: dict[str, Any] | None, rom_id: int, slot: str) -> str:
        cleaned = _clean_slot(slot)
        if not cleaned:
            raise SaveSyncError("A sync slot needs a name made of letters, digits, dots, dashes or underscores.",
                                {"status": "error"})
        self.state.set_slot(f"{self._server_key(server)}|{int(rom_id)}", cleaned)
        self.log(f"save sync: rom {rom_id} syncs slot {cleaned}")
        return cleaned

    def create_slot(self, rom: dict[str, Any], mapping: dict[str, Any], emulation_root: str,
                    client, server: dict[str, Any] | None, slot: str,
                    seed: bool = True) -> dict[str, Any]:
        """Make a named sync slot for this game, optionally holding the local save.

        RomM has no empty slot: a slot exists as soon as it holds a version, so
        seeding copies the save on this machine into it.  Without a local save
        the slot is remembered here and gets its first version on the next play.
        """
        server_key = self._server_key(server)
        rom_id = int(rom["id"])
        cleaned = _clean_slot(slot)
        if not cleaned:
            raise SaveSyncError(
                "A slot name needs letters, digits, dots, dashes or underscores.",
                {"status": "error"},
            )
        unsupported = self.unsupported(mapping)
        if unsupported:
            raise SaveSyncError(unsupported, {"status": "unsupported"})
        self.state.set_slot(f"{server_key}|{rom_id}", cleaned)
        context = self.save_context(server_key, rom, mapping, emulation_root, cleaned)
        if context.reason:
            raise SaveSyncError(context.reason, {"status": "unsupported"})
        local = context.saves
        result: dict[str, Any] = {"slot": cleaned, "seeded": False, "file": ""}
        if seed and local:
            identity = self.identity(client, server)
            item = {"do": "upload", "slot": cleaned, "local": local[0], "reason": "slot created"}
            self._push(client, server_key, rom_id, item, identity, mapping)
            result.update({"seeded": True, "file": local[0].name,
                           "save_id": item.get("save_id")})
        self.log(f"save sync: rom {rom_id} created slot {cleaned}"
                 + (" (seeded from this machine)" if result["seeded"] else ""))
        return result

    def saves_for(self, rom: dict[str, Any], mapping: dict[str, Any],
                  emulation_root: str, client, server: dict[str, Any] | None) -> dict[str, Any]:
        """Server saves (every version), local saves and the active slot."""
        settings = self.settings()
        server_key = self._server_key(server)
        rom_id = int(rom["id"])
        slot = self.active_slot(server_key, rom_id)
        context = self.save_context(server_key, rom, mapping, emulation_root, slot)
        out: dict[str, Any] = {
            "rom_id": rom_id,
            "slot": slot,
            "provider": context.provider,
            "binding": [str(item.get("id")) for item in self._bound(rom)],
            # Saves on this machine that no game has claimed: the operator binds
            # one, because pairing a product code to a ROM by name would be a guess.
            "bindable": list(context.bindable),
            "supported": context.supported,
            "sync": self.snapshot(),
            "server": [],
            "slots": [],
            "local": [],
            "playing": "",
            "root": context.root,
            "title_id": context.title_id,
        }
        if context.reason:
            out["reason"] = context.reason
            return out
        local = context.saves
        main = local[0] if local else None
        out["playing"] = main.name if main else ""
        out["local"] = [
            {
                "name": save.name,
                "slot": save.slot,
                "size": save.size,
                "mtime": save.extra.get("mtime_iso") or "",
                "hash": save.hash or "",
                "dir": save.is_dir,
                "main": save is main,
                "path": save.path,
            }
            for save in local
        ]
        try:
            identity = self.identity(client, server)
            out["device"] = identity.get("device_id") or "token"
            rows = client.saves(rom_id=rom_id) or []
        except SaveSyncUnsupported:
            self._unsupported.add(server_key)
            out["supported"] = False
            out["reason"] = "This RomM server has no save-sync API."
            return out
        except RomMError as exc:
            if _unsupported_error(exc):
                self._unsupported.add(server_key)
                out["supported"] = False
                out["reason"] = "This RomM server has no save-sync API."
                return out
            raise
        rows = sorted(rows, key=lambda row: str(row.get("updated_at") or ""), reverse=True)
        newest: dict[str, Any] = {}
        for row in rows:
            key = row.get("slot")
            if key and key not in newest:
                newest[key] = row.get("id")
        synced = False
        for row in rows:
            item = _save_public(row)
            item["current"] = bool(row.get("slot")) and newest.get(row.get("slot")) == row.get("id")
            item["matches_local"] = bool(main and main.hash and row.get("content_hash") == main.hash)
            if item["current"] and (row.get("slot") or None) == (slot or None) and item["matches_local"]:
                synced = True
            out["server"].append(item)
        out["synced"] = synced
        slots: dict[str, dict[str, Any]] = {}
        for row in rows:
            key = str(row.get("slot") or "")
            entry = slots.setdefault(key, {"slot": row.get("slot"), "count": 0, "latest": None})
            entry["count"] += 1
            if entry["latest"] is None:
                entry["latest"] = row.get("id")
        out["slots"] = sorted(slots.values(), key=lambda entry: (entry["slot"] is None, entry["slot"] or ""))
        return out

    def _slot_head_matches(self, client, rom_id: int, slot: str,
                           content_hash: str | None) -> bool:
        """Whether the slot's newest save already holds exactly these bytes.

        RomM stores a new save version per upload unless the file name and
        hashes line up, so a promote that changes nothing still leaves a
        duplicate in the list.
        """
        if not content_hash:
            return False
        try:
            rows = client.saves(rom_id=int(rom_id)) or []
        except RomMError:
            return False
        head: dict[str, Any] | None = None
        for row in rows:
            if (row.get("slot") or None) != (slot or None):
                continue
            if head is None or str(row.get("updated_at") or "") > str(head.get("updated_at") or ""):
                head = row
        return bool(head) and str(head.get("content_hash") or "") == str(content_hash)

    def restore_save(self, rom: dict[str, Any], mapping: dict[str, Any], emulation_root: str,
                     client, server: dict[str, Any] | None, save_id: int) -> dict[str, Any]:
        """Write one server save here and make it this game's synced save."""
        server_key = self._server_key(server)
        rom_id = int(rom["id"])
        slot = self.active_slot(server_key, rom_id)
        context = self.save_context(server_key, rom, mapping, emulation_root, slot)
        if context.reason:
            raise SaveSyncError(context.reason, {"status": "unsupported"})
        root = context.root
        stem = context.stem
        if not root or not stem:
            raise SaveSyncError("No save folder is known for this platform.", {"status": "error"})
        os.makedirs(root, exist_ok=True)
        _tidy_legacy_backups(root, stem)
        save = client.save(int(save_id)) or {}
        if int(save.get("rom_id") or 0) != rom_id:
            raise SaveSyncError("That save belongs to a different game.", {"status": "error"})
        identity = self.identity(client, server)
        response = client.open_save_content(
            int(save_id), device_id=identity.get("device_id") or "", optimistic=False
        )
        try:
            content = response.read(MAX_UPLOAD + 1)
            content_type = (response.headers.get("Content-Type") or "").lower()
        finally:
            response.close()
        if len(content) > MAX_UPLOAD:
            raise SaveSyncError("That save is larger than RomMArcade will restore.", {"status": "error"})
        extension = os.path.splitext(str(save.get("file_name") or ""))[1]
        backup = ""
        if content[:4] == b"PK\x03\x04" or "zip" in content_type:
            target_dir = os.path.join(root, stem)
            if os.path.isdir(target_dir):
                backup = _backup_path(target_dir)
                import shutil

                shutil.rmtree(target_dir, ignore_errors=True)
            _extract_zip(content, target_dir)
            name = (f"{context.title_id[:8]}-{context.title_id[8:]}"
                    if context.kind == "cemu" else os.path.basename(target_dir))
            local = LocalSave(path=target_dir, name=name, slot=slot,
                              is_dir=True, size=_size_of(target_dir), mtime=_newest_mtime(target_dir),
                              hash=folder_hash(target_dir))
        else:
            if context.kind == "cemu":
                raise SaveSyncError(
                    "That server save is a single file; Cemu saves are folders.",
                    {"status": "error"},
                )
            if not extension:
                extension = "." + slot[len(SIDECAR_PREFIX):] if slot.startswith(SIDECAR_PREFIX) else ".srm"
            target = os.path.join(root, stem + extension)
            if os.path.exists(target):
                backup = _backup_path(target)
            _write_atomic(target, content)
            try:
                stamp = _parse_time(save.get("updated_at"))
                if stamp > 0:
                    os.utime(target, (stamp, stamp))
            except OSError:
                pass
            local = LocalSave(path=target, name=os.path.basename(target), slot=slot,
                              size=_size_of(target), mtime=_newest_mtime(target),
                              hash=_md5_bytes(content))
        local.extra["mtime_iso"] = datetime.fromtimestamp(local.mtime, timezone.utc).isoformat()
        # Promote the chosen version into the sync slot, so the next launch on
        # this machine or another one starts from it instead of the old head.
        # When the slot's newest save already holds these exact bytes there is
        # nothing to promote, and uploading anyway stores another copy of a
        # save the server already has.
        item = {"do": "upload", "slot": slot, "local": local, "reason": "restored"}
        promoted = not self._slot_head_matches(client, rom_id, slot, local.hash)
        if promoted:
            self._push(client, server_key, rom_id, item, identity, mapping)
        else:
            item["save_id"] = int(save_id)
            self.state.put(
                f"{server_key}|{rom_id}|{slot}",
                {
                    "local_hash": local.hash,
                    "server_hash": local.hash,
                    "save_id": int(save_id),
                    "path": local.path,
                    "synced_at": datetime.now(timezone.utc).isoformat(),
                },
            )
        self.state.set_slot(f"{server_key}|{rom_id}", slot)
        if identity.get("device_id"):
            try:
                client.confirm_save_downloaded(int(save_id), identity["device_id"],
                                                save.get("content_hash"))
            except RomMError:
                pass
        self.log(f"save sync: restored save {save_id} into {local.path}"
                 f"{' (slot already held it)' if not promoted else ' (promoted)'}")
        return {
            "save_id": int(save_id),
            "slot": slot,
            "path": local.path,
            "bytes": len(content),
            "backup": backup,
            "uploaded": item.get("save_id"),
            "promoted": promoted,
            "file": local.name,
        }

    def upload_local(self, rom: dict[str, Any], mapping: dict[str, Any], emulation_root: str,
                     client, server: dict[str, Any] | None, name: str) -> dict[str, Any]:
        """Upload one of this machine's saves as the game's synced save."""
        unsupported = self.unsupported(mapping)
        if unsupported:
            raise SaveSyncError(unsupported, {"status": "unsupported"})
        server_key = self._server_key(server)
        rom_id = int(rom["id"])
        slot = self.active_slot(server_key, rom_id)
        context = self.save_context(server_key, rom, mapping, emulation_root, slot)
        if context.reason:
            raise SaveSyncError(context.reason, {"status": "unsupported"})
        root = context.root
        stem = context.stem
        clean = os.path.basename(str(name or ""))
        if not clean or not root:
            raise SaveSyncError("That save is not in this game's save folder.", {"status": "error"})
        local = next((save for save in context.saves if save.name == clean), None)
        if local is None:
            local = next((save for save in context.saves if save.path == os.path.join(root, clean)), None)
        if local is None:
            path = os.path.join(root, clean)
            if os.path.commonpath([os.path.abspath(root), os.path.abspath(path)]) != os.path.abspath(root):
                raise SaveSyncError("That save is not in this game's save folder.", {"status": "error"})
            if not os.path.exists(path):
                raise SaveSyncError("That save file is no longer on this machine.", {"status": "error"})
            if context.kind == "cemu" or not matches_rom_stem(clean, stem):
                raise SaveSyncError("That file does not belong to this game.", {"status": "error"})
            local = LocalSave(path=path, name=clean, slot=slot, is_dir=os.path.isdir(path),
                              size=_size_of(path), mtime=_newest_mtime(path),
                              hash=folder_hash(path) if os.path.isdir(path) else _md5_file(path))
        identity = self.identity(client, server)
        head = None
        try:
            for row in client.saves(rom_id=rom_id):
                if row.get("slot") != local.slot:
                    continue
                if head is None or str(row.get("updated_at") or "") > str(head.get("updated_at") or ""):
                    head = row
        except RomMError:
            head = None
        if head and local.hash and head.get("content_hash") == local.hash:
            # RomM already holds exactly this save; a forced upload would only
            # add an identical version.
            self.state.put(f"{server_key}|{rom_id}|{local.slot}", {
                "local_hash": local.hash, "server_hash": local.hash,
                "save_id": head.get("id"), "path": local.path,
                "synced_at": datetime.now(timezone.utc).isoformat(),
            })
            return {"slot": local.slot, "file": local.name, "save_id": head.get("id"),
                    "bytes": 0, "no_op": True}
        item = {"do": "upload", "slot": local.slot, "local": local, "reason": "manual upload"}
        self._push(client, server_key, rom_id, item, identity, mapping)
        self.state.set_slot(f"{server_key}|{rom_id}", local.slot)
        return {"slot": local.slot, "file": local.name, "save_id": item.get("save_id"),
                "bytes": item.get("bytes") or 0}

    def download_save(self, client, save_id: int) -> tuple[bytes, str, str]:
        """Bytes, media type and file name for one server save."""
        response = client.open_save_content(int(save_id), optimistic=False)
        try:
            data = response.read(MAX_UPLOAD + 1)
            content_type = response.headers.get("Content-Type") or "application/octet-stream"
            disposition = response.headers.get("Content-Disposition") or ""
        finally:
            response.close()
        if len(data) > MAX_UPLOAD:
            raise SaveSyncError("That save is larger than RomMArcade will download.", {"status": "error"})
        name = ""
        marker = "filename*=utf-8''"
        lowered = disposition.lower()
        if marker in lowered:
            name = urllib.parse.unquote(disposition[lowered.index(marker) + len(marker):].split(";")[0].strip().strip('"'))
        elif "filename=" in lowered:
            name = disposition[lowered.index("filename=") + 9:].split(";")[0].strip().strip('"')
        return data, content_type, name or f"save-{int(save_id)}.bin"

    def watch_exit(self, process, rom: dict[str, Any], mapping: dict[str, Any],
                   emulation_root: str, client, server: dict[str, Any] | None) -> None:
        """Upload the game's save once the emulator has closed."""
        if not self.settings()["enabled"]:
            return

        def run() -> None:
            try:
                process.wait()
            except Exception:  # noqa: BLE001 - the wait itself must never raise
                return
            time.sleep(CLOCK_SKEW_FLUSH)
            try:
                self.after_play(rom, mapping, emulation_root, client, server)
            except Exception as exc:  # noqa: BLE001 - a daemon thread must not die loudly
                self.log(f"save sync: post-play watcher failed for rom {rom.get('id')}: {exc}")

        threading.Thread(target=run, name=f"rommarcade-saves-{rom.get('id')}", daemon=True).start()

    # -- planning ---------------------------------------------------------
    def _plan(self, saves: list[LocalSave], operations: list[dict[str, Any]],
              server_key: str, rom_id: int, active_slot: str = SLOT) -> list[dict[str, Any]]:
        """Decide, per operation, what this launch must do.

        RomM decides by timestamps when it has no sync history for a device,
        which is how a save gets lost: a fresh install's starter save is
        "newer" than years of progress.  The local record of what was last
        agreed is the tie-breaker, and an unknown local file that would
        replace a different server save is a conflict, never an upload.
        """
        by_slot = {save.slot: save for save in saves}
        plan: list[dict[str, Any]] = []
        answered: set[str] = set()
        for op in operations:
            slot = op.get("slot")
            if not slot:
                continue
            local = by_slot.get(slot)
            answered.add(slot)
            action = str(op.get("action") or "no_op")
            server_hash = op.get("server_content_hash") or ""
            record = self.state.get(f"{server_key}|{rom_id}|{slot}")
            local_changed = bool(local) and (
                record is None or (record.get("local_hash") or "") != (local.hash or "")
            )
            if action == "no_op":
                if local and server_hash and local.hash != server_hash:
                    action = "upload" if local_changed else "download"
                else:
                    if local:
                        self.state.put(f"{server_key}|{rom_id}|{slot}", {
                            "local_hash": local.hash, "server_hash": server_hash or local.hash,
                            "save_id": op.get("save_id"), "path": local.path,
                            "synced_at": datetime.now(timezone.utc).isoformat(),
                        })
                    continue
            if action == "delete":
                plan.append({"do": "skip", "slot": slot, "local": local, "op": op,
                             "reason": "Removed on the server; left alone here."})
                continue
            if action == "download":
                if local and (record is None or local_changed):
                    plan.append({"do": "conflict", "slot": slot, "local": local, "op": op,
                                 "reason": "This machine's save and the server's both changed."})
                    continue
                if not local and not _slot_is_ours(slot, active_slot):
                    plan.append({"do": "skip", "slot": slot, "local": None, "op": op,
                                 "reason": "Another device's slot."})
                    continue
                plan.append({"do": "download", "slot": slot, "local": local, "op": op,
                             "reason": op.get("reason") or ""})
                continue
            if action == "upload":
                if local and record is None and server_hash and local.hash != server_hash:
                    plan.append({"do": "conflict", "slot": slot, "local": local, "op": op,
                                 "reason": "A save here was never synced and the server holds a different one."})
                    continue
                if not local:
                    plan.append({"do": "skip", "slot": slot, "local": None, "op": op,
                                 "reason": "The server expects a save this machine no longer has."})
                    continue
                plan.append({"do": "upload", "slot": slot, "local": local, "op": op,
                             "reason": op.get("reason") or ""})
                continue
            if action == "conflict":
                policy = self.settings()["conflicts"]
                if policy == "newest" and local:
                    server_at = _parse_time(op.get("server_updated_at"))
                    policy = "local" if (local.mtime >= server_at) else "server"
                if policy == "local" and local:
                    plan.append({"do": "upload", "slot": slot, "local": local, "op": op,
                                 "overwrite": True, "reason": "Conflict: keeping this machine's copy."})
                elif policy == "server":
                    plan.append({"do": "download", "slot": slot, "local": local, "op": op,
                                 "force": True, "reason": "Conflict: keeping the server copy."})
                else:
                    plan.append({"do": "conflict", "slot": slot, "local": local, "op": op,
                                 "reason": op.get("reason") or "Changed on both sides."})
                continue
            plan.append({"do": "skip", "slot": slot, "local": local, "op": op,
                         "reason": f"Unknown operation {action}."})
        # A local save the server never answered still has to go up, or the
        # server silently falls behind this machine.  Unless the last agreed
        # state already holds these bytes: then the silence means "no change",
        # and uploading would store a duplicate of a save the server has.
        for save in saves:
            if save.slot in answered:
                continue
            record = self.state.get(f"{server_key}|{rom_id}|{save.slot}")
            if record and (record.get("server_hash") or "") == (save.hash or ""):
                plan.append({"do": "skip", "slot": save.slot, "local": save, "op": {},
                             "reason": "Already in step with the server."})
                continue
            plan.append({"do": "upload", "slot": save.slot, "local": save, "op": {},
                         "reason": "The server has no copy of this save."})
        return plan

    # -- transfers --------------------------------------------------------
    def _download(self, client, server_key: str, rom_id: int, item: dict[str, Any],
                  identity: dict[str, Any], root: str, stem: str) -> None:
        op = item.get("op") or {}
        save_id = int(op.get("save_id") or 0)
        if not save_id:
            raise SaveSyncError("The server offered no save to download.", {"status": "error"})
        slot = str(item.get("slot") or SLOT)
        local: LocalSave | None = item.get("local")
        if item.get("force") and local and not local.is_dir:
            backup = local.path + time.strftime(".pre-sync-%Y%m%d-%H%M%S")
            try:
                import shutil

                shutil.copy2(local.path, backup)
                self.log(f"save sync: kept this machine's conflicted save at {backup}")
            except OSError:
                pass
        response = client.open_save_content(
            save_id,
            device_id=identity.get("device_id") or "",
            optimistic=False,
        )
        try:
            content = response.read(MAX_UPLOAD + 1)
            content_type = (response.headers.get("Content-Type") or "").lower()
        finally:
            response.close()
        if len(content) > MAX_UPLOAD:
            raise SaveSyncError("That save is larger than RomMArcade will restore.", {"status": "error"})
        if not root:
            raise SaveSyncError("No save folder to restore into.", {"status": "error"})
        os.makedirs(root, exist_ok=True)
        if content[:4] == b"PK\x03\x04" or "zip" in content_type:
            target_dir = local.path if local and local.is_dir else os.path.join(root, stem)
            if local and local.is_dir and os.path.isdir(target_dir):
                _backup_path(target_dir)
                import shutil

                shutil.rmtree(target_dir, ignore_errors=True)
            _extract_zip(content, target_dir)
            local_hash = folder_hash(target_dir)
            path = target_dir
        else:
            extension = os.path.splitext(str(op.get("file_name") or ""))[1]
            if slot.startswith(SIDECAR_PREFIX):
                extension = "." + slot[len(SIDECAR_PREFIX):]
            target = local.path if local and not local.is_dir else os.path.join(root, stem + (extension or ".srm"))
            _write_atomic(target, content)
            try:
                stamp = _parse_time(op.get("server_updated_at"))
                if stamp > 0:
                    os.utime(target, (stamp, stamp))
            except OSError:
                pass
            local_hash = _md5_bytes(content)
            path = target
        server_hash = op.get("server_content_hash") or local_hash or ""
        self.state.put(f"{server_key}|{rom_id}|{slot}", {
            "local_hash": local_hash, "server_hash": server_hash,
            "save_id": save_id, "path": path,
            "synced_at": datetime.now(timezone.utc).isoformat(),
        })
        if identity.get("device_id"):
            try:
                client.confirm_save_downloaded(save_id, identity["device_id"], server_hash or None)
            except RomMError as exc:
                self.log(f"save sync: RomM did not confirm save {save_id}: {exc}")
        item["file"] = os.path.basename(path)
        item["bytes"] = len(content)
        self.log(f"save sync: downloaded save {save_id} ({slot}) -> {path}")

    def _push(self, client, server_key: str, rom_id: int, item: dict[str, Any],
              identity: dict[str, Any], mapping: dict[str, Any]) -> None:
        """Upload without duplicating a version the slot already holds.

        RomM only promotes an existing version when `overwrite` is false.  A
        409 means the slot moved since this device last synced; a save the user
        chose, or one an emulator just wrote, then wins explicitly.
        """
        try:
            self._upload(client, server_key, rom_id, item, identity, mapping, overwrite=False)
        except RomMError as exc:
            if exc.status != 409:
                raise
            self._upload(client, server_key, rom_id, item, identity, mapping, overwrite=True)

    def _upload(self, client, server_key: str, rom_id: int, item: dict[str, Any],
                identity: dict[str, Any], mapping: dict[str, Any], overwrite: bool) -> None:
        local: LocalSave | None = item.get("local")
        if not local:
            return
        if local.is_dir:
            data, file_name, content_hash = _zip_folder(local.path, local.name)
        else:
            size = os.path.getsize(local.path)
            if size > MAX_UPLOAD:
                raise RomMError("That save is larger than the server allows.", 413)
            with open(local.path, "rb") as handle:
                data = handle.read()
            file_name, content_hash = local.name, local.hash or _md5_bytes(data)
        emulator = str(mapping.get("core") or mapping.get("launcher") or "") or None
        result = client.upload_save(
            rom_id,
            data,
            file_name=file_name,
            emulator=emulator,
            slot=item.get("slot"),
            device_id=identity.get("device_id") or "",
            content_hash=content_hash,
            overwrite=bool(overwrite or item.get("overwrite")),
        )
        server_hash = str((result or {}).get("content_hash") or content_hash or "")
        item["save_id"] = (result or {}).get("id")
        self.state.put(
            f"{server_key}|{rom_id}|{item.get('slot')}",
            {
                "local_hash": local.hash,
                "server_hash": server_hash,
                "save_id": (result or {}).get("id"),
                "path": local.path,
                "synced_at": datetime.now(timezone.utc).isoformat(),
            },
        )
        item["file"] = file_name
        item["bytes"] = len(data)
        self.log(f"save sync: uploaded {file_name} ({item.get('slot')}) for rom {rom_id}")


def _slot_is_ours(slot: str, active: str = SLOT) -> bool:
    return slot == active or slot.startswith(active + "-")


def _client_state(rom: dict[str, Any], save: LocalSave) -> dict[str, Any]:
    return {
        "rom_id": int(rom["id"]),
        "file_name": save.name,
        "slot": save.slot,
        "content_hash": save.hash,
        "updated_at": save.extra.get("mtime_iso") or datetime.fromtimestamp(save.mtime, timezone.utc).isoformat(),
        "file_size_bytes": save.size,
    }


def _item_public(item: dict[str, Any]) -> dict[str, Any]:
    local = item.get("local")
    out = {
        "action": item.get("do"),
        "slot": item.get("slot"),
        "file": item.get("file") or (local.name if local else ""),
        "reason": item.get("reason") or "",
    }
    if item.get("bytes"):
        out["bytes"] = item["bytes"]
    return out


def _clean_slot(slot: str) -> str:
    cleaned = "".join(ch for ch in str(slot or "").strip() if ch.isalnum() or ch in "._-")
    return cleaned[:64]


def _backup_path(path: str) -> str:
    """Keep the pre-restore copy out of the folder the save scan reads."""
    import shutil

    path = path.rstrip(os.sep)
    folder = os.path.join(os.path.dirname(path), ".rommarcade", "backups")
    name = os.path.basename(path)
    os.makedirs(folder, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup = os.path.join(folder, f"{name}-{stamp}")
    try:
        if os.path.isdir(path):
            shutil.copytree(path, backup)
        else:
            shutil.copy2(path, backup)
    except OSError:
        return ""
    _prune_backups(folder, name)
    return backup


def _prune_backups(folder: str, name: str, keep: int = 10) -> None:
    try:
        entries = sorted(
            entry for entry in os.listdir(folder) if entry.startswith(name + "-")
        )
    except OSError:
        return
    for entry in entries[:-keep]:
        target = os.path.join(folder, entry)
        try:
            if os.path.isdir(target):
                import shutil

                shutil.rmtree(target, ignore_errors=True)
            else:
                os.unlink(target)
        except OSError:
            continue


def _tidy_legacy_backups(root: str, stem: str) -> None:
    """Move `<stem>.srm.pre-restore-…` files left in the save folder aside."""
    try:
        names = os.listdir(root)
    except OSError:
        return
    for name in names:
        if ".pre-restore-" not in name.lower():
            continue
        source = os.path.join(root, name)
        folder = os.path.join(root, ".rommarcade", "backups")
        try:
            os.makedirs(folder, exist_ok=True)
            os.replace(source, os.path.join(folder, name))
        except OSError:
            continue


def _save_public(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row.get("id"),
        "rom_id": row.get("rom_id"),
        "file_name": row.get("file_name") or "",
        "slot": row.get("slot"),
        "emulator": row.get("emulator") or "",
        "size": int(row.get("file_size_bytes") or 0),
        "updated_at": row.get("updated_at") or "",
        "created_at": row.get("created_at") or "",
        "content_hash": row.get("content_hash") or "",
        "favorite": bool(row.get("is_favorite")),
        "labels": row.get("labels") or [],
        "public": bool(row.get("is_public")),
        "missing": bool(row.get("missing_from_fs")),
    }


def _write_atomic(path: str, data: bytes) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    temp = path + ".part"
    with open(temp, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temp, path)


def _extract_zip(content: bytes, target_dir: str) -> None:
    import io

    staging = target_dir + ".extracting"
    if os.path.isdir(staging):
        import shutil

        shutil.rmtree(staging, ignore_errors=True)
    os.makedirs(staging, exist_ok=True)
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as bundle:
            for member in bundle.infolist():
                if member.is_dir():
                    continue
                name = member.filename.replace("\\", "/")
                parts = [p for p in name.split("/") if p not in ("", ".")]
                if name.startswith("/") or any(p == ".." for p in parts):
                    raise zipfile.BadZipFile("unsafe path in save archive")
                target = os.path.join(staging, *parts)
                os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
                with bundle.open(member) as source, open(target, "wb") as out:
                    out.write(source.read(MAX_UPLOAD))
    except Exception:
        import shutil

        shutil.rmtree(staging, ignore_errors=True)
        raise
    os.makedirs(target_dir, exist_ok=True)
    import shutil

    for entry in os.listdir(staging):
        source = os.path.join(staging, entry)
        target = os.path.join(target_dir, entry)
        if os.path.isdir(source):
            if os.path.isdir(target):
                shutil.rmtree(target)
            shutil.move(source, target)
        else:
            os.replace(source, target)
    shutil.rmtree(staging, ignore_errors=True)


def _zip_folder(path: str, name: str) -> tuple[bytes, str, str | None]:
    import io

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as bundle:
        for base, _dirs, files in os.walk(path):
            for file_name in sorted(files):
                full = os.path.join(base, file_name)
                relative = os.path.relpath(full, path).replace(os.sep, "/")
                bundle.write(full, relative)
    data = buffer.getvalue()
    if len(data) > MAX_UPLOAD:
        raise RomMError("That save is larger than the server allows.", 413)
    return data, (name or "save") + ".zip", folder_hash(path)


def _parse_time(value: Any) -> float:
    if isinstance(value, (int, float)) and value:
        return float(value)
    text = str(value or "").strip()
    if not text:
        return 0.0
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.timestamp()
    except ValueError:
        return 0.0


def _detail_text(exc: RomMError) -> str:
    detail = exc.detail
    if isinstance(detail, dict):
        return str(detail.get("detail") or detail.get("message") or "")
    if isinstance(detail, str):
        return detail
    return str(exc)


def _device_problem(exc: RomMError) -> bool:
    text = _detail_text(exc).lower()
    return "device" in text


def _unsupported_error(exc: RomMError) -> bool:
    """A 404/405 that is about the route itself, not about a device."""
    return exc.status in (404, 405) and not _device_problem(exc)


def _platform_name() -> str:
    if sys.platform == "win32":
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    return "linux"
