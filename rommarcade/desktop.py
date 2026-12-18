"""Native desktop shell for RomMArcade.

The app is the same local service and UI as `rommarcade serve`, but it runs in
a native webview window instead of a browser tab.  That keeps one codebase for
Linux, macOS and Windows: the OS supplies the webview, the Python side supplies
RomM and EmuLibrary.
"""

from __future__ import annotations

import inspect
import json
import os
import signal
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser

from . import PRODUCT, PRODUCT_TAGLINE, __version__
from .config import ConfigStore, config_dir, data_dir
from .padbridge import PadBridge
from .server import App, Handler, Server


def _port_file() -> str:
    return os.path.join(data_dir(), "desktop-port")


def _probe(base: str) -> bool:
    try:
        with urllib.request.urlopen(base + "/api/status", timeout=1.5) as response:
            data = json.loads(response.read() or b"{}")
        return data.get("product") == PRODUCT
    except (urllib.error.URLError, OSError, json.JSONDecodeError, ValueError):
        return False


def _remember_port(port: int) -> None:
    try:
        os.makedirs(os.path.dirname(_port_file()) or ".", exist_ok=True)
        with open(_port_file(), "w", encoding="utf-8") as handle:
            handle.write(str(port))
    except OSError:
        pass


def _forget_port(port: int) -> None:
    try:
        with open(_port_file(), "r", encoding="utf-8") as handle:
            remembered = handle.read().strip()
        if remembered == str(port):
            os.unlink(_port_file())
    except OSError:
        pass


def _existing_base() -> str:
    candidates = ["http://127.0.0.1:8790"]
    try:
        with open(_port_file(), "r", encoding="utf-8") as handle:
            port = int(handle.read().strip() or 0)
        if port:
            candidates.insert(0, f"http://127.0.0.1:{port}")
    except (OSError, ValueError):
        pass
    for base in candidates:
        if _probe(base):
            return base
    return ""


def _shut_down(webview) -> None:  # noqa: ANN001 - the pywebview module
    """Close the window so `webview.start()` returns and `run()` cleans up.

    Called from the update thread once the new files are in place.  GTK is not
    thread-safe, so the destroy goes through the main loop when GLib is around;
    a short timer is the backstop if the window never closes on its own.
    """

    def close() -> None:
        try:
            for window in list(webview.windows):
                window.destroy()
        except Exception:  # noqa: BLE001 - the timer below still ends the app
            pass

    try:
        from gi.repository import GLib  # type: ignore[import-not-found]

        GLib.idle_add(close)
    except Exception:  # noqa: BLE001 - no GTK (macOS/Windows): destroy directly
        close()
    timer = threading.Timer(5.0, lambda: os._exit(0))
    timer.daemon = True
    timer.start()


def _raise_window(window) -> None:  # noqa: ANN001 - the pywebview window
    """Show and raise the window, on the GTK main loop when there is one.

    A press in the browser leaves the browser on top, so the page the link
    changes is one the user cannot see. `on_top` is the call every backend
    answers, and it is released straight away so the window is not left above
    everything else. GTK is not thread-safe and the link arrives on the HTTP
    thread, hence the idle callback the shutdown path also uses.
    """

    def raise_it() -> None:
        try:
            window.show()
            window.on_top = True
            window.on_top = False
        except Exception:  # noqa: BLE001 - a backend without on_top still shows
            pass

    try:
        from gi.repository import GLib  # type: ignore[import-not-found]

        GLib.idle_add(raise_it)
    except Exception:  # noqa: BLE001 - no GTK (macOS/Windows)
        raise_it()


def _on_gui_loop(callback) -> None:  # noqa: ANN001
    """Run a window action on GTK's loop when there is one, else inline."""
    try:
        from gi.repository import GLib  # type: ignore[import-not-found]

        GLib.idle_add(callback)
    except Exception:  # noqa: BLE001 - no GTK (macOS/Windows) or a test
        callback()


def _game_window_event(window, event: str, session: dict, log=None) -> None:  # noqa: ANN001
    """Let the game have the screen while it runs, then bring Big Picture back.

    A game launched from Big Picture is a game session, like Steam: the
    launcher window gets out of the way (minimised, not closed) and returns
    when the emulator exits.  Launches from the ordinary library leave the
    window where it is.  Both calls go through GTK's idle callback because
    the game session event arrives on an HTTP/watcher thread and GTK is not
    thread-safe.
    """
    if not session.get("game_mode"):
        return

    def act() -> None:
        try:
            if event == "started":
                minimize = getattr(window, "minimize", None)
                if callable(minimize):
                    minimize()
                else:
                    hide = getattr(window, "hide", None)
                    if callable(hide):
                        hide()
            elif event == "ended":
                show = getattr(window, "show", None)
                if callable(show):
                    show()
                restore = getattr(window, "restore", None)
                if callable(restore):
                    restore()
                window.on_top = True
                window.on_top = False
        except Exception as exc:  # noqa: BLE001 - window state must not stop a game
            if log:
                log(f"window: game session {event} failed: {exc}")

    try:
        _on_gui_loop(act)
    except Exception as exc:  # noqa: BLE001 - window state must not stop a game
        if log:
            log(f"window: game session {event} failed: {exc}")

