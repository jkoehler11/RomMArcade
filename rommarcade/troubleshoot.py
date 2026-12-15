"""What could keep an installed game from starting, and a fix where there is one.

The checks mirror the game page's own gates: the installed file is there and
readable, its folder can be written to, the platform has an emulator and core,
and the BIOS and storage files the emulator needs are present.  The last launch's
own output is read out of `launcher.log` so the person sees what the emulator said
the last time it ran, and a missing-library line is raised as a problem instead
of hiding in the tail.
"""

from __future__ import annotations

import os
import re
import shutil
import urllib.parse
from typing import Any

from .config import data_dir

_LAUNCH_HEADER = re.compile(r"^--- \d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} rommarcade: (.*)$")
_LOG_TAIL_BYTES = 512 * 1024
_LOG_LINES = 12
_LOW_DISK_BYTES = 2 * 1024 * 1024 * 1024


def _check(level: str, title: str, detail: str = "", *, fix: dict[str, str] | None = None,
           log: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {"level": level, "title": title, "detail": detail}
    if fix:
        out["fix"] = fix
    if log:
        out["log"] = True
    return out


def _platform_slug(rom: dict[str, Any]) -> str:
    mapping = rom.get("mapping") or {}
    return str(
        rom.get("platform_fs_slug")
        or rom.get("platform_slug")
        or mapping.get("platform")
        or ""
    )


def _platform_route(rom: dict[str, Any]) -> str:
    slug = _platform_slug(rom)
    return f"/platform/{urllib.parse.quote(slug, safe='')}" if slug else "/platforms"


def _emulators_route(rom: dict[str, Any]) -> str:
    slug = _platform_slug(rom)
    return f"/emulators?platform={urllib.parse.quote(slug, safe='')}" if slug else "/emulators"


def _last_launch_output(log_path: str, needles: list[str], limit: int = _LOG_LINES) -> list[str]:
    """The last non-empty output lines from the launch whose command names this game."""
    wanted = [needle for needle in needles if needle]
    if not log_path or not wanted or not os.path.isfile(log_path):
        return []
    try:
        with open(log_path, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - _LOG_TAIL_BYTES))
            text = handle.read().decode("utf-8", "replace")
    except OSError:
        return []
    blocks: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for line in text.splitlines():
        match = _LAUNCH_HEADER.match(line)
        if match:
            if current is not None:
                blocks.append(current)
            current = {"command": match.group(1), "lines": []}
        elif current is not None:
            current["lines"].append(line)
    if current is not None:
        blocks.append(current)
    chosen = next(
        (block for block in reversed(blocks) if any(needle in block["command"] for needle in wanted)),
        None,
    )
    if chosen is None:
        return []
    useful = [line.rstrip() for line in chosen["lines"] if line.strip()]
    return useful[-limit:]


def _log_problem(lines: list[str]) -> tuple[str, str, str] | None:
    """A bad line the emulator printed last time, when it says something is missing."""
    for line in reversed(lines[-80:]):
        low = line.lower()
        if "glibc_" in low and "not found" in low:
            return (
                "bad",
                "Its Linux build needs a newer Linux",
                "It was built for a newer system library than this computer has. "
                "Update the system or choose a Linux build for an older system.",
            )
        if ("required extensions are missing" in low
                or "missing required extension: vk_" in low
                or "unable to create instance" in low):
            return (
                "bad",
                "The graphics driver can't run it",
                "Vulkan could not start with the parts this game needs. "
                "Update the graphics driver from its maker.",
            )
        if ("error while loading shared libraries" in low
                or "cannot open shared object file" in low):
            return ("bad", "It says something it needs is missing", line.strip()[:300])
        if any(marker in low for marker in (
            "status=missing", "no executable found", "could not find", "couldn't find",
            "not found", "no such file", " missing",
        )):
            return ("bad", "It says something it needs is missing", line.strip()[:300])
    return None


def _written_ok(folder: str) -> tuple[bool, str]:
    probe = os.path.join(folder, ".rommarcade-write-test")
    try:
        with open(probe, "wb") as handle:
            handle.write(b"ok")
    except OSError as exc:
        return False, str(exc)
    try:
        os.remove(probe)
    except OSError:
        pass
    return True, ""


