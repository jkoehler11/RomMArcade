"""How a launch reaches the screen: fullscreen flags, one per emulator.

Every flag here was read off that emulator's own `--help` on a real machine, not
guessed.  An emulator missing from the table has no flag we trust, so it keeps
its own window mode and the settings page says so rather than pretending.

The flag goes immediately after argv[0], never before the ROM: `xemu`'s game is
given by `-dvd_path <file>`, so appending to the end of the command would put the
flag where the path belongs.
"""

from __future__ import annotations

import glob
import json
import os
import re
import subprocess
import sys
import time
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
    # -f, --fullscreen: Eden keeps the yuzu command line it forked from.
    "eden": ["-f"],
    "ppsspp": ["--fullscreen"],
    "pcsx2": ["-fullscreen"],
    # flycast takes transient config: -config section:key=value
    "flycast": ["-config", "video:fullscreen=yes"],
}

# Emulators whose window origin lives in their own settings file.  Ryujinx has
# no monitor flag at all; the screen is whatever contains these coordinates.
WINDOW_POSITION_TARGETS: dict[str, dict[str, Any]] = {
    "ryujinx": {
        "relative": ("Ryujinx", "Config.json"),
        "section": "window_startup",
        "x": "window_position_x",
        "y": "window_position_y",
        "width": "window_size_width",
        "height": "window_size_height",
    },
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
            # A launch plan may name a portable emulator's own directory
            # (shadPS5's user/ folder); it is not created until first use, and
            # Popen refuses a missing cwd outright.
            os.makedirs(cwd, exist_ok=True)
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
        # Not every backend can say where an output sits (macOS reports names
        # only).  Keep those unknown rather than inventing 0,0, which is a
        # real monitor's position on a multi-head desktop.
        display.setdefault("x", None)
        display.setdefault("y", None)
    return displays


def _int_or_none(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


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
            "x": _int_or_none(geometry.get("x")),
            "y": _int_or_none(geometry.get("y")),
            "primary": output.get("priority") == 1,
        })
    return _finish_displays(displays)


def _parse_xrandr(text: str) -> list[dict[str, Any]]:
    """X11: `xrandr --listmonitors` lines such as `0: +*DP-3 2560/597x1440/336+1920+0  DP-3`."""
    displays: list[dict[str, Any]] = []
    for line in (text or "").splitlines():
        match = re.match(
            r"\s*\d+:\s+\+?(\*?)(\S+)\s+(\d+)/\d+x(\d+)/\d+([+-]\d+)([+-]\d+)",
            line,
        )
        if not match:
            continue
        displays.append({
            "name": match.group(2),
            "label": match.group(2),
            "primary": match.group(1) == "*",
            "width": int(match.group(3)),
            "height": int(match.group(4)),
            "x": int(match.group(5)),
            "y": int(match.group(6)),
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
            "x": _int_or_none(parts[2]),
            "y": _int_or_none(parts[3]),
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
        position = row.get("position") or {}
        name = str(row.get("name") or f"output-{len(displays)}")
        displays.append({
            "name": name,
            "label": name,
            "primary": False,
            "width": int(current.get("width") or 0),
            "height": int(current.get("height") or 0),
            "x": _int_or_none(position.get("x")) if isinstance(position, dict) else None,
            "y": _int_or_none(position.get("y")) if isinstance(position, dict) else None,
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


def _merge_positions(rows: list[dict[str, Any]], source: list[dict[str, Any]]) -> None:
    """Fill missing output origins from another backend's answer, by name."""
    by_name = {str(row.get("name")): row for row in source}
    for row in rows:
        if row.get("x") is not None and row.get("y") is not None:
            continue
        other = by_name.get(str(row.get("name")))
        if other is not None:
            row["x"], row["y"] = other.get("x"), other.get("y")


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
        # Plasma's JSON has no geometry on some layouts (the outputs are placed
        # by KWin rather than by kscreen).  XWayland still knows the origins,
        # and they are the coordinates an X11 emulator sees.
        if displays and any(row.get("x") is None for row in displays):
            _merge_positions(displays, _parse_xrandr(_display_probe(["xrandr", "--listmonitors"])))
    return {"source": source if displays else "none", "displays": displays}


def _window_position_target(emulator: Any) -> dict[str, Any] | None:
    """Emulators that place their own window from a settings file."""
    name = normalise(emulator)
    for key, spec in WINDOW_POSITION_TARGETS.items():
        if name == key or name.startswith(key + "-") or name.endswith("-" + key):
            return spec
    return None


def _position_window(emulator: Any, display: dict[str, Any], *,
                     config_root: str | None = None) -> str:
    """Write a window origin into an emulator's own settings file.

    Ryujinx (Avalonia) has no monitor switch: it opens its window at the
    coordinates in ``window_startup`` and goes fullscreen on the screen that
    contains them.  Without this, a chosen display is only an SDL hint it never
    reads and the game opens on whichever screen the saved coordinates point
    at.  Returns the path written, or an empty string when nothing was done.
    """
    spec = _window_position_target(emulator)
    if spec is None:
        return ""
    x, y = display.get("x"), display.get("y")
    if x is None or y is None:
        return ""
    root = config_root or os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    path = os.path.join(root, *spec["relative"])
    if not os.path.isfile(path):
        return ""
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return ""
    if not isinstance(data, dict):
        return ""
    section = data.get(spec["section"])
    if not isinstance(section, dict):
        section = {}
        data[spec["section"]] = section
    screen_width = int(display.get("width") or 0)
    screen_height = int(display.get("height") or 0)
    width = _int_or_none(section.get(spec["width"])) or 1280
    height = _int_or_none(section.get(spec["height"])) or 720
    width = max(320, width)
    height = max(200, height)
    if screen_width > 0:
        width = min(width, screen_width)
    if screen_height > 0:
        height = min(height, screen_height)
    # Centred inside the chosen output, so the whole window fits on that screen
    # before fullscreen takes over and the startup-coordinate check is happy.
    left = int(x) + max(0, (screen_width - width) // 2)
    top = int(y) + max(0, (screen_height - height) // 2)
    section[spec["x"]] = left
    section[spec["y"]] = top
    section[spec["width"]] = width
    section[spec["height"]] = height
    try:
        mode = os.stat(path).st_mode & 0o777
        tmp = path + ".part"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except OSError:
        return ""
    return path


def apply_display(command: list[str], display: str, config_file: str,
                  displays: list[dict[str, Any]] | None = None, *,
                  emulator: str | None = None, write: bool = True,
                  ) -> tuple[list[str], dict[str, str]]:
    """Ask one launch to use a display, returning the argv and extra environment.

    ``display`` is an output name (``HDMI-A-2``, ``\\\\.\\DISPLAY1``).  RetroArch
    takes ``video_monitor_index`` through an appended config; SDL-based
    emulators read ``SDL_VIDEO_FULLSCREEN_DISPLAY``.  Ryujinx has neither: its
    window is placed on the output before launch and fullscreen follows the
    window.  Standing alone means the emulator keeps its own choice, so every
    other launcher is left untouched.
    """
    if not command or not display:
        return command, {}
    rows = displays if displays is not None else list_displays()["displays"]
    found = next((row for row in rows if str(row.get("name")) == display), None)
    if found is None:
        return command, {}
    index = int(found.get("index") or 0)
    env = {"SDL_VIDEO_FULLSCREEN_DISPLAY": str(index)}
    if found.get("x") is not None and found.get("y") is not None:
        env["SDL_VIDEO_WINDOW_POS"] = f"{found['x']},{found['y']}"
        if write:
            _position_window(emulator or command[0], found)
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