#: A window larger than this share of the working area is clamped: leaving a
#: margin keeps a restored window visibly smaller than a maximized one and
#: below GeometrySaver's "fills the screen" line (#558).
MAX_WINDOW_FRACTION = 0.85
MIN_WINDOW_SIZE = (1000, 640)


def _window_kwargs(data: dict, screen: tuple[int, int] | None = None) -> dict:
    """The saved window geometry, or something sane for a big display.

    A hard-coded 1440x900 on a 1080p or 4K cabinet leaves dead space on two
    sides, which is what "it does not show all the way" was.  On a display
    narrower or shorter than the request, the window is clamped inside the
    working area: a 1440x900 form on a 1280x800 screen starts with its
    window controls off-screen (#558).
    """
    window = (data.get("web") or {}).get("window") or {}
    width = int(window.get("width") or 1440)
    height = int(window.get("height") or 900)
    if screen and (width > screen[0] or height > screen[1]):
        max_width = max(MIN_WINDOW_SIZE[0], int(screen[0] * MAX_WINDOW_FRACTION))
        max_height = max(MIN_WINDOW_SIZE[1], int(screen[1] * MAX_WINDOW_FRACTION))
        width = min(width, max_width)
        height = min(height, max_height)
    kwargs: dict = {
        "width": width,
        "height": height,
        "min_size": MIN_WINDOW_SIZE,
        "confirm_close": False,
        "text_select": True,
    }
    # The custom titlebar is opt-in until it has a platform matrix: a frameless
    # window on a backend that cannot drag it is a window nobody can move.  On
    # Wayland a toplevel cannot position itself (`gtk_window_move` is a no-op),
    # and a drag needs the seat serial of the press, which an HTTP call cannot
    # carry — so Wayland keeps the frame the compositor drew.
    # Windows has the WebView2 drag region (#529), so a fresh Windows home
    # opens frameless without needing a key the old release never wrote; an
    # explicit `false` still asks for the native frame.
    frameless = window["frameless"] if "frameless" in window else sys.platform.startswith("win")
    if frameless and _frameless_supported():
        kwargs["frameless"] = True
        # pywebview's easy_drag starts a window move from a drag anywhere in
        # the page (sliders and text selection included); the shell's own
        # `data-drag-region` band is the drag surface instead.
        kwargs["easy_drag"] = False
    # Wayland cannot position a toplevel, so a saved x/y is a value the
    # compositor ignores; passing it anyway reopens at a position only an X11
    # session honours (#391).
    if not _wayland_session():
        for key in ("x", "y"):
            value = window.get(key)
            if isinstance(value, int):
                kwargs[key] = value
    return kwargs


def _wayland_session() -> bool:
    """Whether this session is Wayland, where a toplevel cannot be positioned."""
    return os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland"


def _use_topbar_drag(webview) -> None:  # noqa: ANN001 - the pywebview module
    """Point pywebview's drag region at the shell's `data-drag-region` band.

    pywebview injects a page mousedown listener for `DRAG_REGION_SELECTOR`,
    which moves a frameless window on Windows (WebView2) without the default
    `easy_drag` that would start a move from any drag in the page.
    """
    try:
        webview.settings["DRAG_REGION_SELECTOR"] = "[data-drag-region]"
    except Exception:  # noqa: BLE001 - a fake or older pywebview has no settings
        pass


def _x11_drag_available() -> bool:
    """The GTK `button-press` handler is not built; until it is, X11 says no.

    This False is what makes a config flag unable to produce a frameless window
    on X11: gating on it is why the rule "a frameless window that cannot be
    moved is not reachable by config alone" is true rather than merely written.
    """
    return False


def _frameless_supported() -> bool:
    """Whether this session can host a frameless window *and move it*.

    Chromium's app-region moves a frameless window on Windows.  X11 can move
    one only through the GTK press handler, which is not built yet, so a
    frameless X11 window today is a window nobody can move — the state #258
    forbids by config.  Wayland cannot position a toplevel at all.
    Windows is not asked for an X session: the WebView2 page owns its drag
    region, so the platform gets the frameless window.

    `ROMARCADE_WINDOW_EXPERIMENT=1` is a test affordance, not a setting: it
    lets the harness measure the window, the controls, double-click and the
    restore rect before the drag handler exists, and the strip still reports
    `movable: false`, so it offers no drag and claims nothing it cannot do.
    """
    if os.environ.get("ROMARCADE_WINDOW_EXPERIMENT") == "1":
        return True
    if sys.platform.startswith("win"):
        return True
    if _wayland_session():
        return False
    session = os.environ.get("XDG_SESSION_TYPE", "").lower()
    if session == "x11":
        return _x11_drag_available()
    # No session type (a plain `serve`, a container): assume the frame is ours
    # only when there is an X display and no Wayland one.
    return bool(os.environ.get("DISPLAY")) and not os.environ.get("WAYLAND_DISPLAY")


