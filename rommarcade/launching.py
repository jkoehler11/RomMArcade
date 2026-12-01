"""How a launch reaches the screen: fullscreen flags, one per emulator.

Every flag here was read off that emulator's own `--help` on a real machine, not
guessed.  An emulator missing from the table has no flag we trust, so it keeps
its own window mode and the settings page says so rather than pretending.

The flag goes immediately after argv[0], never before the ROM: `xemu`'s game is
given by `-dvd_path <file>`, so appending to the end of the command would put the
flag where the path belongs.
"""

from __future__ import annotations

import os
from typing import Any

FULLSCREEN_FLAGS: dict[str, list[str]] = {
    # -f, --fullscreen: Start the program in fullscreen regardless of config setting.
    "retroarch": ["--fullscreen"],
    # -fullscreen: Enters fullscreen mode immediately after starting.
    "duckstation": ["-fullscreen"],
    # Dolphin has no fullscreen switch, only config overrides (-C System.Section.Key=Value).
    "dolphin": ["-C", "Dolphin.Display.Fullscreen=True"],
    "primehack": ["-C", "Dolphin.Display.Fullscreen=True"],
    # -f [ --fullscreen ]
    "cemu": ["-f"],
    # -f, --fullscreen: Start in fullscreen mode
    "azahar": ["-f"],
    "citra": ["-f"],
    # -full-screen: start in full screen
    "xemu": ["-full-screen"],
    "xemu-emu": ["-full-screen"],
    # --fullscreen
    "ryujinx": ["--fullscreen"],
    "ppsspp": ["--fullscreen"],
    "pcsx2": ["-fullscreen"],
    # flycast takes transient config: -config section:key=value
    "flycast": ["-config", "video:fullscreen=yes"],
}


def normalise(emulator: Any) -> str:
    """`/path/to/DuckStation.AppImage`, `duck_station` and `duckstation` agree."""
    name = os.path.basename(str(emulator or "").strip().lower())
    if name.endswith((".appimage", ".sh", ".bat", ".cmd", ".exe")):
        name = os.path.splitext(name)[0]
    return name.replace("_", "-")


def flags_for(emulator: Any) -> list[str]:
    """The flags that emulator understands, or an empty list when unknown."""
    name = normalise(emulator)
    if name in FULLSCREEN_FLAGS:
        return list(FULLSCREEN_FLAGS[name])
    for key, flags in FULLSCREEN_FLAGS.items():
        if name.startswith(key + "-") or name.endswith("-" + key):
            return list(flags)
    return []


def fullscreen_enabled(table: Any, emulator: Any) -> bool:
    """Per-emulator switch: absent means on, because a cabinet asked for a game."""
    if isinstance(table, dict):
        key = str(emulator or "").strip().lower()
        if key in table:
            return bool(table[key])
        short = normalise(key)
        if short in table:
            return bool(table[short])
    return True


def supports(emulator: Any) -> bool:
    return bool(flags_for(emulator))


def _insert_at(command: list[str]) -> int:
    """Where an emulator's own arguments start.

    Usually that is right after argv[0].  `flatpak run <app-id> ...` is the
    exception that matters: flatpak parses everything before the app id, so a
    flag there is flatpak's problem, not the emulator's.
    """
    if not command:
        return 1
    head = os.path.basename(command[0]).lower()
    if head == "flatpak":
        try:
            run_at = command.index("run")
        except ValueError:
            return 1
        for index in range(run_at + 1, len(command)):
            if not command[index].startswith("-"):
                return index + 1        # just after the application id
    return 1


def apply_fullscreen(command: list[str], emulator: Any, enabled: bool) -> list[str]:
    """Put the emulator's fullscreen flags where the emulator will read them."""
    if not command or not enabled:
        return list(command)
    flags = flags_for(emulator or command[0])
    if not flags:
        return list(command)
    if any(flag in command for flag in flags):
        return list(command)
    at = _insert_at(command)
    return [*command[:at], *flags, *command[at:]]


def failure_hint(emulator: object, tail: str) -> str:
    """One sentence of advice for a launch that died, when the output says why.

    MAME's split sets are the case that matters: the emulator exits with
    "633e08.10g NOT FOUND", which is true and useless to a person. The files it
    cannot find are the parent set's, so say that.
    """
    name = normalise(emulator)
    text = str(tail or "")
    if not text:
        return ""
    missing = "NOT FOUND" in text.upper() or "not found" in text
    if not missing:
        return ""
    if name in ("mame", "arcade"):
        return (
            " That is a split MAME set without its parent: install the parent archive "
            "for this game, or a merged set, and it will start."
        )
    return ""
