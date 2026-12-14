"""The cabinet's controller, read below the web engine (#366).

WebKitGTK 2.54.4 never exposes a gamepad that was already connected when the
page loaded: `libmanette` holds the device open while `navigator.getGamepads()`
reports zero, and only a udev add after the page is live reaches the DOM.  The
reproduction is a page that polls for ten seconds with the pad attached and
never sees it, then sees it within three seconds of a rebind - and a reload, a
second WebView and a fresh page in the same process all stay at zero, so the
miss is per UI process and nothing inside the app can recover it.

So the pad is read here, from the kernel, and the edges are pushed into the
page.  This module is the pure half: the event decoding and the mapping from
Linux input codes to the vocabulary the cabinet already speaks (`up`, `down`,
`left`, `right`, `a`, `b-press`, `b-release`, `lb`, `rb`, `exit`), which is the
same list `frontend/src/lib/padIntent.ts` names.  It imports nothing outside the
standard library, so the payload keeps its no-dependency rule.

The reader is deliberately dumb about hardware: it scans sysfs for input nodes
that advertise a gamepad button, opens the matching `/dev/input/eventN`, and
decodes the 24-byte `struct input_event` records.  A pad the operator adds while
the cabinet is open is picked up by the scan loop, which is the same event the
engine misses.
"""

from __future__ import annotations

import os
import struct
import threading
import time
from typing import Callable, Iterable

#: `struct input_event` on a 64-bit kernel: two 8-byte timevals, then type,
#: code and value.  Both shipped architectures (x86-64, aarch64) are 24 bytes.
EVENT = struct.Struct("qqHHi")
EVENT_SIZE = EVENT.size

EV_SYN = 0x00
EV_KEY = 0x01
EV_ABS = 0x03

#: Linux input codes, as `xpad` reports a standard-mapping pad.
BTN_SOUTH = 0x130   # A
BTN_EAST = 0x131    # B
BTN_TL = 0x136      # LB
BTN_TR = 0x137      # RB
BTN_SELECT = 0x13A
BTN_START = 0x13B
ABS_HAT0X = 0x10
ABS_HAT0Y = 0x11

BUTTONS: dict[int, str] = {
    BTN_SOUTH: "a",
    BTN_EAST: "b",
    BTN_TL: "lb",
    BTN_TR: "rb",
}

DIRECTIONS: dict[tuple[int, int], str] = {
    (ABS_HAT0X, -1): "left",
    (ABS_HAT0X, 1): "right",
    (ABS_HAT0Y, -1): "up",
    (ABS_HAT0Y, 1): "down",
}

#: The pad's chord for the exit sheet: Back + Start, the same two the page's
#: `padEdges` reads as buttons 8 and 9.
CHORD = (BTN_SELECT, BTN_START)


def decode(payload: bytes) -> tuple[int, int, int] | None:
    """One `struct input_event`, or None for a partial read."""
    if len(payload) < EVENT_SIZE:
        return None
    _sec, _usec, kind, code, value = EVENT.unpack(payload[:EVENT_SIZE])
    return kind, code, value


def edges_for(kind: int, code: int, value: int, state: dict[str, object]) -> list[str]:
    """The edges one kernel event produces, given what is already held.

    Pure, so the mapping is a row rather than something somebody has to plug a
    controller in to check.  `value == 2` is the kernel's autorepeat: a held
    button must not fire again, which is the same rule `padEdges` applies in
    the page.
    """
    fired: list[str] = []
    if kind == EV_KEY:
        if code in CHORD:
            pressed = value != 0
            key = f"chord:{code}"
            if pressed and not state.get(key):
                state[key] = True
                if all(state.get(f"chord:{other}") for other in CHORD):
                    fired.append("exit")
            elif not pressed:
                state[key] = False
            return fired
        name = BUTTONS.get(code)
        if name is None:
            return fired
        pressed = value != 0
        key = f"btn:{code}"
        if name == "b":
            # A tap goes back and a hold leaves, so both edges travel and the
            # screen - the only side with a clock - decides which it was.
            if pressed and not state.get(key):
                fired.append("b-press")
            elif not pressed and state.get(key):
                fired.append("b-release")
            state[key] = pressed
            return fired
        if pressed and not state.get(key):
            fired.append(name)
        state[key] = pressed
        return fired
    if kind == EV_ABS:
        key = f"abs:{code}"
        if value == 0:
            state.pop(key, None)
            return fired
        direction = DIRECTIONS.get((code, 1 if value > 0 else -1))
        if direction and state.get(key) != direction:
            # A held direction is one edge, the same rule the keyboard's own
            # repeat suppression follows.
            state[key] = direction
            fired.append(direction)
        return fired
    return fired


