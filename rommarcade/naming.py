"""Naming and path rules for installed games and firmware.

These are the pieces every install path shares: what a game's files are, what
its folder or file is called on this machine, and where a platform's folder
lives.  Nothing here depends on a provider: a mapping says where the
platform's folder is and the rest is arithmetic.
"""

from __future__ import annotations

import os
from typing import Any

MEDIA_CATEGORIES = {"manual", "walkthrough", "screenshot", "soundtrack"}
# Files that are applied over a game rather than being one.  RomM 5.5 tags a
# patch and an update explicitly, so a patch sitting beside its base game is not
# mistaken for the game when naming or installing it.
ADDENDA_CATEGORIES = {"patch", "update"}


class InstallError(RuntimeError):
    """An install step worth showing to the user as-is.

    ``payload`` rides along to the JSON body so a refusal can name what it
    collided with (an active job id, the rom that owns the destination) instead
    of only a sentence.
    """

    def __init__(self, message: str, payload: dict[str, Any] | None = None):
        super().__init__(message)
        self.payload = payload or {}


def _game_files(rom: dict[str, Any]) -> list[dict[str, Any]]:
    """The ROM's own files, without documents or soundtrack tracks.

    RomM lists manuals, walkthroughs, screenshots and soundtrack files in the
    same ``files`` array as the game.  Counting those as extra ROM files made a
    game with a manual look like a multi-file install and changed its target
    name; only launchable content belongs in these decisions.
    """
    files = [f for f in (rom.get("files") or []) if isinstance(f, dict)]
    return [f for f in files
            if str(f.get("category") or "game") not in MEDIA_CATEGORIES | ADDENDA_CATEGORIES]


def rom_file(rom: dict[str, Any]) -> dict[str, Any] | None:
    files = _game_files(rom)
    top = [f for f in files if f.get("is_top_level")] or files
    if not top:
        return None
    return top[0]


def is_multi_file(rom: dict[str, Any]) -> bool:
    """True when the game is a tree, not one file.

    RomM sets ``has_multiple_files`` for folders, but a single archive that
    contains a whole game (an Xbox rip, for example) reports ``False`` while
    its ``files`` list holds every member.  Either shape must install into a
    directory and be extracted.
    """
    return bool(rom.get("has_multiple_files")) or len(_game_files(rom)) > 1


def sanitize_name(name: str) -> str:
    cleaned = str(name).replace("\x00", "").replace("/", "-").replace("\\", "-").strip()
    cleaned = cleaned.lstrip(".")
    return cleaned or "rom"


def rom_target_name(rom: dict[str, Any]) -> str:
    if is_multi_file(rom):
        stem = rom.get("fs_name_no_ext") or rom.get("fs_name") or rom.get("name") or f"rom-{rom.get('id')}"
        return sanitize_name(stem)
    file_info = rom_file(rom) or {}
    name = file_info.get("file_name") or rom.get("fs_name") or rom.get("file_name")
    if not name:
        base = rom.get("name") or f"rom-{rom.get('id')}"
        extension = rom.get("fs_extension") or ""
        return sanitize_name(base + (("." + extension) if extension else ""))
    return sanitize_name(name)


def install_path(rom: dict[str, Any], mapping: dict[str, Any]) -> str:
    directory = mapping.get("path") or ""
    if not directory:
        raise InstallError(
            f"No game folder is set for {mapping.get('name') or 'this platform'}. "
            "Choose where games should be stored in Settings, Emulators."
        )
    return os.path.join(directory, rom_target_name(rom))


def bios_target(firmware: dict[str, Any], bios_root: str) -> str:
    relative = str(firmware.get("file_path") or "").replace("\\", "/").lstrip("/")
    if relative.startswith("bios/"):
        relative = relative[len("bios/") :]
    elif relative == "bios":
        relative = ""
    parts = [p for p in relative.split("/") if p and p not in (".", "..")]
    file_name = sanitize_name(firmware.get("file_name") or "firmware.bin")
    return os.path.join(bios_root, *parts, file_name)


def _save_matches(name: str, stem: str) -> bool:
    """Whether a save file belongs to one ROM.

    The emulator names a save after the ROM file, so the stem has to match
    whole: ``Game (USA).srm`` belongs to ``Game (USA)``, while
    ``Game (USA) (En,Fr).srm`` is another ROM's save that merely starts with
    the same words.  RetroArch keeps every system in one saves folder, so
    accepting a shared prefix let a sibling game's save be taken for this
    one: it was uploaded into this game's slot and the real save then read as
    a conflict.
    """
    lowered = name.lower()
    wanted = stem.lower()
    return lowered == wanted or lowered.startswith(wanted + ".")


def matches_rom_stem(name: str, stem: str) -> bool:
    """Whether a save name belongs to one ROM, by the emulator's naming rule."""
    return bool(name and stem) and _save_matches(name, stem)