#: How long a window control waits for the window's own state event before
#: answering with the state it actually has (a WM may refuse the request).
WINDOW_STATE_WAIT = 1.0


def _native_window_call(window, action: str) -> bool:  # noqa: ANN001
    """Call `maximize`/`unmaximize` on pywebview's native window, on its loop.

    pywebview's `Window.restore()` only deiconifies a *minimized* window: on
    GTK it is `deiconify()+present()`, so it cannot undo a maximize.  The
    native Gtk window it wraps (`Window.native`) has `unmaximize()`.  GTK
    calls belong on the GLib loop, exactly where pywebview runs its own
    `maximize()`.  False when the backend exposes no such native method
    (winforms/Qt/cocoa handle restore() themselves).
    """
    native = getattr(window, "native", None)
    method = getattr(native, action, None)
    if not callable(method):
        return False
    try:
        from gi.repository import GLib  # type: ignore[import-not-found]
    except Exception:  # noqa: BLE001 - a non-GTK native window or a test fake
        method()
        return True
    GLib.idle_add(method)
    return True


def _native_fullscreen_state(window) -> bool | None:  # noqa: ANN001
    """The native window's real fullscreen state, when the backend can say.

    pywebview tracks only the state its own toggle set: a compositor shortcut
    can leave that flag stale.  GTK reports FULLSCREEN on the Gdk window;
    WinForms drops WindowState to Normal when the form is restored.
    """
    native = getattr(window, "native", None)
    if native is None:
        return None
    get_window = getattr(native, "get_window", None)
    if callable(get_window):
        try:
            from gi.repository import Gdk  # type: ignore[import-not-found]
            gdk_window = get_window()
            if gdk_window is not None:
                return bool(gdk_window.get_state() & Gdk.WindowState.FULLSCREEN)
        except Exception:  # noqa: BLE001 - not GTK, unrealized or a test fake
            return None
        return None
    flag = getattr(native, "is_fullscreen", None)
    if isinstance(flag, bool):
        state = str(getattr(native, "WindowState", ""))
        if state:
            return flag and state.endswith("Maximized")
        return flag
    return None


def _set_window_fullscreen(window, want: bool, state: dict, log=None) -> bool:  # noqa: ANN001
    """Put the window in the wanted fullscreen state; False if unsupported.

    GTK's native window has idempotent fullscreen()/unfullscreen(), so a
    fullscreen the compositor dropped is re-entered without touching
    pywebview's own flag.  WinForms' form owns the toggle and its flag, so a
    stale flag (WindowState restored behind it) takes a leave/enter pair.
    """
    native = getattr(window, "native", None)
    fullscreen = getattr(native, "fullscreen", None)
    unfullscreen = getattr(native, "unfullscreen", None)
    if callable(fullscreen) and callable(unfullscreen):
        real = _native_fullscreen_state(window)
        if real is None:
            real = bool(state.get("fullscreen"))
        if real != want:
            method = fullscreen if want else unfullscreen
            try:
                from gi.repository import GLib  # type: ignore[import-not-found]
                GLib.idle_add(method)
            except Exception:  # noqa: BLE001 - a non-GTK or test window
                method()
            if log:
                log(f"window: fullscreen {'on' if want else 'off'}")
        state["fullscreen"] = want
        return True
    toggle = getattr(native, "toggle_fullscreen", None)
    if callable(toggle):
        real = _native_fullscreen_state(window)
        if real is None:
            real = bool(state.get("fullscreen"))
        if real != want:
            if want and getattr(native, "is_fullscreen", False):
                # The form's flag still says fullscreen after a WM restore:
                # the first toggle leaves, the second enters again.
                toggle()
            toggle()
            if log:
                log(f"window: fullscreen {'on' if want else 'off'}")
        state["fullscreen"] = want
        return True
    toggle = getattr(window, "toggle_fullscreen", None)
    if not callable(toggle):
        return False
    if want != bool(state.get("fullscreen")):
        toggle()
        state["fullscreen"] = want
        if log:
            log(f"window: fullscreen {'on' if want else 'off'}")
    return True


def _wants_maximized(data: dict) -> bool:
    window = (data.get("web") or {}).get("window") or {}
    return bool(window.get("maximized", True))


def _supports_maximized(webview) -> bool:  # noqa: ANN001 - the pywebview module
    """pywebview 6 grew a `maximized=` argument; 5 only has `Window.maximize()`."""
    try:
        return "maximized" in inspect.signature(webview.create_window).parameters
    except (TypeError, ValueError):
        return False


def _storage_kwargs(webview) -> dict:  # noqa: ANN001 - the pywebview module
    """Persistent webview storage, so the UI's remembered choices survive a restart.

    pywebview starts private by default: localStorage lives in memory and every
    launch forgets the platform layout, sort order and hidden transfers the UI
    keeps there. Point the webview at a directory under the app's own data dir.
    A backend that cannot do it simply keeps the old behaviour.
    """
    try:
        params = inspect.signature(webview.start).parameters
    except (TypeError, ValueError):
        return {}
    kwargs: dict = {}
    if "private_mode" in params:
        kwargs["private_mode"] = False
    if "storage_path" in params:
        try:
            path = os.path.join(data_dir(), "webview")
            os.makedirs(path, exist_ok=True)
            kwargs["storage_path"] = path
        except OSError:
            pass
    return kwargs


