"""The controller a game is played with, made to work before the game starts.

A controller is not "supported" because the emulator has a menu for it: the
binding has to name the pad that is actually plugged in.  Azahar writes an SDL
GUID into every binding, and a profile written for a different pad matches no
joystick at all — the game opens, the pad does nothing, and nothing in the UI
says why.  EmuDeck's stock profiles carry the GUID of whatever pad it saw when
it wrote them, so a replaced controller silently stops working.

This module reads the pads SDL itself sees, writes a complete input profile into
Azahar's `qt-config.ini`, and selects it.  Bindings name the pad's real GUID when
one is known; without SDL the profile is written guid-free, which Azahar resolves
to "any joystick, port 0" — the first pad still works.

Nothing else in an emulator's config is touched: the file is edited section by
section, every other profile is kept, and a backup is written once per config.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any

PROFILE_NAME = "RomMArcade Pad"

# A 3DS pad on an Xbox-style controller: A is the right-hand button, so it is
# pad button 1, not 0.  Axis 2/5 are the analog triggers and 3/4 the right
# stick, matching the profile EmuDeck has always written for this hardware.
PAD_BINDINGS: dict[str, str] = {
    "button_a": "button:1",
    "button_b": "button:0",
    "button_x": "button:3",
    "button_y": "button:2",
    "button_zl": "button:4",
    "button_zr": "button:5",
    "button_select": "button:6",
    "button_start": "button:7",
    "button_up": "hat:0,direction:up",
    "button_down": "hat:0,direction:down",
    "button_left": "hat:0,direction:left",
    "button_right": "hat:0,direction:right",
    "button_l": "axis:2,threshold:0.5,direction:+",
    "button_r": "axis:5,threshold:0.5,direction:+",
    "circle_pad": "axis_x:0,axis_y:1,deadzone:0.100000",
    "c_stick": "axis_x:3,axis_y:4,deadzone:0.100000",
}

# Keys a profile needs beyond the pad itself, so Azahar does not fall back to
# another profile's touch or motion device.
PROFILE_EXTRAS: dict[str, str] = {
    "motion_device": "engine:cemuhookudp",
    "touch_device": "engine:emu_window",
    "use_touchpad": "false",
    "use_touch_from_button": "false",
    "controller_touch_device": "",
    "touch_from_button_map": "0",
    "udp_input_address": "127.0.0.1",
    "udp_input_port": "26760",
    "udp_pad_index": "0",
}

# Keyboard fallbacks Azahar ships for buttons that are not on a pad.  They stay
# keyboard bindings: the pad profile should not take them over.
KEYBOARD_EXTRAS: dict[str, str] = {
    "button_home": "code:66,engine:keyboard",
    "button_power": "code:86,engine:keyboard",
    "button_debug": "code:79,engine:keyboard",
    "button_gpio14": "code:80,engine:keyboard",
}

SDL_INIT_JOYSTICK = 0x00000200
PROFILE_FIELDS = set(PAD_BINDINGS) | set(PROFILE_EXTRAS) | set(KEYBOARD_EXTRAS) | {"name", "input_maptype"}

_SDL_LOCK = threading.Lock()


def _sdl_library() -> str:
    for name in ("libSDL2-2.0.so.0", "libSDL2.so.0", "libSDL2.so"):
        found = ctypes.util.find_library(name)
        if found:
            return found
    for path in (
        "/usr/lib/libSDL2-2.0.so.0",
        "/usr/lib/x86_64-linux-gnu/libSDL2-2.0.so.0",
        "/usr/lib64/libSDL2-2.0.so.0",
        "/usr/local/lib/libSDL2-2.0.so.0",
    ):
        if os.path.exists(path):
            return path
    return ""


def pads() -> list[dict[str, Any]]:
    """Every joystick SDL can see, with the GUID Azahar binds against.

    SDL is the same library the emulator uses, so its answer is the one that
    matters; a pad the kernel lists but SDL rejects cannot be bound either.
    """
    library = _sdl_library()
    if not library:
        return []
    result: list[dict[str, Any]] = []
    with _SDL_LOCK:
        try:
            sdl = ctypes.CDLL(library)
        except OSError:
            return []
        try:
            if sdl.SDL_InitSubSystem(SDL_INIT_JOYSTICK) != 0:
                return []
        except Exception:  # noqa: BLE001 - a probe, never a failure
            return []
        try:
            class _GUID(ctypes.Structure):
                _fields_ = [("data", ctypes.c_uint8 * 16)]

            sdl.SDL_NumJoysticks.restype = ctypes.c_int
            sdl.SDL_JoystickNameForIndex.restype = ctypes.c_char_p
            sdl.SDL_JoystickGetDeviceGUID.restype = _GUID
            count = int(sdl.SDL_NumJoysticks() or 0)
            for index in range(max(0, min(count, 16))):
                name = sdl.SDL_JoystickNameForIndex(index) or b""
                guid = sdl.SDL_JoystickGetDeviceGUID(index)
                result.append({
                    "index": index,
                    "name": name.decode("utf-8", "replace") if isinstance(name, bytes) else str(name),
                    "guid": "".join(f"{byte:02x}" for byte in guid.data),
                })
        except Exception:  # noqa: BLE001
            return result
        finally:
            try:
                sdl.SDL_QuitSubSystem(SDL_INIT_JOYSTICK)
            except Exception:  # noqa: BLE001
                pass
    return result


# -- Azahar's config file ----------------------------------------------------

def azahar_config_path(home: str | Path | None = None) -> Path:
    """Where Azahar keeps qt-config.ini, flatpak first when both exist."""
    base = Path(home or os.path.expanduser("~"))
    native = base / ".config" / "azahar-emu" / "qt-config.ini"
    flatpak = base / ".var" / "app" / "org.azahar_emu.Azahar" / "config" / "azahar-emu" / "qt-config.ini"
    if flatpak.is_file():
        return flatpak
    return native


def _split_value(raw: str) -> str:
    text = raw.strip()
    if len(text) >= 2 and text[:1] == '"' and text[-1:] == '"':
        return text[1:-1]
    return text


def _quote(value: str) -> str:
    return '"' + value.replace('"', '\\"') + '"'


def _section_bounds(lines: list[str], title: str) -> tuple[int, int] | None:
    start = None
    for index, line in enumerate(lines):
        if line.strip() == f"[{title}]":
            start = index
            break
    if start is None:
        return None
    end = len(lines)
    for index in range(start + 1, len(lines)):
        if lines[index].lstrip().startswith("["):
            end = index
            break
    return start, end


def _read_config(path: Path) -> tuple[list[str], dict[str, str], dict[str, str]]:
    """Lines, the Controls section's values, and each value as it is written.

    A value is returned twice: parsed (for decisions) and raw (so a profile this
    module does not own is written back exactly as Azahar wrote it — quoting a
    plain `Default` would churn every line of a file the emulator also edits).
    """
    text = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
    lines = text.splitlines()
    keys: dict[str, str] = {}
    raw: dict[str, str] = {}
    bounds = _section_bounds(lines, "Controls")
    if bounds:
        for line in lines[bounds[0] + 1:bounds[1]]:
            key, sep, value = line.partition("=")
            if not sep or key.lstrip().startswith("#"):
                continue
            name = key.strip()
            keys[name] = _split_value(value)
            raw[name] = value.strip()
    return lines, keys, raw


def _profile_indexes(keys: dict[str, str]) -> list[int]:
    found = set()
    for key in keys:
        match = re.match(r"profiles\\(\d+)\\", key)
        if match:
            found.add(int(match.group(1)))
    return sorted(found)


def _profile_field(keys: dict[str, str], index: int, field: str) -> str:
    return keys.get(f"profiles\\{index}\\{field}", "")


def _profile_ready(keys: dict[str, str], index: int, guid: str) -> bool:
    """Is this profile a complete pad mapping for the pad that is connected?"""
    for field in ("button_a", "button_b", "button_x", "button_y", "circle_pad"):
        value = _profile_field(keys, index, field)
        if "engine:sdl" not in value:
            return False
        bound = re.search(r"guid:([0-9a-fA-F]{32})", value)
        if guid and (bound is None or bound.group(1).lower() != guid.lower()):
            return False
    return True


def _binding_value(base: str, guid: str) -> str:
    """`button:1` -> `button:1,engine:sdl,guid:…,port:0`, as Azahar writes it.

    The port is always present: with maptype "guid+port" (the profile's
    `input_maptype=2`) Azahar reads `port` to pick the pad, and a missing port
    means -1, which matches no joystick at all.  Without a GUID the binding still
    resolves — Azahar treats a missing guid as every joystick, so port 0 is the
    first pad whatever it is.
    """
    pieces = [piece for piece in base.split(",") if piece]
    pieces.append("engine:sdl")
    if guid:
        pieces.append(f"guid:{guid}")
    pieces.append("port:0")
    return ",".join(pieces)


def azahar_input_status(path: Path | None = None) -> dict[str, Any]:
    """What the config says about the pad, without changing anything."""
    target = path or azahar_config_path()
    pads_seen = pads()
    status: dict[str, Any] = {
        "config": str(target),
        "exists": target.is_file(),
        "pads": pads_seen,
        "profile": "",
        "profile_index": 0,
        "profiles": [],
        "ready": False,
        "reason": "",
    }
    if not target.is_file():
        status["reason"] = "Azahar has not written its settings yet; they are created on first launch."
        return status
    _, keys, _ = _read_config(target)
    indexes = _profile_indexes(keys)
    names = {index: _profile_field(keys, index, "name") or f"Profile {index}" for index in indexes}
    try:
        active = int(keys.get("profile", "0") or 0)
    except ValueError:
        active = 0
    active_number = max(1, active + 1)
    status["profiles"] = [{"index": index, "name": names[index]} for index in indexes]
    status["profile_index"] = active_number
    status["profile"] = names.get(active_number, f"Profile {active_number}")
    primary = pads_seen[0]["guid"] if pads_seen else ""
    status["ready"] = _profile_ready(keys, active_number, primary)
    if status["ready"]:
        status["reason"] = ""
    elif not pads_seen:
        status["reason"] = "No controller is connected."
    else:
        status["reason"] = (
            f"{status['profile']} does not bind {pads_seen[0]['name']}. "
            "A profile written for a different controller does nothing at all."
        )
    return status


def _state_path(data_root: str | Path) -> Path:
    return Path(data_root) / "input-profiles.json"


def _read_state(data_root: str | Path) -> dict[str, Any]:
    try:
        data = json.loads(_state_path(data_root).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_state(data_root: str | Path, payload: dict[str, Any]) -> None:
    path = _state_path(data_root)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".part")
        tmp.write_text(json.dumps(payload, indent=1, sort_keys=True), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


def _profile_lines(index: int, fields: dict[str, str], raw: dict[str, str]) -> list[str]:
    out: list[str] = []
    for field, written in fields.items():
        key = f"profiles\\{index}\\{field}"
        flag_key = key + "\\default"
        out.append(f"{key}={written}")
        out.append(f"{flag_key}={raw.get(flag_key, 'false')}")
    return out


def _render_controls(lines: list[str], bounds: tuple[int, int], raw: dict[str, str],
                     index: int, fields: dict[str, str], active: int,
                     size: int) -> list[str]:
    """Edit the [Controls] section in place: only our profile's lines move.

    Every other key — the other profiles, the touch maps, hotkeys — is copied
    through untouched, so a config Azahar also writes does not churn on every
    launch.  Our profile is replaced where it already sits, or appended when it
    is new.
    """
    start, end = bounds
    body: list[str] = []
    placed = False
    sized = False
    prefix = f"profiles\\{index}\\"
    for line in lines[start + 1:end]:
        key = line.partition("=")[0].strip()
        if key == "profile":
            body.append(f"profile={active}")
            continue
        if key == "profile\\default":
            body.append("profile\\default=false")
            continue
        if key == "profiles\\size":
            body.append(f"profiles\\size={size}")
            sized = True
            continue
        if key.startswith(prefix):
            if not placed:
                body.extend(_profile_lines(index, fields, raw))
                placed = True
            continue
        body.append(line)
    if not placed:
        body.extend(_profile_lines(index, fields, raw))
    if not sized:
        body.insert(0, f"profiles\\size={size}")
    return [*lines[:start + 1], *body, *lines[end:]]


def ensure_azahar_pad(path: Path | None = None, *, force: bool = False,
                      data_root: str | Path | None = None) -> dict[str, Any]:
    """Make a connected pad work in Azahar, once, without fighting the user.

    A config that already binds the connected controller is left alone.  So is
    one where the user has since picked another profile after this module wrote
    its own: the choice belongs to the person who made it.  `force` is the
    button in the UI and always (re)writes and selects the profile.
    """
    target = path or azahar_config_path()
    status = azahar_input_status(target)
    status["changed"] = False
    if not target.is_file():
        return status
    pads_seen = status["pads"]
    guid = pads_seen[0]["guid"] if pads_seen else ""
    lines, keys, raw = _read_config(target)
    bounds = _section_bounds(lines, "Controls")
    if bounds is None:
        return status
    indexes = _profile_indexes(keys)
    try:
        active = int(keys.get("profile", "0") or 0)
    except ValueError:
        active = 0
    if status["ready"] and not force:
        return status
    state = _read_state(data_root) if data_root else {}
    marker = state.get(str(target)) or {}
    ours = next((index for index in indexes
                 if _profile_field(keys, index, "name") == PROFILE_NAME), None)
    # The user switched profiles after we wrote ours: leave the choice alone
    # until the profile disappears (a reset or a replaced config file), or the
    # pad changes while our own profile is still the selected one.
    if (ours is not None and not force and marker.get("profile") == ours
            and active != ours - 1):
        status["reason"] = (
            f"{status['profile']} is selected. RomMArcade set up {PROFILE_NAME} earlier; "
            "pick it in Azahar's Controls settings to use the pad again."
        )
        status["user_choice"] = True
        return status

    profiles: dict[int, dict[str, str]] = {}
    for index in indexes:
        profiles[index] = {
            key.split("\\", 2)[2]: raw.get(key, value) for key, value in keys.items()
            if key.startswith(f"profiles\\{index}\\") and key.count("\\") == 2
        }
        profiles[index].setdefault(
            "name", _quote(_profile_field(keys, index, "name") or f"Profile {index}")
        )
    index = ours if ours is not None else (max(indexes) + 1 if indexes else 1)
    fields = profiles.setdefault(index, {})
    fields["name"] = _quote(PROFILE_NAME)
    fields["input_maptype"] = "2"          # GuidPort: this pad, first port
    for key, base in PAD_BINDINGS.items():
        fields[key] = _quote(_binding_value(base, guid))
    for key, value in {**PROFILE_EXTRAS, **KEYBOARD_EXTRAS}.items():
        fields.setdefault(key, _quote(value))
    try:
        declared = int(keys.get("profiles\\size", "0") or 0)
    except ValueError:
        declared = 0
    size = max(index, declared, max(indexes) if indexes else 0)
    rendered = _render_controls(lines, bounds, raw, index, fields, index - 1, size)
    backup = target.with_name(target.name + ".rommarcade.bak")
    try:
        if not backup.exists():
            backup.write_bytes(target.read_bytes())
        tmp = target.with_name(target.name + ".part")
        tmp.write_text("\n".join(rendered) + "\n", encoding="utf-8")
        os.replace(tmp, target)
    except OSError as exc:
        status["reason"] = f"The settings file could not be written: {exc}"
        return status
    if data_root:
        state[str(target)] = {"profile": index, "active": index - 1, "guid": guid,
                              "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        _write_state(data_root, state)
    status = azahar_input_status(target)
    status["changed"] = True
    status["profile"] = PROFILE_NAME
    status["profile_index"] = index
    return status


# -- RPCS3's input configuration ---------------------------------------------
#
# RPCS3 starts from a keyboard-only pad: with no input configuration saved, its
# log says "Input configuration empty. Adding default keyboard pad handler" and
# a connected controller is never bound.  Picking the handler in the UI writes
# `input_configs/global/Default.yml`:
#
#   Player 1 Input:
#     Handler: SDL
#     Device: Microsoft X-Box 360 pad 1
#
# The SDL handler supplies its own default bindings, so the handler and the
# device name are the whole configuration.  The device name is the SDL gamepad
# name plus the count of same-named pads, starting at 1.

RPCS3_HANDLER = "SDL"
RPCS3_PLAYER = "Player 1 Input"
RPCS3_PAD_SUFFIX = " 1"


def rpcs3_config_path(home: str | Path | None = None) -> Path:
    """Where RPCS3 keeps its global pad configuration (flatpak first)."""
    base = Path(home or os.path.expanduser("~"))
    native = base / ".config" / "rpcs3" / "input_configs" / "global" / "Default.yml"
    flatpak_root = base / ".var" / "app" / "net.rpcs3.RPCS3" / "config" / "rpcs3"
    flatpak = flatpak_root / "input_configs" / "global" / "Default.yml"
    if flatpak.is_file() or flatpak_root.is_dir():
        return flatpak
    return native


def _yaml_block(lines: list[str], key: str) -> tuple[int, int] | None:
    """The line range of a top-level YAML key and the keys nested under it.

    RPCS3 writes nested keys indented, but a config edited by hand can hold them
    at column 0; both are accepted, and the block ends at a key this module does
    not know or at the next player.
    """
    known = {"Handler", "Device", "Config", "Buddy Device", "Saved Configurations"}
    for index, line in enumerate(lines):
        if line.rstrip() == f"{key}:":
            end = index + 1
            while end < len(lines):
                text = lines[end]
                if not text.strip():
                    break
                if not text[:1].isspace():
                    name = text.split(":", 1)[0].strip()
                    if name not in known:
                        break
                end += 1
            return index, end
    return None


def _block_value(lines: list[str], bounds: tuple[int, int], key: str) -> str:
    for line in lines[bounds[0] + 1:bounds[1]]:
        name, sep, value = line.strip().partition(":")
        if sep and name.strip() == key:
            return value.strip().strip('"').strip("'")
    return ""


def rpcs3_input_status(path: Path | None = None) -> dict[str, Any]:
    target = path or rpcs3_config_path()
    status: dict[str, Any] = {"config": str(target), "changed": False,
                              "handler": "", "device": "", "pads": pads()}
    try:
        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines = []
    bounds = _yaml_block(lines, RPCS3_PLAYER)
    if bounds:
        status["handler"] = _block_value(lines, bounds, "Handler")
        status["device"] = _block_value(lines, bounds, "Device")
    status["ready"] = status["handler"] == RPCS3_HANDLER and bool(status["device"])
    return status


def ensure_rpcs3_pad(path: Path | None = None, *, force: bool = False,
                     data_root: str | Path | None = None) -> dict[str, Any]:
    """Bind the connected pad as RPCS3's player 1, once, without fighting the user.

    RPCS3 has no auto-binding: a fresh install plays with the keyboard until
    someone opens Pads and picks a handler, and a pad bound by name stops
    working when that pad is replaced.  The handler is written only when the
    config is still empty or keyboard-only, or when it names a pad that is no
    longer connected.  A handler the person picked themselves is left alone.
    """
    target = Path(path) if path else rpcs3_config_path()
    status = rpcs3_input_status(target)
    status["changed"] = False
    pads_seen = status["pads"]
    if not pads_seen:
        status["reason"] = "No controller is connected, so RPCS3 keeps its keyboard bindings."
        return status
    ours = f"{pads_seen[0]['name']}{RPCS3_PAD_SUFFIX}"
    handler = status["handler"]
    device = status["device"]
    connected = {f"{pad['name']}{RPCS3_PAD_SUFFIX}" for pad in pads_seen}
    connected |= {pad["name"] for pad in pads_seen}
    state = _read_state(data_root) if data_root else {}
    marker = state.get(str(target)) or {}
    if not force:
        if handler == RPCS3_HANDLER:
            if not device or device in connected:
                status["ready"] = True
                status["reason"] = ""
                status["device"] = device or ours
                return status
            # The pad this config names is no longer connected: rebind ours.
        elif handler in ("", "null", "Null", "Keyboard"):
            if marker.get("handler") == RPCS3_HANDLER and not marker.get("overridden"):
                # We bound a pad here before and the config is keyboard-only
                # again: whoever changed it meant it.
                status["reason"] = (
                    "RomMArcade bound this pad earlier; RPCS3 is back on the "
                    "keyboard, so the choice belongs to whoever changed it."
                )
                return status
        else:
            status["reason"] = (
                f"RPCS3 player 1 uses the {handler} handler. RomMArcade leaves a "
                "handler you chose alone."
            )
            return status
    try:
        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines = []
    bounds = _yaml_block(lines, RPCS3_PLAYER)
    if bounds is None:
        if lines and lines[-1].strip():
            lines.append("")
        lines.extend([f"{RPCS3_PLAYER}:", f"  Handler: {RPCS3_HANDLER}",
                      f"  Device: {ours}", '  Buddy Device: ""'])
    else:
        start, end = bounds
        body = lines[start + 1:end]
        written: dict[str, bool] = {"Handler": False, "Device": False}
        rebuilt: list[str] = []
        for line in body:
            name, sep, _value = line.strip().partition(":")
            if sep and name.strip() in written:
                indent = line[:len(line) - len(line.lstrip())] or "  "
                rebuilt.append(f"{indent}{name.strip()}: {RPCS3_HANDLER if name.strip() == 'Handler' else ours}")
                written[name.strip()] = True
            else:
                rebuilt.append(line)
        if not written["Handler"]:
            rebuilt.insert(0, f"  Handler: {RPCS3_HANDLER}")
        if not written["Device"]:
            rebuilt.insert(1, f"  Device: {ours}")
        lines = [*lines[:start + 1], *rebuilt, *lines[end:]]
    backup = target.with_name(target.name + ".rommarcade.bak")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.is_file() and not backup.exists():
            backup.write_bytes(target.read_bytes())
        tmp = target.with_name(target.name + ".part")
        tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
        os.replace(tmp, target)
    except OSError as exc:
        status["reason"] = f"The pad configuration could not be written: {exc}"
        return status
    if data_root:
        state[str(target)] = {"handler": RPCS3_HANDLER, "device": ours,
                              "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        _write_state(data_root, state)
    status.update({"changed": True, "ready": True, "handler": RPCS3_HANDLER,
                   "device": ours, "profile": f"{RPCS3_HANDLER}: {ours}", "reason": ""})
    return status


def prepare_for_launch(emulator: str, *, data_root: str | Path | None = None,
                       config_path: str | Path | None = None) -> dict[str, Any]:
    """The launch-time hook: bind a connected pad before the emulator starts."""
    key = str(emulator or "").strip().lower()
    if key == "azahar":
        target = Path(config_path) if config_path else azahar_config_path()
        hook = ensure_azahar_pad
    elif key == "rpcs3":
        target = Path(config_path) if config_path else rpcs3_config_path()
        hook = ensure_rpcs3_pad
    else:
        return {}
    try:
        return hook(target, data_root=data_root)
    except Exception as exc:  # noqa: BLE001 - never stop a game for this
        return {"config": str(target), "changed": False,
                "reason": f"{type(exc).__name__}: {exc}"}
