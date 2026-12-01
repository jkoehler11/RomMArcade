"""EmuDeck integration: find its trees, map RomM platforms and launch games.

EmuDeck owns the emulators; RomMArcade only has to hand a ROM to the right
launcher.  Everything here is read-only discovery plus one detached exec, so a
user's EmuDeck setup is never rewritten.
"""

from __future__ import annotations

import glob
import json
import os
import re
import io
import shutil
import subprocess
import urllib.request
import zipfile
import sys
import threading
import time
from typing import Any

# RomM files the app must not treat as game content (install targets, stems).
MEDIA_CATEGORIES = {"manual", "walkthrough", "screenshot", "soundtrack"}

# RomM's fs_slug is normally the EmuDeck folder name.  These are the real
# disagreements between the two catalogues.
ALIASES: dict[str, list[str]] = {
    "ngc": ["gc"],
    "gc": ["gc"],
    "3ds": ["n3ds"],
    "n3ds": ["n3ds"],
    "dc": ["dreamcast"],
    "dreamcast": ["dreamcast"],
    "sega32": ["sega32x"],
    "sega32x": ["sega32x"],
    "sega-cd": ["segacd"],
    "megadrive": ["genesis"],
    "genesis": ["genesis"],
    "gg": ["gamegear"],
    "gamegear": ["gamegear"],
    "sms": ["mastersystem"],
    "mastersystem": ["mastersystem"],
    "ps1": ["psx"],
    "playstation": ["psx"],
    "psx": ["psx"],
    "famicom": ["nes"],
    "nes": ["nes"],
    "superfamicom": ["snes"],
    "snes": ["snes"],
    "turbografx16": ["pcengine"],
    "tg16": ["pcengine"],
    "pcengine": ["pcengine"],
    "pcenginecd": ["pcenginecd"],
    "turbografxcd": ["pcenginecd"],
    "nsw": ["switch"],
    "switch": ["switch"],
    "wiiu": ["wiiu"],
    "wii": ["wii"],
    "n64": ["n64"],
    "gb": ["gb"],
    "gbc": ["gbc"],
    "gba": ["gba"],
    "nds": ["nds"],
    "saturn": ["saturn"],
    "atari2600": ["atari2600"],
    "atari5200": ["atari5200"],
    "atari7800": ["atari7800"],
    "lynx": ["atarilynx", "lynx"],
    "xbox360": ["xbox360"],
    "xbox": ["xbox"],
    "psp": ["psp"],
    "ps3": ["ps3"],
    "ps4": ["ps4"],
    "arcade": ["arcade"],
    "mame": ["arcade", "mame"],
    "fbneo": ["arcade"],
    "naomi": ["arcade"],
    "model2": ["model2"],
    "virtualboy": ["virtualboy"],
    "wonderswan": ["wonderswan"],
    "wonderswancolor": ["wonderswancolor"],
    "ngp": ["ngp"],
    "ngpc": ["ngpc"],
    "vectrex": ["vectrex"],
    "c64": ["c64"],
    "amiga": ["amiga"],
    "amigacd32": ["amigacd32"],
    "dos": ["dos"],
    "scummvm": ["scummvm"],
    "easyrpg": ["easyrpg"],
    "pico8": ["pico8"],
    "ports": ["ports"],
}

# Systems whose EmuDeck setup includes a dedicated emulator launcher.
STANDALONE: dict[str, list[str]] = {
    "gc": ["dolphin-emu", "dolphin"],
    "wii": ["dolphin-emu", "dolphin"],
    "wiiu": ["cemu"],
    "psx": ["duckstation"],
    "ps2": ["pcsx2-qt", "pcsx2"],
    "psp": ["ppsspp"],
    "nds": ["melonds"],
    "n3ds": ["azahar", "lime3ds", "citra"],
    "switch": ["ryujinx", "sudachi", "yuzu"],
    "dreamcast": ["flycast"],
    "xbox": ["xemu-emu", "xemu"],
    "xbox360": ["xenia-emu", "xenia"],
    "ps3": ["rpcs3"],
    "ps4": ["shadps4"],
    "psvita": ["vita3k"],
    "model2": ["model-2-emulator", "supermodel"],
    "scummvm": ["scummvm"],
    "saturn": ["retroarch"],
    "arcade": ["retroarch"],
}

# Preferred libretro core per system, best first.  Only a core that exists on
# disk is ever chosen, so a partial RetroArch install degrades to the launcher
# without -L rather than to a black window.
CORES: dict[str, list[str]] = {
    "nes": ["mesen", "nestopia", "fceumm"],
    "fds": ["mesen", "nestopia"],
    "snes": ["snes9x", "bsnes", "mesen-s"],
    "gb": ["gambatte", "sameboy", "mgba"],
    "gbc": ["gambatte", "sameboy", "mgba"],
    "gba": ["mgba", "gambatte", "vbam"],
    "genesis": ["genesis_plus_gx", "picodrive"],
    "gamegear": ["genesis_plus_gx", "gearsystem"],
    "mastersystem": ["genesis_plus_gx", "gearsystem"],
    "sega32x": ["picodrive"],
    "segacd": ["genesis_plus_gx"],
    "n64": ["mupen64plus_next"],
    "atari2600": ["stella"],
    "atari5200": ["a5200", "atari800"],
    "atari7800": ["prosystem"],
    "atarilynx": ["mednafen_lynx", "handy"],
    "lynx": ["mednafen_lynx", "handy"],
    "pcengine": ["mednafen_pce_fast", "mednafen_pce"],
    "pcenginecd": ["mednafen_pce"],
    "neogeo": ["fbneo", "mame"],
    "arcade": ["fbneo", "mame", "mame2003_plus"],
    "mame": ["mame", "fbneo"],
    "saturn": ["kronos", "mednafen_saturn"],
    "psp": ["ppsspp"],
    "nds": ["melondsds", "melonds", "desmume"],
    "virtualboy": ["mednafen_vb"],
    "wonderswan": ["mednafen_wswan"],
    "wonderswancolor": ["mednafen_wswan"],
    "ngp": ["mednafen_ngp"],
    "ngpc": ["mednafen_ngp"],
    "vectrex": ["vecx"],
    "c64": ["vice_x64sc"],
    "amiga": ["puae"],
    "amigacd32": ["puae"],
    "dos": ["dosbox_pure"],
    "scummvm": ["scummvm"],
    "easyrpg": ["easyrpg"],
    "3do": ["opera"],
    "pcfx": ["mednafen_pcfx"],
    "atari800": ["atari800"],
    "chailove": ["chailove"],
}

EMULATOR_LABELS = {
    "retroarch": "RetroArch",
    "dolphin-emu": "Dolphin",
    "dolphin": "Dolphin",
    "cemu": "Cemu",
    "duckstation": "DuckStation",
    "pcsx2-qt": "PCSX2",
    "pcsx2": "PCSX2",
    "ppsspp": "PPSSPP",
    "melonds": "melonDS",
    "azahar": "Azahar",
    "lime3ds": "Lime3DS",
    "citra": "Citra",
    "ryujinx": "Ryujinx",
    "yuzu": "yuzu",
    "sudachi": "Sudachi",
    "flycast": "Flycast",
    "xenia-emu": "Xenia",
    "xenia": "Xenia",
    "xemu-emu": "xemu",
    "xemu": "xemu",
    "rpcs3": "RPCS3",
    "shadps4": "shadPS4",
    "vita3k": "Vita3K",
    "model-2-emulator": "Model 2 Emulator",
    "supermodel": "Supermodel",
    "scummvm": "ScummVM",
}

# Official project pages, used when EmuDeck cannot install the emulator for the
# user.  Keyed by the EmuDeck launcher id.
EMULATOR_WEBSITES = {
    "retroarch": "https://www.retroarch.com/",
    "dolphin-emu": "https://dolphin-emu.org/",
    "dolphin": "https://dolphin-emu.org/",
    "cemu": "https://cemu.info/",
    "duckstation": "https://www.duckstation.org/",
    "pcsx2-qt": "https://pcsx2.net/",
    "pcsx2": "https://pcsx2.net/",
    "ppsspp": "https://www.ppsspp.org/",
    "melonds": "https://melonds.kuribo64.net/",
    "azahar": "https://azahar-emu.org/",
    "lime3ds": "https://lime3ds.github.io/",
    "citra": "https://citra-emu.org/",
    "ryujinx": "https://ryujinx.app/",
    "yuzu": "https://yuzu-emu.org/",
    "sudachi": "https://github.com/sudachi-emu/sudachi",
    "flycast": "https://github.com/flyinghead/flycast",
    "xenia": "https://xenia.jp/",
    "xenia-emu": "https://xenia.jp/",
    "xemu-emu": "https://xemu.app/",
    "xemu": "https://xemu.app/",
    "rpcs3": "https://rpcs3.net/",
    "shadps4": "https://shadps4.net/",
    "vita3k": "https://vita3k.org/",
    "supermodel": "https://www.supermodel3.com/",
    "scummvm": "https://www.scummvm.org/",
}

