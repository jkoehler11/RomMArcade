"""MPRIS, so the desktop's media widget and keyboard keys drive the jukebox.

WebKitGTK has no Media Session support, so a webview page gets nothing from KDE's
media applet, GNOME's shell or the media keys.  This exposes the same information
over D-Bus (`org.mpris.MediaPlayer2.Player`), which is what those do speak:

    page  --POST /api/player-->  App.player  -->  this service  -->  media widget
    page  <--GET /api/player/command--  queue  <--  Play/Next/Seek…

The page owns playback; this is only the bridge, so a command is queued here and
answered to the page on its next poll.  Nothing here runs when there is no session
bus (a headless `serve`, a container, Windows, macOS).
"""

from __future__ import annotations

import threading
import time
from typing import Any, Callable

BUS_NAME = "org.mpris.MediaPlayer2.rommarcade"
OBJECT_PATH = "/org/mpris/MediaPlayer2"
ROOT_IFACE = "org.mpris.MediaPlayer2"
PLAYER_IFACE = "org.mpris.MediaPlayer2.Player"


def track_path(track_id: Any) -> str:
    """A valid MPRIS object path for one queue entry.

    `mpris:trackid` is an object path, not a string: a widget that type-checks
    the metadata map rejects the whole property when it gets `s`, and then shows
    a title-less player with no art.
    """
    text = str(track_id or "").strip() or "rommarcade"
    safe = "".join(char if char.isalnum() or char == "_" else "_" for char in text)
    return f"/org/rommarcade/track/{safe}"


def command_for(method: str, args: tuple[Any, ...] | list[Any]) -> dict[str, Any] | None:
    """The page command an MPRIS method means, if it means one at all.

    Playback belongs to the page, so every widget action is translated into the
    same action name the page's own buttons use.  `PlayPause` is the key most
    media keyboards send, and `Seek` carries a relative offset while
    `SetPosition` carries an absolute one - two different page operations.
    """
    simple = {
        "Play": "play", "Pause": "pause", "PlayPause": "toggle", "Toggle": "toggle",
        "Stop": "stop", "Next": "next", "Previous": "previous",
        "Raise": "raise", "Quit": "quit",
    }
    if method in simple:
        return {"command": simple[method]}
    values = list(args)
    if method == "Seek" and values:
        return {"command": "seek", "offset": int(values[0]) / 1_000_000}
    if method == "SetPosition" and len(values) >= 2:
        return {"command": "seek", "position": int(values[1]) / 1_000_000}
    if method == "OpenUri" and values:
        return {"command": "open", "uri": str(values[0])}
    return None


INTROSPECTION = """
<node>
  <interface name="org.mpris.MediaPlayer2">
    <method name="Raise"/>
    <method name="Quit"/>
    <property name="Identity" type="s" access="read"/>
    <property name="DesktopEntry" type="s" access="read"/>
    <property name="CanQuit" type="b" access="read"/>
    <property name="CanRaise" type="b" access="read"/>
    <property name="HasTrackList" type="b" access="read"/>
    <property name="SupportedUriSchemes" type="as" access="read"/>
    <property name="SupportedMimeTypes" type="as" access="read"/>
  </interface>
  <interface name="org.mpris.MediaPlayer2.Player">
    <method name="Next"/>
    <method name="Previous"/>
    <method name="Pause"/>
    <method name="PlayPause"/>
    <method name="Stop"/>
    <method name="Play"/>
    <method name="Seek">
      <arg direction="in" type="x" name="Offset"/>
    </method>
    <method name="SetPosition">
      <arg direction="in" type="o" name="TrackId"/>
      <arg direction="in" type="x" name="Position"/>
    </method>
    <method name="OpenUri">
      <arg direction="in" type="s" name="Uri"/>
    </method>
    <property name="PlaybackStatus" type="s" access="read"/>
    <property name="LoopStatus" type="s" access="readwrite"/>
    <property name="Rate" type="d" access="readwrite"/>
    <property name="Shuffle" type="b" access="readwrite"/>
    <property name="Metadata" type="a{sv}" access="read"/>
    <property name="Volume" type="d" access="readwrite"/>
    <property name="Position" type="x" access="read"/>
    <property name="MinimumRate" type="d" access="read"/>
    <property name="MaximumRate" type="d" access="read"/>
    <property name="CanGoNext" type="b" access="read"/>
    <property name="CanGoPrevious" type="b" access="read"/>
    <property name="CanPlay" type="b" access="read"/>
    <property name="CanPause" type="b" access="read"/>
    <property name="CanSeek" type="b" access="read"/>
    <property name="CanControl" type="b" access="read"/>
  </interface>
</node>
"""