def _primary_screen(webview):  # noqa: ANN001, ANN201 - the pywebview module
    """The first screen pywebview reports, or None."""
    try:
        screens = webview.screens
        if screens:
            return screens[0]
    except Exception:  # noqa: BLE001 - a backend without screens still runs
        pass
    return None


def _frame_rect(frame) -> tuple[int, int, int, int] | None:  # noqa: ANN001
    """(x, y, width, height) off a backend frame, or None when it is opaque.

    WinForms gives a system Rectangle (capital X/Y/Width/Height); GTK hands a
    `Gdk.Rectangle` (lowercase).  Cocoa's frame is an NSRect this does not
    read, so a backend whose frame is neither keeps its plain screen size.
    """
    if frame is None:
        return None
    values = []
    for names in (("X", "x"), ("Y", "y"), ("Width", "width"), ("Height", "height")):
        value = None
        for name in names:
            candidate = getattr(frame, name, None)
            if isinstance(candidate, int):
                value = candidate
                break
        if value is None:
            return None
        values.append(value)
    x, y, width, height = values
    if width <= 0 or height <= 0:
        return None
    return x, y, width, height


def _screen_size(webview):  # noqa: ANN001, ANN201 - the pywebview module
    """The primary screen's working-area size, when the backend can tell us.

    pywebview's Windows backend puts the WinForms `WorkingArea` rectangle in
    `Screen.frame`; GTK and Cocoa put the full monitor/screen frame there.
    Using the working area keeps a taskbar-aware maximize and lets
    GeometrySaver tell a filled working area from a window that merely fills
    the screen bounds (#558).
    """
    first = _primary_screen(webview)
    if first is None:
        return None
    rect = _frame_rect(getattr(first, "frame", None))
    if rect is not None:
        return rect[2], rect[3]
    try:
        return int(first.width), int(first.height)
    except Exception:  # noqa: BLE001 - an unknown screen shape still runs
        return None


def _windows_apply_requested_size(window, width: int, height: int) -> bool:  # noqa: ANN001
    """Re-apply the requested outer size once the Windows window is mapped (#562).

    pywebview's WinForms backend sets `Form.Size` while the form still has its
    native frame and switches to `FormBorderStyle.None` afterwards, so the
    frameless switch keeps the client rect and drops the horizontal frame: a
    1088x640 window is created 1072x640 (the minimum height then hides the
    vertical loss too).  GeometrySaver reports the outer size, so without this
    the saved width would shrink 16 px on every launch.  `Window.resize` after
    `shown` (frameless applied) lands the window on the requested rectangle.
    """
    resize = getattr(window, "resize", None)
    if not callable(resize):
        return False
    try:
        resize(int(width), int(height))
        return True
    except Exception:  # noqa: BLE001 - a backend without resize still opens
        return False


def _windows_maximized_bounds(window, screen) -> bool:  # noqa: ANN001
    """Keep a frameless WinForms maximize on the working area (#558).

    A borderless WinForms Form created with `maximized=True` before
    `FormBorderStyle = None` is applied lands at the OS placement instead of
    the monitor origin, and maximizes to the full screen bounds.  Pinning
    `MaximizedBounds` to the screen's `WorkingArea` and maximizing after the
    window is mapped puts a restored maximize back at the working-area origin.
    """
    frame = getattr(screen, "frame", None) if screen is not None else None
    native = getattr(window, "native", None)
    if native is None:
        shown = getattr(getattr(window, "events", None), "shown", None)
        if shown is not None:
            try:
                shown.wait(15)
            except Exception:  # noqa: BLE001 - proceed with what is there
                pass
        native = getattr(window, "native", None)
    if native is None or frame is None:
        return False
    try:
        from System import Func, Type  # type: ignore[import-not-found]

        def apply() -> None:
            native.MaximizedBounds = frame

        invoke = getattr(native, "Invoke", None)
        if callable(invoke):
            invoke(Func[Type](apply))
        else:
            apply()
        return True
    except Exception:  # noqa: BLE001 - a non-WinForms backend still opens
        return False