# BIOS files an emulator cannot boot without when RomM does not track them as
# firmware.  Keyed by launcher id; the files live directly in the EmuDeck BIOS
# folder (xemu resolves them from <bios>/mcpx_1.0.bin and <bios>/Complex_4627*.bin).
EMULATOR_BIOS_SPEC: dict[str, list[dict[str, Any]]] = {
    "xemu-emu": [
        {"name": "mcpx_1.0.bin", "size": 512, "aliases": []},
        {
            "name": "Complex_4627v1.03.bin",
            "size": 1024 * 1024,
            "aliases": [
                "Complex_4627.bin", "Complex_4627v1.00.bin",
                "Complex_4627v1.02.bin", "Complex_4627v1.04.bin",
            ],
        },
    ],
}
EMULATOR_BIOS_SPEC["xemu"] = EMULATOR_BIOS_SPEC["xemu-emu"]


def cemu_keys_path() -> str:
    """Cemu's user-data keys file, which is separate from the EmuDeck BIOS copy."""
    if sys.platform == "darwin":
        return os.path.join(os.path.expanduser("~"), "Library", "Application Support", "Cemu", "keys.txt")
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
        return os.path.join(base, "Cemu", "keys.txt")
    return os.path.join(os.path.expanduser("~"), ".local", "share", "Cemu", "keys.txt")


def _key_values(path: str) -> list[str]:
    """Read the key lines Cemu understands without ever exposing their values."""
    values: list[str] = []
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            for raw in handle:
                value = raw.split("#", 1)[0].strip()
                if re.fullmatch(r"[0-9A-Fa-f]{32}|[0-9A-Fa-f]{48}", value):
                    values.append(value)
    except OSError:
        return []
    return values


def cemu_keys_status(emulation_root: str, dest: str = "") -> dict[str, Any]:
    source = os.path.join(emulation_root, "bios", "keys.txt") if emulation_root else ""
    target = dest or cemu_keys_path()
    source_values = _key_values(source) if source else []
    target_values = _key_values(target) if target else []
    known = {item.casefold() for item in target_values}
    missing = [value for value in source_values if value.casefold() not in known]
    return {
        "source": source,
        "target": target,
        "source_keys": len(source_values),
        "target_keys": len(target_values),
        "missing_keys": len(missing),
        "present": bool(target_values) and not missing,
    }


def sync_cemu_keys(emulation_root: str, dest: str = "") -> dict[str, Any]:
    """Merge EmuDeck's disc keys into Cemu's own keys file.

    EmuDeck keeps a full key database in ``bios/keys.txt``. Cemu reads its own
    user-data copy; a fresh install often contains only the common key and then
    fails every encrypted WUD/WUX with "Could not decrypt title". Merge instead
    of replace so user-added keys survive, and keep a timestamped backup.
    """
    source = os.path.join(emulation_root, "bios", "keys.txt") if emulation_root else ""
    target = dest or cemu_keys_path()
    if not source or not os.path.isfile(source):
        return {"status": "no-source", **cemu_keys_status(emulation_root, target)}
    source_values = _key_values(source)
    target_values = _key_values(target)
    known = {value.casefold() for value in target_values}
    missing = [value for value in source_values if value.casefold() not in known]
    if not missing:
        return {"status": "present", **cemu_keys_status(emulation_root, target)}
    try:
        os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
        backup = ""
        if os.path.isfile(target):
            backup = f"{target}.bak-{time.strftime('%Y%m%d-%H%M%S')}"
            shutil.copy2(target, backup)
            with open(target, "a", encoding="utf-8") as handle:
                handle.write("\n")
                handle.write("\n".join(missing))
                handle.write("\n")
        else:
            shutil.copy2(source, target)
        os.chmod(target, 0o600)
    except OSError as exc:
        raise EmuDeckError(
            f"Cemu's key file could not be updated at {target}: {exc}. "
            "Copy Emulation/bios/keys.txt there manually and try again."
        ) from exc
    return {
        "status": "updated",
        "added": len(missing),
        "backup": backup,
        **cemu_keys_status(emulation_root, target),
    }

# A few systems need the same files whichever emulator/core runs them.  These
# are the EmuDeck requirements (RetroBIOS) and are merged with the launcher's
# own list; keep this to files that are genuinely required, not region variants.
PLATFORM_BIOS: dict[str, list[dict[str, Any]]] = {
    "dreamcast": [
        {"name": "dc_boot.bin", "size": 2 * 1024 * 1024, "aliases": [], "folder": "platform"},
        {"name": "dc_flash.bin", "size": 128 * 1024, "aliases": [], "folder": "platform"},
    ],
}
EMULATOR_BIOS: dict[str, list[str]] = {
    key: [entry["name"] for entry in entries] for key, entries in EMULATOR_BIOS_SPEC.items()
}


def _folder_files(folder: str) -> dict[str, str]:
    try:
        return {name.casefold(): name for name in os.listdir(folder)}
    except OSError:
        return {}


def bios_status(launcher_id: str, bios_root: str, platform_slug: str = "") -> list[dict[str, Any]]:
    """Where each required BIOS file is, whether its size is right, and how to fix it."""
    specs = list(EMULATOR_BIOS_SPEC.get((launcher_id or "").casefold(), []))
    specs += list(PLATFORM_BIOS.get((platform_slug or "").casefold(), []))
    seen: set[str] = set()
    specs = [spec for spec in specs if not (spec["name"].casefold() in seen or seen.add(spec["name"].casefold()))]
    if not specs:
        return []
    root_files = _folder_files(bios_root) if bios_root else {}
    platform_folder = os.path.join(bios_root, platform_slug) if bios_root and platform_slug else ""
    platform_files = _folder_files(platform_folder) if platform_folder else {}
    out: list[dict[str, Any]] = []
    for spec in specs:
        name = spec["name"]
        size = int(spec["size"])
        aliases = list(spec.get("aliases") or [])
        in_platform = spec.get("folder") == "platform" and bool(platform_folder)
        target_folder = platform_folder if in_platform else bios_root
        target_files = platform_files if in_platform else root_files
        other_folder = bios_root if in_platform else platform_folder
        other_files = root_files if in_platform else platform_files
        entry: dict[str, Any] = {
            "name": name,
            "size": size,
            "path": os.path.join(target_folder, name) if target_folder else "",
            "aliases": aliases,
            "found": "",
            "actual_size": 0,
            "status": "missing",
            "can_repair": False,
        }
        # Exact name where the emulator reads it.
        actual_name = target_files.get(name.casefold())
        if actual_name:
            path = os.path.join(target_folder, actual_name)
            actual = os.path.getsize(path)
            entry.update(found=path, actual_size=actual)
            entry["status"] = "present" if actual == size else "invalid"
            out.append(entry)
            continue
        # A known alias in the right folder is usable as-is.
        for alias in aliases:
            actual_name = target_files.get(alias.casefold())
            if actual_name:
                path = os.path.join(target_folder, actual_name)
                actual = os.path.getsize(path)
                entry.update(found=path, actual_size=actual)
                entry["status"] = "alias" if actual == size else "invalid"
                entry["can_repair"] = actual == size
                break
        if entry["found"]:
            out.append(entry)
            continue
        # The right file in the other location can be copied into place.
        for candidate in [name] + aliases:
            actual_name = other_files.get(candidate.casefold()) if other_folder else None
            if actual_name:
                path = os.path.join(other_folder, actual_name)
                actual = os.path.getsize(path)
                entry.update(found=path, actual_size=actual)
                entry["status"] = "misplaced" if actual == size else "invalid"
                entry["can_repair"] = actual == size
                break
        out.append(entry)
    return out


def repair_emulator_bios(launcher_id: str, bios_root: str, platform_slug: str = "") -> dict[str, Any]:
    """Copy a valid file found under the platform folder or an alias to its expected path."""
    result: dict[str, Any] = {"copied": [], "failed": []}
    if not bios_root:
        return result
    for entry in bios_status(launcher_id, bios_root, platform_slug):
        if entry["status"] == "present":
            continue
        if entry["can_repair"] and entry["found"]:
            try:
                os.makedirs(os.path.dirname(entry["path"]) or bios_root, exist_ok=True)
                shutil.copy2(entry["found"], entry["path"])
                result["copied"].append({"name": entry["name"], "from": entry["found"]})
            except OSError as exc:
                result["failed"].append({"name": entry["name"], "reason": str(exc)})
        elif entry["status"] == "invalid":
            result["failed"].append({
                "name": entry["name"],
                "reason": f"{entry['actual_size']} bytes; expected {entry['size']}",
            })
    result["status"] = bios_status(launcher_id, bios_root, platform_slug)
    return result


def missing_emulator_bios(launcher_id: str, bios_root: str, platform_slug: str = "") -> list[str]:
    return [
        entry["name"] for entry in bios_status(launcher_id, bios_root, platform_slug)
        if entry["status"] != "present"
    ]


# System files an emulator needs beyond BIOS.  Keyed by launcher id; paths are
# relative to the EmuDeck storage folder.  A missing hard-drive image is a
# launch blocker; the EEPROM is reported but xemu can create one on first boot.
EMULATOR_STORAGE: dict[str, list[dict[str, Any]]] = {
    "xemu-emu": [
        {
            "kind": "hdd",
            "label": "Xbox hard drive",
            "dir": "xemu",
            "file": "xbox_hdd.qcow2",
            "size": 8 * 1024 ** 3,
            "download": "https://github.com/mborgerson/xemu-hdd-image/releases/latest/download/xbox_hdd.qcow2.zip",
            "member": "xbox_hdd.qcow2",
        },
        {
            "kind": "eeprom",
            "label": "Xbox EEPROM",
            "dir": "xemu",
            "file": "eeprom.bin",
            "size": 256,
        },
    ],
}
EMULATOR_STORAGE["xemu"] = EMULATOR_STORAGE["xemu-emu"]


