"""What RetroArch's own retroarch.cfg says about where it writes saves.

The catalogue and the EmuDeck tree both describe an install's *default* folders.
RetroArch lets a machine move them (Settings -> Directory -> Save States), which
writes `savestate_directory` into retroarch.cfg, and a client that keeps reading
the default folder shows an empty panel while the emulator writes somewhere
else.  Reading the config is the only way to follow that decision.

Only the keys a client needs are here, and they are read, never written.
"""

from __future__ import annotations

import os

# Where RetroArch keeps its config, most specific first.  A Flatpak install uses
# its own config dir; a native one `~/.config/retroarch`; the pre-XDG location
# still exists on machines that never migrated.
CONFIG_PATHS = (
    ".var/app/org.libretro.RetroArch/config/retroarch/retroarch.cfg",
    ".config/retroarch/retroarch.cfg",
    ".retroarch/retroarch.cfg",
)


def config_candidates(home: str = "", emulation_root: str = "") -> list[str]:
    """The retroarch.cfg files that could be this machine's, in order."""
    home = os.path.expanduser(home or "~")
    out = [os.path.join(home, *relative.split("/")) for relative in CONFIG_PATHS]
    if emulation_root:
        out.append(os.path.join(emulation_root, "tools", "retroarch", "retroarch.cfg"))
    return out


def parse_cfg(text: str) -> dict[str, str]:
    """`key = "value"` lines, the way RetroArch writes them."""
    out: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key:
            out[key] = value
    return out


def resolve_path(value: str, cfg_path: str) -> str:
    """Turn a RetroArch directory setting into an absolute path.

    `default` is RetroArch's own default, which this module cannot know better
    than the caller's fallback, so it answers "".  Relative paths are relative to
    the config file, which is how RetroArch itself reads them.
    """
    value = (value or "").strip()
    if not value or value.casefold() == "default":
        return ""
    value = os.path.expandvars(os.path.expanduser(value))
    if not os.path.isabs(value):
        value = os.path.join(os.path.dirname(cfg_path), value)
    return os.path.normpath(value)


def savestate_directory(paths: list[str] | tuple[str, ...]) -> tuple[str, str]:
    """(folder, config path) from the first retroarch.cfg that names one."""
    for cfg_path in paths:
        try:
            with open(cfg_path, "r", encoding="utf-8", errors="replace") as handle:
                text = handle.read()
        except OSError:
            continue
        folder = resolve_path(parse_cfg(text).get("savestate_directory", ""), cfg_path)
        if folder:
            return folder, cfg_path
    return "", ""


def savestate_dir_here(home: str = "", emulation_root: str = "") -> str:
    """The folder this machine's RetroArch writes save states into, or ""."""
    folder, _cfg = savestate_directory(config_candidates(home, emulation_root))
    return folder
