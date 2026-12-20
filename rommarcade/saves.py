"""Keep emulator saves in step with RomM around a launch.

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
from typing import Any, Callable, Iterable

from . import CLIENT_ID, __version__
from .config import data_dir
from .naming import ADDENDA_CATEGORIES, MEDIA_CATEGORIES, matches_rom_stem, rom_target_name
from .romm import RomMError

SLOT = "autosave"
SIDECAR_PREFIX = "autosave-"
# RomM appends its own version timestamp to a stored save's display name
# (`Mcd001 [2026-12-18_15-41-27-043].ps2`).  It is not part of the file name
# any emulator reads, so a restore has to be able to drop it.
ROMM_VERSION_TAG_RE = re.compile(r"\s*\[\d{4}-\d{2}-\d{2}[_ ]\d{2}-\d{2}-\d{2}(?:-\d{3})?\]$")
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

    EmuLibrary knows each emulator's save folder and the artifact inside it, so
    ``root`` is that folder and the artifacts are read from the library's scan.
    """

    kind: str = "library"
    root: str = ""
    stem: str = ""
    saves: list[LocalSave] = field(default_factory=list)
    reason: str = ""
    title_id: str = ""
    provider: str = "emulibrary"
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


def _emulator_save_name(server_name: str, stem: str, slot: str) -> str:
    """The file name the emulator itself uses for a save RomM holds.

    RomM shows its own version tag in a save's name (`1942 [2026-11-26_12-00].srm`).
    Writing that into RetroArch's save folder leaves the emulator looking for the
    plain stem and loading nothing.  A memory card or a sidecar is the exception:
    its own name (a product code, a `-rtc` suffix) is what the emulator reads.
    RomM's timestamp tag is not part of that name — PCSX2 opens `Mcd001.ps2`,
    never `Mcd001 [2026-12-18_15-41-27-043].ps2`.
    """
    base = os.path.basename(str(server_name or "").strip())
    if not base:
        return ""
    if slot != SLOT and not slot.startswith(SIDECAR_PREFIX):
        return base
    head, extension = os.path.splitext(base)
    tagless = re.sub(r"\s*\[[^\]]*\]$", "", head).strip()
    if matches_rom_stem(tagless, stem):
        return stem + (extension or "")
    untagged = ROMM_VERSION_TAG_RE.sub("", head).strip()
    if untagged and untagged != head:
        return untagged + (extension or "")
    return base


def _zip_stem(name: str) -> str:
    """The folder name RomM archived under a `.zip`, as one safe path component."""
    base = os.path.basename(str(name or "").strip())
    if base.lower().endswith(".zip"):
        base = base[:-4]
    return "" if base in ("", ".", "..") else base


# -- Dreamcast VMU cards --------------------------------------------------
#
# A VMU image is 128 KB: 256 blocks of 512 bytes.  Each save on it is a file
# whose description — the game's own name for the save — sits in the first 32
# bytes of its first block, as two 16-character lines ("MAIN FILE       " /
# "SONIC ADVENTURE ").  That is the only place a per-game VMU says which game it
# belongs to, because its file name is a product code.
#
# Flycast's per-game images keep the directory table in block 253 and the FAT in
# 254 where a stock card uses the last block, so the table is found by shape.
# The name is offered for display only, never for pairing: Sonic Adventure 2
# labels its card "SONIC ADVENTURE", so a match on it would hand one game's card
# to another.

VMU_BLOCK = 512
VMU_MAX_READ = 512 * 256
VMU_GENERIC_LABELS = {"main file", "game data", "save data", "data", "save"}


def _vmu_text(raw: bytes) -> str:
    return " ".join(raw.split(b"\x00")[0].decode("ascii", "replace").split())


def _vmu_printable(raw: bytes) -> bool:
    return all(32 <= ch < 127 or ch == 0 for ch in raw)