def _bitmap(root: str, node: str, name: str) -> int:
    """One sysfs capability bitmap, as an integer.

    sysfs prints these **most-significant word first**: the first word of
    `KEY=7cdb000000000000 0 0 0 0` holds bits 256-319, not 0-63.  Reading it as
    the low word scrambles every mask, and the shipped version of this function
    found no pads at all on a machine with one attached - while `status()`
    still reported `{"bridge": true, "pads": 0}`, which is the worst shape of
    the three because nothing looks wrong.
    """
    try:
        with open(os.path.join(root, node, "device", "capabilities", name), encoding="utf-8") as handle:
            words = [int(word, 16) for word in handle.read().split()]
    except (OSError, ValueError):
        return 0
    value = 0
    # Printed most-significant first, so shift left as we go: the first word
    # ends up 64*(n-1) bits up, which is where its bits belong.
    for word in words:
        value = (value << 64) | word
    return value


def _capabilities(root: str, node: str) -> int:
    return _bitmap(root, node, "key")


def _axes(root: str, node: str) -> int:
    return _bitmap(root, node, "abs")


def is_pad(root: str, node: str) -> bool:
    """A node that reports a gamepad's south button *and* an absolute axis.

    The key bit alone is not enough: a virtual keyboard announces every key
    code, `BTN_SOUTH` included, so on this machine `RustDesk UInput Keyboard`
    matched.  What a pad has and a keyboard does not is the hat - and the hat is
    the only thing this module reads for directions anyway.
    """
    return bool(_capabilities(root, node) >> BTN_SOUTH & 1) and bool(_axes(root, node) >> ABS_HAT0X & 1)


def find_pads(root: str = "/sys/class/input") -> list[str]:
    """Every `/dev/input/eventN` that advertises a gamepad button, sorted."""
    try:
        nodes = sorted(entry for entry in os.listdir(root) if entry.startswith("event"))
    except OSError:
        return []
    return [f"/dev/input/{node}" for node in nodes if is_pad(root, node)]


class PadReader:
    """Reads one device and calls `emit` with the edges it produces.

    A device that disappears (unplugged, rebound) ends the read; the caller's
    scan loop starts a new one, which is why this class owns no retry logic.
    """

    def __init__(self, path: str, emit: Callable[[str], None], log: Callable[[str], None] | None = None) -> None:
        self.path = path
        self.emit = emit
        self.log = log or (lambda _message: None)
        self._state: dict[str, object] = {}
        self._stop = threading.Event()
        #: Whether the device is actually open.  `find_pads()` counts nodes;
        #: this counts devices, and the two disagree the moment permissions or
        #: a busy node stop an open - which is a state the status described as
        #: healthy (`pads: n`) while nothing was read.
        self.opened = False

    def stop(self) -> None:
        self._stop.set()

    def run(self) -> None:
        try:
            fd = os.open(self.path, os.O_RDONLY | os.O_NONBLOCK)
        except OSError as exc:
            self.log(f"pad: cannot open {self.path}: {exc}")
            return
        self.opened = True
        self.log(f"pad: reading {self.path}")
        try:
            while not self._stop.is_set():
                try:
                    payload = os.read(fd, EVENT_SIZE)
                except BlockingIOError:
                    time.sleep(0.01)
                    continue
                except OSError as exc:
                    self.log(f"pad: {self.path} stopped: {exc}")
                    return
                if not payload:
                    time.sleep(0.01)
                    continue
                event = decode(payload)
                if event is None:
                    continue
                for name in edges_for(*event, self._state):
                    self.emit(name)
        finally:
            try:
                os.close(fd)
            except OSError:
                pass


