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
            # A reader that has left is not reading (#375).  This was set True
            # on open and never cleared, so `readers` counted a dead thread as
            # open and reading for as long as its node stayed in sysfs — one
            # claimed, zero real, which is the lie the field exists to prevent.
            self.opened = False


class PadBridge:
    """Finds pads, reads them on threads and reports what happened to each edge.

    `emit` receives the same names the page's own edge function produces, so the
    cabinet has one vocabulary and two sources.  `status` is what the page is
    told: whether a bridge is attached at all, how many pads it can see, and what
    happened to the edges it read.

    Three separation-of-duties rules, each earned by a defect (#375):

    * **A reader only decodes and queues.**  It used to call `emit` inline, and
      `emit` is a webview call: one that never returned froze the reader before
      its next `os.read`, permanently, while `delivered` was already counted and
      `dropped`/`last_error` were only written by an exception a hang never
      raises.  A queue makes a stalled call cost latency instead of the pad.
    * **One emitter, and never a second.**  `emit` is called from exactly one
      thread at a time.  When a call outstays `emit_deadline` the wire is marked
      wedged and every later edge is counted dropped rather than retried: a
      webview call that did not come back cannot be safely re-entered, and a
      second emitter would be re-entry.
    * **A pad that loses its reader gets one back.**  Readers were only created
      when `find_pads()` *changed*, so a reader that died on a node which stayed
      in sysfs was never replaced — one replug, and the pad was gone for the
      session.  The scan loop now supervises: a dead or never-opened reader is
      retried on a growing delay, so a permanently failing node costs a log line
      every cap rather than a spin.
    """

    #: Edges waiting for the emitter.  Bounded: a client that has stopped
    #: answering must not grow this without limit.
    QUEUE = 32
    #: First retry delay for a pad whose reader left, doubling to `backoff_cap`.
    BACKOFF = 2.0

    def __init__(self, emit: Callable[[str], None], log: Callable[[str], None] | None = None,
                 root: str = "/sys/class/input", poll: float = 2.0,
                 emit_deadline: float = 2.0, backoff_cap: float = 30.0,
                 clock: Callable[[], float] = time.monotonic,
                 discover: Callable[[str], list[str]] = find_pads) -> None:
        self.emit = emit
        self.log = log or (lambda _message: None)
        self.root = root
        self.poll = poll
        self.emit_deadline = emit_deadline
        self.backoff_cap = backoff_cap
        self.clock = clock
        self.discover = discover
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
        #: One reader per path, its thread, and the retry budget for a path that
        #: keeps failing.  Keyed by path rather than held in a list so a reader
        #: can be judged against the thread that runs it (#375).
        self._readers: dict[str, PadReader] = {}
        self._threads: dict[str, threading.Thread] = {}
        self._attempts: dict[str, int] = {}
        self._retry_at: dict[str, float] = {}
        self._pending: collections.deque[tuple[str, float]] = collections.deque()
        self._lock = threading.Lock()
        self._emitter: threading.Thread | None = None
        self._inflight = ""
        self._inflight_at = 0.0
        self._wedged = False

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, daemon=True, name="rommarcade-pad")
        self._thread.start()
        self.started = int(time.time())

    def stop(self) -> None:
        self._stop.set()
        for reader in list(self._readers.values()):
            reader.stop()
        if self._thread is not None:
            self._thread.join(timeout=1.0)
            self._thread = None
        for thread in list(self._threads.values()):
            thread.join(timeout=1.0)
        # The emitter may be inside a call that never returns: it is a daemon
        # thread, so the process can still exit, and joining it is not worth a
        # second of shutdown for a thread already known to be stuck.
        emitter = self._emitter
        if emitter is not None and emitter.is_alive() and not self._wedged:
            self._emitter = None

    def status(self) -> dict[str, object]:
        # A status read is a health check, so it judges the outstanding call
        # rather than waiting for the next edge to arrive and do it.
        self._check_stall()
        with self._lock:
            inflight = self._inflight
            age = int((self.clock() - self._inflight_at) * 1000) if inflight else 0
            pending = len(self._pending)
            wedged = self._wedged
        return {
            "bridge": True,
            "pads": len(self.pads),
            # A reader counts only while it is actually reading: `opened` is
            # cleared when the thread leaves, whatever left it.
            "readers": sum(1 for reader in self._readers.values() if reader.opened),
            "delivered": self.delivered,
            "dropped": self.dropped,
            "queued": pending,
            "inflight": inflight,
            "age_ms": age,
            "wedged": wedged,
            "last_error": self.last_error,
        }

    def deliver(self, name: str) -> None:
        """Queue one edge.  Called from a reader thread, so it never blocks.

        Returns nothing on purpose: the caller is a kernel read loop, and the
        only answer it could act on — "the page took it" — is not known here.
        """
        now = self.clock()
        self._check_stall(now)
        drop = ""
        with self._lock:
            if self._wedged:
                drop = f"pad: the page stopped answering ({self.last_error}); {name!r} was dropped"
            elif len(self._pending) >= self.QUEUE:
                drop = f"pad: {self.QUEUE} edges are already waiting for the page; {name!r} was dropped"
            else:
                self._pending.append((name, now))
                if self._emitter is None or not self._emitter.is_alive():
                    self._emitter = threading.Thread(
                        target=self._drain, daemon=True, name="rommarcade-pad-emit")
                    self._emitter.start()
        if drop:
            self._drop(drop)

    def _drop(self, message: str) -> None:
        """Count a lost edge, and say so once per session rather than per edge."""
        with self._lock:
            self.dropped += 1
            first = not self._dropped_logged
            self._dropped_logged = True
        if first:
            self.log(message)

    def _drain(self) -> None:
        """Hand queued edges to `emit`, one at a time, from this thread only."""
        while not self._stop.is_set():
            with self._lock:
                if self._wedged:
                    # Whatever is still waiting was read from the kernel and will
                    # never reach the page: count it rather than discard it
                    # silently, which is the shape this whole file exists against.
                    lost = len(self._pending)
                    self._pending.clear()
                    self.dropped += lost
                    return
                if not self._pending:
                    return
                name, _queued_at = self._pending.popleft()
                self._inflight = name
                self._inflight_at = self.clock()
            ok = False
            error = ""
            try:
                ok = bool(self.emit(name))
            except Exception as exc:  # noqa: BLE001 - a delivery failure is data
                error = f"{type(exc).__name__}: {exc}"
            with self._lock:
                self._inflight = ""
                self._inflight_at = 0.0
            if error:
                self.last_error = error
                self._drop(f"pad: delivery failed for {name!r}: {error}")
            elif ok:
                self.delivered += 1
            else:
                self._drop("pad: the page has no edge hook yet; edges are being dropped")

    def _check_stall(self, now: float | None = None) -> None:
        """Judge the call that is outstanding, and give up on the wire if it is stuck."""
        moment = self.clock() if now is None else now
        with self._lock:
            if self._wedged or not self._inflight:
                return
            age = moment - self._inflight_at
            if age < self.emit_deadline:
                return
            self._wedged = True
            name = self._inflight
            self.last_error = f"emit wedged after {int(age * 1000)}ms"
        # Out of the lock: the log is the shell's, and a wedged call may be
        # holding a lock inside it.
        self.log(f"pad: {self.last_error} on {name!r}; the wire is off for this session")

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
            self._check_stall()
            self._supervise()
            self._stop.wait(self.poll)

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
            reader = PadReader(path, self.deliver, self.log)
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
    names.extend(DIRECTIONS.values())
    names.append("exit")
    return tuple(dict.fromkeys(names))
