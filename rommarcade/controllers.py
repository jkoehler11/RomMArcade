"""Controller hardware detection, profiles and the in-game Start gesture.

The cabinet is driven by whatever is plugged into the machine: an Xbox pad, a
PlayStation pad, a Switch Pro controller, an arcade stick or a keyboard-clone
arcade encoder (I-PAC, Zero Delay and friends).  They disagree about which
button is "A"/accept and about what a person reads on the button, so the
profile follows the hardware that is actually attached.  Settings shows the
same table and lets an operator override the automatic choice.

Everything here is standard library.  Linux sysfs supplies the kernel's own
view of the device; SDL (through `inputs.pads`) supplies the GUID view that
SDL-based emulators use.  Other platforms have SDL pads only and fall back to
the keyboard when there is no pad.
"""

from __future__ import annotations

import os
import select
import signal
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

from . import inputs as input_probes
from . import padbridge

# ------------------------------------------------------------------ profiles ---

PROFILE_LABELS: dict[str, str] = {
    "keyboard": "Keyboard",
    "xbox": "Xbox controller",
    "playstation": "PlayStation controller",
    "nintendo": "Nintendo Switch controller",
    "arcade": "Arcade joystick",
    "generic": "Controller",
}

PROFILES: tuple[dict[str, str], ...] = (
    {"id": "auto", "label": "Detect automatically"},
    {"id": "xbox", "label": "Xbox controller"},
    {"id": "playstation", "label": "PlayStation controller"},
    {"id": "nintendo", "label": "Nintendo Switch controller"},
    {"id": "arcade", "label": "Arcade joystick"},
    {"id": "keyboard", "label": "Keyboard"},
)
PROFILE_IDS = frozenset(entry["id"] for entry in PROFILES) | {"generic"}

# What a person reads on the button, not the Linux code it arrives as.
UI_LABELS: dict[str, dict[str, str]] = {
    "keyboard": {
        "move": "Arrows",
        "accept": "Enter",
        "back": "Esc",
        "prev": "[",
        "next": "]",
        "start": "1",
    },
    "xbox": {
        "move": "D-pad",
        "accept": "A",
        "back": "B",
        "prev": "LB",
        "next": "RB",
        "start": "Start",
    },
    "playstation": {
        "move": "D-pad",
        "accept": "Cross",
        "back": "Circle",
        "prev": "L1",
        "next": "R1",
        "start": "Start",
    },
    "nintendo": {
        "move": "D-pad",
        "accept": "A",
        "back": "B",
        "prev": "L",
        "next": "R",
        "start": "Start",
    },
    "arcade": {
        "move": "Stick",
        "accept": "Button 1",
        "back": "Button 2",
        "prev": "L button",
        "next": "R button",
        "start": "Start",
    },
    "generic": {
        "move": "D-pad",
        "accept": "A",
        "back": "B",
        "prev": "LB",
        "next": "RB",
        "start": "Start",
    },
}


def labels_for(profile: str) -> dict[str, str]:
    """The visible key names for one effective profile."""
    return dict(UI_LABELS.get(profile, UI_LABELS["generic"]))


def mapping_rows(profile: str) -> list[dict[str, str]]:
    """Action -> input rows, the same vocabulary the cabinet uses."""
    labels = labels_for(profile)
    rows = [
        {"action": "Move", "input": labels["move"]},
        {"action": "Play or select", "input": labels["accept"]},
        {"action": "Back", "input": labels["back"]},
        {"action": "Previous shelf", "input": labels["prev"]},
        {"action": "Next shelf", "input": labels["next"]},
        {"action": "Exit game or leave", "input": labels["start"]},
    ]
    return [row for row in rows if row["input"]]


# ---------------------------------------------------------------- hardware ---