class PadBridge:
    """Finds pads, reads them on a thread and reports what it found.

    `emit` receives the same names the page's own edge function produces, so
    the cabinet has one vocabulary and two sources.  `status` is what the page
    is told: whether a bridge is attached at all, and how many pads it can see.
    """

    def __init__(self, emit: Callable[[str], None], log: Callable[[str], None] | None = None,
                 root: str = "/sys/class/input", poll: float = 2.0) -> None:
        self.emit = emit
        self.log = log or (lambda _message: None)
        self.root = root
        self.poll = poll
        self.pads: list[str] = []
        self.started = 0
        #: What the page was told, and what actually happened to each edge:
        #: `pads` is "visible to the kernel", `readers` is "open and reading",
        #: and `delivered`/`dropped` are the wire.  A bridge that finds pads and
        #: delivers nothing is the failure this exists to make visible - the
        #: first packaged run reported `pads: 2` and never reached the page.
        self.delivered = 0
        self.dropped = 0
        self.last_error = ""
        self._dropped_logged = False
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._readers: list[PadReader] = []

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, daemon=True, name="rommarcade-pad")
        self._thread.start()
        self.started = int(time.time())

    def stop(self) -> None:
        self._stop.set()
        for reader in list(self._readers):
            reader.stop()
        if self._thread is not None:
            self._thread.join(timeout=1.0)
            self._thread = None

    def status(self) -> dict[str, object]:
        return {
            "bridge": True,
            "pads": len(self.pads),
            "readers": sum(1 for reader in self._readers if reader.opened),
            "delivered": self.delivered,
            "dropped": self.dropped,
            "last_error": self.last_error,
        }

    def send(self, name: str) -> bool:
        """Deliver one edge, and say whether it arrived.

        Counted rather than trusted: the packaged app reported `pads: 2` while
        the page never latched a pad, and a bare `except: pass` around the
        delivery is why that was invisible from every row that existed.
        """
        try:
            ok = bool(self.emit(name))
        except Exception as exc:  # noqa: BLE001 - a delivery failure is data
            self.dropped += 1
            self.last_error = f"{type(exc).__name__}: {exc}"
            if not self._dropped_logged:
                self._dropped_logged = True
                self.log(f"pad: delivery failed for {name!r}: {self.last_error}")
            return False
        if ok:
            self.delivered += 1
        else:
            self.dropped += 1
            if not self._dropped_logged:
                self._dropped_logged = True
                self.log("pad: the page has no edge hook yet; edges are being dropped")
        return ok

    def _run(self) -> None:
        while not self._stop.is_set():
            found = find_pads(self.root)
            if found != self.pads:
                self.pads = found
                names = ", ".join(os.path.basename(path) for path in found) or "none"
                self.log(f"pad: {len(found)} controller(s) visible to the kernel ({names})")
                for reader in list(self._readers):
                    if reader.path not in found:
                        reader.stop()
                self._readers = [reader for reader in self._readers if reader.path in found]
                for path in found:
                    if any(reader.path == path for reader in self._readers):
                        continue
                    reader = PadReader(path, self.send, self.log)
                    thread = threading.Thread(target=reader.run, daemon=True, name=f"pad-{os.path.basename(path)}")
                    thread.start()
                    self._readers.append(reader)
            self._stop.wait(self.poll)


def edge_names() -> Iterable[str]:
    """Every name this module can emit, derived from the tables it emits from.

    Derived rather than typed: a row that compares a hand-written list against
    the page's list only proves the two lists match each other, and a button
    added to `BUTTONS` would never reach it.
    """
    names: list[str] = []
    for name in BUTTONS.values():
        names.extend(["b-press", "b-release"] if name == "b" else [name])
    names.extend(DIRECTIONS.values())
    names.append("exit")
    return tuple(dict.fromkeys(names))