def collect(rom: dict[str, Any], log_path: str | None = None) -> list[dict[str, Any]]:
    """Every check for one game, problems first and the launch log last."""
    mapping = rom.get("mapping") or {}
    installed = rom.get("installed") or {}
    path = str(installed.get("path") or rom.get("target") or "")
    checks: list[dict[str, Any]] = []

    if not installed and not path:
        checks.append(_check(
            "bad",
            "The game isn't installed on this machine",
            "Install it first, then press Play. Troubleshoot can check the game once it is installed.",
        ))
        return checks

    # The installed file or folder itself.
    if not path or not os.path.exists(path):
        checks.append(_check(
            "bad",
            "Its game files aren't there anymore",
            path or "No install path is recorded for this game.",
        ))
    else:
        if not os.access(path, os.R_OK):
            checks.append(_check("bad", "Its game file can't be read", path))
        else:
            checks.append(_check("ok", "Its game files are there", path))
        folder = path if os.path.isdir(path) else (os.path.dirname(path) or ".")
        ok, error = _written_ok(folder)
        if ok:
            checks.append(_check("ok", "RomMArcade can write to the game folder", folder))
        else:
            checks.append(_check(
                "bad",
                "RomMArcade can't write to the game folder",
                f"{error}. Saves and settings may fail in {folder}.",
            ))
        try:
            free = shutil.disk_usage(folder).free
        except OSError:
            free = None
        if free is not None and free < _LOW_DISK_BYTES:
            checks.append(_check(
                "warn",
                "The drive is nearly full",
                f"{free / 1_073_741_824:.1f} GB free in {folder}. "
                "Some games need room for saves and shader caches.",
            ))

    # What runs the game.
    launcher = str(mapping.get("launcher") or "")
    launcher_name = str(mapping.get("launcher_name") or launcher or "The emulator")
    platform_name = str(rom.get("platform_name") or _platform_slug(rom) or "this platform")
    platform_route = _platform_route(rom)
    if mapping.get("enabled") is False:
        checks.append(_check(
            "warn",
            "Emulation is off",
            "Turn emulation on from the Emulators page, then press Play again.",
            fix={"label": "Open Emulators", "to": "/emulators"},
        ))
    elif not launcher:
        checks.append(_check(
            "bad",
            "No emulator is mapped for this platform",
            "Open the platform and choose an emulator, then press Play again.",
            fix={"label": "Open platform", "to": platform_route},
        ))
    else:
        if mapping.get("launcher_ready") is False:
            checks.append(_check(
                "bad",
                f"{launcher_name} is not installed",
                f"Install {launcher_name} from the Emulators page, then press Play again.",
                fix={"label": "Open Emulators", "to": _emulators_route(rom)},
            ))
        else:
            checks.append(_check(
                "ok",
                f"{launcher_name} is installed",
                str(mapping.get("launcher_path") or ""),
            ))
        if mapping.get("core_ready") is False:
            missing = [str(name) for name in mapping.get("core_missing") or [] if name]
            detail = (
                f"Missing {', '.join(missing)}. Install the core from the platform page."
                if missing
                else "This platform needs a libretro core before it can start."
            )
            checks.append(_check(
                "bad",
                f"{launcher_name} has no {platform_name} core installed",
                detail,
                fix={"label": "Open platform", "to": platform_route},
            ))
        elif mapping.get("core") or mapping.get("core_required"):
            checks.append(_check("ok", "Its core is installed", str(mapping.get("core") or "")))

        bios_required = [str(name) for name in mapping.get("bios_required") or [] if name]
        bios_missing = [str(name) for name in mapping.get("bios_missing") or [] if name]
        bios_folder = str(mapping.get("bios_folder") or "")
        if bios_missing:
            where = f" in {bios_folder}" if bios_folder else ""
            checks.append(_check(
                "bad",
                f"{launcher_name} needs BIOS files",
                f"Missing {', '.join(bios_missing)}{where}. Install them from the platform page.",
                fix={"label": "Open platform", "to": platform_route},
            ))
        elif bios_required:
            checks.append(_check(
                "ok",
                "BIOS files are in place",
                bios_folder,
            ))
        storage_missing = [str(name) for name in mapping.get("storage_missing") or [] if name]
        if storage_missing:
            storage_folder = str(mapping.get("storage_folder") or "")
            where = f" in {storage_folder}" if storage_folder else ""
            checks.append(_check(
                "bad",
                f"{launcher_name} needs extra storage files",
                f"Missing {', '.join(storage_missing)}{where}. Install them from the platform page.",
                fix={"label": "Open platform", "to": platform_route},
            ))

    # What it printed last time.
    needles = [path, os.path.basename(path) if path else "", str(rom.get("target") or "")]
    if rom.get("file_name"):
        needles.append(str(rom.get("file_name")))
    lines = _last_launch_output(log_path or os.path.join(data_dir(), "launcher.log"), needles)
    if lines:
        problem = _log_problem(lines)
        if problem:
            level, title, detail = problem
            checks.append(_check(level, title, detail))
        checks.append(_check("info", "What it printed last time", "\n".join(lines), log=True))

    rank = {"bad": 0, "warn": 1, "info": 2, "ok": 3}
    checks.sort(key=lambda row: 9 if row.get("log") else rank.get(str(row.get("level")), 4))
    return checks
