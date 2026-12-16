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

import collections
import os
import struct
import threading
import time
from typing import Any, Callable, Iterable

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows has no evdev nodes
    fcntl = None  # type: ignore[assignment]

#: `struct input_event` on a 64-bit kernel: two 8-byte timevals, then type,
#: code and value.  Both shipped architectures (x86-64, aarch64) are 24 bytes.
EVENT = struct.Struct("qqHHi")
EVENT_SIZE = EVENT.size
#: `EVIOCGABS(n)`: read the kernel's input_absinfo (six 32-bit ints).
EV_ABS_IOCTL = 0x80184540
ABS_INFO = struct.Struct("iiiiii")

EV_SYN = 0x00
EV_KEY = 0x01
#: The kernel's own "you fell behind and events were dropped" marker; the
#: held-button state it invalidates is cleared when one arrives (#375).
SYN_DROPPED = 3
EV_ABS = 0x03

#: Linux input codes, as `xpad` reports a standard-mapping pad.
BTN_SOUTH = 0x130   # A (Xbox) / Cross (PlayStation) / B label (Nintendo)
BTN_EAST = 0x131    # B (Xbox) / Circle (PlayStation) / A label (Nintendo)
BTN_TL = 0x136      # LB
BTN_TR = 0x137      # RB
BTN_SELECT = 0x13A
BTN_START = 0x13B
BTN_DPAD_UP = 0x220
BTN_DPAD_DOWN = 0x221
BTN_DPAD_LEFT = 0x222
BTN_DPAD_RIGHT = 0x223
#: Arcade sticks and generic joystick boards use the joystick button range.
BTN_TRIGGER = 0x120
BTN_THUMB = 0x121
BTN_THUMB2 = 0x122
BTN_TOP = 0x123
ABS_X = 0x00
ABS_Y = 0x01
ABS_HAT0X = 0x10
ABS_HAT0Y = 0x11

#: A controller's button range.  `find_pads` requires one of these *and* an
#: absolute axis: a virtual keyboard announces every key code (including the
#: gamepad range) and has no abs file, which is why the axis half matters.
GAMEPAD_BUTTON_CODES = (
    BTN_TRIGGER, BTN_THUMB, BTN_THUMB2, BTN_TOP, 0x124, 0x125, 0x126, 0x127,
    BTN_SOUTH, BTN_EAST, 0x132, 0x133, 0x134, 0x135, BTN_TL, BTN_TR,
    0x138, 0x139, BTN_SELECT, BTN_START, 0x13C, 0x13D, 0x13E, 0x13F,
    BTN_DPAD_UP, BTN_DPAD_DOWN, BTN_DPAD_LEFT, BTN_DPAD_RIGHT,
)

BUTTONS: dict[int, str] = {
    BTN_SOUTH: "a",
    BTN_EAST: "b",
    BTN_TL: "lb",
    BTN_TR: "rb",
}

#: Arcade sticks report joystick buttons rather than gamepad face buttons.
ARCADE_BUTTONS: dict[int, str] = {
    BTN_TRIGGER: "a",
    BTN_THUMB: "b",
    BTN_THUMB2: "a",
    BTN_TOP: "b",
}