class PlayerState:
    """What the page last reported, plus the commands waiting for it."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._state: dict[str, Any] = {
            "title": "", "artist": "", "album": "", "art": "", "playing": False,
            "position": 0.0, "duration": 0.0, "shuffle": False, "loop": "None",
            "volume": 1.0, "track_id": "", "can_next": False, "can_prev": False,
        }
        self._commands: list[dict[str, Any]] = []
        self._changed: Callable[[], None] | None = None

    # -- the page's side ---------------------------------------------------
    def update(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            for key in self._state:
                if key in payload:
                    self._state[key] = payload[key]
            self._state["playing"] = bool(self._state.get("playing"))
            snapshot = dict(self._state)
        if self._changed:
            self._changed()
        return snapshot

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._state)

    def take_command(self) -> dict[str, Any] | None:
        with self._lock:
            return self._commands.pop(0) if self._commands else None

    # -- the widget's side -------------------------------------------------
    def push(self, command: str, **value: Any) -> None:
        with self._lock:
            self._commands.append({"command": command, **value})
            if len(self._commands) > 32:
                del self._commands[: len(self._commands) - 32]

    def on_change(self, callback: Callable[[], None]) -> None:
        self._changed = callback

    # -- MPRIS shape -------------------------------------------------------
    def mpris_metadata(self) -> dict[str, Any]:
        state = self.snapshot()
        track = track_path(state.get("track_id"))
        metadata: dict[str, Any] = {
            "mpris:trackid": track,
            "xesam:title": str(state.get("title") or ""),
            "xesam:artist": [str(state.get("artist"))] if state.get("artist") else [],
            "xesam:album": str(state.get("album") or ""),
        }
        duration = float(state.get("duration") or 0)
        if duration > 0:
            metadata["mpris:length"] = int(duration * 1_000_000)
        art = str(state.get("art") or "")
        # `xesam:artUrl` is a URL: a relative path (or a bare file name) leaves
        # the widget with nothing it can load, which is why sending the page's
        # own `/api/...` route unmodified showed no cover.
        if art and ("://" in art or art.startswith("file:")):
            metadata["xesam:artUrl"] = art
        return metadata

    def metadata_variant(self):
        """`Metadata` as the `a{sv}` the specification describes, types and all."""
        from gi.repository import GLib  # local: gi is Linux-only and optional

        state = self.snapshot()
        values: dict[str, Any] = {
            "mpris:trackid": GLib.Variant("o", track_path(state.get("track_id"))),
            "xesam:title": GLib.Variant("s", str(state.get("title") or "")),
            "xesam:album": GLib.Variant("s", str(state.get("album") or "")),
        }
        artist = str(state.get("artist") or "")
        values["xesam:artist"] = GLib.Variant("as", [artist] if artist else [])
        duration = float(state.get("duration") or 0)
        if duration > 0:
            values["mpris:length"] = GLib.Variant("x", int(duration * 1_000_000))
        art = str(state.get("art") or "")
        if art and ("://" in art or art.startswith("file:")):
            values["xesam:artUrl"] = GLib.Variant("s", art)
        return GLib.Variant("a{sv}", values)

    def mpris_status(self) -> str:
        return "Playing" if self.snapshot().get("playing") else "Paused"


def _unpack(value: Any) -> Any:
    """A property-setter argument as a plain Python value."""
    return value.unpack() if hasattr(value, "unpack") else value


def available() -> bool:
    """Whether a session bus and PyGObject are both there."""
    import os

    if not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        return False
    try:
        from gi.repository import Gio, GLib  # noqa: F401
    except Exception:  # noqa: BLE001 - no PyGObject: no bridge, nothing broken
        return False
    return True


class MprisService:
    """The D-Bus side: properties read from PlayerState, methods queue commands."""

    def __init__(self, state: PlayerState) -> None:
        self.state = state
        self.connection = None
        self.loop = None
        self.thread = None
        # The page publishes position about once a second while it plays; the
        # widget only needs a signal when something it draws has changed.
        self._last_signal: tuple[Any, ...] | None = None

    def start(self) -> bool:
        """Own the bus name and run the GLib loop that answers its calls."""
        from gi.repository import Gio, GLib

        node = Gio.DBusNodeInfo.new_for_xml(INTROSPECTION)
        iface_root = node.lookup_interface(ROOT_IFACE)
        iface_player = node.lookup_interface(PLAYER_IFACE)

        def on_call(connection, sender, path, interface, method, params, invocation):
            self._handle(method, params, invocation)

        def on_get(connection, sender, path, interface, prop):
            return self._property(prop)

        def on_set(connection, sender, path, interface, prop, value):
            return self._set_property(prop, value)

        def on_bus(connection, _name):
            # Called on the GLib thread once the name is ours.
            self.connection = connection
            connection.register_object(OBJECT_PATH, iface_root, on_call, on_get, on_set)
            connection.register_object(OBJECT_PATH, iface_player, on_call, on_get, on_set)

        def run():
            # A main context of this thread's own.  `GLib.MainLoop()` with no
            # argument runs on the process-wide default context and holds it for
            # as long as the bridge lives, which is exactly what keeps GTK's
            # application from starting on the main thread: the window dies with
            # "cannot acquire the default main context because it is already
            # acquired by another thread" and the app falls back to the browser.
            # With its own context the media widget and the window both work.
            context = GLib.MainContext.new()
            context.push_thread_default()
            try:
                self.loop = GLib.MainLoop(context)
                Gio.bus_own_name(Gio.BusType.SESSION, BUS_NAME, Gio.BusNameOwnerFlags.NONE,
                                 on_bus, None, None)
                self.loop.run()
            except Exception:  # noqa: BLE001 - a stopped loop is the shutdown path
                pass
            finally:
                context.pop_thread_default()

        self.thread = threading.Thread(target=run, name="rommarcade-mpris", daemon=True)
        self.thread.start()
        # The name is claimed on the bridge thread, so "started" is not the same
        # as "on the bus": a bad DBUS_SESSION_BUS_ADDRESS kills the loop at once
        # and the caller would otherwise log a media widget that is not there.
        for _ in range(20):
            if self.connection is not None:
                return True
            if not self.thread.is_alive():
                return False
            time.sleep(0.1)
        return self.connection is not None

    def stop(self) -> None:
        if self.loop is not None:
            try:
                self.loop.quit()
            except Exception:  # noqa: BLE001 - already stopped
                pass

    # -- property plumbing -------------------------------------------------
    def _property(self, name: str):
        from gi.repository import GLib

        state = self.state
        snapshot = state.snapshot()
        if name == "Identity":
            return GLib.Variant("s", "RomMArcade")
        if name == "DesktopEntry":
            return GLib.Variant("s", "rommarcade")
        if name == "CanQuit":
            return GLib.Variant("b", True)
        if name == "CanRaise":
            return GLib.Variant("b", True)
        if name == "HasTrackList":
            return GLib.Variant("b", False)
        if name == "SupportedUriSchemes":
            return GLib.Variant("as", [])
        if name == "SupportedMimeTypes":
            return GLib.Variant("as", ["audio/mpeg", "audio/flac", "audio/ogg"])
        if name == "PlaybackStatus":
            return GLib.Variant("s", state.mpris_status())
        if name == "Metadata":
            return state.metadata_variant()
        if name == "Position":
            return GLib.Variant("x", int(float(snapshot.get("position") or 0) * 1_000_000))
        if name == "Volume":
            return GLib.Variant("d", float(snapshot.get("volume") or 1.0))
        if name == "LoopStatus":
            loop = str(snapshot.get("loop") or "None")
            return GLib.Variant("s", loop if loop in ("None", "Track", "Playlist") else "None")
        if name == "Shuffle":
            return GLib.Variant("b", bool(snapshot.get("shuffle")))
        if name == "Rate":
            return GLib.Variant("d", 1.0)
        if name in ("MinimumRate", "MaximumRate"):
            return GLib.Variant("d", 1.0)
        if name == "CanGoNext":
            return GLib.Variant("b", bool(snapshot.get("can_next")))
        if name == "CanGoPrevious":
            return GLib.Variant("b", bool(snapshot.get("can_prev")))
        if name in ("CanPlay", "CanPause", "CanSeek", "CanControl"):
            return GLib.Variant("b", bool(snapshot.get("title")))
        return None

    def _set_property(self, name: str, value):
        from gi.repository import GLib

        value = _unpack(value)
        if name == "Volume":
            self.state.push("volume", value=float(value))
        elif name == "Shuffle":
            self.state.push("shuffle", value=bool(value))
        elif name == "LoopStatus":
            self.state.push("loop", value=str(value))
        elif name == "Rate":
            return True
        else:
            return False
        # A property write has the same reply/emit ordering as a method call:
        # answering "false" makes the widget think the write failed, and
        # emitting before the reply deadlocks the bus.
        GLib.idle_add(self._emit_change_soon)
        return True

    def _handle(self, method: str, params, invocation) -> None:
        """Answer the call, then announce the change.

        Emitting `PropertiesChanged` inside the handler is a blocking bus call, and
        the bus is waiting for this method's reply: the two deadlock and the widget
        reports "connection timed out". So the reply goes first and the signal is
        scheduled on the loop.
        """
        from gi.repository import GLib

        try:
            args = params.unpack()
        except Exception:  # noqa: BLE001 - a no-argument method unpacks nothing
            args = ()
        if not isinstance(args, tuple):
            args = (args,)
        command = command_for(method, args)
        if command is not None:
            self.state.push(**command)
        invocation.return_value(None)
        if method in ("Play", "Pause", "PlayPause", "Stop", "Next", "Previous"):
            GLib.idle_add(self._emit_change_soon)
        _ = GLib

    def _emit_change_soon(self) -> bool:
        self._emit_change()
        return False  # one shot

    def _emit_change(self) -> None:
        """Tell the widget what changed, and stay quiet when nothing did."""
        from gi.repository import Gio

        if not self.connection:
            return
        snapshot = self.state.snapshot()
        signature = (
            snapshot.get("track_id"), snapshot.get("title"), snapshot.get("artist"),
            snapshot.get("album"), snapshot.get("art"), bool(snapshot.get("playing")),
            bool(snapshot.get("can_next")), bool(snapshot.get("can_prev")),
            float(snapshot.get("volume") or 1.0), bool(snapshot.get("shuffle")),
            str(snapshot.get("loop") or "None"),
        )
        if signature == self._last_signal:
            return
        self._last_signal = signature
        try:
            self.connection.emit_signal(
                None, OBJECT_PATH, "org.freedesktop.DBus.Properties", "PropertiesChanged",
                _signature_and_values(self.state),
            )
        except Exception:  # noqa: BLE001 - a signal we cannot send is not fatal
            pass
        _ = Gio


def _signature_and_values(state: PlayerState):
    from gi.repository import GLib

    changed = {
        "PlaybackStatus": GLib.Variant("s", state.mpris_status()),
        "Metadata": state.metadata_variant(),
        "CanGoNext": GLib.Variant("b", bool(state.snapshot().get("can_next"))),
        "CanGoPrevious": GLib.Variant("b", bool(state.snapshot().get("can_prev"))),
        "Volume": GLib.Variant("d", float(state.snapshot().get("volume") or 1.0)),
        "Shuffle": GLib.Variant("b", bool(state.snapshot().get("shuffle"))),
        "LoopStatus": GLib.Variant("s", str(state.snapshot().get("loop") or "None")),
    }
    return GLib.Variant("(sa{sv}as)", (PLAYER_IFACE, changed, []))


def start(state: PlayerState) -> MprisService | None:
    """Start the bridge when this machine can host one."""
    if not available():
        return None
    service = MprisService(state)
    try:
        if not service.start():
            return None
    except Exception:  # noqa: BLE001 - never block playback on the bridge
        return None
    state.on_change(service._emit_change)
    return service
