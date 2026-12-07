"""What RetroArch's own retroarch.cfg says about where it writes saves.

The catalogue describes an install's *default* folders.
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


def config_candidates(home: str = "", binaries: list[str] | tuple[str, ...] = ()) -> list[str]:
    """The retroarch.cfg files that could be this machine's, in order.

    A portable Windows build keeps its config beside retroarch.exe, which is why
    the caller can hand in the detected binaries: that file outranks the guesses
    under the home directory.
    """
    home = os.path.expanduser(home or "~")
    paths = [os.path.join(home, *relative.split("/")) for relative in CONFIG_PATHS]
    if os.name == "nt":
        appdata = os.environ.get("APPDATA")
        if appdata:
            paths.append(os.path.join(appdata, "RetroArch", "retroarch.cfg"))
    for binary in binaries:
        if binary:
            paths.append(os.path.join(os.path.dirname(str(binary)), "retroarch.cfg"))
    return list(dict.fromkeys(paths))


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


# RetroArch's ":" prefix means "next to retroarch.cfg" - the portable layout every
# Windows download uses (`savefile_directory = ":\saves"`).  A plain join would
# build `C:\RetroArch-Win64\:\saves`, which never exists.
RETROARCH_CONFIG_PREFIX = ":"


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
    if value.startswith(RETROARCH_CONFIG_PREFIX):
        value = value[len(RETROARCH_CONFIG_PREFIX):].lstrip("\\/")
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


def savestate_dir_here(home: str = "") -> str:
    """The folder this machine's RetroArch writes save states into, or ""."""
    folder, _cfg = savestate_directory(config_candidates(home))
    return folder


# Where RetroArch looks for cores, most specific first: a Flatpak install keeps
# them in its own data dir, a native one under the config dir, and a distro
# package in the system libretro directory.
CORE_DIRECTORIES = (
    ".var/app/org.libretro.RetroArch/config/retroarch/cores",
    ".config/retroarch/cores",
    ".local/lib/libretro",
    "/usr/lib/libretro",
    "/usr/lib64/libretro",
)


def core_directories(home: str = "") -> list[str]:
    home = os.path.expanduser(home or "~")
    out = []
    for relative in CORE_DIRECTORIES:
        path = relative if os.path.isabs(relative) else os.path.join(home, *relative.split("/"))
        if path not in out:
            out.append(path)
    return out


def retroarch_core_path(core: str, home: str = "") -> str:
    """The installed `*_libretro.so` for a core name, or "" when it is absent."""
    name = str(core or "").strip()
    if not name:
        return ""
    name = name.removesuffix("_libretro")
    suffixes = (".so", ".dylib", ".dll")
    for folder in core_directories(home):
        for suffix in suffixes:
            candidate = os.path.join(folder, f"{name}_libretro{suffix}")
            if os.path.isfile(candidate):
                return candidate
    return ""