def _vmu_entries(block: bytes) -> tuple[list[tuple[str, int]], int]:
    """Named files in one directory block, and how many slots were empty."""
    files: list[tuple[str, int]] = []
    empty = 0
    for index in range(VMU_BLOCK // 32):
        entry = block[index * 32:(index + 1) * 32]
        if len(entry) < 32 or entry[0] in (0x00, 0xFF):
            empty += 1
            continue
        first = int.from_bytes(entry[2:4], "little")
        name = entry[4:16]
        if first >= 256 or not _vmu_printable(name):
            empty += 1
            continue
        cleaned = _vmu_text(name)
        if cleaned:
            files.append((cleaned, first))
        else:
            empty += 1
    return files, empty


def vmu_contents(path: str) -> dict[str, Any]:
    """What a VMU card holds: the names of its files and of the games on it.

    A card Flycast has created but never written to is blank or unformatted and
    answers with nothing rather than with a guess.
    """
    try:
        if os.path.getsize(path) > VMU_MAX_READ:
            return {}
        with open(path, "rb") as handle:
            data = handle.read(VMU_MAX_READ)
    except OSError:
        return {}
    if len(data) < VMU_BLOCK * 2:
        return {}
    files: list[str] = []
    descriptions: list[tuple[str, str]] = []
    for index in range(len(data) // VMU_BLOCK):
        found, empty = _vmu_entries(data[index * VMU_BLOCK:(index + 1) * VMU_BLOCK])
        # A directory holds a handful of files; a block of save data that happens
        # to look like entries is denser than that.
        if not found or empty < (VMU_BLOCK // 32) // 2:
            continue
        for name, first in found:
            if name in files:
                continue
            files.append(name)
            header = data[first * VMU_BLOCK:first * VMU_BLOCK + 32]
            if len(header) < 32 or not _vmu_printable(header):
                continue
            descriptions.append((_vmu_text(header[:16]), _vmu_text(header[16:])))
    out: dict[str, Any] = {}
    if files:
        out["files"] = files[:16]
    lines = [line for pair in descriptions for line in pair if line]
    if lines:
        out["titles"] = lines[:16]
    title = ""
    for _first, second in descriptions:
        if second and second.lower() not in VMU_GENERIC_LABELS:
            title = second
            break
    if not title:
        for first_line, _second in descriptions:
            if first_line and first_line.lower() not in VMU_GENERIC_LABELS:
                title = first_line
                break
    if title:
        out["title"] = title
    return out


def rom_stem(rom: dict[str, Any]) -> str:
    """The name the emulator gives this game's save, without its extension."""
    return os.path.splitext(rom_target_name(rom))[0]


_SWITCH_TITLE_RE = re.compile(r"\b(0100[0-9A-F]{12})\b", re.I)


def switch_title_id(rom: dict[str, Any]) -> str:
    """The Switch title id a ROM file name carries, when it carries one.

    Ryujinx save folders are named by save id, but imkvdb.arc maps them to the
    title id.  Dumps often put ``[0100…]`` in the file name; that is enough to
    pair an existing save with its game before it is ever launched.
    """
    for key in ("file_name", "target_name", "name", "path"):
        match = _SWITCH_TITLE_RE.search(str(rom.get(key) or ""))
        if match:
            return match.group(1).upper()
    return ""


# Kinds EmuLibrary reports that hold save data for a game. `state` is a save
# state, `config` is emulator configuration and neither belongs in RomM's saves.
LIBRARY_SAVE_KINDS = ("save", "memory_card")


def _fingerprint(artifact: dict[str, Any]) -> tuple[str, int]:
    """Enough of an artifact to tell whether the emulator touched it."""
    return (str(artifact.get("mtime") or ""), int(artifact.get("size_bytes") or 0))


def _artifact_mtime(artifact: dict[str, Any]) -> float:
    raw = str(artifact.get("mtime") or "")
    if not raw:
        return 0.0
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _artifact_card(artifact: dict[str, Any]) -> dict[str, Any]:
    """What the save file itself says it holds, for formats that say anything."""
    if artifact.get("is_dir"):
        return {}
    name = str(artifact.get("filename") or "").lower()
    if str(artifact.get("format") or "").lower() != "vmu" and not name.endswith(".vmu"):
        return {}
    path = str(artifact.get("path") or "")
    return vmu_contents(path) if path else {}


def _local_hash(path: str, is_dir: bool) -> str | None:
    """The hash RomM stores for a file or folder save: an MD5.

    A catalogue reports SHA-256, and every comparison against the server is on
    RomM's `content_hash`, so a SHA-256 here makes every save look changed: a
    re-upload of identical bytes is stored again, and the panel never says
    "Synced".  Folders hash the way RomM hashes the zip it keeps.
    """
    if not path:
        return None
    return folder_hash(path) if is_dir else _md5_file(path)


def _artifact_local_save(artifact: dict[str, Any], slot: str) -> LocalSave:
    path = str(artifact.get("path") or "")
    name = str(artifact.get("filename") or os.path.basename(path))
    is_dir = bool(artifact.get("is_dir"))
    card = _artifact_card(artifact)
    digest = _local_hash(path, is_dir)
    return LocalSave(
        path=path,
        name=name,
        slot=_slot_for_extension(name, slot),
        is_dir=is_dir,
        size=int(artifact.get("size_bytes") or 0),
        mtime=_artifact_mtime(artifact),
        hash=digest or artifact.get("sha256") or None,
        extra={
            "artifact_id": artifact.get("id"),
            "emulator": artifact.get("emulator"),
            "format": artifact.get("format"),
            "rom_key": artifact.get("rom_key"),
            # What the catalogue itself computed, kept for debugging: the hash the
            # sync compares is the MD5 above.
            "sha256": artifact.get("sha256") or "",
            # A card's own name for what it holds ("SONIC ADVENTURE"), when the
            # format has one to read.
            "title": card.get("title") or "",
            "titles": card.get("titles") or [],
        },
    )


def build_library_save_context(rom: dict[str, Any], artifacts: list[dict[str, Any]],
                               slot: str = SLOT, binding: list[str] | tuple[str, ...] = (),
                               *, claimed: Iterable[str] = (),
                               server_names: Iterable[str] = (),
                               offerable_emulators: Iterable[str] | None = None,
                               locations: Iterable[dict[str, Any]] = ()) -> SaveContext:
    """This game's saves as EmuLibrary's catalogue describes them, not as a folder shape guesses.

    Three ways to decide which artifacts are this game's, all of them evidence:

    * an explicit binding, written by an operator once ("this VMU is that game");
    * the name stem, which is exactly how a RetroArch-family save is named
      (`Breath of Fire (USA).srm`);
    * a save RomM already holds for this ROM under that file name.  RomM pairs a
      save with a rom id, so a local `T40301N_00_vmu_save_A1.bin` is Sonic
      Adventure's because the server's copy for Sonic Adventure is called that.

    Anything else stays out of this game's saves.  A save another game has claimed
    is never offered here either: listing it under every Dreamcast game is what
    made the panel look like it showed the wrong saves.  What remains unclaimed is
    offered back as `bindable` — an operator can still say "this one is that game",
    but nothing is paired by a guess.
    """
    stem = rom_stem(rom)
    usable = [item for item in artifacts if item.get("kind") in LIBRARY_SAVE_KINDS]
    elsewhere = {str(value) for value in (claimed or ()) if str(value)}
    if elsewhere:
        usable = [item for item in usable if str(item.get("id")) not in elsewhere]
    names = {str(value) for value in (server_names or ()) if str(value)}
    wanted = {str(value) for value in (binding or []) if str(value)}
    if wanted:
        chosen = [item for item in usable if str(item.get("id")) in wanted]
        claimed_ids = set(wanted)
    else:
        chosen = [item for item in usable if matches_rom_stem(str(item.get("rom_key") or ""), stem)]
        known = {str(item.get("id")) for item in chosen}
        # A Switch title id in the dump's file name is the same evidence as a
        # matching stem: Ryujinx's save is already named by that title id.
        title_id = switch_title_id(rom)
        if title_id:
            for item in usable:
                if (str(item.get("id")) not in known
                        and str(item.get("format") or "") == "switch-title-save"
                        and str(item.get("title_id") or "").upper() == title_id):
                    chosen.append(item)
                    known.add(str(item.get("id")))
        for item in usable:
            # A name RomM already stores for this game is the emulator's own name
            # for its save; the server is the one place that pairing is written down.
            if str(item.get("id")) not in known and str(item.get("filename") or "") in names:
                chosen.append(item)
                known.add(str(item.get("id")))
        claimed_ids = known
    saves = [_artifact_local_save(item, slot) for item in chosen]
    # One save is the game's own (the shared slot); the rest are sidecars, exactly
    # as the mapping decides it: a known save extension wins, the biggest among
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
    if not root:
        # No save file exists yet, but the catalogue still names the folder the
        # emulator will write into.  Prefer this platform's own folder over one
        # shared by every platform.  A folder the emulator's own config names
        # outranks both: PCSX2's MemoryCards folder may not exist yet, and
        # writing the card to the default `memcards/` folder leaves PCSX2 blind.
        known = sorted(
            (item for item in locations if isinstance(item, dict) and item.get("path")),
            key=lambda item: (not item.get("configured"), not item.get("exists"),
                              str(item.get("scope") or "") != "game"),
        )
        for item in known:
            path = str(item.get("path") or "")
            if item.get("configured") or os.path.isdir(path):
                root = path
                break
    reason = "" if (usable or root) else "The catalogue knows no save folder for this platform."
    def bindable_row(item: dict[str, Any]) -> dict[str, Any]:
        card = _artifact_card(item)
        return {
            "id": item.get("id"),
            "name": item.get("filename") or os.path.basename(str(item.get("path") or "")),
            "emulator": item.get("emulator_name") or item.get("emulator") or "",
            "format": item.get("format") or "",
            "size": int(item.get("size_bytes") or 0),
            "mtime": item.get("mtime") or "",
            "path": item.get("path") or "",
            "title_id": item.get("title_id") or "",
            # What the save itself says it holds, so an operator can tell one
            # unclaimed card from another without decoding a product code.
            "title": card.get("title") or "",
            "titles": card.get("titles") or [],
            "files": card.get("files") or [],
        }

    offerable = None if offerable_emulators is None else {str(value) for value in offerable_emulators}
    bindable = [
        bindable_row(item)
        for item in usable
        if offerable is None or str(item.get("emulator")) in offerable
        if str(item.get("id")) not in claimed_ids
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


def _normalize_title(value: Any) -> str:
    """A game's name reduced to the words that identify it.

    Save cards name their game in their own spelling ("SONIC ADVENTURE"); matching
    that to RomM's title needs case, accents and punctuation out of the way.
    """
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.casefold().replace("&apos;", "'")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return " ".join(text.split())


def _never_library() -> bool:
    return False


class LibrarySaves:
    """EmuLibrary's saves for a platform, with this installation's bindings applied."""

    def __init__(self, service, config, log, ttl: float = 5.0):
        self.service = service
        self.config = config
        self.log = log
        self.ttl = ttl
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._offering: dict[str, tuple[float, set[str] | None]] = {}
        self._lock = threading.RLock()

    def invalidate(self) -> None:
        with self._lock:
            self._cache.clear()
            self._offering.clear()

    def _fetch(self, platform: str) -> dict[str, Any]:
        """EmuLibrary's saves payload for a platform, cached for a few seconds."""
        platform = str(platform or "").strip().lower()
        if not platform:
            return {"saves": [], "by_emulator": []}
        now = time.time()
        with self._lock:
            hit = self._cache.get(platform)
            if hit and now - hit[0] < self.ttl:
                return hit[1]
        try:
            payload = self.service.saves(platform, checksum=True, include_locations=True) or {}
        except Exception as exc:  # noqa: BLE001 - a library miss is not a crash
            self.log(f"save sync: EmuLibrary saves for {platform} failed: {exc}")
            payload = {"saves": [], "by_emulator": []}
        with self._lock:
            self._cache[platform] = (now, payload)
        return payload

    def artifacts(self, platform: str) -> list[dict[str, Any]]:
        return [item for item in (self._fetch(platform).get("saves") or [])
                if isinstance(item, dict)]

    def locations(self, platform: str) -> list[dict[str, Any]]:
        """The save folders the catalogue expects, even when they hold no files.

        A game that has never been played still has a save folder, and the panel
        has to name it: an empty folder is not "no save support".
        """
        rows: list[dict[str, Any]] = []
        for group in self._fetch(platform).get("by_emulator") or []:
            for location in group.get("locations") or []:
                if isinstance(location, dict) and location.get("path"):
                    rows.append({**location, "emulator": group.get("emulator")})
        return rows

    def offering_emulators(self, platform: str) -> set[str] | None:
        """The emulators whose save folder belongs to this platform first.

        A folder can serve two platforms — Flycast writes VMUs for Dreamcast and
        for Naomi arcade boards, Dolphin keeps GameCube cards beside Wii saves — and
        a file in it cannot say which of the two it is.  Offering the folder under
        both is how an arcade game came to list five Dreamcast cards as its own
        unclaimed saves.  The catalogue's first platform for the emulator is the one
        the folder belongs to; ``None`` means the catalogue would not say.
        """
        platform = str(platform or "").strip().lower()
        if not platform:
            return None
        now = time.time()
        with self._lock:
            hit = self._offering.get(platform)
            if hit and now - hit[0] < self.ttl:
                return hit[1]
        info = None
        try:
            info = self.service.platform_info(platform) or {}
        except Exception as exc:  # noqa: BLE001 - a library miss is not a crash
            self.log(f"save sync: EmuLibrary platform {platform} failed: {exc}")
        rows = [row for row in (info or {}).get("emulators") or [] if isinstance(row, dict)]
        if not rows:
            with self._lock:
                self._offering[platform] = (now, None)
            return None
        offered = {str(row.get("id")) for row in rows
                   if [str(value) for value in row.get("platforms") or []][:1] == [platform]}
        with self._lock:
            self._offering[platform] = (now, offered)
        return offered

    def bindings(self, rom_id: int) -> list[str]:
        section = (self.config.get().get("save_sync") or {})
        table = section.get("bindings") if isinstance(section.get("bindings"), dict) else {}
        value = table.get(str(int(rom_id))) or []
        return [str(item) for item in value if str(item)] if isinstance(value, list) else []

    def refused(self, rom_id: int) -> set[str]:
        """Saves the operator took off this game: never claimed automatically."""
        section = (self.config.get().get("save_sync") or {})
        raw = section.get("refused")
        table: dict[str, Any] = raw if isinstance(raw, dict) else {}
        value = table.get(str(int(rom_id))) or []
        return {str(item) for item in value if str(item)} if isinstance(value, list) else set()

    def refuse(self, rom_id: int, ids: Iterable[str]) -> None:
        writer = getattr(self.config, "set_save_refusals", None)
        if writer is not None:
            writer(int(rom_id), sorted(self.refused(rom_id) | {str(i) for i in ids if str(i)}))

    def accept(self, rom_id: int, ids: Iterable[str]) -> None:
        """Saves the operator bound by hand are not refused any more."""
        keep = self.refused(rom_id) - {str(i) for i in ids if str(i)}
        writer = getattr(self.config, "set_save_refusals", None)
        if writer is not None:
            writer(int(rom_id), sorted(keep))

    def claimed_elsewhere(self, rom_id: int) -> set[str]:
        """Save ids another game has already claimed.

        A VMU, a PSP save and a 3DS title folder all live in one folder per
        platform.  Handing every one of them to every game on that platform is
        what made Dreamcast games list each other's saves; a save that one game
        has claimed is not a candidate for the next one.
        """
        section = (self.config.get().get("save_sync") or {})
        raw = section.get("bindings")
        table: dict[str, Any] = raw if isinstance(raw, dict) else {}
        mine = str(int(rom_id))
        out: set[str] = set()
        for key, value in table.items():
            if str(key) == mine or not isinstance(value, list):
                continue
            out.update(str(item) for item in value if str(item))
        return out

    def bind(self, rom_id: int, ids: Iterable[str]) -> None:
        """Remember which saves belong to one game (`bindings` in the config)."""
        writer = getattr(self.config, "set_save_bindings", None)
        if writer is None:
            return
        writer(int(rom_id), [str(item) for item in ids if str(item)])
        self.invalidate()
        self.log(f"save sync: rom {rom_id} now owns {len(list(ids))} save(s)")

    def context(self, rom: dict[str, Any], slot: str = SLOT,
                server_names: Iterable[str] = ()) -> SaveContext:
        platform = str(rom.get("platform_fs_slug") or rom.get("platform_slug") or "")
        return build_library_save_context(
            rom, self.artifacts(platform), slot=slot,
            binding=self.bindings(int(rom["id"])),
            claimed=self.claimed_elsewhere(int(rom["id"])),
            server_names=server_names,
            offerable_emulators=self.offering_emulators(platform),
            locations=self.locations(platform),
        )


class SyncState:
    """What this machine last agreed with the server, per server/ROM/slot.

    The Rust core writes the same file, so every call reads it again.
    """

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
            self._load()
            entry = self._data["saves"].get(key)
            return dict(entry) if isinstance(entry, dict) else None

    def put(self, key: str, record: dict[str, Any]) -> None:
        with self._lock:
            self._load()
            self._data["saves"][key] = record
            self._save()

    def drop(self, key: str) -> None:
        with self._lock:
            self._load()
            if self._data["saves"].pop(key, None) is not None:
                self._save()

    def title_for(self, key: str) -> str:
        with self._lock:
            self._load()
            return str(self._data.get("titles", {}).get(key) or "")

    def set_title(self, key: str, title_id: str) -> None:
        with self._lock:
            self._load()
            titles = self._data.setdefault("titles", {})
            if title_id:
                titles[key] = title_id
            else:
                titles.pop(key, None)
            self._save()

    def slot_for(self, key: str) -> str:
        with self._lock:
            self._load()
            return str(self._data["slots"].get(key) or "")

    def set_slot(self, key: str, slot: str) -> None:
        with self._lock:
            self._load()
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
        # emulator keeps its saves, which a guessed folder shape cannot say.
        self.library: "LibrarySaves | None" = None
        self.library_active: "Callable[[], bool]" = _never_library
        self._lock = threading.RLock()
        self._last: dict[str, Any] = {}
        self._unsupported: set[str] = set()
        # What the platform's save folder held when the emulator started, per rom:
        # the diff after it exits is the game's own save (see _learn_saves).
        self._player_before: dict[str, dict[str, tuple[str, int]]] = {}
        # The ROM file a channel keys to, per rom; and servers too old to have
        # save channels, which are asked once and never again.
        self._rom_files: dict[int, int] = {}
        self._snapshots_unsupported: set[str] = set()
        # Channels already holding a current snapshot: never pushed into again.
        self._channels_settled: set[str] = set()
        # The server's own snapshot retention and branch lifetime, per server.
        self._limits: dict[str, tuple[float, dict[str, Any]]] = {}
        # Every game on a platform by normalized name, for identifying a save that
        # names its own game (a Dreamcast card says "SONIC ADVENTURE").
        self._platform_games: dict[int, dict[str, list[int]]] = {}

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
                    client, server: dict[str, Any] | None) -> dict[str, Any]:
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
        # What the emulator will write is not named after the ROM for a VMU, a disc
        # id or a title id, so the local side is attributed with the server's own
        # pairing before anything is compared or restored.
        rows = self._server_saves(client, int(rom["id"]))
        names = ([str(row.get("file_name") or "") for row in rows if row.get("file_name")]
                 if self.library is not None and self.library_active() else [])
        self._remember_saves(rom)
        context = self.save_context(server_key, rom, mapping, active_slot,
                                    server_names=names)
        if context.reason:
            summary["status"] = "unsupported"
            summary["reason"] = context.reason
            return summary
        root = context.root
        stem = context.stem
        if not root:
            summary["reason"] = "No save folder is known for this platform."
            return summary
        # A card that names its own game is claimed before the launch looks for
        # this game's saves, so the session syncs the right file.
        if self._claim_identified(client, rom, context):
            context = self.save_context(server_key, rom, mapping, active_slot,
                                        server_names=names)
        # A save RomM still files as "Older client" is made the channel's snapshot
        # here too: the launch plan's no-op path never uploads the bytes again.
        if rows:
            try:
                identity_row = self.identity(client, server)
            except (RomMError, SaveSyncUnsupported):
                identity_row = None
            self._ensure_snapshot(client, server_key, rom,
                                  self._head_for(rows, active_slot), mapping, identity_row)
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
                        self._download(client, server_key, int(rom["id"]), item, identity, root, stem,
                                       named=context.provider == "emulibrary")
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
                                     overwrite=bool(item.get("overwrite")), rom=rom)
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
                   client, server: dict[str, Any] | None) -> dict[str, Any]:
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
        # The emulator just wrote into the folder the library scanned before it
        # started; read it again rather than an artifact list from before the play.
        if self.library is not None:
            self.library.invalidate()
        # Which file the emulator wrote is the answer to "whose save is this" for
        # a VMU or a disc id; claim it before anything is read or uploaded.
        learned = self._learn_saves(rom)
        if learned:
            summary["learned"] = learned
        context = self.save_context(server_key, rom, mapping, active_slot,
                                    server_names=self._server_save_names(client, int(rom["id"])))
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
                        self._push(client, server_key, int(rom["id"]), item, identity, mapping, rom=rom)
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

        EmuLibrary names each emulator's save path, so it has the answer.  Without
        it there is no folder to read and the panel says so instead of guessing.
        """
        if self.library is not None and self.library_active():
            return ""
        return "EmuLibrary is unavailable, so there is no save folder to read."

    def save_context(self, server_key: str, rom: dict[str, Any], mapping: dict[str, Any],
                     slot: str = SLOT, *,
                     server_names: Iterable[str] = ()) -> SaveContext:
        """Where this game's saves live, from EmuLibrary's own inventory."""
        if self.library is not None and self.library_active():
            return self.library.context(rom, slot, server_names=server_names)
        return SaveContext(
            reason="EmuLibrary is unavailable, so there is no save folder to read.",
        )

    def _server_saves(self, client, rom_id: int) -> list[dict[str, Any]]:
        """Every save row RomM holds for one game, newest last."""
        try:
            return list(client.saves(rom_id=int(rom_id)) or [])
        except (RomMError, SaveSyncUnsupported):
            return []

    def _server_save_names(self, client, rom_id: int) -> list[str]:
        """The file names RomM holds for one game.

        A VMU is named after a product code, so its own name says nothing about
        which ROM it belongs to; the server does, because RomM stores the save
        under the rom id it was uploaded for.  That pairing is evidence, not a
        guess, and it is what tells a Dreamcast game its own save from the rest.
        """
        if self.library is None or not self.library_active():
            return []
        return [str(row.get("file_name") or "") for row in self._server_saves(client, rom_id)
                if row.get("file_name")]

    def _saves_platform(self, rom: dict[str, Any]) -> str:
        return str(rom.get("platform_fs_slug") or rom.get("platform_slug") or "")

    # -- claiming a save by the game it names -----------------------------
    #
    # A Dreamcast card writes the game's own name inside it, so the panel can
    # often say which game a card is before anyone plays.  Claiming it is the same
    # binding an operator makes with one click, made only when the name is
    # unambiguous: "SONIC ADVENTURE" on a card could be Sonic Adventure 2's, so a
    # platform that has a game whose name extends the title makes it a guess.

    def _platform_game_names(self, client, platform_id: int) -> dict[str, list[int]]:
        """Every game on a platform, by normalized name."""
        if platform_id in self._platform_games:
            return self._platform_games[platform_id]
        index: dict[str, list[int]] = {}
        offset = 0
        for _page in range(4):
            try:
                data = client.roms(platform_ids=[platform_id], limit=500, offset=offset) or {}
            except RomMError:
                break
            items = data.get("items") or []
            for row in items:
                try:
                    ident = int(row.get("id") or 0)
                except (TypeError, ValueError):
                    continue
                if not ident:
                    continue
                for value in (row.get("name"), row.get("fs_name_no_tags")):
                    key = _normalize_title(value)
                    if key and ident not in index.setdefault(key, []):
                        index[key].append(ident)
            offset += len(items)
            if not items or offset >= int(data.get("total") or 0):
                break
        self._platform_games[platform_id] = index
        return index

    def _identified_game(self, title: str, index: dict[str, list[int]]) -> int:
        """The one game a save's own name points at, or 0 when it is not certain."""
        key = _normalize_title(title)
        if not key:
            return 0
        matches = index.get(key) or []
        if len(matches) != 1:
            return 0
        rom_id = matches[0]
        for other, ids in index.items():
            if other == key or not other.startswith(key + " "):
                continue
            if any(ident != rom_id for ident in ids):
                # The platform has a game whose name extends this one, so the save
                # may belong to it: "SONIC ADVENTURE" is written on Sonic
                # Adventure 2's card too.
                return 0
        return rom_id

    def _claim_identified(self, client, rom: dict[str, Any],
                          context: SaveContext) -> list[dict[str, Any]]:
        """Claim the unclaimed saves whose own game name is certain."""
        if self.library is None or not self.library_active() or not context.bindable:
            return []
        titled = [item for item in context.bindable if item.get("title") and item.get("id")]
        if not titled:
            return []
        platform_id = int(rom.get("platform_id") or 0)
        if not platform_id:
            return []
        index = self._platform_game_names(client, platform_id)
        if not index:
            return []
        here = int(rom["id"])
        elsewhere = self.library.claimed_elsewhere(here)
        wanted: dict[int, set[str]] = {}
        names: dict[str, str] = {}
        for item in titled:
            ident = str(item.get("id"))
            if ident in elsewhere:
                continue
            owner = self._identified_game(str(item.get("title")), index)
            if not owner:
                continue
            if ident in self.library.refused(owner):
                # The operator took this save off that game; a claim would undo it.
                continue
            wanted.setdefault(owner, set()).add(ident)
            names[ident] = str(item.get("title"))
        claimed: list[dict[str, Any]] = []
        for owner, ids in wanted.items():
            current = set(self.library.bindings(owner))
            add = sorted(ids - current)
            if not add:
                continue
            self.library.bind(owner, sorted(current | set(add)))
            claimed.append({
                "rom_id": owner,
                "this_game": owner == here,
                "names": [names[ident] for ident in add if ident in names],
            })
        return claimed

    def _remember_saves(self, rom: dict[str, Any]) -> None:
        """Note what the platform's save folder holds before the emulator runs.

        Flycast, PPSSPP and Citra name a save after a product, disc or title id,
        so the honest way to learn which file is this game's is to watch which one
        the emulator writes.  The panel has the answer from the next launch on, and
        the post-play upload has it immediately.
        """
        if self.library is None or not self.library_active():
            return
        try:
            self.library.invalidate()
            artifacts = self.library.artifacts(self._saves_platform(rom))
        except Exception:  # noqa: BLE001 - a library miss must not block a launch
            return
        with self._lock:
            self._player_before[str(int(rom["id"]))] = {
                str(item.get("id")): _fingerprint(item) for item in artifacts
            }

    def _learn_saves(self, rom: dict[str, Any]) -> list[str]:
        """Claim the saves the emulator wrote for the game that just closed.

        Only files that changed while this game was running are taken, and only
        ones no other game has claimed.  Without a baseline nothing is claimed: an
        unclaimed VMU that was already there is someone else's, and binding a whole
        folder to whichever game was played last is how saves get mixed up.
        """
        if self.library is None or not self.library_active():
            return []
        with self._lock:
            before = self._player_before.pop(str(int(rom["id"])), None)
        if before is None:
            return []
        self.library.invalidate()
        try:
            artifacts = self.library.artifacts(self._saves_platform(rom))
        except Exception:  # noqa: BLE001 - a library miss must not break the sync
            return []
        mine = set(self.library.bindings(int(rom["id"])))
        claimed = self.library.claimed_elsewhere(int(rom["id"]))
        found: list[str] = []
        for item in artifacts:
            ident = str(item.get("id"))
            if ident in mine or ident in claimed:
                continue
            if item.get("kind") not in LIBRARY_SAVE_KINDS:
                continue
            if item.get("platform_scope") == "shared":
                # RetroArch's one folder holds every system's saves, so a change
                # there says nothing about this platform; the name match covers the
                # case where the file really is this game's.
                continue
            if before.get(ident) != _fingerprint(item):
                found.append(ident)
        if found:
            self.library.bind(int(rom["id"]), sorted(mine | set(found)))
            self.log(f"save sync: rom {rom['id']} now owns {len(found)} save(s) the emulator wrote")
        return found

    def _server_saves(self, client, rom_id: int) -> list[dict[str, Any]]:
        """Every save row RomM holds for one game, newest last."""
        try:
            return list(client.saves(rom_id=int(rom_id)) or [])
        except (RomMError, SaveSyncUnsupported):
            return []

    def _server_save_names(self, client, rom_id: int) -> list[str]:
        """The file names RomM holds for one game.

        A VMU is named after a product code, so its own name says nothing about
        which ROM it belongs to; the server does, because RomM stores the save
        under the rom id it was uploaded for.  That pairing is evidence, not a
        guess, and it is what tells a Dreamcast game its own save from the rest.
        """
        if self.library is None or not self.library_active():
            return []
        return [str(row.get("file_name") or "") for row in self._server_saves(client, rom_id)
                if row.get("file_name")]

    def _saves_platform(self, rom: dict[str, Any]) -> str:
        return str(rom.get("platform_fs_slug") or rom.get("platform_slug") or "")

    # -- claiming a save by the game it names -----------------------------
    #
    # A Dreamcast card writes the game's own name inside it, so the panel can
    # often say which game a card is before anyone plays.  Claiming it is the same
    # binding an operator makes with one click, made only when the name is
    # unambiguous: "SONIC ADVENTURE" on a card could be Sonic Adventure 2's, so a
    # platform that has a game whose name extends the title makes it a guess.

    def _platform_game_names(self, client, platform_id: int) -> dict[str, list[int]]:
        """Every game on a platform, by normalized name."""
        if platform_id in self._platform_games:
            return self._platform_games[platform_id]
        index: dict[str, list[int]] = {}
        offset = 0
        for _page in range(4):
            try:
                data = client.roms(platform_ids=[platform_id], limit=500, offset=offset) or {}
            except RomMError:
                break
            items = data.get("items") or []
            for row in items:
                try:
                    ident = int(row.get("id") or 0)
                except (TypeError, ValueError):
                    continue
                if not ident:
                    continue
                for value in (row.get("name"), row.get("fs_name_no_tags")):
                    key = _normalize_title(value)
                    if key and ident not in index.setdefault(key, []):
                        index[key].append(ident)
            offset += len(items)
            if not items or offset >= int(data.get("total") or 0):
                break
        self._platform_games[platform_id] = index
        return index

    def _identified_game(self, title: str, index: dict[str, list[int]]) -> int:
        """The one game a save's own name points at, or 0 when it is not certain."""
        key = _normalize_title(title)
        if not key:
            return 0
        matches = index.get(key) or []
        if len(matches) != 1:
            return 0
        rom_id = matches[0]
        for other, ids in index.items():
            if other == key or not other.startswith(key + " "):
                continue
            if any(ident != rom_id for ident in ids):
                # The platform has a game whose name extends this one, so the save
                # may belong to it: "SONIC ADVENTURE" is written on Sonic
                # Adventure 2's card too.
                return 0
        return rom_id

    def _claim_identified(self, client, rom: dict[str, Any],
                          context: SaveContext) -> list[dict[str, Any]]:
        """Claim the unclaimed saves whose own game name is certain."""
        if self.library is None or not self.library_active() or not context.bindable:
            return []
        titled = [item for item in context.bindable if item.get("title") and item.get("id")]
        if not titled:
            return []
        platform_id = int(rom.get("platform_id") or 0)
        if not platform_id:
            return []
        index = self._platform_game_names(client, platform_id)
        if not index:
            return []
        here = int(rom["id"])
        elsewhere = self.library.claimed_elsewhere(here)
        wanted: dict[int, set[str]] = {}
        names: dict[str, str] = {}
        for item in titled:
            ident = str(item.get("id"))
            if ident in elsewhere:
                continue
            owner = self._identified_game(str(item.get("title")), index)
            if not owner:
                continue
            if ident in self.library.refused(owner):
                # The operator took this save off that game; a claim would undo it.
                continue
            wanted.setdefault(owner, set()).add(ident)
            names[ident] = str(item.get("title"))
        claimed: list[dict[str, Any]] = []
        for owner, ids in wanted.items():
            current = set(self.library.bindings(owner))
            add = sorted(ids - current)
            if not add:
                continue
            self.library.bind(owner, sorted(current | set(add)))
            claimed.append({
                "rom_id": owner,
                "this_game": owner == here,
                "names": [names[ident] for ident in add if ident in names],
            })
        return claimed

    def _remember_saves(self, rom: dict[str, Any]) -> None:
        """Note what the platform's save folder holds before the emulator runs.

        Flycast, PPSSPP and Citra name a save after a product, disc or title id,
        so the honest way to learn which file is this game's is to watch which one
        the emulator writes.  The panel has the answer from the next launch on, and
        the post-play upload has it immediately.
        """
        if self.library is None or not self.library_active():
            return
        try:
            self.library.invalidate()
            artifacts = self.library.artifacts(self._saves_platform(rom))
        except Exception:  # noqa: BLE001 - a library miss must not block a launch
            return
        with self._lock:
            self._player_before[str(int(rom["id"]))] = {
                str(item.get("id")): _fingerprint(item) for item in artifacts
            }

    def _learn_saves(self, rom: dict[str, Any]) -> list[str]:
        """Claim the saves the emulator wrote for the game that just closed.

        Only files that changed while this game was running are taken, and only
        ones no other game has claimed.  Without a baseline nothing is claimed: an
        unclaimed VMU that was already there is someone else's, and binding a whole
        folder to whichever game was played last is how saves get mixed up.
        """
        if self.library is None or not self.library_active():
            return []
        with self._lock:
            before = self._player_before.pop(str(int(rom["id"])), None)
        if before is None:
            return []
        self.library.invalidate()
        try:
            artifacts = self.library.artifacts(self._saves_platform(rom))
        except Exception:  # noqa: BLE001 - a library miss must not break the sync
            return []
        mine = set(self.library.bindings(int(rom["id"])))
        claimed = self.library.claimed_elsewhere(int(rom["id"]))
        found: list[str] = []
        for item in artifacts:
            ident = str(item.get("id"))
            if ident in mine or ident in claimed:
                continue
            if item.get("kind") not in LIBRARY_SAVE_KINDS:
                continue
            if item.get("platform_scope") == "shared":
                # RetroArch's one folder holds every system's saves, so a change
                # there says nothing about this platform; the name match covers the
                # case where the file really is this game's.
                continue
            if before.get(ident) != _fingerprint(item):
                found.append(ident)
        if found:
            self.library.bind(int(rom["id"]), sorted(mine | set(found)))
            self.log(f"save sync: rom {rom['id']} now owns {len(found)} save(s) the emulator wrote")
        return found

    def set_active_slot(self, server: dict[str, Any] | None, rom_id: int, slot: str) -> str:
        cleaned = _clean_slot(slot)
        if not cleaned:
            raise SaveSyncError("A sync slot needs a name made of letters, digits, dots, dashes or underscores.",
                                {"status": "error"})
        self.state.set_slot(f"{self._server_key(server)}|{int(rom_id)}", cleaned)
        self.log(f"save sync: rom {rom_id} syncs slot {cleaned}")
        return cleaned

    def create_slot(self, rom: dict[str, Any], mapping: dict[str, Any],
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
        context = self.save_context(server_key, rom, mapping, cleaned)
        if context.reason:
            raise SaveSyncError(context.reason, {"status": "unsupported"})
        local = context.saves
        result: dict[str, Any] = {"slot": cleaned, "seeded": False, "file": ""}
        if seed and local:
            identity = self.identity(client, server)
            item = {"do": "upload", "slot": cleaned, "local": local[0], "reason": "slot created"}
            self._push(client, server_key, rom_id, item, identity, mapping, rom=rom)
            result.update({"seeded": True, "file": local[0].name,
                           "save_id": item.get("save_id")})
        self.log(f"save sync: rom {rom_id} created slot {cleaned}"
                 + (" (seeded from this machine)" if result["seeded"] else ""))
        return result

    def saves_for(self, rom: dict[str, Any], mapping: dict[str, Any],
                  client, server: dict[str, Any] | None) -> dict[str, Any]:
        """Server saves (every version), local saves and the active slot."""
        settings = self.settings()
        server_key = self._server_key(server)
        rom_id = int(rom["id"])
        slot = self.active_slot(server_key, rom_id)
        # RomM's own pairing of a save name to a rom id is what attributes a VMU, a
        # disc id or a title id to this game.  Read it before the local side, so the
        # panel can tell this game's save from the rest of the folder.
        identity: dict[str, Any] | None = None
        rows: list[dict[str, Any]] = []
        unsupported = ""
        try:
            identity = self.identity(client, server)
            rows = client.saves(rom_id=rom_id) or []
        except SaveSyncUnsupported:
            self._unsupported.add(server_key)
            unsupported = "This RomM server has no save-sync API."
        except RomMError as exc:
            if not _unsupported_error(exc):
                raise
            self._unsupported.add(server_key)
            unsupported = "This RomM server has no save-sync API."
        names = [str(row.get("file_name") or "") for row in rows if row.get("file_name")]
        context = self.save_context(server_key, rom, mapping, slot,
                                    server_names=names)
        # A card that names its own game is claimed for it before the panel is
        # drawn, so the operator sees the save under the right game instead of a
        # list to choose from.
        claimed = self._claim_identified(client, rom, context)
        if claimed:
            context = self.save_context(server_key, rom, mapping, slot,
                                        server_names=names)
        out: dict[str, Any] = {
            "rom_id": rom_id,
            "slot": slot,
            "provider": context.provider,
            "binding": [str(item.get("id")) for item in self._bound(rom)],
            # Saves on this machine that no game has claimed.  They are offered, not
            # assigned: pairing a product code to a ROM by name would be a guess, and
            # showing them as if they were this game's is how the panel came to list
            # one Dreamcast game's save under another.
            "bindable": list(context.bindable),
            "supported": context.supported,
            "sync": self.snapshot(),
            "server": [],
            "slots": [],
            "local": [],
            "playing": "",
            "playing_at": "",
            "root": context.root,
            # What this machine will read the save with; a download can ask RomM
            # to convert the save for this core.
            "emulator": str(mapping.get("launcher_name") or mapping.get("launcher") or ""),
            "core": str(mapping.get("core") or ""),
            "title_id": context.title_id,
            # Saves just bound to the game whose name they carry.
            "claimed": claimed,
        }
        if identity is not None:
            out["device"] = identity.get("device_id") or "token"
        if context.reason:
            out["reason"] = context.reason
            return out
        local = context.saves
        main = local[0] if local else None
        out["playing"] = main.name if main else ""
        out["playing_at"] = (
            main.extra.get("mtime_iso")
            or (datetime.fromtimestamp(main.mtime, timezone.utc).isoformat() if main.mtime else "")
        ) if main else ""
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
                # What the save itself calls the game it holds, when it says so.
                "title": save.extra.get("title") or "",
            }
            for save in local
        ]
        if unsupported:
            out["supported"] = False
            out["reason"] = unsupported
            return out
        rows = sorted(rows, key=lambda row: str(row.get("updated_at") or ""), reverse=True)
        newest: dict[str, Any] = {}
        for row in rows:
            key = row.get("slot")
            if key and key not in newest:
                newest[key] = row.get("id")
        synced = False
        for row in rows:
            item = _save_public(row)
            item["current"] = bool(row.get("slot")) and newest.get(row.get("slot") or "") == row.get("id")
            item["matches_local"] = bool(main and main.hash and row.get("content_hash") == main.hash)
            # A channel's current save carries no slot of its own, and on a library
            # provider the head RomM hands a client is exactly that row: the same
            # bytes in it mean this machine and the server agree.
            same_slot = (row.get("slot") or None) in (None, "") or (row.get("slot") or None) == (slot or None)
            if item["matches_local"] and same_slot and (item["current"] or not row.get("slot")):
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
        # RomM 5.5 files saves as channels (one playthrough of one ROM file) and
        # versions each sync as a snapshot. The slot rows above stay, because a
        # legacy upload still lands there; the channels are what the Save data
        # tab shows, with their history and the pin/branch controls.
        try:
            out.update(self.channels_for(rom, client, server_key))
        except RomMError as exc:
            if not _unsupported_error(exc):
                raise
            out["channels"] = []
            out["channels_supported"] = False
        out["limits"] = self.sync_limits(client, server_key)
        return out

    # -- channels and snapshots -------------------------------------------
    #
    # RomM 5.5 keeps each channel's newest SNAPSHOT_RETENTION snapshots plus any
    # pinned one, and leaves an unpinned branch for
    # SNAPSHOT_BRANCH_LIFETIME_DAYS.  The numbers are the server's, so they come
    # from the heartbeat rather than being guessed here.

    def sync_limits(self, client, server_key: str) -> dict[str, Any]:
        """The server's snapshot limits, read once every few minutes."""
        cached = self._limits.get(server_key)
        now = time.monotonic()
        if cached is not None and now - cached[0] < 300:
            return dict(cached[1])
        limits: dict[str, Any] = {}
        try:
            block = client.heartbeat().get("SAVE_SYNC") or {}
            if isinstance(block, dict):
                for key, name in (("SNAPSHOT_RETENTION", "retention"),
                                  ("SNAPSHOT_BRANCH_LIFETIME_DAYS", "branch_days")):
                    value = block.get(key)
                    if isinstance(value, int) and value > 0:
                        limits[name] = value
        except (RomMError, AttributeError):
            limits = {}
        self._limits[server_key] = (now, limits)
        return dict(limits)

    def channels_for(self, rom: dict[str, Any], client,
                     server_key: str) -> dict[str, Any]:
        """Every channel on this game's ROM file, with its current snapshot."""
        if server_key in self._snapshots_unsupported:
            return {"channels": [], "channels_supported": False}
        file_id = self._rom_file_id(client, rom)
        if not file_id:
            return {"channels": [], "channels_supported": True, "rom_file_id": 0}
        try:
            rows = client.channels(rom_file_id=file_id) or []
        except RomMError as exc:
            if _unsupported_error(exc):
                self._snapshots_unsupported.add(server_key)
                return {"channels": [], "channels_supported": False}
            raise
        rows = [row for row in rows if isinstance(row, dict)]
        return {
            "channels": [_channel_public(row) for row in rows],
            "channels_supported": True,
            "rom_file_id": file_id,
        }

    def snapshots_for(self, rom: dict[str, Any], client,
                      server_key: str, channel_id: str,
                      cursor: str | int | None = None,
                      limit: int = 30) -> dict[str, Any]:
        """One channel's history, newest first, with the channel's own row."""
        if server_key in self._snapshots_unsupported:
            raise SaveSyncError(
                "This RomM server has no save channels.",
                {"status": "unsupported", "channel_id": channel_id},
            )
        channel = self._channel(client, server_key, channel_id)
        if channel is None:
            raise SaveSyncError("No such save channel on RomM.", {"status": "error"})
        file_id = self._rom_file_id(client, rom)
        if file_id and channel.get("rom_file_id") not in (None, file_id):
            raise SaveSyncError("That save channel belongs to a different game.",
                                {"status": "error"})
        page = client.snapshots(channel_id, limit=limit, cursor=cursor) or []
        page = [row for row in page if isinstance(row, dict)]
        oldest = page[-1].get("id") if page else None
        return {
            "channel": _channel_public(channel),
            "snapshots": [_snapshot_public(row) for row in page],
            "cursor": oldest if page and len(page) >= limit else None,
            "more": bool(page) and len(page) >= limit,
            "limits": self.sync_limits(client, server_key),
        }

    def snapshot_action(self, rom: dict[str, Any], mapping: dict[str, Any],
                        client, server: dict[str, Any] | None, body: dict[str, Any]) -> dict[str, Any]:
        """Restore, fork or pin a snapshot, as RomM's Save data tab does.

        - **restore** makes an older snapshot the channel's new current; the
          server nests it as the new snapshot's parent, so no bytes travel.
        - **fork** starts a new channel from a snapshot, which is how a branch is
          kept without touching the playthrough it came from.
        - **pin** keeps a snapshot past the channel's retention limit.
        """
        server_key = self._server_key(server)
        op = str(body.get("op") or "").strip().lower()
        channel_id = str(body.get("channel_id") or "").strip()
        snapshot_id = int(body.get("snapshot_id") or 0)
        if op not in ("restore", "fork", "pin", "unpin"):
            raise SaveSyncError("Unknown save channel action.", {"status": "error"})
        if not channel_id:
            raise SaveSyncError("A save channel is required.", {"status": "error"})
        channel = self._channel(client, server_key, channel_id)
        if channel is None:
            raise SaveSyncError("No such save channel on RomM.", {"status": "error"})
        if op in ("pin", "unpin"):
            if snapshot_id <= 0:
                raise SaveSyncError("A snapshot is required.", {"status": "error"})
            row = client.set_snapshot_pinned(snapshot_id, op == "pin") or {}
            return {"channel": _channel_public(channel),
                    "snapshot": _snapshot_public(row) if row else None}
        if snapshot_id <= 0:
            raise SaveSyncError("A snapshot is required.", {"status": "error"})
        snapshot = client.json("GET", f"/api/snapshots/{int(snapshot_id)}") or {}
        if not isinstance(snapshot, dict) or int(snapshot.get("id") or 0) != snapshot_id:
            raise SaveSyncError("That snapshot is not on RomM any more.", {"status": "error"})
        file_id = int(channel.get("rom_file_id") or 0) or self._rom_file_id(client, rom)
        if not file_id:
            raise SaveSyncError("This game has no file a channel can hold.",
                                {"status": "error"})
        identity = self.identity(client, server) or {}
        manifest: dict[str, Any] = {
            "rom_file_id": int(file_id),
            "parent_snapshot_id": snapshot_id,
        }
        if snapshot.get("is_hardcore"):
            manifest["is_hardcore"] = True
        if op == "restore":
            manifest["channel_id"] = channel_id
            manifest["expected_current_id"] = channel.get("current_snapshot_id")
        else:
            label = str(body.get("label") or "").strip() or self._fork_label(channel)
            manifest["label"] = label
            manifest["expected_current_id"] = None
        try:
            result = client.push_snapshot_manifest(
                manifest, device_id=identity.get("device_id") or None
            ) or {}
        except RomMError as exc:
            if exc.status == 409:
                raise SaveSyncError(
                    "Another device pushed to this channel first. Refresh and try "
                    "again — the earlier push is kept as a branch.",
                    {"status": "branch", "channel_id": channel_id},
                ) from None
            if _unsupported_error(exc):
                self._snapshots_unsupported.add(server_key)
                raise SaveSyncError("This RomM server has no save channels.",
                                    {"status": "unsupported"}) from None
            raise
        refreshed = self._channel(client, server_key,
                                  str(result.get("channel_id") or channel_id))
        self._channels_settled.discard(channel_id)
        return {
            "ok": True,
            "op": op,
            "snapshot": _snapshot_public(result),
            "channel": _channel_public(refreshed or channel),
        }

    @staticmethod
    def _fork_label(channel: dict[str, Any]) -> str:
        base = str(channel.get("label") or "default").strip() or "default"
        return _clean_slot(f"{base} fork")[:64]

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

    def restore_save(self, rom: dict[str, Any], mapping: dict[str, Any],
                     client, server: dict[str, Any] | None, save_id: int) -> dict[str, Any]:
        """Write one server save here and make it this game's synced save."""
        server_key = self._server_key(server)
        rom_id = int(rom["id"])
        slot = self.active_slot(server_key, rom_id)
        context = self.save_context(server_key, rom, mapping, slot)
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
        # A library save is named the way its emulator names it — `T40301N_00_vmu_save_A1.bin`,
        # a title id — so a restore has to put it back under that name.  Writing it
        # under the ROM's name leaves the emulator reading the old file.
        server_name = _zip_stem(str(save.get("file_name") or ""))
        library = context.provider == "emulibrary"
        backup = ""
        if content[:4] == b"PK\x03\x04" or "zip" in content_type:
            target_dir = os.path.join(root, server_name if library and server_name else stem)
            if os.path.isdir(target_dir):
                backup = _backup_path(target_dir)
                import shutil

                shutil.rmtree(target_dir, ignore_errors=True)
            _extract_zip(content, target_dir)
            name = os.path.basename(target_dir)
            local = LocalSave(path=target_dir, name=name, slot=slot,
                              is_dir=True, size=_size_of(target_dir), mtime=_newest_mtime(target_dir),
                              hash=folder_hash(target_dir))
        else:
            if not extension:
                extension = "." + slot[len(SIDECAR_PREFIX):] if slot.startswith(SIDECAR_PREFIX) else ".srm"
            target = os.path.join(root, stem + extension)
            if library:
                restored = _emulator_save_name(server_name, stem, slot)
                target = os.path.join(root, restored or stem + extension)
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
            self._push(client, server_key, rom_id, item, identity, mapping, rom=rom)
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

    def upload_local(self, rom: dict[str, Any], mapping: dict[str, Any],
                     client, server: dict[str, Any] | None, name: str) -> dict[str, Any]:
        """Upload one of this machine's saves as the game's synced save."""
        unsupported = self.unsupported(mapping)
        if unsupported:
            raise SaveSyncError(unsupported, {"status": "unsupported"})
        server_key = self._server_key(server)
        rom_id = int(rom["id"])
        slot = self.active_slot(server_key, rom_id)
        context = self.save_context(server_key, rom, mapping, slot)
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
            if not matches_rom_stem(clean, stem):
                raise SaveSyncError("That file does not belong to this game.", {"status": "error"})
            local = LocalSave(path=path, name=clean, slot=slot, is_dir=os.path.isdir(path),
                              size=_size_of(path), mtime=_newest_mtime(path),
                              hash=folder_hash(path) if os.path.isdir(path) else _md5_file(path))
        identity = self.identity(client, server)
        try:
            head = self._head_like(self._server_saves(client, rom_id), local.slot)
        except RomMError:
            head = None
        if head and local.hash and head.get("content_hash") == local.hash:
            # RomM already holds exactly this save; a forced upload would only
            # add an identical version.  It can still be a legacy row, so the
            # snapshot RomM would make by hand is made here.
            self.state.put(f"{server_key}|{rom_id}|{local.slot}", {
                "local_hash": local.hash, "server_hash": local.hash,
                "save_id": head.get("id"), "path": local.path,
                "synced_at": datetime.now(timezone.utc).isoformat(),
            })
            self._ensure_snapshot(client, server_key, rom, head, mapping, identity)
            return {"slot": local.slot, "file": local.name, "save_id": head.get("id"),
                    "bytes": 0, "no_op": True}
        item = {"do": "upload", "slot": local.slot, "local": local, "reason": "manual upload"}
        self._push(client, server_key, rom_id, item, identity, mapping, rom=rom)
        self.state.set_slot(f"{server_key}|{rom_id}", local.slot)
        return {"slot": local.slot, "file": local.name, "save_id": item.get("save_id"),
                "bytes": item.get("bytes") or 0}

    def download_save(self, client, save_id: int, core: str = "") -> tuple[bytes, str, str, bool]:
        """Bytes, media type, file name and whether RomM converted them.

        `core` asks RomM 5.5 to convert the save for the emulator that will read
        it (a melonDS DS save becomes a DeSmuME one).  A server that cannot
        convert answers 400/422/503; the stored file is served instead, so a
        download never fails over a conversion the user did not need.
        """
        converted = False
        try:
            response = client.open_save_content(
                int(save_id), optimistic=False, core=core or None
            )
        except RomMError as exc:
            if not core or exc.status not in (400, 404, 409, 422, 501, 503):
                raise
            self.log(f"save {save_id}: RomM could not convert it for {core} ({exc}); "
                     "downloading the stored file")
            response = client.open_save_content(int(save_id), optimistic=False)
        else:
            converted = bool(core)
        try:
            data = response.read(MAX_UPLOAD + 1)
            content_type = response.headers.get("Content-Type") or "application/octet-stream"
            disposition = response.headers.get("Content-Disposition") or ""
            # A converted save is named for the emulator it is for, and the
            # server says where it belongs relative to the save root.
            save_path = response.headers.get("X-Save-Path") or ""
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
        if save_path:
            target = urllib.parse.unquote(save_path).replace("\\", "/").rstrip("/")
            if target:
                name = target.rsplit("/", 1)[-1] or name
        return data, content_type, name or f"save-{int(save_id)}.bin", converted

    def watch_exit(self, process, rom: dict[str, Any], mapping: dict[str, Any],
                   client, server: dict[str, Any] | None) -> None:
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
                self.after_play(rom, mapping, client, server)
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
                  identity: dict[str, Any], root: str, stem: str,
                  *, named: bool = False) -> None:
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
            if named and not (local and local.is_dir):
                # A library save's folder is named the way the emulator names it
                # (a title id, a product code); RomM stored that name with a .zip
                # suffix when it archived the folder.
                folder = _zip_stem(str(op.get("file_name") or ""))
                if folder:
                    target_dir = os.path.join(root, folder)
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
            if named and not (local and not local.is_dir):
                # Restoring a VMU or a disc-id save must put it back under the name
                # the emulator looks for, not under the ROM's name -- and RomM's
                # own version tag is stripped from a plain save's name.
                server_name = _emulator_save_name(str(op.get("file_name") or ""), stem, slot)
                if server_name and server_name not in (".", ".."):
                    target = os.path.join(root, server_name)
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
              identity: dict[str, Any], mapping: dict[str, Any],
              rom: dict[str, Any] | None = None) -> None:
        """Upload without duplicating a version the slot already holds.

        RomM only promotes an existing version when `overwrite` is false.  A
        409 means the slot moved since this device last synced; a save the user
        chose, or one an emulator just wrote, then wins explicitly.
        """
        try:
            self._upload(client, server_key, rom_id, item, identity, mapping, overwrite=False,
                         rom=rom)
        except RomMError as exc:
            if exc.status != 409:
                raise
            self._upload(client, server_key, rom_id, item, identity, mapping, overwrite=True,
                         rom=rom)

    def _upload(self, client, server_key: str, rom_id: int, item: dict[str, Any],
                identity: dict[str, Any], mapping: dict[str, Any], overwrite: bool,
                rom: dict[str, Any] | None = None) -> None:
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
        self._file_as_snapshot(client, server_key, rom, item, identity, mapping, result)

    # -- snapshots --------------------------------------------------------
    #
    # RomM files saves as channels: one playthrough of one ROM file, which holds a
    # current save and a history of snapshots.  A save written through the older
    # slot API is accepted, but unless a channel already exists it sits there as a
    # legacy row that RomM's UI labels "Older client" and offers to convert.  One
    # push with `copy_of` names that save, so the server copies the bytes it has
    # just stored and the upload becomes a real snapshot with history.

    def _rom_file_id(self, client, rom: dict[str, Any]) -> int:
        """The ROM file a channel keys to: the one an emulator loads."""
        cached = self._rom_files.get(int(rom["id"]))
        if cached is not None:
            return cached
        files = [item for item in rom.get("files") or [] if isinstance(item, dict)]
        files = [item for item in files
                 if not item.get("missing_from_fs")
                 and str(item.get("category") or "game") not in MEDIA_CATEGORIES | ADDENDA_CATEGORIES]
        if not files:
            detail = client.rom(int(rom["id"])) or {}
            rom = {**rom, "files": detail.get("files") or rom.get("files") or []}
            files = [item for item in rom.get("files") or [] if isinstance(item, dict)]
            files = [item for item in files
                     if not item.get("missing_from_fs")
                     and str(item.get("category") or "game") not in MEDIA_CATEGORIES | ADDENDA_CATEGORIES]
        if not files:
            return 0
        loaders = {"cue", "gdi", "m3u", "ccd", "mds", "toc"}
        ordered = sorted(files, key=lambda item: str(item.get("file_name") or "").lower())
        preferred = [item for item in ordered
                     if str(item.get("file_name") or "").rsplit(".", 1)[-1].lower() in loaders]
        chosen = (preferred or ordered)[0]
        file_id = int(chosen.get("id") or 0)
        if file_id:
            self._rom_files[int(rom["id"])] = file_id
        return file_id

    def _channel_label(self, slot: str) -> str:
        """The channel a legacy slot files its save under."""
        label = str(slot or SLOT)
        return "default" if label in ("autosave", "default") else label

    def _channel(self, client, server_key: str, channel_id: str) -> dict[str, Any] | None:
        """One channel as the server reports it, with its current snapshot."""
        try:
            rows = client.json("GET", "/api/channels", {"channel_id": channel_id}) or []
        except RomMError as exc:
            if exc.status in (404, 405):
                self._snapshots_unsupported.add(server_key)
                self.log("save sync: this RomM server has no save channels; saves stay legacy")
                return None
            self.log(f"save sync: channel {channel_id} could not be read: {exc}")
            return None
        if isinstance(rows, dict):
            rows = rows.get("items") or []
        for row in rows:
            if isinstance(row, dict) and str(row.get("id")) == str(channel_id):
                return row
        return None

    def _head_for(self, rows: list[dict[str, Any]], slot: str) -> dict[str, Any] | None:
        """The newest server save in one slot."""
        head = None
        for row in rows:
            if (row.get("slot") or None) != (slot or None):
                continue
            if head is None or str(row.get("updated_at") or "") > str(head.get("updated_at") or ""):
                head = row
        return head

    def _head_like(self, rows: list[dict[str, Any]], slot: str) -> dict[str, Any] | None:
        """The save this slot would compare against, slotted or channel-held.

        A channel's current save has no slot of its own, so a machine that already
        has those bytes finds no row in its slot and uploads a duplicate of a save
        the server is serving it.  Fall back to the channel-held row, and only then
        to the newest row there is.
        """
        exact = self._head_for(rows, slot)
        if exact is not None:
            return exact
        loose = [row for row in rows if not row.get("slot")]
        if loose:
            return max(loose, key=lambda row: str(row.get("updated_at") or ""))
        return max(rows, key=lambda row: str(row.get("updated_at") or "")) if rows else None

    def _ensure_snapshot(self, client, server_key: str, rom: dict[str, Any] | None,
                         row: dict[str, Any] | None, mapping: dict[str, Any],
                         identity: dict[str, Any] | None = None) -> None:
        """Make a save RomM filed as a legacy row into its channel's snapshot.

        A channel with no current save holds only rows an older client wrote, and
        RomM's UI labels those "Older client" and offers to convert them by hand.
        The push uses `copy_of`, so the server copies the bytes it already stores.

        This also has to run when nothing is uploaded: a re-upload of bytes the
        server already has is a no-op, and the launch check takes the same path,
        so a legacy row would otherwise stay one for ever.
        """
        if not row or rom is None or server_key in self._snapshots_unsupported:
            return
        save_id = int(row.get("id") or 0)
        channel_id = str(row.get("channel_id") or "")
        if not save_id or not channel_id or channel_id in self._channels_settled:
            return
        channel = self._channel(client, server_key, channel_id)
        if channel is None:
            return
        current = channel.get("current") or None
        if current:
            self._channels_settled.add(channel_id)
            if int((current.get("save") or {}).get("id") or 0) != save_id:
                # The bridge declined this upload on purpose (hardcore, a neutral
                # current, another emulator's save); forcing a push would branch.
                self.log(f"save sync: save {save_id} stays legacy; channel {channel_id} "
                         f"keeps snapshot {current.get('id')}")
            return
        file_id = self._rom_file_id(client, rom)
        if not file_id:
            self.log(f"save sync: rom {rom.get('id')} has no file for a channel; save {save_id} stays legacy")
            return
        emulator = str(mapping.get("launcher") or mapping.get("core") or "") or None
        core = str(mapping.get("core") or "") or None
        try:
            snapshot = client.push_snapshot(
                file_id,
                save_id=save_id,
                channel_id=channel_id,
                label=str(channel.get("label") or self._channel_label(str(row.get("slot") or SLOT))),
                device_id=(identity or {}).get("device_id") or "",
                emulator=emulator,
                core=core,
            )
        except RomMError as exc:
            if exc.status in (404, 405):
                # A server without save channels: keep the upload, stop asking.
                self._snapshots_unsupported.add(server_key)
                self.log("save sync: this RomM server has no save channels; saves stay legacy")
                return
            self.log(f"save sync: save {save_id} stayed legacy: {exc}")
            return
        self._channels_settled.add(channel_id)
        self.log(
            f"save sync: save {save_id} is snapshot {(snapshot or {}).get('id')} "
            f"in channel {(snapshot or {}).get('channel_id') or channel_id}"
        )

    def _file_as_snapshot(self, client, server_key: str, rom: dict[str, Any] | None,
                          item: dict[str, Any], identity: dict[str, Any],
                          mapping: dict[str, Any], result: dict[str, Any] | None) -> None:
        """Name an upload as a snapshot when the server left it a legacy row."""
        save_id = int((result or {}).get("id") or item.get("save_id") or 0)
        if not save_id:
            return
        self._ensure_snapshot(
            client, server_key, rom,
            {"id": save_id, "channel_id": (result or {}).get("channel_id"),
             "slot": item.get("slot")},
            mapping, identity,
        )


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