DIRECTIONS: dict[tuple[int, int], str] = {
    (ABS_HAT0X, -1): "left",
    (ABS_HAT0X, 1): "right",
    (ABS_HAT0Y, -1): "up",
    (ABS_HAT0Y, 1): "down",
}
DPAD_BUTTONS: dict[int, str] = {
    BTN_DPAD_LEFT: "left",
    BTN_DPAD_RIGHT: "right",
    BTN_DPAD_UP: "up",
    BTN_DPAD_DOWN: "down",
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


def _sources(state: dict[str, object]) -> dict[str, set[str]]:
    raw = state.get("_directions")
    if not isinstance(raw, dict):
        raw = {}
        state["_directions"] = raw
    return raw  # type: ignore[return-value]


def _direction(state: dict[str, object], token: str, direction: str | None) -> list[str]:
    """Hold one direction source; emit only when the direction is new."""
    sources = _sources(state)
    previous = state.pop(f"dir:{token}", None)
    if previous:
        bucket = sources.get(str(previous))
        if bucket is not None:
            bucket.discard(token)
            if not bucket:
                sources.pop(str(previous), None)
    if direction is None or previous == direction:
        if direction is not None:
            sources.setdefault(direction, set()).add(token)
            state[f"dir:{token}"] = direction
        return []
    bucket = sources.setdefault(direction, set())
    was_empty = not bucket
    bucket.add(token)
    state[f"dir:{token}"] = direction
    return [direction] if was_empty else []


def _button_name(code: int, profile: str) -> str | None:
    if profile == "nintendo":
        if code == BTN_SOUTH:
            return "b"
        if code == BTN_EAST:
            return "a"
    if profile == "arcade" and code in ARCADE_BUTTONS:
        return ARCADE_BUTTONS[code]
    if code in BUTTONS:
        return BUTTONS[code]
    if code in ARCADE_BUTTONS:
        return ARCADE_BUTTONS[code]
    return None


def edges_for(kind: int, code: int, value: int, state: dict[str, object],
              profile: str = "xbox",
              ranges: dict[int, tuple[int, int]] | None = None) -> list[str]:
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
                elif code == BTN_START and not state.get(f"chord:{BTN_SELECT}"):
                    # Start alone leaves a running game / opens the exit sheet.
                    fired.append("start")
            elif not pressed:
                state[key] = False
            return fired
        direction = DPAD_BUTTONS.get(code)
        if direction is not None:
            active = value != 0
            token = f"dpad:{code}"
            return _direction(state, token, direction if active else None)
        name = _button_name(code, profile)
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
        if code in (ABS_HAT0X, ABS_HAT0Y):
            token = f"abs:{code}"
            if value == 0:
                return _direction(state, token, None)
            direction = DIRECTIONS.get((code, 1 if value > 0 else -1))
            return _direction(state, token, direction) if direction else []
        if code in (ABS_X, ABS_Y):
            # Analog stick/arcade axis: evdev values use the device's own range.
            # When PadReader read the axis limits, a quarter either side of
            # centre is the no-drift gap; a plain test value falls back to the
            # common -32768..32767 quarter threshold.
            token = f"abs:{code}"
            span = ranges.get(code) if ranges else None
            if span and span[1] > span[0]:
                low, high = span
                centre = (low + high) / 2
                dead = max(0.0, (high - low) / 4)
                direction = (
                    None if abs(value - centre) <= dead
                    else ("right" if value > centre else "left") if code == ABS_X
                    else ("down" if value > centre else "up")
                )
            else:
                if abs(value) < 8192:
                    direction = None
                elif code == ABS_X:
                    direction = "right" if value > 0 else "left"
                else:
                    direction = "down" if value > 0 else "up"
            return _direction(state, token, direction)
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
    """A node that reports a gamepad button *and* an absolute axis.

    The key bit alone is not enough: a virtual keyboard announces every key
    code, gamepad buttons included, so on this machine `RustDesk UInput
    Keyboard` matched.  What a pad has and a keyboard does not is an absolute
    axis.  Any gamepad button counts (face buttons, shoulders, start/select,
    d-pad-as-buttons and joystick buttons): an arcade stick reports axis 0/1
    and joystick buttons rather than BTN_SOUTH, and a pad whose d-pad is
    BTN_DPAD_* has no hat axis at all (#370).
    """
    key = _capabilities(root, node)
    axes = _axes(root, node)
    if not axes:
        return False
    return any(key >> code & 1 for code in GAMEPAD_BUTTON_CODES)


def find_pads(root: str = "/sys/class/input") -> list[str]:
    """Every `/dev/input/eventN` that advertises a gamepad button, sorted."""
    try:
        nodes = sorted(entry for entry in os.listdir(root) if entry.startswith("event"))
    except OSError:
        return []
    return [f"/dev/input/{node}" for node in nodes if is_pad(root, node)]


class PadReader:
    """Reads one device and calls `emit` with each edge and its kernel read time.

    A device that disappears (unplugged, rebound) ends the read; the caller's
    scan loop starts a new one, which is why this class owns no retry logic.
    """

    def __init__(self, path: str, emit: Callable[[str, float], None], log: Callable[[str], None] | None = None,
                 profile: Callable[[], str] | str = "xbox") -> None:
        self.path = path
        self.emit = emit
        self.log = log or (lambda _message: None)
        self.profile = profile
        self._state: dict[str, object] = {}
        self._stop = threading.Event()
        #: Whether the device is actually open.  `find_pads()` counts nodes;
        #: this counts devices, and the two disagree the moment permissions or
        #: a busy node stop an open - which is a state the status described as
        #: healthy (`pads: n`) while nothing was read.
        self.opened = False

    def stop(self) -> None:
        self._stop.set()

    def _axis_ranges(self, fd: int) -> dict[int, tuple[int, int]]:
        """The device's own axis limits, so 0..255 and 0..4095 sticks work."""
        ranges: dict[int, tuple[int, int]] = {}
        if fcntl is None:
            return ranges
        for axis in (ABS_X, ABS_Y):
            buf = bytearray(ABS_INFO.size)
            try:
                fcntl.ioctl(fd, EV_ABS_IOCTL | axis, buf, True)
                _value, low, high, _fuzz, _flat, _res = ABS_INFO.unpack(bytes(buf))
            except (OSError, ValueError):
                continue
            if high > low:
                ranges[axis] = (low, high)
        return ranges

    def run(self) -> None:
        try:
            fd = os.open(self.path, os.O_RDONLY | os.O_NONBLOCK)
        except OSError as exc:
            self.log(f"pad: cannot open {self.path}: {exc}")
            return
        self.opened = True
        axis_ranges = self._axis_ranges(fd)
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
                read_at = time.monotonic()
                if not payload:
                    time.sleep(0.01)
                    continue
                event = decode(payload)
                if event is None:
                    continue
                kind, code, value = event
                if kind == EV_SYN and code == SYN_DROPPED:
                    # The kernel's ring overflowed: whatever we think is held
                    # may already be released, so every held flag is dropped
                    # rather than smuggling a stuck `b` into the next press.
                    self._state.clear()
                    self.log(f"pad: {self.path} reported SYN_DROPPED; held state cleared")
                    continue
                profile = str(self.profile() if callable(self.profile) else self.profile)
                for name in edges_for(kind, code, value, self._state, profile=profile,
                                      ranges=axis_ranges):
                    self.emit(name, read_at)
        finally:
            try:
                os.close(fd)
            except OSError:
                pass
            # A reader that has left is not reading (#375).  This was set True
            # on open and never cleared, so `readers` counted a dead thread as
            # open and reading for as long as its node stayed in sysfs — one
            # claimed, zero real, which is the lie the field exists to prevent.
            self.opened = False


class PadBridge:
    """Finds pads, reads them on threads, and keeps a ring of edges for the page.

    The page pulls edges over HTTP (`GET /api/pad/edges`) instead of the shell
    pushing them through `evaluate_js` (#375).  Three rules, each earned by a
    defect:

    * **A reader only decodes and queues.**  It used to call into the webview
      from its read loop: a call that never returned froze the reader before
      its next `os.read`, permanently, while `delivered` was already counted.
    * **The bridge never calls into the webview.**  A wedged engine call can no
      longer cost an edge or a press: edges wait in a bounded ring until the
      page pulls them, and an evicted edge is counted in `dropped`.
    * **`delivered` is the cursor the page acknowledged.**  The page's poll
      names the last cursor it applied, so `delivered` cannot claim an edge the
      page never saw; the oldest unacknowledged edge is named in `inflight` /
      `age_ms`, and an ack that is more than `stale` seconds late becomes
      `last_error` `no ack for N ms` rather than a healthy-looking block.

    * **A pad that loses its reader gets one back.**  Readers were only created
      when `find_pads()` *changed*, so a reader that died on a node which stayed
      in sysfs was never replaced; the scan loop supervises and retries on a
      growing delay.
    """

    #: Edges kept for the page to pull.  Bounded: a page that stops reading must
    #: not grow this without limit; eviction is counted as `dropped`.
    QUEUE = 32
    #: First retry delay for a pad whose reader left, doubling to `backoff_cap`.
    BACKOFF = 2.0
    #: How long an unacknowledged edge may sit before `last_error` names it.
    STALE = 2.0

    def __init__(self, log: Callable[[str], None] | None = None,
                 root: str = "/sys/class/input", poll: float = 2.0,
                 ring: int = QUEUE, stale: float = STALE,
                 backoff_cap: float = 30.0,
                 clock: Callable[[], float] = time.monotonic,
                 discover: Callable[[str], list[str]] = find_pads,
                 profile: Callable[[], str] | str = "xbox") -> None:
        self.log = log or (lambda _message: None)
        self.profile = profile
        self.root = root
        self.interval = poll
        self.ring = max(1, int(ring))
        self.stale = stale
        self.backoff_cap = backoff_cap
        self.clock = clock
        self.discover = discover
        self.pads: list[str] = []
        self.started = 0
        #: What the page is told: `pads` is "visible to the kernel", `readers`
        #: is "open and reading", `delivered` is the cursor the page last
        #: acknowledged, and `dropped` counts edges lost before delivery.
        self.delivered = 0
        self.dropped = 0
        self.last_error = ""
        self._dropped_logged = False
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        #: One reader per path, its thread, and the retry budget for a path that
        #: keeps failing.  Keyed by path rather than held in a list so a reader
        #: can be judged against the thread that runs it (#375).
        self._readers: dict[str, PadReader] = {}
        self._threads: dict[str, threading.Thread] = {}
        self._attempts: dict[str, int] = {}
        self._retry_at: dict[str, float] = {}
        #: The edge ring: (seq, name, read_at) in kernel-read order.  `seq` is
        #: one-based and never reused; `read_at` is the monotonic clock reading
        #: taken when the kernel record was read, so the page can tell a late
        #: edge from a long gesture.
        self._edges: collections.deque[tuple[int, str, float]] = collections.deque()
        self._next_seq = 1
        self._client = ""
        self._visible = True
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, daemon=True, name="rommarcade-pad")
        self._thread.start()
        self.started = int(time.time())

    def stop(self) -> None:
        self._stop.set()
        with self._cond:
            self._cond.notify_all()
        for reader in list(self._readers.values()):
            reader.stop()
        if self._thread is not None:
            self._thread.join(timeout=1.0)
            self._thread = None
        for thread in list(self._threads.values()):
            thread.join(timeout=1.0)

    def status(self) -> dict[str, object]:
        """The register the page and `/api/status` read."""
        now = self.clock()
        message = ""
        with self._cond:
            unacked = [edge for edge in self._edges if edge[0] > self.delivered]
            oldest = unacked[0] if unacked else None
            age_ms = max(0, int((now - oldest[2]) * 1000)) if oldest else 0
            stale = bool(oldest) and self._visible and age_ms > int(self.stale * 1000)
            if stale:
                message = f"no ack for {age_ms}ms"
                self.last_error = message
            pending = len(unacked)
            return {
                "bridge": True,
                "pads": len(self.pads),
                # A reader counts only while it is actually reading: `opened` is
                # cleared when the thread leaves, whatever left it.
                "readers": sum(1 for reader in self._readers.values() if reader.opened),
                "delivered": self.delivered,
                "dropped": self.dropped,
                "queued": pending,
                "inflight": oldest[1] if oldest else "",
                "age_ms": age_ms,
                "wedged": stale,
                "last_error": self.last_error,
            }

    def deliver(self, name: str, at: float | None = None) -> None:
        """Queue one edge, stamped with when the kernel record was read.

        Called from a reader thread, so it never blocks on the page.  A full
        ring evicts its oldest edge and counts it dropped: the page has fallen
        too far behind to offer it that edge, and silently overwriting it would
        make `dropped` a lie.
        """
        moment = self.clock() if at is None else at
        message = ""
        with self._cond:
            if len(self._edges) >= self.ring:
                _seq, old, _at = self._edges.popleft()
                self.dropped += 1
                if not self._dropped_logged:
                    self._dropped_logged = True
                    message = (f"pad: the page fell behind and {old!r} was "
                               f"dropped ({self.ring}-edge ring)")
            self._edges.append((self._next_seq, name, moment))
            self._next_seq += 1
            self._cond.notify_all()
        if message:
            self.log(message)

    def poll(self, since: int = 0, wait: float = 0.0, client: str = "",
             readonly: bool = False, visible: bool = True) -> dict[str, object]:
        """Long-poll edges after `since`, acknowledging everything up to it.

        `since` is the cursor the page last applied: naming it here is the ack.
        A `readonly` poll (or one from a client other than the page that has
        been acking) returns the edges without moving `delivered` and without
        suppressing the stale warning.
        """
        since = max(0, int(since or 0))
        with self._cond:
            if readonly:
                pass
            else:
                if client:
                    self._client = client
                self._visible = bool(visible)
                cap = self._next_seq - 1
                acked = min(since, cap)
                if acked > self.delivered:
                    self.delivered = acked
                    # The page is reading again, so a later drop is worth a
                    # fresh log line rather than staying silent behind a latch
                    # that latched true on the first drop (#375).
                    self._dropped_logged = False
                    if self.last_error.startswith("no ack for "):
                        self.last_error = ""
        waited_ms = max(0.0, float(wait or 0))
        deadline = time.monotonic() + min(waited_ms, 5000.0) / 1000.0
        with self._cond:
            while True:
                edges = [edge for edge in self._edges if edge[0] > since]
                if edges or self._stop.is_set() or time.monotonic() >= deadline:
                    break
                self._cond.wait(min(0.05, max(0.0, deadline - time.monotonic())))
            now = self.clock()
            payload = [
                {"seq": seq, "name": name, "age_ms": max(0, int((now - at) * 1000))}
                for seq, name, at in edges
            ]
            cursor = self._next_seq - 1
        return {"edges": payload, "cursor": cursor, "wait_ms": int(waited_ms)}

    def _run(self) -> None:
        while not self._stop.is_set():
            found = self.discover(self.root)
            if found != self.pads:
                self.pads = found
                names = ", ".join(os.path.basename(path) for path in found) or "none"
                self.log(f"pad: {len(found)} controller(s) visible to the kernel ({names})")
                for path in list(self._readers):
                    if path in found:
                        continue
                    self._readers.pop(path).stop()
                    self._threads.pop(path, None)
                    self._attempts.pop(path, None)
                    self._retry_at.pop(path, None)
            self._supervise()
            self._stop.wait(self.interval)

    def _supervise(self) -> None:
        """Keep one live reader on every pad, and one retry budget per pad."""
        now = self.clock()
        for path in list(self.pads):
            thread = self._threads.get(path)
            if thread is not None and thread.is_alive():
                reader = self._readers.get(path)
                if reader is not None and reader.opened:
                    # It is reading, so whatever went wrong before is over.
                    self._attempts.pop(path, None)
                continue
            if thread is not None:
                # The reader left: it died on a live node, or it never opened at
                # all (a node whose ACL has not landed yet, a busy device).  Both
                # are worth another try, neither is worth a spin.
                self._threads.pop(path, None)
                attempt = self._attempts.get(path, 0) + 1
                self._attempts[path] = attempt
                delay = min(self.backoff_cap, self.BACKOFF * 2 ** (attempt - 1))
                self._retry_at[path] = now + delay
                self.log(f"pad: {os.path.basename(path)} lost its reader; retrying in {delay:.0f}s")
            if now < self._retry_at.get(path, 0.0):
                continue
            self._retry_at.pop(path, None)
            reader = PadReader(path, self.deliver, self.log, profile=self.profile)
            thread = threading.Thread(target=reader.run, daemon=True,
                                      name=f"pad-{os.path.basename(path)}")
            thread.start()
            self._readers[path] = reader
            self._threads[path] = thread


def edge_names() -> Iterable[str]:
    """Every name this module can emit, derived from the tables it emits from.

    Derived rather than typed: a row that compares a hand-written list against
    the page's list only proves the two lists match each other, and a button
    added to `BUTTONS` would never reach it.
    """
    names: list[str] = []
    for name in BUTTONS.values():
        names.extend(["b-press", "b-release"] if name == "b" else [name])
    for name in ARCADE_BUTTONS.values():
        names.extend(["b-press", "b-release"] if name == "b" else [name])
    names.extend(DIRECTIONS.values())
    names.extend(["exit", "start"])
    return tuple(dict.fromkeys(names))