class GeometrySaver:
    """Persist size and position, debounced, so the next launch opens here.

    pywebview exposes no "is this window maximized" property (5 and 6 both only
    have `maximize()`), so the state is inferred from the size the window
    reports: filling the working area means maximized, and a maximized window's
    size is the working area's -- storing that as a restore size would make the
    next launch open at screen size without being maximized.  A clamped or
    restored window stays below the threshold (#558).

    The handle exists because the write is deferred by 0.6 s: a caller must be
    able to `flush()` a pending write before it shuts down or tears its
    environment down, and `cancel()` one that should not happen at all.  A timer
    that outlives its owner writes into a directory that is gone, and the
    failure used to be invisible — see #156.
    """

    DELAY = 0.6

    def __init__(self, cfg: ConfigStore, window, screen=None) -> None:  # noqa: ANN001
        self.cfg, self.window, self.screen = cfg, window, screen
        self._timer: threading.Timer | None = None
        # The last geometry the window reported in an event.  On GTK every
        # `window.width` / `.height` / `.x` / `.y` is `glib.idle_add(...)` followed
        # by `semaphore.acquire()` -- a question only the main loop can answer.
        # The `closing` handler runs *on* that loop, so asking from there blocks
        # it forever and the close never completes (measured on a cage seat:
        # main thread parked in `gtk.get_size` under `on_closing`).  The
        # resized/moved events carry the numbers, so remember them and never
        # need to ask.
        self._size: tuple[int, int] | None = None
        self._position: tuple[int, int] | None = None

    def _on_resized(self, width=None, height=None) -> None:  # noqa: ANN001
        if isinstance(width, int) and isinstance(height, int):
            self._size = (width, height)
        self.later()

    def _on_moved(self, x=None, y=None) -> None:  # noqa: ANN001
        if isinstance(x, int) and isinstance(y, int):
            self._position = (x, y)
        self.later()

    def save(self, *_args, live: bool = True) -> None:  # noqa: ANN002
        """Write the remembered geometry.  `live=False` never asks the window.

        Only the closing path passes `live=False`: it is the one caller that
        runs on the backend's UI thread, where a blocking getter is a deadlock.
        """
        width, height = self._size if self._size is not None else (None, None)
        x, y = self._position if self._position is not None else (None, None)
        wayland = _wayland_session()
        if live:
            if width is None or height is None:
                width = getattr(self.window, "width", None)
                height = getattr(self.window, "height", None)
            if not wayland and (x is None or y is None):
                x = getattr(self.window, "x", None)
                y = getattr(self.window, "y", None)
        elif width is None or height is None:
            # Nothing has reported a size and asking is what deadlocks: there is
            # nothing truthful to write, so write nothing.
            return
        screen = self.screen
        fills = bool(
            screen
            and isinstance(width, int) and isinstance(height, int)
            and width >= screen[0] * 0.92
            and height >= screen[1] * 0.90
        )
        try:
            if fills:
                self.cfg.update({"web": {"window": {"maximized": True}}})
                return
            state: dict = {"maximized": False}
            for key, value in (("x", x), ("y", y), ("width", width), ("height", height)):
                # Wayland has no position memory: the compositor chose where
                # the window sat, and the app cannot reproduce it (#391).
                if key in ("x", "y") and wayland:
                    continue
                if isinstance(value, int) and value > 0:
                    state[key] = value
            self.cfg.update({"web": {"window": state}})
        except Exception as exc:  # noqa: BLE001 - never let geometry kill the app
            # Say it: the old bare `pass` is why a deferred write into a deleted
            # directory looked like an unrelated test failing one place later.
            print(f"{PRODUCT}: could not save the window geometry: {exc}", file=sys.stderr)

    def _fire(self, timer: threading.Timer) -> None:
        """The debounce timer: write, and forget the timer that wrote.

        Forgetting it is what keeps a later `flush()` from redoing a write that
        already landed, which is also what used to put a blocking geometry read
        on the closing path after any resize at all.
        """
        if self._timer is timer:
            self._timer = None
        self.save()

    def later(self, *_args) -> None:  # noqa: ANN002
        self.cancel()
        timer = threading.Timer(self.DELAY, self._fire)
        timer.args = (timer,)
        timer.daemon = True
        self._timer = timer
        timer.start()

    def flush(self, *_args, live: bool = True) -> bool:  # noqa: ANN002
        """Write a pending change now.  True when there was one to write.

        The answer is for callers and tests, not for pywebview: `False` means
        "nothing was pending", and a `closing` handler that returns it is read
        as a veto.  Bind `on_closing`, never this.  See #377.
        """
        timer = self._timer
        self._timer = None
        if timer is None:
            return False
        timer.cancel()
        self.save(live=live)
        return True

    def on_closing(self, *_args) -> None:  # noqa: ANN002
        """The `closing` handler, which returns no value on purpose.

        pywebview's `Event.set` cancels the close when any handler returns
        `False` (`any(value is False for value in return_values)`), and GTK's
        `close_window` then keeps the window mapped.  `flush` answers `False`
        whenever no geometry write is armed, and on Wayland no resize or move
        save is ever armed, so binding `flush` refused every close there while
        X11's early write made it look healthy (#377).

        It also runs on the backend's UI thread, so the flush asks the window
        for nothing (`live=False`); a getter there deadlocks the main loop and
        the close never lands either (#377, measured on a seat).
        """
        self.flush(live=False)

    def cancel(self) -> None:
        timer = self._timer
        self._timer = None
        if timer is not None:
            timer.cancel()

    def bind(self, events=("resized", "moved", "maximized", "restored")) -> None:
        handlers = {
            "resized": self._on_resized,
            "moved": self._on_moved,
        }
        for name in events:
            handler = handlers.get(name, self.later)
            try:
                getattr(self.window.events, name).__iadd__(handler)
            except Exception:  # noqa: BLE001 - a backend without that event still runs
                pass
        # Closing flushes rather than debouncing: the process is about to exit,
        # so a 0.6 s timer is a write that never happens.
        # `on_closing`, not `flush`: pywebview reads a `False` return as a veto,
        # and `flush` is False whenever no write is pending (#377).
        try:
            self.window.events.closing.__iadd__(self.on_closing)
        except Exception:  # noqa: BLE001 - a backend without it still closes
            pass