def _qcow2_virtual_size(path: str) -> int:
    """The virtual disk size in a qcow2 header (0 when it is not qcow2)."""
    try:
        with open(path, "rb") as handle:
            header = handle.read(32)
    except OSError:
        return 0
    if len(header) < 32 or header[:4] != b"QFI\xfb":
        return 0
    return int.from_bytes(header[24:32], "big")


def storage_status(launcher_id: str, storage_root: str) -> list[dict[str, Any]]:
    specs = EMULATOR_STORAGE.get((launcher_id or "").casefold(), [])
    out: list[dict[str, Any]] = []
    for spec in specs:
        folder = os.path.join(storage_root, spec["dir"]) if storage_root else ""
        path = os.path.join(folder, spec["file"]) if folder else ""
        entry: dict[str, Any] = {
            "kind": spec["kind"],
            "label": spec["label"],
            "file": spec["file"],
            "path": path,
            "size": int(spec["size"]),
            "actual_size": 0,
            "virtual_size": 0,
            "present": False,
            "status": "missing",
            "download": spec.get("download") or "",
        }
        if path and os.path.isfile(path):
            actual = os.path.getsize(path)
            virtual = _qcow2_virtual_size(path) if spec["kind"] == "hdd" else 0
            entry.update(actual_size=actual, virtual_size=virtual)
            if spec["kind"] == "hdd":
                entry["present"] = actual > 0 and (virtual >= spec["size"] or actual >= spec["size"])
            else:
                entry["present"] = actual == spec["size"]
            entry["status"] = "present" if entry["present"] else "invalid"
        out.append(entry)
    return out


def download_emulator_storage(launcher_id: str, storage_root: str, kind: str = "hdd") -> dict[str, Any]:
    """Fetch a system image the emulator ships separately (xemu's HDD)."""
    specs = EMULATOR_STORAGE.get((launcher_id or "").casefold(), [])
    spec = next((item for item in specs if item["kind"] == kind), None)
    if spec is None:
        raise EmuDeckError(f"{launcher_id or 'This emulator'} has no {kind} image to download.")
    url = spec.get("download") or ""
    if not url:
        raise EmuDeckError(f"The {spec['label']} cannot be downloaded automatically.")
    if not storage_root:
        raise EmuDeckError("No EmuDeck storage folder was found.")
    folder = os.path.join(storage_root, spec["dir"])
    os.makedirs(folder, exist_ok=True)
    target = os.path.join(folder, spec["file"])
    try:
        with urllib.request.urlopen(url, timeout=120) as response:
            payload = response.read()
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            data = archive.read(spec.get("member") or spec["file"])
    except Exception as exc:
        raise EmuDeckError(f"Could not download the {spec['label']}: {exc}") from exc
    if spec["kind"] == "hdd" and data[:4] != b"QFI\xfb":
        raise EmuDeckError("The downloaded hard-drive image is not a qcow2 file.")
    if os.path.exists(target):
        shutil.copy2(target, f"{target}.bak-{time.strftime('%Y%m%d-%H%M%S')}")
    temporary = target + ".part"
    with open(temporary, "wb") as handle:
        handle.write(data)
    os.replace(temporary, target)
    return {"path": target, "bytes": len(data), "status": storage_status(launcher_id, storage_root)}


_LAUNCHER_CACHE: dict[str, Any] = {"fingerprint": None, "data": None, "lock": threading.Lock()}
_FLATPAK_CACHE: dict[str, Any] = {"at": 0.0, "apps": set()}
# Launchers whose script finds a sidecar binary at runtime; an empty backend
# string is not proof they are installed (ryujinx is the usual corpse).
SIDECAR_EMULATORS = {
    "ryujinx": "ryujinx",
    "yuzu": "yuzu",
    "sudachi": "sudachi",
    "citra": "citra",
    "lime3ds": "lime3ds",
    "xenia": "xenia",
    "xenia-emu": "xenia",
}


class EmuDeckError(RuntimeError):
    pass


def emudeck_settings_path() -> str:
    if sys.platform == "win32":
        root = os.environ.get("APPDATA") or os.path.expanduser("~")
        return os.path.join(root, "EmuDeck", "settings.json")
    if sys.platform == "darwin":
        return os.path.join(
            os.path.expanduser("~"), "Library", "Application Support", "EmuDeck", "settings.json"
        )
    return os.path.join(
        os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")),
        "EmuDeck",
        "settings.json",
    )