KEYBOARD_ENCODER_HINTS = (
    "i-pac", "ipac", "ultimarc", "keyboard encoder", "keystick",
    "arcade encoder",
)
ARCADE_HINTS = (
    "arcade", "joystick", "fight stick", "fightstick", "hitbox",
    "mayflash", "qanba", "zero delay", "zero-delay", "xin-mo", "xinmo",
    "dragonrise", "dragon rise",
)
DEVICE_NAME_HINTS = KEYBOARD_ENCODER_HINTS + ARCADE_HINTS
PLAYSTATION_HINTS = (
    "playstation", "dualshock", "dualsense", "ps4", "ps5", "sony",
    "wireless controller", "054c",
)
NINTENDO_HINTS = (
    "nintendo", "switch", "joy-con", "joycon", "pro controller", "057e",
)
XBOX_HINTS = (
    "xbox", "x-box", "xinput", "xpad", "microsoft", "045e",
)
GAMEPAD_BUTTON_CODES = (
    0x120, 0x121, 0x122, 0x123, 0x124, 0x125, 0x126, 0x127,  # joystick buttons
    0x130, 0x131, 0x132, 0x133, 0x134, 0x135, 0x136, 0x137,  # gamepad buttons
    0x138, 0x139, 0x13A, 0x13B, 0x13C, 0x13D, 0x13E, 0x13F,
    0x220, 0x221, 0x222, 0x223,  # d-pad reported as buttons
)


def classify(name: str, guid: str = "", *, keyboard_encoder: bool = False,
             has_hat: bool = True) -> str:
    """Which controller family a device belongs to, from its visible name."""
    text = f"{name or ''} {guid or ''}".casefold()
    if keyboard_encoder or any(hint in text for hint in KEYBOARD_ENCODER_HINTS):
        # A keyboard-clone arcade encoder is an arcade stick to the person
        # holding it: Stick, Button 1/2, Start.  Its keys still arrive as
        # EV_KEY, which the page handles and the Start watcher knows.
        return "arcade"
    if any(hint in text for hint in PLAYSTATION_HINTS):
        return "playstation"
    if any(hint in text for hint in NINTENDO_HINTS):
        return "nintendo"
    if any(hint in text for hint in XBOX_HINTS):
        return "xbox"
    if any(hint in text for hint in ARCADE_HINTS):
        return "arcade"
    if not has_hat:
        # An axis-only joystick with no hat is the usual arcade stick shape,
        # but a generic pad can also omit the hat: only call it arcade when
        # its name said so (above).  Everything else is a generic controller.
        return "generic"
    return "generic"


def _bit(value: int, code: int) -> bool:
    return bool(value >> code & 1)