def _geometry_saver(cfg: ConfigStore, window, screen=None) -> GeometrySaver:  # noqa: ANN001
    saver = GeometrySaver(cfg, window, screen)
    saver.bind()
    window.geometry_saver = saver
    return saver


def run(port: int = 0, debug: bool = False, reuse: bool = True, kiosk: bool = False,
        fallback_to_browser: bool = True) -> int:

    try:
        import webview  # type: ignore[import-not-found]
    except ImportError:
        print(
            f"{PRODUCT}: the desktop shell needs pywebview.\n"
            "Install it with: python3 -m pip install \"rommarcade[desktop]\"\n"
            "Linux also needs WebKitGTK and PyGObject from the distribution.",
            file=sys.stderr,
        )
        return 2

    cfg = ConfigStore()
    data = cfg.get()
    primary = _primary_screen(webview)
    screen = _screen_size(webview)
    window_kwargs = _window_kwargs(data, screen)
    fullscreen = bool(kiosk)
    want_maximized = not fullscreen and _wants_maximized(data)
    # 6.x takes it at creation (no visible un-maximized frame); 5.x needs the
    # call after the loop starts.  On Windows a frameless window created with
    # `maximized=True` is placed at the OS placement with screen-bounds size
    # instead of the working area's origin (#558), so it maximizes after map.
    windows = sys.platform.startswith("win")
    begin_maximized = want_maximized and _supports_maximized(webview) and not windows
    # pywebview's Window has maximize() and restore(), not toggle_maximize, so
    # the control hook remembers which end it is at: a second Maximize press
    # must restore instead of calling maximize() on an already-maximized window.
    maximized_state = {"maximized": bool(begin_maximized)}
    state_changed = threading.Event()

    def open_window(url: str):
        kwargs = dict(window_kwargs)
        if begin_maximized:
            kwargs["maximized"] = True
        _use_topbar_drag(webview)
        window = webview.create_window(
            PRODUCT,
            url,
            fullscreen=fullscreen,
            **kwargs,
        )
        _geometry_saver(cfg, window, screen)

        # A compositor shortcut (or a window manager restore) changes the state
        # behind the control's back: follow the window's own events.
        def mark_maximized(*_args) -> None:  # noqa: ANN002
            maximized_state["maximized"] = True
            state_changed.set()

        def mark_restored(*_args) -> None:  # noqa: ANN002
            maximized_state["maximized"] = False
            state_changed.set()

        for name, handler in (("maximized", mark_maximized), ("restored", mark_restored)):
            try:
                getattr(window.events, name).__iadd__(handler)
            except Exception:  # noqa: BLE001 - a backend without that event still runs
                pass

        def after_start() -> None:
            # #562: pywebview's WinForms form loses its native frame after the
            # requested size is applied, so the first launch would report (and
            # save) a window 16 px narrower than asked.  Re-apply the requested
            # size once the frameless window is mapped, before maximizing, so
            # both the restored rect and a later Restore land on it.
            if windows:
                _windows_apply_requested_size(window, window_kwargs["width"], window_kwargs["height"])
            # A restore size on a bigger screen reads as "it does not fill the
            # window"; maximize unless the operator sized it deliberately.
            if want_maximized and not begin_maximized:
                if windows:
                    _windows_maximized_bounds(window, primary)
                try:
                    window.maximize()
                    maximized_state["maximized"] = True
                except Exception:  # noqa: BLE001 - a backend without it still runs
                    pass

        return window, after_start

    existing = _existing_base() if reuse and not kiosk else ""
    if existing:
        print(f"{PRODUCT} {__version__} — opening {existing}")
        window, after_start = open_window(existing)
        webview.start(after_start, debug=debug, **_storage_kwargs(webview))
        return 0

    host = "127.0.0.1"
    wanted = int(port or data.get("web", {}).get("port") or 8790)
    app = App(cfg)
    # The same dict is the app's `/api/status.window.maximized` seed, so the
    # first paint labels a window launched maximized as Restore.
    app.window_maximized = maximized_state
    # WebKitGTK plays audio through the host's GStreamer plugins.  Ask the
    # service to check them before the page offers Play: without the "good"
    # plugin set, starting playback wedges the window instead of failing.
    app.jukebox_audio_check = sys.platform.startswith("linux")
    if kiosk:
        # For this process only: the persisted flag is what the PIN unlocks, and
        # a launch flag must never become a way to clear it.
        app.kiosk_forced = True
        app.log("kiosk: forced on for this launch")
    app.exit_hook = lambda: _shut_down(webview)
    app.start_media_bridge()
    app.updates.start()
    httpd: Server | None = None
    try:
        httpd = Server((host, wanted), Handler, app)
    except OSError:
        httpd = Server((host, 0), Handler, app)
    actual = int(httpd.server_address[1])
    base = f"http://{host}:{actual}"
    _remember_port(actual)

    thread = threading.Thread(target=httpd.serve_forever, daemon=True, name="rommarcade-http")
    thread.start()
    app.log(f"{PRODUCT} {__version__} desktop listening on {base}")
    print(f"{PRODUCT} {__version__} — {PRODUCT_TAGLINE}")
    print(f"Desktop window: {base}  (config: {config_dir()})")

    window, after_start = open_window(base)
    app.focus_hook = lambda: _raise_window(window)
    app.game_hook = lambda event, session: _game_window_event(window, event, session, app.log)
    # What the UI is told, not what the config asked for: the shell knows
    # whether this session can move a frameless window at all.
    app.window_frameless = bool(window_kwargs.get("frameless"))

    # The cabinet's controller, read below the engine (#366).  WebKitGTK never
    # exposes a pad that was already attached when the page loaded: a reload, a
    # second WebView and a fresh page in the same process all stay at zero, so
    # nothing inside the app can recover it.  The edges come from the kernel and
    # are pushed into the page; `web.pad.bridge = false` turns it off for a
    # build that would rather keep the DOM as the only source.
    pad_bridge: PadBridge | None = None
    if bool(data.get("web", {}).get("pad", {}).get("bridge", True)):
        # No `evaluate_js` here on purpose (#375): the reader that used to push
        # edges into the page through it wedged in the engine, losing every
        # later press while the status kept claiming healthy.  Edges wait in the
        # bridge's ring and the page pulls them via `GET /api/pad/edges`.
        pad_bridge = PadBridge(log=app.log, profile=app.controller_profile)
        pad_bridge.start()
        app.pad_hook = pad_bridge.status
        app.pad_edges = pad_bridge.poll
    # Whether a press on the strip can actually move the window.  Chromium's
    # app-region does it on Windows; X11 needs a GTK press handler that is not
    # built yet, and Wayland cannot do it at all.  A fact, not a wish: an
    # operator who turns the flag on should learn this before the strip has no
    # effect.
    app.window_movable = bool(app.window_frameless) and (
        sys.platform.startswith("win") or _x11_drag_available()
    )

    # F11 in the page asks the window, not the document: in the desktop app the
    # webview window owns the screen. `Window` exposes no fullscreen property, so
    # the state is tracked here -- starting from what the window was created with.
    fullscreen_state = {"fullscreen": bool(fullscreen)}

    def window_control(action: str, value: object = None) -> dict:
        """One hook for the titlebar's four actions.

        `fullscreen` toggles the screen; the other three are the controls a
        frameless window has to draw itself.  A backend that lacks a method
        says `supported: false` rather than raising, so the page can fall back
        to the frame the OS drew.
        """
        if action == "minimize":
            method = getattr(window, "minimize", None)
            if method is None:
                return {"supported": False}
            method()
            return {"supported": True}
        if action in ("maximize", "restore"):
            # A backend with a real toggle owns its own state.  pywebview has
            # maximize()/restore() only: pick by the state this hook remembers,
            # so pressing Maximize twice maximizes and then restores.
            toggle = getattr(window, "toggle_maximize", None)
            if toggle is not None:
                toggle()
                maximized_state["maximized"] = not maximized_state["maximized"]
                return {"supported": True, "maximized": maximized_state["maximized"]}
            want = (not maximized_state["maximized"]) if action == "maximize" else False
            if maximized_state["maximized"] == want:
                return {"supported": True, "maximized": want}
            if callable(getattr(getattr(window, "native", None), "maximize" if want else "unmaximize", None)):
                state_changed.clear()
                _native_window_call(window, "maximize" if want else "unmaximize")
                # The window's own state event is the truth: wait for it so the
                # reply says what the window did, not what we asked of it.
                deadline = time.monotonic() + WINDOW_STATE_WAIT
                while maximized_state["maximized"] != want and time.monotonic() < deadline:
                    state_changed.wait(0.05)
                return {"supported": True, "maximized": bool(maximized_state["maximized"])}
            method = getattr(window, "maximize" if want else "restore", None)
            if method is None:
                # No restore on this backend: a no-op second call would read as
                # a dead control, so say so rather than pretend.
                return {"supported": False}
            method()
            maximized_state["maximized"] = want
            return {"supported": True, "maximized": want}
        if action == "drag":
            # GTK starts a move from a button press on the window itself.  The
            # webview does not expose it on every backend, so this reports
            # unsupported rather than pretending; X11 is measured by #258.
            begin = getattr(window, "begin_move_drag", None)
            if begin is None:
                return {"supported": False}
            point = value if isinstance(value, dict) else {}
            begin(1, int(point.get("x") or 0), int(point.get("y") or 0), 0)
            return {"supported": True}
        if action == "close":
            method = getattr(window, "destroy", None)
            if method is None:
                return {"supported": False}
            app.log("window: close from the titlebar")
            method()
            return {"supported": True}
        return window_fullscreen(value)

    def window_fullscreen(wanted: bool | None = None) -> dict:
        want = (not fullscreen_state["fullscreen"]) if wanted is None else bool(wanted)
        if not _set_window_fullscreen(window, want, fullscreen_state, app.log):
            # An older backend: let the page try the DOM API instead.
            return {"fullscreen": fullscreen_state["fullscreen"], "supported": False}
        return {"fullscreen": want, "supported": True}

    app.window_control = window_control
    app.window_fullscreen = fullscreen_state
    showed = {"loaded": False, "closed": False}

    def note_closed(*_args) -> None:  # noqa: ANN002
        """Record that this window was asked to go away.

        A close that lands before `loaded` fires is indistinguishable from a
        page that never painted, and the fallback below is what turns the
        former into a process no close can end (#378).  Both events are bound
        because the two close paths report differently: a WM close fires
        `closing` and then `closed`, while `window.destroy()` from the titlebar
        can arrive on the backend as `closed` alone.
        """
        showed["closed"] = True

    try:
        window.events.closing.__iadd__(note_closed)
        window.events.closed.__iadd__(note_closed)
    except Exception:  # noqa: BLE001 - an older backend reports nothing either way
        pass
    try:
        window.events.loaded += lambda *_: showed.update(loaded=True)
    except Exception:  # noqa: BLE001 - an older backend reports nothing either way
        pass
    try:
        webview.start(after_start, debug=debug, **_storage_kwargs(webview))
    except Exception as exc:  # noqa: BLE001 - no display, broken webview, etc.
        print(f"{PRODUCT}: the desktop window could not open: {exc}", file=sys.stderr)
        return 2
    # Two facts decide what a returned loop means: did the page load, and was
    # the window closed?  Only (not loaded, not closed) is the "never painted"
    # case the browser fallback exists for; a close is an exit whether or not
    # the page got that far (#378, #387), and a page that loaded is never a
    # reason to fall back.
    closed_early = showed["closed"] and not showed["loaded"]
    if closed_early:
        # The operator closed the window before the page finished loading.  That
        # is not "the page never painted": there is nothing to fall back to, and
        # parking in the browser loop below is how the process outlived its only
        # close (#378).  Fall through to the cleanup.
        app.log("window: closed before the page loaded; exiting without the browser fallback")
    elif fallback_to_browser and not showed["loaded"]:
        # Only a page that never showed is a reason to fall back.  A close after
        # `loaded` is the ordinary exit: without the guard here every close on
        # the app parked the process and opened a browser tab (#387).
        # WebKitGTK inside a frozen bundle can return from the loop before the
        # page is ever shown: the process prints its banner and exits 0, which
        # reads as an app that does nothing. The service is up either way, so
        # open the same UI in the browser and keep serving until this process
        # is stopped.
        app.log(f"window: the page never showed; serving {base} for the browser")
        # There is no window to close and nothing to start the new copy: the
        # loop below runs until the process is stopped.  The hook set before
        # the window opened would make an update believe it can hand over, so
        # the job would park at "Restarting…" while the file is already new.
        app.exit_hook = None
        # The page now runs in the user's browser, which has its own audio
        # stack; the webview's GStreamer check no longer applies.
        app.jukebox_audio_check = False
        print(f"{PRODUCT}: the window did not appear — opening {base} in your browser.")
        try:
            webbrowser.open(base)
        except Exception:  # noqa: BLE001 - a headless box has no browser either
            pass
        # Serving for a browser must still be endable: a barrier with no exit
        # condition needed SIGKILL (#378), so a signal ends the loop and the
        # cleanup below runs.  Handlers are restored afterwards, because this
        # process can outlive the fallback only through them.
        stop = threading.Event()

        def stop_serving(signum, _frame) -> None:  # noqa: ANN001
            app.log(f"window: signal {signum} while serving the browser fallback; exiting")
            stop.set()

        restored: dict = {}
        for name in ("SIGTERM", "SIGINT", "SIGHUP"):
            number = getattr(signal, name, None)
            if number is None:
                continue
            try:
                restored[number] = signal.signal(number, stop_serving)
            except (ValueError, OSError):  # not the main thread: no handler here
                pass
        try:
            while not stop.is_set():
                time.sleep(1.0)
        except KeyboardInterrupt:
            app.log("window: interrupted while serving the browser fallback; exiting")
        finally:
            for number, handler in restored.items():
                try:
                    signal.signal(number, handler)
                except (ValueError, OSError):
                    pass
    if pad_bridge is not None:
        pad_bridge.stop()
    httpd.shutdown()
    httpd.server_close()
    app.updates.stop()
    app.downloads.shutdown()
    app.emulibrary.close()
    _forget_port(actual)
    app.log(f"{PRODUCT} desktop closed")
    return 0