def _read_settings() -> dict[str, Any]:
    path = emudeck_settings_path()
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def resolve_roots(config: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return the active game tree, honouring explicit config overrides.

    Two kinds of tree can own the games: an EmuDeck ``Emulation`` folder, or a
    plain library the user chose when EmuDeck is not installed on this machine.
    An explicitly configured library wins over EmuDeck auto-detection: it is a
    decision the user made, while detection is only a guess.
    """
    config = config or {}
    emu_cfg = config.get("emudeck") or {}
    library = library_roots(config)
    if library["root"]:
        return {
            "mode": "library",
            "detected": False,
            "storage_path": os.path.dirname(library["root"]),
            "root": "",
            "roms_root": library["roms_root"],
            "bios_root": library["bios_root"],
            "launchers_root": "",
            "settings": _read_settings(),
            "library": library,
        }
    settings = _read_settings()
    manual = str(emu_cfg.get("root") or "").strip()
    settings_storage = str(settings.get("storagePath") or "").strip()
    storage = manual or settings_storage
    candidates: list[str] = []
    if manual:
        if os.path.basename(os.path.abspath(manual)) == "Emulation":
            # An explicit Emulation folder is a user decision; keep it.
            candidates.append(manual)
        else:
            # A storage base, not a tree: EmuDeck puts the tree in
            # <storagePath>/Emulation, and that is what its launchers use.
            if settings_storage:
                candidates.append(os.path.join(settings_storage, "Emulation"))
            candidates.append(os.path.join(manual, "Emulation"))
            candidates.append(manual)
    elif settings_storage:
        candidates.append(os.path.join(settings_storage, "Emulation"))
        candidates.append(settings_storage)
    # settings.json's romsPath names the real tree even when storagePath is a
    # storage folder or a parent that would make an extra Emulation level.
    for key in ("romsPath", "biosPath"):
        value = str(settings.get(key) or "").strip()
        if value:
            parent = os.path.dirname(os.path.abspath(os.path.expanduser(value)))
            if parent:
                candidates.append(parent)
    home = os.path.expanduser("~")
    candidates.extend(
        [
            os.path.join(home, "Emulation"),
            os.path.join(home, ".local", "share", "Emulation"),
        ]
    )
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA") or home
        local = os.environ.get("LOCALAPPDATA") or appdata
        candidates.extend(
            [
                os.path.join(appdata, "EmuDeck", "Emulation"),
                os.path.join(local, "EmuDeck", "Emulation"),
                os.path.join(home, "AppData", "Roaming", "EmuDeck", "Emulation"),
            ]
        )
    elif sys.platform == "darwin":
        candidates.extend(
            [
                os.path.join(home, "Library", "Application Support", "EmuDeck", "Emulation"),
                os.path.join(home, "Library", "Application Support", "Emulation"),
            ]
        )
    emulation_root = ""
    for candidate in candidates:
        if candidate and os.path.isdir(candidate):
            if os.path.basename(os.path.abspath(candidate)) == "Emulation":
                emulation_root = os.path.abspath(candidate)
            elif os.path.isdir(os.path.join(candidate, "roms")):
                emulation_root = os.path.abspath(candidate)
            if emulation_root:
                break
    if not emulation_root:
        return {
            "mode": "",
            "detected": False,
            "storage_path": storage,
            "root": "",
            "roms_root": "",
            "bios_root": "",
            "launchers_root": "",
            "settings": settings,
            "library": library,
        }
    roms = str(emu_cfg.get("roms_root") or os.path.join(emulation_root, "roms"))
    bios = str(emu_cfg.get("bios_root") or os.path.join(emulation_root, "bios"))
    launchers = str(
        emu_cfg.get("launchers_root") or os.path.join(emulation_root, "tools", "launchers")
    )
    return {
        "mode": "emudeck",
        "detected": True,
        "storage_path": storage or os.path.dirname(emulation_root),
        "root": emulation_root,
        "roms_root": roms,
        "bios_root": bios,
        "launchers_root": launchers,
        "settings": settings,
        "library": library,
    }


MIGRATION_CATEGORIES = ("bios", "roms", "saves", "storage")


def _looks_like_emulation_tree(path: str) -> bool:
    return (os.path.isdir(os.path.join(path, "bios"))
            or os.path.isdir(os.path.join(path, "roms")))


def _migration_scan_root(config: dict[str, Any], active_root: str) -> str:
    """Scan the folder that contains the active tree, never the whole home.

    The root override can be a grandparent (``/home/james``), and descending
    from there would find mounted NAS libraries and unrelated dumps.  An extra
    EmuDeck tree lives beside the active one, so its parent is enough.
    """
    return os.path.dirname(os.path.abspath(active_root)) or active_root


def _migration_candidates(scan_root: str, active_root: str) -> list[str]:
    active = os.path.realpath(active_root)
    found: set[str] = set()

    def consider(path: str) -> None:
        real = os.path.realpath(path)
        if real != active and _looks_like_emulation_tree(path):
            found.add(real)

    consider(scan_root)
    try:
        entries = list(os.scandir(scan_root))
    except OSError:
        entries = []
    for entry in entries:
        if entry.is_dir(follow_symlinks=False) and not entry.name.startswith("."):
            consider(entry.path)
    return sorted(found)


def _migration_plan(config: dict[str, Any] | None = None) -> dict[str, Any]:
    roots = resolve_roots(config)
    active = roots.get("root") or ""
    if not active:
        return {"active_root": "", "scan_root": "", "sources": [], "categories": {}, "totals": {}, "moves": []}
    active = os.path.abspath(active)
    scan_root = _migration_scan_root(config or {}, active)
    destinations = {
        "bios": roots.get("bios_root") or os.path.join(active, "bios"),
        "roms": roots.get("roms_root") or os.path.join(active, "roms"),
        "saves": os.path.join(active, "saves"),
        "storage": os.path.join(active, "storage"),
    }
    sources = _migration_candidates(scan_root, active)
    plan: dict[str, Any] = {
        "active_root": active,
        "scan_root": scan_root,
        "sources": [],
        "categories": {category: {
            "files": 0, "bytes": 0, "move_files": 0, "move_bytes": 0,
            "present_files": 0, "conflict_files": 0,
        } for category in MIGRATION_CATEGORIES},
        "totals": {"files": 0, "bytes": 0, "move_files": 0, "move_bytes": 0,
                   "present_files": 0, "conflict_files": 0},
        "moves": [],
        "samples": {"move": [], "conflict": []},
    }
    for source in sources:
        source_entry = {"root": source, "categories": {}, "totals": {
            "files": 0, "bytes": 0, "move_files": 0, "move_bytes": 0,
            "present_files": 0, "conflict_files": 0,
        }}
        for category in MIGRATION_CATEGORIES:
            source_folder = os.path.join(source, category)
            destination_folder = destinations[category]
            counts = source_entry["categories"].setdefault(category, {
                "files": 0, "bytes": 0, "move_files": 0, "move_bytes": 0,
                "present_files": 0, "conflict_files": 0,
            })
            if not os.path.isdir(source_folder):
                continue
            for dirpath, dirnames, filenames in os.walk(source_folder):
                dirnames[:] = [name for name in dirnames if not name.startswith(".")]
                for filename in filenames:
                    source_path = os.path.join(dirpath, filename)
                    if os.path.islink(source_path):
                        continue
                    try:
                        size = os.path.getsize(source_path)
                    except OSError:
                        continue
                    relative = os.path.relpath(source_path, source_folder)
                    destination_path = os.path.join(destination_folder, relative)
                    action = "move"
                    if os.path.lexists(destination_path):
                        try:
                            same = (os.path.isfile(destination_path)
                                    and os.path.getsize(destination_path) == size)
                        except OSError:
                            same = False
                        action = "present" if same else "conflict"
                    counts["files"] += 1
                    counts["bytes"] += size
                    plan["totals"]["files"] += 1
                    plan["totals"]["bytes"] += size
                    source_entry["totals"]["files"] += 1
                    source_entry["totals"]["bytes"] += size
                    if action == "move":
                        counts["move_files"] += 1
                        counts["move_bytes"] += size
                        plan["totals"]["move_files"] += 1
                        plan["totals"]["move_bytes"] += size
                        source_entry["totals"]["move_files"] += 1
                        source_entry["totals"]["move_bytes"] += size
                        plan["moves"].append({
                            "category": category, "source": source_path,
                            "destination": destination_path, "size": size,
                        })
                        if len(plan["samples"]["move"]) < 8:
                            plan["samples"]["move"].append({
                                "category": category, "name": relative, "size": size,
                                "source": source, "destination": destination_folder,
                            })
                    elif action == "present":
                        counts["present_files"] += 1
                        plan["totals"]["present_files"] += 1
                        source_entry["totals"]["present_files"] += 1
                    else:
                        counts["conflict_files"] += 1
                        plan["totals"]["conflict_files"] += 1
                        source_entry["totals"]["conflict_files"] += 1
                        if len(plan["samples"]["conflict"]) < 8:
                            plan["samples"]["conflict"].append({
                                "category": category, "name": relative, "size": size,
                            })
            for key in ("files", "bytes", "move_files", "move_bytes", "present_files", "conflict_files"):
                plan["categories"][category][key] += counts[key]
        if source_entry["totals"]["files"]:
            plan["sources"].append(source_entry)
    return plan


def migration_snapshot(config: dict[str, Any] | None = None) -> dict[str, Any]:
    plan = _migration_plan(config)
    return {key: value for key, value in plan.items() if key != "moves"}


def migration_move(config: dict[str, Any] | None = None) -> dict[str, Any]:
    plan = _migration_plan(config)
    active = plan.get("active_root") or ""
    result: dict[str, Any] = {
        "active_root": active, "moved_files": 0, "moved_bytes": 0,
        "present_files": plan.get("totals", {}).get("present_files", 0),
        "conflict_files": plan.get("totals", {}).get("conflict_files", 0),
        "failed": [], "removed_dirs": 0,
    }
    if not active:
        return result
    active_real = os.path.realpath(active)
    for item in plan.get("moves", []):
        source = item["source"]
        destination = item["destination"]
        try:
            parent_real = os.path.realpath(os.path.dirname(destination))
            if not (parent_real == active_real or parent_real.startswith(active_real + os.sep)):
                result["failed"].append({"name": os.path.basename(source), "reason": "outside the active tree"})
                continue
            os.makedirs(os.path.dirname(destination), exist_ok=True)
            if os.path.lexists(destination):
                result["conflict_files"] += 1
                continue
            shutil.move(source, destination)
            result["moved_files"] += 1
            result["moved_bytes"] += int(item.get("size") or 0)
        except OSError as exc:
            result["failed"].append({"name": os.path.basename(source), "reason": str(exc)})
    # Remove only directories that became empty; never touch a file.
    for source in plan.get("sources", []):
        for category in MIGRATION_CATEGORIES:
            folder = os.path.join(source["root"], category)
            if not os.path.isdir(folder):
                continue
            for dirpath, dirnames, filenames in os.walk(folder, topdown=False):
                try:
                    if not os.listdir(dirpath):
                        os.rmdir(dirpath)
                        result["removed_dirs"] += 1
                except OSError:
                    pass
    return result


def _library_root_value(raw: str) -> str:
    return os.path.normpath(os.path.abspath(os.path.expanduser(str(raw or "").strip())))


def library_roots(config: dict[str, Any] | None = None) -> dict[str, Any]:
    """Resolve the plain ``library`` config section into ROM and BIOS roots.

    ``mode: romm`` is the server's own layout (``<root>/roms`` plus
    ``<root>/bios``); ``mode: custom`` uses the folder itself for ROMs and a
    sibling ``bios`` folder unless the user pointed at a ``roms`` folder.
    """
    library = (config or {}).get("library") or {}
    mode = str(library.get("mode") or "").strip().lower()
    raw = str(library.get("root") or "").strip()
    root = _library_root_value(raw) if raw else ""
    roms = ""
    bios = ""
    if root:
        if mode == "romm":
            roms = os.path.join(root, "roms")
            bios = _library_root_value(library.get("bios_root")) if library.get("bios_root") else os.path.join(root, "bios")
        else:
            roms = root
            if library.get("bios_root"):
                bios = _library_root_value(library.get("bios_root"))
            elif os.path.basename(root) == "roms":
                bios = os.path.join(os.path.dirname(root), "bios")
            else:
                bios = os.path.join(root, "bios")
    return {
        "mode": mode if root else "",
        "root": root,
        "roms_root": roms,
        "bios_root": bios,
        "exists": bool(roms and os.path.isdir(roms)),
    }


def suggest_library_root(mode: str) -> str:
    home = os.path.expanduser("~")
    return os.path.join(home, "RomM" if str(mode or "").lower() == "romm" else "ROMs")


def plan_library(mode: str, root: str) -> dict[str, Any]:
    """Validate a requested layout and return the folders it would use."""
    mode = str(mode or "").strip().lower()
    if mode not in ("romm", "custom"):
        raise EmuDeckError("Choose the RomM layout or a folder of your own.")
    raw = str(root or "").strip()
    if not raw:
        raise EmuDeckError("Choose a folder for the game library.")
    expanded = os.path.expanduser(raw)
    if not os.path.isabs(expanded):
        raise EmuDeckError("Use an absolute folder path, for example " + suggest_library_root(mode))
    base = os.path.normpath(expanded)
    if base == os.path.sep:
        raise EmuDeckError("A library cannot be the filesystem root.")
    if os.path.exists(base) and not os.path.isdir(base):
        raise EmuDeckError(f"{base} is a file, not a folder.")
    if mode == "romm":
        roms = os.path.join(base, "roms")
        bios = os.path.join(base, "bios")
    else:
        roms = base
        bios = os.path.join(os.path.dirname(base), "bios") if os.path.basename(base) == "roms" else os.path.join(base, "bios")
    return {"mode": mode, "root": base, "roms_root": roms, "bios_root": bios}


def create_library(plan: dict[str, Any], platforms: list[dict[str, Any]]) -> dict[str, Any]:
    """Create a library tree, one folder per RomM platform with games.

    Existing folders win over new ones, including alias-named ones such as
    ``psx`` for a ``ps1`` platform, so pointing at a collection the user
    already has never duplicates it.
    """
    roms = str(plan.get("roms_root") or "")
    bios = str(plan.get("bios_root") or "")
    if not roms:
        raise EmuDeckError("The library plan has no ROM folder.")
    os.makedirs(roms, exist_ok=True)
    if bios:
        os.makedirs(bios, exist_ok=True)
    existing = sorted(
        name for name in os.listdir(roms) if os.path.isdir(os.path.join(roms, name))
    )
    created: list[str] = []
    mapped: list[dict[str, Any]] = []
    for platform in platforms:
        if platform.get("is_game_platform") is False:
            continue
        games = int(platform.get("game_count") or platform.get("rom_count") or 0)
        if games <= 0:
            continue
        slug = str(platform.get("fs_slug") or platform.get("slug") or "").strip()
        if not slug:
            continue
        found = find_platform_dir(slug, roms, existing)
        if found:
            mapped.append({"platform": slug, "dir": found, "created": False})
            continue
        folder = slug if re.fullmatch(r"[A-Za-z0-9._-]+", slug) else sanitize_name(slug)
        target = os.path.join(roms, folder)
        if not os.path.isdir(target):
            os.makedirs(target, exist_ok=True)
            created.append(folder)
        existing.append(folder)
        mapped.append({"platform": slug, "dir": folder, "created": True})
    return {"created": created, "platforms": mapped}


def _resolve_script_token(token: str, emulation_root: str) -> str:
    """Resolve the EmuDeck variables a launcher script puts in front of its binary."""
    text = str(token or "").strip().strip("\"'")
    home = os.path.expanduser("~")
    variables = {
        "${HOME}": home,
        "$HOME": home,
        "${romsPath}": os.path.join(emulation_root, "roms"),
        "$romsPath": os.path.join(emulation_root, "roms"),
        "${toolsPath}": os.path.join(emulation_root, "tools"),
        "$toolsPath": os.path.join(emulation_root, "tools"),
        "${biosPath}": os.path.join(emulation_root, "bios"),
        "$biosPath": os.path.join(emulation_root, "bios"),
        "${savesPath}": os.path.join(emulation_root, "saves"),
        "$savesPath": os.path.join(emulation_root, "saves"),
    }
    if not emulation_root:
        for key in [name for name in variables if "HOME" not in name]:
            variables[key] = ""
    for variable, value in variables.items():
        if value:
            text = text.replace(variable, value)
    if not text or "$" in text or not os.path.isabs(text):
        return ""
    return os.path.normpath(text)


def _script_backend(path: str, emulation_root: str = "") -> str:
    """What a launcher needs: a flatpak id, an AppImage, or a Proton/Wine exe.

    EmuDeck's Xenia launcher is a Proton wrapper around
    ``roms/xbox360/xenia_canary.exe``; there is no AppImage or flatpak to find,
    so readiness has to come from the executable the script names.
    """
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            text = handle.read(20000)
    except OSError:
        return ""
    match = re.search(r"flatpak\s+run\s+([A-Za-z0-9_.-]+)", text)
    if match:
        return "flatpak:" + match.group(1)
    missing = ""
    if re.search(r"proton-launch|\bwine\b", text, re.IGNORECASE):
        for token in re.findall(r"""[^\s"']+\.exe\b""", text, re.IGNORECASE):
            resolved = _resolve_script_token(token, emulation_root)
            if not resolved:
                continue
            if os.path.exists(resolved):
                return "proton:" + resolved
            missing = missing or "proton:" + resolved
        if missing:
            return missing
    for line in text.splitlines():
        if "AppImage" in line:
            for token in re.findall(r"""[^\s"']+\.AppImage""", line):
                resolved = _resolve_script_token(token, emulation_root)
                if not resolved:
                    continue
                if os.path.exists(resolved):
                    return "appimage:" + resolved
                missing = missing or "appimage:" + resolved
    return missing