def _read_text(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def _read_hex_int(path: str) -> int:
    text = _read_text(path)
    try:
        return int(text, 16) if text else 0
    except ValueError:
        return 0


def _capabilities(event_dir: str) -> tuple[int, int]:
    key = padbridge._bitmap(os.path.dirname(event_dir), os.path.basename(event_dir), "key")
    abs_ = padbridge._bitmap(os.path.dirname(event_dir), os.path.basename(event_dir), "abs")
    return key, abs_


def _device_row(event_dir: str, event_name: str) -> dict[str, Any] | None:
    """One sysfs input node as a controller row, or None when it is not one."""
    device = os.path.join(event_dir, "device")
    name = _read_text(os.path.join(device, "name"))
    if not name:
        return None
    key, abs_ = _capabilities(event_dir)
    keyboard_encoder = any(hint in name.casefold() for hint in KEYBOARD_ENCODER_HINTS)
    named_controller = any(hint in name.casefold() for hint in DEVICE_NAME_HINTS)
    has_gamepad_button = any(_bit(key, code) for code in GAMEPAD_BUTTON_CODES)
    has_abs = abs_ != 0
    if not named_controller and not (has_gamepad_button and has_abs):
        return None
    vendor = _read_hex_int(os.path.join(device, "id", "vendor"))
    product = _read_hex_int(os.path.join(device, "id", "product"))
    capabilities: list[str] = []
    if _bit(abs_, 0) or _bit(abs_, 1):
        capabilities.append("analog stick")
    if _bit(abs_, padbridge.ABS_HAT0X) or _bit(abs_, padbridge.ABS_HAT0Y):
        capabilities.append("hat")
    if any(_bit(key, code) for code in (0x220, 0x221, 0x222, 0x223)):
        capabilities.append("d-pad buttons")
    if any(_bit(key, code) for code in (0x130, 0x131, 0x132, 0x133)):
        capabilities.append("face buttons")
    if _bit(key, 0x13B):
        capabilities.append("start")
    if keyboard_encoder:
        capabilities.append("keyboard encoder")
    kind = classify(name, keyboard_encoder=keyboard_encoder,
                    has_hat=_bit(abs_, padbridge.ABS_HAT0X))
    row: dict[str, Any] = {
        "name": name,
        "kind": kind,
        "kind_label": PROFILE_LABELS.get(kind, kind.title()),
        "path": f"/dev/input/{event_name}",
        "source": "linux",
        "vendor": f"{vendor:04x}" if vendor else "",
        "product": f"{product:04x}" if product else "",
        "capabilities": capabilities,
    }
    return row


def linux_controllers(root: str = "/sys/class/input") -> list[dict[str, Any]]:
    """Controllers the kernel exposes under `/sys/class/input`."""
    try:
        names = sorted(entry for entry in os.listdir(root) if entry.startswith("event"))
    except OSError:
        return []
    found: list[dict[str, Any]] = []
    for name in names:
        row = _device_row(os.path.join(root, name), name)
        if row is not None:
            found.append(row)
    return found


def _normalise_sdl_row(row: dict[str, Any]) -> dict[str, Any] | None:
    name = str(row.get("name") or "").strip()
    if not name:
        return None
    out = dict(row)
    guid = str(out.get("guid") or "")
    if not out.get("kind"):
        out["kind"] = classify(name, guid)
    out.setdefault("kind_label", PROFILE_LABELS.get(str(out["kind"]), str(out["kind"]).title()))
    out.setdefault("path", "")
    out.setdefault("source", "sdl")
    out.setdefault("guid", guid)
    out.setdefault("capabilities", [])
    return out


def _sdl_rows() -> list[dict[str, Any]]:
    try:
        rows = input_probes.pads()
    except Exception:  # noqa: BLE001 - no SDL or no display is just no rows
        return []
    out: list[dict[str, Any]] = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        normalised = _normalise_sdl_row(row)
        if normalised is not None:
            out.append(normalised)
    return out


def detect_controllers(*, root: str = "/sys/class/input",
                       sdl: Callable[[], list[dict[str, Any]]] | None = None) -> list[dict[str, Any]]:
    """Every controller this machine can see, kernel rows first."""
    rows = linux_controllers(root) if sys.platform.startswith("linux") else []
    extra = (sdl or _sdl_rows)() if sdl is not None or not sys.platform.startswith("linux") else _sdl_rows()
    seen = {str(row.get("name") or "").strip().casefold() for row in rows}
    for row in extra or []:
        if not isinstance(row, dict):
            continue
        normalised = _normalise_sdl_row(row)
        if normalised is None:
            continue
        key = str(normalised.get("name") or "").strip().casefold()
        if key in seen:
            continue
        # A Linux pad SDL sees with a slightly different name is still one
        # device; match on the kind/name token when the full string differs.
        if any(key in existing or existing in key for existing in seen if existing):
            continue
        seen.add(key)
        rows.append(normalised)
    return rows


def resolve_profile(override: Any, controllers: list[dict[str, Any]]) -> str:
    """The profile the cabinet uses right now."""
    wanted = str(override or "auto").strip().lower()
    if wanted in PROFILE_IDS and wanted not in ("auto", "generic"):
        return wanted
    if wanted == "generic":
        return "generic"
    for row in controllers:
        kind = str(row.get("kind") or "")
        if kind in ("xbox", "playstation", "nintendo", "arcade", "keyboard"):
            return kind
    return "keyboard"


def status(override: Any = "auto", *, start_exits_game: bool = True,
           controllers: list[dict[str, Any]] | None = None,
           root: str = "/sys/class/input",
           sdl: Callable[[], list[dict[str, Any]]] | None = None) -> dict[str, Any]:
    """The payload Settings and the cabinet read."""
    rows = controllers if controllers is not None else detect_controllers(root=root, sdl=sdl)
    active = resolve_profile(override, rows)
    return {
        "profile": active,
        "profile_label": PROFILE_LABELS.get(active, active.title()),
        "override": str(override or "auto").strip().lower()
        if str(override or "auto").strip().lower() in PROFILE_IDS else "auto",
        "controllers": rows,
        "keyboard": not rows,
        "labels": labels_for(active),
        "mappings": mapping_rows(active),
        "profiles": [dict(entry) for entry in PROFILES],
        "start_exits_game": bool(start_exits_game),
    }


# ------------------------------------------------------- Start exits a game ---

BTN_START = padbridge.BTN_START
KEY_1 = 2
EV_KEY = padbridge.EV_KEY


def is_start_code(profile: str, code: int, value: int) -> bool:
    """A fresh press of the controller's Start button.

    Pads report `BTN_START`; a keyboard-clone arcade encoder's 1P Start is
    normally the `1` key.  Autorepeat (`value == 2`) and releases never fire.
    """
    if value != 1:
        return False
    if code == BTN_START:
        return True
    if code == KEY_1 and profile in ("keyboard", "arcade"):
        return True
    return False


class StartDetector:
    """Per-device edge tracker: one Start press opens the door once."""

    def __init__(self, profile: str = "xbox") -> None:
        self.profile = profile
        self._held: set[int] = set()

    def feed(self, kind: int, code: int, value: int) -> bool:
        if kind != EV_KEY:
            return False
        if is_start_code(self.profile, code, value):
            if code in self._held:
                return False
            self._held.add(code)
            return True
        if value == 0:
            self._held.discard(code)
        return False


def terminate_process(process: Any, grace: float = 3.0,
                      log: Callable[[str], None] | None = None) -> None:
    """End the launched emulator, and the session it started, politely first."""
    if process is None:
        return
    pid = getattr(process, "pid", None)
    written: list[str] = []
    try:
        if hasattr(os, "killpg") and pid:
            try:
                # Only signal a group this child leads; a test or caller that
                # spawned it in our own process group must not get SIGTERM too.
                if os.getpgid(int(pid)) == int(pid):
                    os.killpg(int(pid), signal.SIGTERM)
                    written.append(f"SIGTERM to process group {int(pid)}")
            except (OSError, TypeError, ValueError):
                pass
        if not written:
            process.terminate()
            written.append("terminate()")
    except Exception as exc:  # noqa: BLE001 - a departed process is already ended
        if log:
            log(f"controller: could not stop pid={pid}: {exc}")
    if log and written:
        log(f"controller: Start received; stopping pid={pid} ({', '.join(written)})")

    def force() -> None:
        try:
            if getattr(process, "poll", lambda: None)() is not None:
                return
            if hasattr(os, "killpg") and pid:
                try:
                    if os.getpgid(int(pid)) == int(pid):
                        os.killpg(int(pid), signal.SIGKILL)
                        return
                except (OSError, TypeError, ValueError):
                    pass
            process.kill()
        except Exception:  # noqa: BLE001
            pass

    if grace > 0:
        timer = threading.Timer(grace, force)
        timer.daemon = True
        timer.start()
    else:
        force()


class StartWatcher:
    """Reads controller devices while a game runs and reports Start presses.

    Passive reads: the emulator keeps the controller too.  The watcher never
    grabs a device and never touches the UI thread.
    """

    def __init__(self, paths: list[str], on_start: Callable[[], Any],
                 profile: Callable[[], str] | str = "xbox",
                 log: Callable[[str], None] | None = None,
                 stop: threading.Event | None = None) -> None:
        self.paths = [path for path in dict.fromkeys(paths or []) if path]
        self.on_start = on_start
        self.profile = profile
        self.log = log or (lambda _message: None)
        self.stop_event = stop or threading.Event()
        self._threads: list[threading.Thread] = []
        self._fds: list[int] = []
        self._fired = threading.Event()
        self._lock = threading.Lock()

    def _profile_now(self) -> str:
        if callable(self.profile):
            try:
                return str(self.profile() or "xbox")
            except Exception:  # noqa: BLE001
                return "xbox"
        return str(self.profile or "xbox")

    def start(self) -> bool:
        for path in self.paths:
            try:
                fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
            except OSError as exc:
                self.log(f"controller: cannot watch {path}: {exc}")
                continue
            with self._lock:
                self._fds.append(fd)
            thread = threading.Thread(target=self._read, args=(path, fd),
                                      name=f"rommarcade-start-{os.path.basename(path)}",
                                      daemon=True)
            thread.start()
            self._threads.append(thread)
        return bool(self._threads)

    def _fire(self) -> None:
        if self._fired.is_set():
            return
        self._fired.set()
        self.stop_event.set()
        try:
            self.on_start()
        except Exception as exc:  # noqa: BLE001 - a watcher must not die loudly
            self.log(f"controller: exit action failed: {exc}")

    def _read(self, path: str, fd: int) -> None:
        detector = StartDetector(self._profile_now())
        payload_size = padbridge.EVENT_SIZE
        profile = self._profile_now()
        try:
            while not self.stop_event.is_set():
                try:
                    ready, _, _ = select.select([fd], [], [], 0.25)
                except (OSError, ValueError):
                    break
                if not ready:
                    continue
                try:
                    payload = os.read(fd, payload_size * 8)
                except BlockingIOError:
                    continue
                except OSError:
                    break
                if not payload:
                    break
                for offset in range(0, len(payload) - payload_size + 1, payload_size):
                    event = padbridge.decode(payload[offset:offset + payload_size])
                    if event is None:
                        continue
                    kind, code, value = event
                    current = self._profile_now()
                    if current != profile:
                        profile = current
                        detector.profile = profile
                    if detector.feed(kind, code, value):
                        self._fire()
                        return
        finally:
            try:
                os.close(fd)
            except OSError:
                pass

    def stop(self) -> None:
        self.stop_event.set()
        for thread in list(self._threads):
            thread.join(timeout=0.6)


def start_paths(root: str = "/sys/class/input") -> list[str]:
    """Existing input event nodes worth watching for a Start press."""
    rows = linux_controllers(root)
    return [str(row.get("path")) for row in rows if row.get("path")]


# Helpers shared with tests: a device row from a raw capability mask pair.
def device_from_capabilities(name: str, key: int, abs_: int, *, path: str = "",
                             vendor: int = 0, product: int = 0) -> dict[str, Any]:
    keyboard_encoder = any(hint in name.casefold() for hint in KEYBOARD_ENCODER_HINTS)
    kind = classify(name, keyboard_encoder=keyboard_encoder,
                    has_hat=_bit(abs_, padbridge.ABS_HAT0X))
    return {
        "name": name,
        "kind": kind,
        "kind_label": PROFILE_LABELS.get(kind, kind.title()),
        "path": path,
        "source": "fixture",
        "vendor": f"{vendor:04x}" if vendor else "",
        "product": f"{product:04x}" if product else "",
        "capabilities": [
            label for label, ok in (
                ("analog stick", _bit(abs_, 0) or _bit(abs_, 1)),
                ("hat", _bit(abs_, padbridge.ABS_HAT0X)),
                ("d-pad buttons", any(_bit(key, code) for code in (0x220, 0x221, 0x222, 0x223))),
                ("keyboard encoder", keyboard_encoder),
            ) if ok
        ],
    }