def _snapshot_public(row: dict[str, Any]) -> dict[str, Any]:
    """One snapshot as the Save data tab draws it."""
    save = row.get("save") if isinstance(row.get("save"), dict) else {}
    device = row.get("device") if isinstance(row.get("device"), dict) else {}
    states = row.get("states") if isinstance(row.get("states"), dict) else {}
    state_slots = sum(len(slots) for slots in states.values() if isinstance(slots, dict))
    return {
        "id": int(row.get("id") or 0),
        "kind": str(row.get("kind") or ""),
        "channel_id": row.get("channel_id") or "",
        "parent_snapshot_id": row.get("parent_snapshot_id"),
        "created_at": row.get("created_at") or "",
        "emulator": str(row.get("emulator") or ""),
        "device": str(device.get("name") or device.get("client") or ""),
        "is_own_device": bool(device.get("is_own")),
        "is_hardcore": bool(row.get("is_hardcore")),
        "is_pinned": bool(row.get("is_pinned")),
        "pin_count": int(row.get("pin_count") or 0),
        "is_public": bool(row.get("is_public")),
        "save_id": int(save.get("id") or 0),
        "file_name": str(save.get("file_name") or ""),
        "size": int(save.get("file_size_bytes") or 0),
        "content_hash": str(save.get("content_hash") or ""),
        "save_emulator": str(save.get("emulator") or ""),
        "save_core": str(save.get("core") or ""),
        "state_slots": state_slots,
        "thumbnail": bool(row.get("thumbnail")),
    }


def _channel_public(row: dict[str, Any]) -> dict[str, Any]:
    """One channel with its current snapshot, as the Save data tab draws it."""
    current = row.get("current") if isinstance(row.get("current"), dict) else None
    return {
        "id": str(row.get("id") or ""),
        "label": str(row.get("label") or "default"),
        "is_own": bool(row.get("is_own")),
        "owner": str(row.get("owner_username") or ""),
        "is_public": bool(row.get("is_public")),
        "is_hardcore": bool(row.get("is_hardcore")),
        "current_snapshot_id": row.get("current_snapshot_id"),
        "snapshot_count": int(row.get("snapshot_count") or 0),
        "rom_file_id": row.get("rom_file_id"),
        "created_at": row.get("created_at") or "",
        "updated_at": row.get("updated_at") or "",
        "current": _snapshot_public(current) if current else None,
    }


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