def _backend_ready(backend: str, stem: str = "") -> bool:
    if not backend:
        return _launcher_binary_present(stem)
    kind, _, value = backend.partition(":")
    if kind == "proton":
        return os.path.exists(value)
    if kind == "appimage":
        return os.path.exists(value)
    if kind == "flatpak":
        flatpak = shutil.which("flatpak")
        if not flatpak:
            return True  # discovery is running somewhere without flatpak
        return value in _flatpak_apps()
    return True


def _flatpak_apps() -> set[str]:
    now = time.time()
    if now - float(_FLATPAK_CACHE["at"]) < 30 and _FLATPAK_CACHE["apps"]:
        return set(_FLATPAK_CACHE["apps"])
    flatpak = shutil.which("flatpak")
    apps: set[str] = set()
    if flatpak:
        try:
            out = subprocess.run(
                [flatpak, "list", "--app", "--columns=application"],
                capture_output=True,
                text=True,
                timeout=8,
            )
            apps = set(out.stdout.split())
        except (OSError, subprocess.SubprocessError):
            apps = set()
    _FLATPAK_CACHE["at"] = now
    _FLATPAK_CACHE["apps"] = apps
    return set(apps)


def _launcher_binary_present(stem: str) -> bool:
    wanted = SIDECAR_EMULATORS.get(stem)
    if not wanted:
        return True
    home = os.path.expanduser("~")
    roots = [
        os.path.join(home, "Applications"),
        os.path.join(home, ".local", "share", "Applications"),
    ]
    for root in roots:
        if not os.path.isdir(root):
            continue
        for pattern in ("*.AppImage", "*/*.AppImage", "publish/*", "*/*/*.AppImage"):
            for path in glob.glob(os.path.join(root, pattern)):
                if wanted in os.path.basename(path).lower():
                    return True
    return any(wanted in app.lower() for app in _flatpak_apps())


def discover_launchers(launchers_root: str, available_cores: set[str], emulation_root: str = "") -> list[dict[str, Any]]:
    if not os.path.isdir(launchers_root):
        return []
    patterns = ["*.sh"]
    if sys.platform == "win32":
        patterns.extend(["*.bat", "*.cmd"])
    elif sys.platform == "darwin":
        patterns.extend(["*.command"])
    seen: dict[str, dict[str, Any]] = {}
    paths = []
    for pattern in patterns:
        paths.extend(sorted(glob.glob(os.path.join(launchers_root, pattern))))
    for path in paths:
        stem = os.path.splitext(os.path.basename(path))[0]
        real = os.path.realpath(path)
        if real in {entry["real_path"] for entry in seen.values()}:
            continue
        backend = _script_backend(real, emulation_root)
        seen[stem] = {
            "id": stem,
            "name": EMULATOR_LABELS.get(stem, stem.replace("-", " ").title()),
            "path": path,
            "real_path": real,
            "backend": backend,
            "ready": _backend_ready(backend, stem),
        }
    return list(seen.values())


def mark_superseded(launchers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Flag a broken launcher variant whose emulator has a working one.

    EmuDeck can leave both ``xenia.sh`` (Proton, working) and ``xenia-emu.sh``
    (an AppImage that is gone).  Both are named Xenia, so counting the broken
    one as a missing emulator is a false warning and a duplicate in a picker.
    """
    ready_names = {
        str(launcher.get("name") or "").strip().lower()
        for launcher in launchers
        if launcher.get("ready")
    }
    for launcher in launchers:
        name = str(launcher.get("name") or "").strip().lower()
        launcher["superseded"] = bool(not launcher.get("ready") and name and name in ready_names)
    return launchers


def discover_cores() -> list[str]:
    home = os.path.expanduser("~")
    roots = [
        os.path.join(home, ".var/app/org.libretro.RetroArch/config/retroarch/cores"),
        os.path.join(home, ".config/retroarch/cores"),
        os.path.join(home, "Emulation/tools/retroarch/cores"),
    ]
    extensions = [".so"]
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA") or home
        roots.extend([
            os.path.join(appdata, "RetroArch", "cores"),
            os.path.join(home, "AppData", "Roaming", "RetroArch", "cores"),
        ])
        extensions = [".dll"]
    elif sys.platform == "darwin":
        roots.extend([
            os.path.join(home, "Library", "Application Support", "RetroArch", "cores"),
        ])
        extensions = [".dylib"]
    found: set[str] = set()
    for root in roots:
        if not os.path.isdir(root):
            continue
        for extension in extensions:
            for path in glob.glob(os.path.join(root, "*" + extension)):
                name = os.path.basename(path)
                stem = name[: -len(extension)]
                if stem.endswith("_libretro"):
                    stem = stem[: -len("_libretro")]
                found.add(stem)
    return sorted(found)


def retroarch_core_path(core: str) -> str:
    """RetroArch's -L takes the core's library path, not its catalogue name."""
    if not core:
        return ""
    home = os.path.expanduser("~")
    roots = [
        os.path.join(home, ".var/app/org.libretro.RetroArch/config/retroarch/cores"),
        os.path.join(home, ".config/retroarch/cores"),
        os.path.join(home, "Emulation/tools/retroarch/cores"),
    ]
    extension = ".so"
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA") or home
        roots.extend([
            os.path.join(appdata, "RetroArch", "cores"),
            os.path.join(home, "AppData", "Roaming", "RetroArch", "cores"),
        ])
        extension = ".dll"
    elif sys.platform == "darwin":
        roots.append(os.path.join(home, "Library", "Application Support", "RetroArch", "cores"))
        extension = ".dylib"
    for root in roots:
        path = os.path.join(root, f"{core}_libretro{extension}")
        if os.path.isfile(path):
            return path
    return ""


def _normalize_dir(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def canonical_platform_dir(fs_slug: str, use_aliases: bool = True) -> str:
    """The EmuDeck folder name a platform uses, whether or not it exists yet.

    ``ALIASES`` is the catalogue of names where RomM and EmuDeck disagree.  A
    system that is not in the catalogue keeps its RomM ``fs_slug``: that is the
    folder EmuDeck/ES-DE would scan, and the user can still remap it later.
    ``use_aliases=False`` returns the plain RomM layout name a plain library
    uses.  Names that could leave the ROM root are rejected.
    """
    key = (fs_slug or "").strip().lower()
    if not key or key.startswith(".") or not re.fullmatch(r"[a-z0-9._-]+", key):
        return ""
    return (ALIASES.get(key) or [key])[0] if use_aliases else key


def find_platform_dir(fs_slug: str, roms_root: str, existing: list[str] | None = None) -> str | None:
    if not roms_root or not os.path.isdir(roms_root):
        return None
    existing = existing if existing is not None else sorted(
        d for d in os.listdir(roms_root) if os.path.isdir(os.path.join(roms_root, d))
    )
    lower = {d.lower(): d for d in existing}
    key = (fs_slug or "").lower()
    if key in lower:
        return lower[key]
    for alias in ALIASES.get(key, []):
        if alias.lower() in lower:
            return lower[alias.lower()]
    target = _normalize_dir(key)
    for directory in existing:
        if _normalize_dir(directory) == target:
            return directory
    return None


def choose_launcher(fs_slug: str, launchers: list[dict[str, Any]], cores: set[str] | None = None) -> dict[str, Any] | None:
    ready = {entry["id"]: entry for entry in launchers if entry.get("ready", True)}
    available = {entry["id"]: entry for entry in launchers}
    candidates = list(STANDALONE.get(fs_slug, []))
    for candidate in candidates:
        if candidate in ready:
            return ready[candidate]
    if "retroarch" in ready:
        if cores is None or choose_core(fs_slug, cores):
            return ready["retroarch"]
        if fs_slug not in STANDALONE:
            return ready["retroarch"]
    # Keep the intended emulator in the mapping even when its backend is
    # missing, so the game page can offer to install it instead of pretending
    # the platform was never mapped.
    for candidate in candidates:
        if candidate in available:
            return available[candidate]
    if candidates:
        # No launcher script at all: keep a stub so the mapping names the
        # emulator (xemu, RPCS3, …) and the game page can offer to install it.
        first = candidates[0]
        return {
            "id": first,
            "name": EMULATOR_LABELS.get(first, first.replace("-", " ").title()),
            "path": "",
            "real_path": "",
            "backend": "",
            "ready": False,
            "stub": True,
        }
    if "retroarch" in available:
        return available["retroarch"]
    return None


def choose_core(fs_slug: str, cores: set[str]) -> str | None:
    for candidate in CORES.get(fs_slug, []):
        if candidate in cores:
            return candidate
    return None


def platform_choices(fs_slug: str, launchers: list[dict[str, Any]], cores: list[str]) -> dict[str, Any]:
    """The launchers and RetroArch cores that can actually run one system.

    The mapping table used to offer every launcher and every installed core for
    every platform, which invites DuckStation on a Mega Drive.  This is the same
    knowledge ``choose_launcher`` uses, exposed for the picker.
    """
    key = (fs_slug or "").lower()
    available = [launcher for launcher in launchers if not launcher.get("superseded")]
    by_id = {launcher["id"]: launcher for launcher in available}
    wanted: list[str] = []
    for candidate in STANDALONE.get(key, []):
        if candidate in by_id and candidate not in wanted:
            wanted.append(candidate)
    installed = set(cores)
    core_names = [core for core in CORES.get(key, []) if core in installed]
    if key not in CORES and key not in STANDALONE:
        # An unknown system keeps every installed core: the list is a fallback,
        # not a claim about what it can run.
        core_names = sorted(installed)
    if (
        "retroarch" in by_id
        and "retroarch" not in wanted
        and (core_names or key not in STANDALONE)
    ):
        wanted.append("retroarch")
    if not wanted and key not in STANDALONE:
        # An unknown system has no rule to narrow by; a known one with nothing
        # installed stays empty on purpose, so no invalid emulator is offered.
        wanted = [launcher["id"] for launcher in available]
    return {
        "launchers": wanted,
        "cores": core_names,
        "core_launcher": "retroarch",
    }


def platform_mapping(
    platform: dict[str, Any],
    roots: dict[str, Any],
    launchers: list[dict[str, Any]],
    cores: list[str],
    overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Resolve one RomM platform to an EmuDeck folder, launcher and core."""
    overrides = overrides or {}
    fs_slug = str(platform.get("fs_slug") or platform.get("slug") or "")
    override = overrides.get(fs_slug) or overrides.get(str(platform.get("slug") or "")) or {}
    roms_root = roots.get("roms_root") or ""
    directory = override.get("dir") or find_platform_dir(fs_slug, roms_root)
    if not directory and roms_root and os.path.isdir(roms_root):
        # EmuDeck creates only the system folders selected during its setup.  A
        # platform it has not created yet still has a known folder name; keep
        # the target so the first install can create it instead of dead-ending
        # on "no game folder".  A plain library uses the RomM layout and keeps
        # its fs_slug, which is the folder create_library() made.
        directory = (
            canonical_platform_dir(fs_slug)
            if roots.get("mode") == "emudeck"
            else canonical_platform_dir(fs_slug, use_aliases=False)
        )
    path = os.path.join(roms_root, directory) if directory and roms_root else ""
    launcher = None
    launcher_id = override.get("launcher")
    if launcher_id:
        launcher = next((l for l in launchers if l["id"] == launcher_id), None)
    if launcher is None:
        launcher = choose_launcher(fs_slug, launchers, set(cores))
    elif not launcher.get("ready", False):
        # A stored preference for a variant EmuDeck left incomplete (the
        # AppImage Xenia, say) must not hide a working sibling launcher.
        fallback = choose_launcher(fs_slug, launchers, set(cores))
        if fallback is not None and fallback.get("ready", False):
            launcher = fallback
    core = override.get("core")
    if core is None:
        core = choose_core(fs_slug, set(cores)) if (launcher or {}).get("id") == "retroarch" else None
    launcher_key = (launcher or {}).get("id") or ""
    bios_root = roots.get("bios_root") or ""
    bios_state = bios_status(launcher_key, bios_root, fs_slug)
    storage_root = os.path.join(roots.get("root") or "", "storage") if roots.get("root") else ""
    storage_state = storage_status(launcher_key, storage_root)
    return {
        "platform": fs_slug,
        "slug": platform.get("slug"),
        "name": platform.get("display_name") or platform.get("name") or fs_slug,
        "dir": directory or "",
        "path": path,
        "exists": bool(path and os.path.isdir(path)),
        "launcher": (launcher or {}).get("id") or "",
        "launcher_name": (launcher or {}).get("name") or "",
        "launcher_path": (launcher or {}).get("path") or "",
        "launcher_ready": bool((launcher or {}).get("ready", False)),
        "launcher_url": EMULATOR_WEBSITES.get((launcher or {}).get("id") or "", ""),
        "bios_required": [entry["name"] for entry in bios_state],
        "bios_missing": [entry["name"] for entry in bios_state if entry["status"] != "present"],
        "bios_status": bios_state,
        "bios_folder": bios_root,
        "storage_status": storage_state,
        "storage_missing": [
            entry["label"] for entry in storage_state
            if entry["kind"] == "hdd" and entry["status"] != "present"
        ],
        "storage_folder": storage_root,
        "core": core or "",
        "source": "override" if override else ("alias" if directory and directory.lower() != fs_slug.lower() else "catalogue"),
    }


def _game_files(rom: dict[str, Any]) -> list[dict[str, Any]]:
    """The ROM's own files, without documents or soundtrack tracks.

    RomM lists manuals, walkthroughs, screenshots and soundtrack files in the
    same ``files`` array as the game.  Counting those as extra ROM files made a
    game with a manual look like a multi-file install and changed its target
    name; only launchable content belongs in these decisions.
    """
    files = [f for f in (rom.get("files") or []) if isinstance(f, dict)]
    return [f for f in files if str(f.get("category") or "game") not in MEDIA_CATEGORIES]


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
        raise EmuDeckError(
            f"No game folder is set for {mapping.get('name') or 'this platform'}. "
            "Choose where games should be stored in Settings, Emulators."
        )
    return os.path.join(directory, rom_target_name(rom))


def sanitize_name(name: str) -> str:
    cleaned = str(name).replace("\x00", "").replace("/", "-").replace("\\", "-").strip()
    cleaned = cleaned.lstrip(".")
    return cleaned or "rom"


def bios_target(firmware: dict[str, Any], bios_root: str) -> str:
    relative = str(firmware.get("file_path") or "").replace("\\", "/").lstrip("/")
    if relative.startswith("bios/"):
        relative = relative[len("bios/") :]
    elif relative == "bios":
        relative = ""
    parts = [p for p in relative.split("/") if p and p not in (".", "..")]
    file_name = sanitize_name(firmware.get("file_name") or "firmware.bin")
    return os.path.join(bios_root, *parts, file_name)


def save_roots(emulation_root: str, platform_dir: str, launcher: str = "") -> list[str]:
    """The emulator's own save and save-state folders for one platform."""
    if not emulation_root:
        return []
    launcher = (launcher or "").casefold()
    if launcher == "retroarch":
        return [
            os.path.join(emulation_root, "saves", "retroarch", "saves"),
            os.path.join(emulation_root, "saves", "retroarch", "states"),
        ]
    if launcher == "melonds":
        return [
            os.path.join(emulation_root, "saves", "melonds", "saves"),
            os.path.join(emulation_root, "saves", "melonds", "states"),
        ]
    directory = sanitize_name(platform_dir or "")
    if not directory:
        return []
    return [
        os.path.join(emulation_root, "saves", directory),
        os.path.join(emulation_root, "saves", directory, "states"),
    ]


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
    return (
        lowered == wanted
        or lowered.startswith(wanted + ".")
    )


def matches_rom_stem(name: str, stem: str) -> bool:
    """Whether a save name belongs to one ROM, by EmuDeck's naming rule."""
    return bool(name and stem) and _save_matches(name, stem)


def remove_game_saves(emulation_root: str, platform_dir: str, rom_stem: str, launcher: str = "") -> list[str]:
    """Remove save files and states whose names belong to one installed ROM.

    Only immediate children of EmuDeck's saves/states folders are touched, and
    only when the name is the ROM stem or the stem plus a suffix.  Memory-card
    images shared by a whole system are deliberately left alone.
    """
    removed: list[str] = []
    stem = sanitize_name(rom_stem or "")
    if not stem:
        return removed
    for root in save_roots(emulation_root, platform_dir, launcher):
        if not os.path.isdir(root):
            continue
        for name in os.listdir(root):
            if not _save_matches(name, stem):
                continue
            path = os.path.join(root, name)
            try:
                if os.path.islink(path) or os.path.isfile(path):
                    os.unlink(path)
                elif os.path.isdir(path):
                    shutil.rmtree(path)
                else:
                    continue
            except OSError:
                continue
            removed.append(os.path.relpath(path, emulation_root))
    return removed


def xemu_disc_path(file_path: str) -> str:
    """xemu only accepts an XISO image; find one for a loose-file game folder."""
    if os.path.isfile(file_path) and file_path.casefold().endswith((".iso", ".xiso")):
        return file_path
    if os.path.isdir(file_path):
        folder = file_path.rstrip("/\\")
        for name in ("rommarcade.iso", "game.iso", os.path.basename(folder) + ".iso"):
            candidate = os.path.join(folder, name)
            if os.path.isfile(candidate):
                return candidate
        try:
            for entry in sorted(os.listdir(folder)):
                if entry.casefold().endswith((".iso", ".xiso")):
                    return os.path.join(folder, entry)
        except OSError:
            pass
    sibling = file_path.rstrip("/\\") + ".iso"
    return sibling if os.path.isfile(sibling) else ""


RYUJINX_EXTENSIONS = (".nsp", ".xci", ".nca", ".nro", ".kip", ".kipx")


def ryujinx_game_path(file_path: str) -> str:
    """Ryujinx opens a game file, not an install folder; pick the largest NSP/XCI."""
    if os.path.isfile(file_path) and file_path.casefold().endswith(RYUJINX_EXTENSIONS):
        return file_path
    if not os.path.isdir(file_path):
        return ""
    candidates: list[tuple[int, str]] = []
    for dirpath, dirnames, filenames in os.walk(file_path):
        dirnames[:] = [name for name in dirnames if not name.startswith(".")]
        for filename in filenames:
            if filename.casefold().endswith(RYUJINX_EXTENSIONS):
                path = os.path.join(dirpath, filename)
                try:
                    candidates.append((os.path.getsize(path), path))
                except OSError:
                    continue
    return max(candidates)[1] if candidates else ""


def build_command(
    mapping: dict[str, Any], file_path: str, entry_slot: int | None = None
) -> list[str]:
    launcher = mapping.get("launcher_path") or ""
    if not launcher or not os.path.exists(launcher):
        raise EmuDeckError(
            f"No EmuDeck launcher is installed for {mapping.get('name') or 'this platform'}."
        )
    if sys.platform == "win32" and launcher.lower().endswith((".bat", ".cmd")):
        command = [os.environ.get("COMSPEC", "cmd.exe"), "/c", launcher]
    else:
        command = [launcher]
    if file_path.casefold().endswith(".zip") and os.path.isfile(file_path):
        with open(file_path, "rb") as handle:
            head = handle.read(512)
        if head.lstrip().lower().startswith((b"<!doctype", b"<html")):
            raise EmuDeckError(
                "This game's ZIP is an HTML page from the server, not a ROM. "
                "Reinstall it from RomM and check the copy on the server."
            )
    if mapping.get("launcher") in ("xemu", "xemu-emu"):
        disc = xemu_disc_path(file_path)
        if not disc:
            raise EmuDeckError(
                "xemu needs an XISO disc image, but this game is installed as loose files. "
                "Repack it with xdvdfs, or install it from an .iso."
            )
        return command + ["-dvd_path", disc]
    if mapping.get("launcher") in ("ryujinx", "ryujinx-canary"):
        game = ryujinx_game_path(file_path)
        if not game:
            raise EmuDeckError(
                "Ryujinx needs an NSP or XCI game file, but this install contains only loose files."
            )
        return command + [game]
    if mapping.get("launcher") == "cemu":
        # Cemu 2.x no longer treats a bare path as a game; it opens its game
        # list unless the file is passed with -g.
        return command + ["-g", file_path]
    if mapping.get("launcher") == "retroarch" and mapping.get("core"):
        core = mapping["core"]
        command += ["-L", retroarch_core_path(core) or core]
    if entry_slot is not None and mapping.get("launcher") == "retroarch":
        command += ["-e", str(int(entry_slot))]
    command.append(file_path)
    return command


def spawn_process(command: list[str], log_file: str, env: dict[str, str] | None = None,
                  cwd: str | None = None):
    """Start an emulator detached from the app, returning the process handle."""
    user_env = dict(os.environ)
    user_env.update(env or {})
    user_env.setdefault("HOME", os.path.expanduser("~"))
    if sys.platform.startswith("linux"):
        runtime = user_env.get("XDG_RUNTIME_DIR") or (
            f"/run/user/{os.getuid()}" if hasattr(os, "getuid") else ""
        )
        if runtime:
            user_env["XDG_RUNTIME_DIR"] = runtime
            if not user_env.get("WAYLAND_DISPLAY") and os.path.isdir(runtime):
                for socket in sorted(glob.glob(os.path.join(runtime, "wayland-*"))):
                    if not socket.endswith(".lock"):
                        user_env["WAYLAND_DISPLAY"] = os.path.basename(socket)
                        break
        user_env.setdefault("DISPLAY", ":0")
        # A service-launched app has no XAUTHORITY, and an X11 client then dies
        # with "Authorization required" instead of opening: read the session's
        # cookie from the runtime dir the same way the Wayland socket is found.
        if not user_env.get("XAUTHORITY") and runtime:
            try:
                for candidate in sorted(glob.glob(os.path.join(runtime, "xauth_*"))):
                    if os.path.isfile(candidate):
                        user_env["XAUTHORITY"] = candidate
                        break
            except OSError:
                pass
        # PyInstaller points LD_LIBRARY_PATH at the app bundle; an AppImage
        # emulator that inherits it loads the bundle's Qt/libc instead of its
        # own and segfaults before opening a window. Strip the packaging vars.
        for name in ("LD_LIBRARY_PATH", "PYTHONHOME", "PYTHONPATH"):
            user_env.pop(name, None)
        # Azahar's AppImage bundles Qt without the Wayland platform plugin; forcing
        # X11 through XWayland avoids its "Could not find the Qt platform plugin"
        # segfault when the desktop session exports QT_QPA_PLATFORM=wayland.
        if any("azahar" in os.path.basename(part).casefold() for part in command):
            user_env["QT_QPA_PLATFORM"] = "xcb"
        user_env["PATH"] = user_env.get("PATH", "") + ":" + os.path.expanduser("~/.local/bin")
    os.makedirs(os.path.dirname(log_file) or ".", exist_ok=True)
    handle = open(log_file, "ab", buffering=0)
    try:
        handle.write(
            f"\n--- {time.strftime('%Y-%m-%d %H:%M:%S')} rommarcade: {' '.join(command)}\n".encode()
        )
        kwargs: dict[str, Any] = {
            "stdout": handle,
            "stderr": subprocess.STDOUT,
            "stdin": subprocess.DEVNULL,
            "env": user_env,
        }
        if cwd:
            kwargs["cwd"] = cwd
        if sys.platform == "win32":
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
        else:
            kwargs["start_new_session"] = True
        process = subprocess.Popen(command, **kwargs)
    finally:
        handle.close()
    return process


def spawn(command: list[str], log_file: str, env: dict[str, str] | None = None) -> int:
    """Start an emulator detached from the app, returning its pid."""
    return spawn_process(command, log_file, env).pid


# -- displays ---------------------------------------------------------------
#
# A game window goes where its emulator and the desktop put it.  RomMArcade can
# only ask: RetroArch takes a monitor index, SDL-based emulators read
# SDL_VIDEO_FULLSCREEN_DISPLAY, and a Wayland compositor still has the last
# word.  The index is the position in the list below, so the UI stores the
# output's stable name and the launch resolves it again.

_WINDOWS_DISPLAYS = (
    "Add-Type -AssemblyName System.Windows.Forms; "
    "[System.Windows.Forms.Screen]::AllScreens | ForEach-Object { "
    "'{0}|{1}|{2}|{3}|{4}|{5}' -f $_.DeviceName, $_.Primary, "
    "$_.Bounds.X, $_.Bounds.Y, $_.Bounds.Width, $_.Bounds.Height }"
)


def _display_probe(command: list[str], timeout: float = 6.0) -> str:
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=timeout, check=False
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        return ""
    return result.stdout if result.returncode == 0 else ""


def _finish_displays(displays: list[dict[str, Any]]) -> list[dict[str, Any]]:
    for index, display in enumerate(displays):
        display["index"] = index
        display.setdefault("label", display.get("name") or f"Display {index + 1}")
        display.setdefault("width", 0)
        display.setdefault("height", 0)
        display.setdefault("primary", False)
    return displays


def _parse_kscreen(text: str) -> list[dict[str, Any]]:
    """KDE Plasma: kscreen-doctor -j, one entry per enabled output."""
    try:
        data = json.loads(text or "{}")
    except ValueError:
        return []
    displays: list[dict[str, Any]] = []
    for output in data.get("outputs") or []:
        if not output.get("connected", True) or not output.get("enabled", True):
            continue
        size: dict[str, Any] = {}
        for mode in output.get("modes") or []:
            if str(mode.get("id")) == str(output.get("currentModeId")):
                size = mode.get("size") or {}
                break
        geometry = output.get("geometry") or {}
        name = str(output.get("name") or f"output-{output.get('id')}")
        displays.append({
            "name": name,
            "label": name,
            "width": int(size.get("width") or geometry.get("width") or 0),
            "height": int(size.get("height") or geometry.get("height") or 0),
            "primary": output.get("priority") == 1,
        })
    return _finish_displays(displays)


def _parse_xrandr(text: str) -> list[dict[str, Any]]:
    """X11: `xrandr --listmonitors` lines such as `0: +*DP-3 2560/597x1440/336+1920+0  DP-3`."""
    displays: list[dict[str, Any]] = []
    for line in (text or "").splitlines():
        match = re.match(r"\s*\d+:\s+\+?(\*?)(\S+)\s+(\d+)/\d+x(\d+)/\d+\S*", line)
        if not match:
            continue
        displays.append({
            "name": match.group(2),
            "label": match.group(2),
            "primary": match.group(1) == "*",
            "width": int(match.group(3)),
            "height": int(match.group(4)),
        })
    return _finish_displays(displays)


def _parse_windows(text: str) -> list[dict[str, Any]]:
    """Windows: PowerShell Screen.AllScreens rows, name|primary|x|y|width|height."""
    displays: list[dict[str, Any]] = []
    for line in (text or "").splitlines():
        parts = [part.strip() for part in line.strip().split("|")]
        if len(parts) != 6:
            continue
        name = parts[0] or f"DISPLAY{len(displays) + 1}"
        displays.append({
            "name": name,
            "label": name.rsplit("\\", 1)[-1],
            "primary": parts[1].casefold() == "true",
            "width": int(parts[4] or 0),
            "height": int(parts[5] or 0),
        })
    return _finish_displays(displays)


def _parse_wlr(text: str) -> list[dict[str, Any]]:
    """wlroots: `wlr-randr --json`."""
    try:
        rows = json.loads(text or "[]")
    except ValueError:
        return []
    displays: list[dict[str, Any]] = []
    for row in rows if isinstance(rows, list) else []:
        if not row.get("enabled", True):
            continue
        current = next((m for m in row.get("modes") or [] if m.get("current")), {}) or {}
        name = str(row.get("name") or f"output-{len(displays)}")
        displays.append({
            "name": name,
            "label": name,
            "primary": False,
            "width": int(current.get("width") or 0),
            "height": int(current.get("height") or 0),
        })
    return _finish_displays(displays)


def _parse_macos(text: str) -> list[dict[str, Any]]:
    """macOS: system_profiler's display list (names only; it has no usable index)."""
    try:
        data = json.loads(text or "{}")
    except ValueError:
        return []
    rows = data.get("SPDisplaysDataType") or []
    displays: list[dict[str, Any]] = []
    for gpu in rows if isinstance(rows, list) else []:
        for row in gpu.get("spdisplays_ndrvs") or []:
            name = str(row.get("_name") or f"Display {len(displays) + 1}")
            displays.append({"name": name, "label": name, "primary": not displays})
    return _finish_displays(displays)


def list_displays() -> dict[str, Any]:
    """Enabled displays on this machine, in the order emulators index them."""
    if sys.platform == "win32":
        displays = _parse_windows(_display_probe(["powershell", "-NoProfile", "-NonInteractive", "-Command", _WINDOWS_DISPLAYS]))
        source = "windows"
    elif sys.platform == "darwin":
        displays = _parse_macos(_display_probe(["system_profiler", "SPDisplaysDataType", "-json"], timeout=12))
        source = "macos"
    else:
        displays = _parse_kscreen(_display_probe(["kscreen-doctor", "-j"]))
        source = "kscreen"
        if not displays:
            displays = _parse_xrandr(_display_probe(["xrandr", "--listmonitors"]))
            source = "xrandr"
        if not displays:
            displays = _parse_wlr(_display_probe(["wlr-randr", "--json"]))
            source = "wlr-randr"
    return {"source": source if displays else "none", "displays": displays}


def apply_display(command: list[str], display: str, config_file: str,
                  displays: list[dict[str, Any]] | None = None) -> tuple[list[str], dict[str, str]]:
    """Ask one launch to use a display, returning the argv and extra environment.

    ``display`` is an output name (``HDMI-A-2``, ``\\\\.\\DISPLAY1``).  RetroArch
    takes ``video_monitor_index`` through an appended config; SDL-based
    emulators read ``SDL_VIDEO_FULLSCREEN_DISPLAY``.  Standing alone means the
    emulator keeps its own choice, so every other launcher is left untouched.
    """
    if not command or not display:
        return command, {}
    rows = displays if displays is not None else list_displays()["displays"]
    found = next((row for row in rows if str(row.get("name")) == display), None)
    if found is None:
        return command, {}
    index = int(found.get("index") or 0)
    env = {"SDL_VIDEO_FULLSCREEN_DISPLAY": str(index)}
    launcher = os.path.basename(command[0]).casefold()
    if "retroarch" in launcher:
        try:
            os.makedirs(os.path.dirname(config_file) or ".", exist_ok=True)
            tmp = config_file + ".part"
            with open(tmp, "w", encoding="utf-8") as handle:
                handle.write(f'video_monitor_index = "{index}"\n')
            os.replace(tmp, config_file)
        except OSError:
            return command, env
        if not any(part.startswith("--appendconfig") for part in command):
            command = [*command, f"--appendconfig={config_file}"]
    return command, env


def detect(config: dict[str, Any] | None = None) -> dict[str, Any]:
    """Full EmuDeck/library snapshot, cheap enough to cache for a few seconds."""
    config = config or {}
    emu_cfg = config.get("emudeck") or {}
    fingerprint = json.dumps(
        {
            "settings_mtime": _mtime(emudeck_settings_path()),
            "root": emu_cfg.get("root"),
            "roms": emu_cfg.get("roms_root"),
            "launchers": emu_cfg.get("launchers_root"),
            "library": config.get("library"),
        },
        sort_keys=True,
    )
    with _LAUNCHER_CACHE["lock"]:
        if _LAUNCHER_CACHE["fingerprint"] == fingerprint and _LAUNCHER_CACHE["data"] is not None:
            return _LAUNCHER_CACHE["data"]
    roots = resolve_roots(config)
    cores = discover_cores()
    launchers = discover_launchers(roots["launchers_root"], set(cores), roots["root"]) if roots["mode"] == "emudeck" else []
    launchers = mark_superseded(launchers)
    rom_dirs = []
    if os.path.isdir(roots["roms_root"]):
        try:
            rom_dirs = sorted(
                name
                for name in os.listdir(roots["roms_root"])
                if os.path.isdir(os.path.join(roots["roms_root"], name))
            )
        except OSError:
            rom_dirs = []
    library = roots.get("library") or library_roots(config)
    data = {
        "mode": roots["mode"],
        "detected": roots["mode"] == "emudeck",
        "usable": bool(roots["mode"]) and os.path.isdir(roots["roms_root"]),
        "storage_path": roots["storage_path"],
        "root": roots["root"],
        "roms_root": roots["roms_root"],
        "bios_root": roots["bios_root"],
        "launchers_root": roots["launchers_root"],
        "library": {**library, "configured": bool(library.get("root"))},
        "settings_path": emudeck_settings_path(),
        "rom_dirs": rom_dirs,
        "launchers": launchers,
        "cores": cores,
        "settings": {
            key: roots["settings"].get(key)
            for key in ("storagePath", "emulatorAlternative", "bezels", "themeESDE")
            if key in roots["settings"]
        },
    }
    with _LAUNCHER_CACHE["lock"]:
        _LAUNCHER_CACHE["fingerprint"] = fingerprint
        _LAUNCHER_CACHE["data"] = data
    return data


def _mtime(path: str) -> float:
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0.0


def invalidate_cache() -> None:
    with _LAUNCHER_CACHE["lock"]:
        _LAUNCHER_CACHE["fingerprint"] = None
        _LAUNCHER_CACHE["data"] = None
