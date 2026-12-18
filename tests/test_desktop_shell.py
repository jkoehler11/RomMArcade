"""The desktop shell: window geometry, maximize and the kiosk window.

`pywebview` cannot open a window in CI, so this drives `desktop.run()` against a
stand-in module and asserts what the shell asks for and what it remembers.  It is
the half I wrote; GTK's own maximise is verified by running the app on a desktop.

The behaviour that matters: a saved 2560x1440 window on a 1080p screen used to be
impossible (the size was hard-coded), the window must maximise unless the
operator sized it on purpose, and a kiosk launch must come up fullscreen.
"""

from __future__ import annotations

import os
import shutil
import signal
import socket
import sys
import tempfile
import threading
import time
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from unittest import mock

from rommarcade import desktop
from rommarcade.config import ConfigStore, config_path, log_path


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class FakeEvent:
    """A pywebview event, with the return-value semantics that matter.

    `Event.set` in pywebview collects handler returns and reports `True` from
    the GTK close path when any of them is `False`, which cancels the close.
    `fire` keeps that contract so a test can tell a handler that permits the
    close from one that vetoes it (#377; the old fake discarded returns, which
    is why the suite could not see the veto).
    """

    def __init__(self, registry, name):
        self._registry = registry
        self._name = name
        self.returns: list = []

    def __iadd__(self, handler):
        self._registry.setdefault(self._name, []).append(handler)
        return self

    def fire(self, *args):
        self.returns = [handler(*args) for handler in list(self._registry.get(self._name, []))]
        return self.returns

    @property
    def vetoed(self) -> bool:
        """True when pywebview would cancel the event -- any `False` return."""
        return any(value is False for value in self.returns)


class FakeWindow:
    def __init__(self, title, url, **kwargs):
        self.title = title
        self.url = url
        self.kwargs = kwargs
        self.events = types.SimpleNamespace()
        self._handlers: dict[str, list] = {}
        for name in ("resized", "moved", "maximized", "restored", "closing", "closed", "loaded"):
            setattr(self.events, name, FakeEvent(self._handlers, name))
        self.maximized_calls = 0
        self._maximized = False
        self.x = kwargs.get("x")
        self.y = kwargs.get("y")
        self.width = kwargs.get("width")
        self.height = kwargs.get("height")

    def maximize(self):
        self.maximized_calls += 1
        self._maximized = True

    def restore(self):
        self.restored_calls = getattr(self, "restored_calls", 0) + 1
        self._maximized = False

    def toggle_fullscreen(self):
        self.fullscreen_calls = getattr(self, "fullscreen_calls", 0) + 1

    @property
    def maximized(self):
        return self._maximized

    @property
    def fullscreen(self):
        return bool(self.kwargs.get("fullscreen"))


class FakeScreen:
    def __init__(self, width, height, frame=None):
        self.width = width
        self.height = height
        self.frame = frame


class FakeWorkingArea:
    """A WinForms-style Rectangle (capital X/Y/Width/Height)."""

    def __init__(self, x, y, width, height):
        self.X = x
        self.Y = y
        self.Width = width
        self.Height = height


class BlockingGeometryWindow(FakeWindow):
    """A GTK-shaped window: its geometry getters need the main loop to answer.

    `pywebview.platforms.gtk.get_size` does `glib.idle_add(...)` and then
    `semaphore.acquire()`, so reading `width` from the `closing` handler -- which
    runs on that same main loop -- parks the loop for good and the window never
    closes.  This fake raises instead of hanging so the row fails loudly.
    """

    def __init__(self, title, url, **kwargs):
        self._width = kwargs.get("width")
        self._height = kwargs.get("height")
        self._x = kwargs.get("x")
        self._y = kwargs.get("y")
        self.reads: list[str] = []
        super().__init__(title, url, **kwargs)

    def _ask(self, name):
        self.reads.append(name)
        raise AssertionError(f"window.{name} blocked the main loop from inside it")

    @property
    def width(self):
        return self._ask("width")

    @width.setter
    def width(self, value):
        self._width = value

    @property
    def height(self):
        return self._ask("height")

    @height.setter
    def height(self, value):
        self._height = value

    @property
    def x(self):
        return self._ask("x")

    @x.setter
    def x(self, value):
        self._x = value

    @property
    def y(self):
        return self._ask("y")

    @y.setter
    def y(self, value):
        self._y = value


class GtkNative:
    """pywebview's `Window.native` on GTK: a Gtk.Window with unmaximize().

    `maximize()`/`unmaximize()` emit the window-state event pywebview turns
    into `events.maximized`/`events.restored`; the fake fires them the same
    way so the desktop shell's own state follows the window.
    """

    def __init__(self, window):
        self.window = window
        self.unmaximize_calls = 0

    def maximize(self):
        self.window.maximized_calls += 1
        self.window._maximized = True
        self.window.events.maximized.fire()

    def unmaximize(self):
        self.unmaximize_calls += 1
        self.window._maximized = False
        self.window.events.restored.fire()


class GtkFakeWindow(FakeWindow):
    """A FakeWindow shaped like pywebview's GTK window (native.unmaximize)."""

    def __init__(self, title, url, **kwargs):
        super().__init__(title, url, **kwargs)
        self.native = GtkNative(self)


class StuckGtkNative(GtkNative):
    """A window manager that refuses unmaximize: no state change, no event."""

    def unmaximize(self):
        self.unmaximize_calls += 1


class FakeWebview(types.ModuleType):
    """pywebview 5 shape: no `maximized=` on create_window."""

    def __init__(self, screen=(1920, 1080)):
        super().__init__("webview")
        self.windows: list[FakeWindow] = []
        self.start_calls: list[dict] = []
        self.screens = [FakeScreen(*screen)]

    def create_window(self, title, url, **kwargs):
        return self._remember(title, url, kwargs)

    def _remember(self, title, url, kwargs):
        window = FakeWindow(title, url, **kwargs)
        self.windows.append(window)
        return window

    def start(self, func=None, debug=False):
        self.start_calls.append({"func": func, "debug": debug})
        if func is not None:
            func()


class FakeWebview6(FakeWebview):
    """pywebview 6 shape: `maximized=` is a real argument."""

    def create_window(self, title, url, maximized=False, **kwargs):
        if maximized:
            kwargs["maximized"] = True
        return self._remember(title, url, kwargs)


class GtkFakeWebview(FakeWebview6):
    def _remember(self, title, url, kwargs):
        window = GtkFakeWindow(title, url, **kwargs)
        self.windows.append(window)
        return window


class StuckGtkWebview(GtkFakeWebview):
    """A GTK window whose WM ignores unmaximize: no state change, no event."""

    def _remember(self, title, url, kwargs):
        window = GtkFakeWindow(title, url, **kwargs)
        window.native = StuckGtkNative(window)
        self.windows.append(window)
        return window


class FakeWebviewStorage(FakeWebview6):
    """pywebview 6 also takes the webview's storage directory on start()."""

    def start(self, func=None, debug=False, private_mode=True, storage_path=None):
        self.start_calls.append({
            "func": func, "debug": debug,
            "private_mode": private_mode, "storage_path": storage_path,
        })
        if func is not None:
            func()


class ClosedBeforeLoadedWebview(FakeWebview):
    """A window that goes away before the page's `loaded` event fires (#378).

    Which close events a backend reports is the point of the row: a WM close
    fires `closing` and then `closed`, while `window.destroy()` from the titlebar
    can arrive as `closed` alone.  Both must read as "the window was closed",
    not as "the page never painted".
    """

    def __init__(self, events=("closing", "closed")):
        super().__init__()
        self._close_events = events

    def start(self, func=None, debug=False):
        self.start_calls.append({"func": func, "debug": debug})
        if func is not None:
            func()
        for window in self.windows:
            for name in self._close_events:
                getattr(window.events, name).fire()
        # `loaded` never fires: the close landed before the page painted.


class LoadedThenClosedWebview(FakeWebview):
    """A window whose page loaded and was then closed by the operator (#387).

    This is the ordinary exit -- distinct from a page that never painted --
    and it used to take the browser fallback because the `loaded` guard had
    been lost from the `elif fallback_to_browser:` branch.
    """

    def __init__(self, events=("closing", "closed")):
        super().__init__()
        self._close_events = events

    def start(self, func=None, debug=False):
        self.start_calls.append({"func": func, "debug": debug})
        if func is not None:
            func()
        for window in self.windows:
            window.events.loaded.fire()
            for name in self._close_events:
                getattr(window.events, name).fire()


class LoadedNoCloseWebview(FakeWebview):
    """The page loaded and the loop returned without a close event (#387).

    A backend that never delivers `closing`/`closed` (the bind above is inside
    a try) is the fourth state of the fallback decision: loaded, not closed.
    It is an ordinary exit -- falling back would park the process and open a
    browser tab for a page that did paint.
    """

    def start(self, func=None, debug=False):
        self.start_calls.append({"func": func, "debug": debug})
        if func is not None:
            func()
        for window in self.windows:
            window.events.loaded.fire()


class DesktopShellTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="rommarcade-shell-")
        self._env = {key: os.environ.get(key) for key in ("ROMARCADE_HOME", "HOME")}
        os.environ["ROMARCADE_HOME"] = os.path.join(self.tmp, "home")
        os.environ["HOME"] = os.path.join(self.tmp, "user")
        os.makedirs(os.environ["HOME"], exist_ok=True)
        self.fake = FakeWebview()
        self._saved_module = sys.modules.get("webview")
        sys.modules["webview"] = self.fake

    def tearDown(self):
        if self._saved_module is not None:
            sys.modules["webview"] = self._saved_module
        else:
            sys.modules.pop("webview", None)
        for key, value in self._env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        # A debounced geometry write can outlive the test that armed it; if it
        # fires after this rmtree it lands in a directory that is gone and the
        # *next* test fails.  Cancel before the tree goes, never after (#156).
        for window in getattr(getattr(self, "fake", None), "windows", []):
            saver = getattr(window, "geometry_saver", None)
            if saver is not None:
                saver.cancel()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, **kwargs):
        port = kwargs.pop("port", _free_port())
        # The test may have swapped the fake webview module after setUp.
        view = sys.modules.get("webview", self.fake)
        before = len(getattr(view, "windows", []))
        code = desktop.run(port=port, reuse=False, fallback_to_browser=False, **kwargs)
        self.assertEqual(len(getattr(view, "windows", [])), before + 1,
                         "run() returned without creating a window: agents below would then "
                         "act on the previous test's window and fail one test later (#156)")
        return code

    def _run_and_log(self, **kwargs):
        """Run the shell with the browser fallback enabled; return (code, log lines).

        The rows below turn on what the fallback decision reads (#378), so they
        need both the exit code and the app's own log -- the decision is only
        visible as a sentence in `rommarcade.log`.
        """
        try:
            os.unlink(log_path())
        except OSError:
            pass
        with mock.patch.object(desktop.App, "start_media_bridge"):
            code = desktop.run(port=kwargs.pop("port", _free_port()), reuse=False, **kwargs)
        try:
            with open(log_path(), "r", encoding="utf-8") as handle:
                lines = handle.read().splitlines()
        except OSError:
            lines = []
        return code, lines

    def test_a_window_that_never_shows_falls_back_to_the_browser(self):
        """WebKitGTK in a frozen build can return before the page shows: exit 0, no window."""
        opened = []
        slept = []

        class FakeBrowser:
            @staticmethod
            def open(url):
                opened.append(url)

        class RecordingApp(desktop.App):
            """Keeps the instance so the fallback's state can be read."""

            made: list = []

            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                RecordingApp.made.append(self)

        real_browser, real_sleep = desktop.webbrowser, desktop.time.sleep
        real_bridge, real_app = desktop.App.start_media_bridge, desktop.App
        desktop.webbrowser = FakeBrowser
        # The media bridge waits on a D-Bus name with time.sleep; patching the
        # global sleep would fire inside it instead of in the window loop.
        desktop.App.start_media_bridge = lambda self: None
        desktop.time.sleep = lambda seconds: (_ for _ in ()).throw(KeyboardInterrupt)
        RecordingApp.made = []
        desktop.App = RecordingApp
        try:
            port = _free_port()
            code = desktop.run(port=port, reuse=False)
        finally:
            desktop.webbrowser, desktop.time.sleep = real_browser, real_sleep
            desktop.App.start_media_bridge = real_bridge
            desktop.App = real_app
        self.assertEqual(code, 0)
        self.assertEqual(len(opened), 1, "the UI must be reachable somewhere")
        self.assertIn(str(port), opened[0])
        # The fallback loops until the process is stopped: there is no window to
        # close, so an update must not think it can hand over.  Without this the
        # job parks at "Restarting…" while the file on disk is already new.
        app = RecordingApp.made[0]
        self.assertIsNone(app.exit_hook)
        self.assertFalse(app.updates._can_exit())

    def test_window_maximizes_on_a_first_run(self):
        self.assertEqual(self._run(), 0)
        window = self.fake.windows[-1]
        self.assertEqual(window.maximized_calls, 1)
        self.assertFalse(window.kwargs.get("fullscreen", False))
        # The old hard-coded 1440x900 is the fallback, not the policy.
        self.assertEqual(window.kwargs["width"], 1440)
        self.assertEqual(window.kwargs["height"], 900)

    def test_a_saved_geometry_is_used_and_kept_maximized(self):
        store = ConfigStore()
        store.update({"web": {"window": {"width": 1600, "height": 900, "x": 12, "y": 34, "maximized": True}}})
        self.assertEqual(self._run(), 0)
        window = self.fake.windows[-1]
        self.assertEqual((window.kwargs["width"], window.kwargs["height"]), (1600, 900))
        self.assertEqual((window.kwargs["x"], window.kwargs["y"]), (12, 34))
        self.assertEqual(window.maximized_calls, 1)

    def test_a_saved_geometry_larger_than_the_screen_is_clamped(self):
        store = ConfigStore()
        store.update({"web": {"window": {"width": 2560, "height": 1440, "x": 12, "y": 34, "maximized": True}}})
        self.assertEqual(self._run(), 0)
        window = self.fake.windows[-1]
        # FakeWebview's screen is 1920x1080: 85% of it, never a window larger
        # than the display (#558).
        self.assertEqual((window.kwargs["width"], window.kwargs["height"]), (1632, 918))
        self.assertEqual((window.kwargs["x"], window.kwargs["y"]), (12, 34))

    def test_an_operator_sized_window_is_not_maximized(self):
        store = ConfigStore()
        store.update({"web": {"window": {"width": 1200, "height": 800, "maximized": False}}})
        self.assertEqual(self._run(), 0)
        window = self.fake.windows[-1]
        self.assertEqual(window.maximized_calls, 0)
        self.assertEqual(window.kwargs["width"], 1200)

    def test_pywebview_6_passes_maximized_at_creation(self):
        six = FakeWebview6()
        sys.modules["webview"] = six
        self.assertEqual(self._run(), 0)
        window = six.windows[-1]
        self.assertTrue(window.kwargs.get("maximized"))
        self.assertEqual(window.maximized_calls, 0, "asking twice fights the window manager")

    def test_windows_creates_inside_the_working_area_and_maximizes_after_map(self):
        # #558: on Windows a 1440x900 form created maximized on a 1280x800
        # display lands at the OS placement with screen-bounds size and its
        # controls off-screen.  Clamp to the working area, create un-maximized
        # with frameless applied, then maximize with MaximizedBounds pinned.
        log = []
        frame = FakeWorkingArea(0, 0, 1280, 752)

        class RecordingNative:
            MaximizedBounds = None

            def Invoke(self, action):
                log.append("invoke")
                action()

        class RecordingWindow(FakeWindow):
            def __init__(self, title, url, **kwargs):
                super().__init__(title, url, **kwargs)
                self.native = RecordingNative()
                self.bounds_at_maximize = "unset"
                self.resized_to = None
                self.order = []

            def resize(self, width, height):
                self.resized_to = (width, height)
                self.order.append("resize")

            def maximize(self):
                self.bounds_at_maximize = self.native.MaximizedBounds
                self.order.append("maximize")
                super().maximize()

        class BoundsWebview(FakeWebview6):
            def _remember(self, title, url, kwargs):
                window = RecordingWindow(title, url, **kwargs)
                self.windows.append(window)
                return window

        class FakeFunc:
            def __class_getitem__(cls, item):
                return lambda fn: fn

        system = types.ModuleType("System")
        system.Func = FakeFunc
        system.Type = object
        windows = BoundsWebview(screen=(1280, 800))
        windows.screens = [FakeScreen(1280, 800, frame=frame)]
        sys.modules["webview"] = windows
        with mock.patch.object(desktop.sys, "platform", "win32"), \
                mock.patch.dict(sys.modules, {"System": system}), \
                mock.patch.dict(os.environ, {"XDG_SESSION_TYPE": "x11"}):
            self.assertEqual(self._run(), 0)
        window = windows.windows[-1]
        self.assertNotIn("maximized", window.kwargs, "created maximized before frameless is applied")
        self.assertEqual((window.kwargs["width"], window.kwargs["height"]), (1088, 640))
        self.assertEqual(window.maximized_calls, 1, "maximizes after the window is mapped")
        self.assertEqual(window.resized_to, (1088, 640), "re-applies the requested outer size after map")
        self.assertEqual(window.order, ["resize", "maximize"], "resize before maximize sets restore bounds")
        self.assertIs(window.native.MaximizedBounds, frame)
        self.assertIs(window.bounds_at_maximize, frame, "bounds must be set before maximize()")
        self.assertIn("invoke", log)

    def test_windows_reapplies_a_saved_restored_rect_after_the_frameless_switch(self):
        # #562: a restored launch saves/reopens 1088x640; pywebview creates the
        # WinForms form framed then switches to borderless, losing the frame,
        # so the shell re-applies the requested size once the window is shown.
        store = ConfigStore()
        store.update({"web": {"window": {
            "width": 1088, "height": 640, "x": 130, "y": 130, "maximized": False,
        }}})
        calls = []

        class ResizingWebview(FakeWebview6):
            def _remember(self, title, url, kwargs):
                window = FakeWindow(title, url, **kwargs)
                window.resized_to = None

                def resize(width, height):
                    window.resized_to = (width, height)
                    calls.append((width, height))

                window.resize = resize
                self.windows.append(window)
                return window

        six = ResizingWebview(screen=(1280, 800))
        six.screens = [FakeScreen(1280, 800, frame=FakeWorkingArea(0, 0, 1280, 752))]
        sys.modules["webview"] = six
        with mock.patch.object(desktop.sys, "platform", "win32"), \
                mock.patch.dict(os.environ, {"XDG_SESSION_TYPE": "x11"}):
            self.assertEqual(self._run(), 0)
        window = six.windows[-1]
        self.assertNotIn("maximized", window.kwargs)
        self.assertEqual((window.kwargs["width"], window.kwargs["height"]), (1088, 640))
        self.assertEqual((window.kwargs["x"], window.kwargs["y"]), (130, 130))
        self.assertEqual(calls, [(1088, 640)], "the shown frameless window gets the requested size")
        self.assertEqual(window.maximized_calls, 0)
        self.assertEqual(window.resized_to, (1088, 640))

    def test_a_non_windows_launch_does_not_resize_after_start(self):
        calls = []

        class ResizingWebview(FakeWebview6):
            def _remember(self, title, url, kwargs):
                window = FakeWindow(title, url, **kwargs)
                window.resize = lambda width, height: calls.append((width, height))
                self.windows.append(window)
                return window

        six = ResizingWebview()
        sys.modules["webview"] = six
        self.assertEqual(self._run(), 0)
        self.assertEqual(calls, [])

    def test_the_webview_keeps_its_storage_between_launches(self):
        """localStorage is where the UI remembers layout and sort; private mode wipes it."""
        self.fake = FakeWebviewStorage()
        sys.modules["webview"] = self.fake
        self._run()
        call = self.fake.start_calls[-1]
        self.assertFalse(call["private_mode"])
        expected = os.path.join(os.environ["ROMARCADE_HOME"], "webview")
        self.assertEqual(call["storage_path"], expected)
        self.assertTrue(os.path.isdir(expected))

    def test_a_kiosk_launch_opens_fullscreen(self):
        self.assertEqual(self._run(kiosk=True), 0)
        window = self.fake.windows[-1]
        self.assertTrue(window.kwargs["fullscreen"])
        self.assertEqual(window.maximized_calls, 0, "fullscreen already fills the screen")

    def test_f11_toggles_the_window_not_the_document(self):
        """The shell owns the screen, so the page has to ask it.

        pywebview exposes `toggle_fullscreen()` and no property to read back, so
        the state lives in the shell: a toggle flips it, an explicit request sets
        it, and asking for the state it is already in does nothing.
        """
        seen = {}
        real_app = desktop.App

        def spy(config=None):
            app = real_app(config)
            seen["app"] = app
            return app

        desktop.App = spy
        try:
            self.assertEqual(self._run(kiosk=False), 0)
        finally:
            desktop.App = real_app
        window = self.fake.windows[-1]
        control = seen["app"].window_control

        self.assertEqual(control("fullscreen", None), {"fullscreen": True, "supported": True})
        self.assertEqual(control("fullscreen"), {"fullscreen": False, "supported": True})
        self.assertEqual(window.fullscreen_calls, 2)
        self.assertEqual(control("fullscreen", False), {"fullscreen": False, "supported": True})
        self.assertEqual(window.fullscreen_calls, 2, "already off: no second call")

    def test_maximize_pressed_twice_maximizes_then_restores_on_pywebview(self):
        # pywebview's Window has maximize()/restore() and no toggle_maximize:
        # the old branch called maximize() for both, so a second press (or a
        # topbar double-click) on a framed-frameless window did nothing.
        seen = {}
        real_app = desktop.App

        def spy(config=None):
            app = real_app(config)
            seen["app"] = app
            return app

        desktop.App = spy
        try:
            self.assertEqual(self._run(), 0)
        finally:
            desktop.App = real_app
        window = self.fake.windows[-1]
        control = seen["app"].window_control
        # A first run maximizes the window after start; Maximize now restores.
        self.assertEqual(window.maximized_calls, 1)
        state = seen["app"].window_maximized
        self.assertTrue(state["maximized"], "status seed starts maximized on a first run")
        self.assertEqual(control("maximize"), {"supported": True, "maximized": False})
        self.assertEqual(window.restored_calls, 1)
        self.assertFalse(state["maximized"])
        self.assertEqual(control("maximize"), {"supported": True, "maximized": True})
        self.assertEqual(window.maximized_calls, 2)
        self.assertTrue(state["maximized"])
        self.assertEqual(control("restore"), {"supported": True, "maximized": False})
        self.assertEqual(window.restored_calls, 2)
        self.assertEqual(control("restore"), {"supported": True, "maximized": False})
        self.assertEqual(window.restored_calls, 2, "already restored: no second call")
        # A compositor shortcut flips the same state the status reports.
        window.events.maximized.fire()
        self.assertTrue(state["maximized"])
        window.events.restored.fire()
        self.assertFalse(state["maximized"])

    def test_gtk_unmaximize_uses_native_and_replies_with_the_windows_state(self):
        # pywebview's restore() only deiconifies; the GTK window's unmaximize()
        # is the real restore.  The reply reports the window event, not a wish.
        fake = GtkFakeWebview()
        sys.modules["webview"] = fake
        seen = {}
        real_app = desktop.App

        def spy(config=None):
            app = real_app(config)
            seen["app"] = app
            return app

        desktop.App = spy
        try:
            self.assertEqual(self._run(), 0)
        finally:
            desktop.App = real_app
        window = fake.windows[-1]
        control = seen["app"].window_control
        # First run maximizes through after_start's pywebview maximize().
        self.assertTrue(seen["app"].window_maximized["maximized"])
        self.assertEqual(control("maximize"), {"supported": True, "maximized": False})
        self.assertEqual(window.native.unmaximize_calls, 1)
        self.assertFalse(seen["app"].window_maximized["maximized"])
        self.assertEqual(control("maximize"), {"supported": True, "maximized": True})
        self.assertTrue(seen["app"].window_maximized["maximized"])
        self.assertEqual(control("restore"), {"supported": True, "maximized": False})
        self.assertEqual(window.native.unmaximize_calls, 2)

    def test_a_refused_unmaximize_does_not_flip_the_state(self):
        fake = StuckGtkWebview()
        sys.modules["webview"] = fake
        seen = {}
        real_app = desktop.App

        def spy(config=None):
            app = real_app(config)
            seen["app"] = app
            return app

        desktop.App = spy
        with mock.patch.object(desktop, "WINDOW_STATE_WAIT", 0.05):
            try:
                self.assertEqual(self._run(), 0)
            finally:
                desktop.App = real_app
        window = fake.windows[-1]
        control = seen["app"].window_control
        self.assertTrue(seen["app"].window_maximized["maximized"])
        # The WM ignored unmaximize: the window is still maximized, so the
        # label says Restore rather than claiming a restore that did not happen.
        self.assertEqual(control("maximize"), {"supported": True, "maximized": True})
        self.assertEqual(window.native.unmaximize_calls, 1)
        self.assertTrue(seen["app"].window_maximized["maximized"])

    def test_a_kiosk_launch_starts_fullscreen_and_toggles_from_there(self):
        seen = {}
        real_app = desktop.App

        def spy(config=None):
            app = real_app(config)
            seen["app"] = app
            return app

        desktop.App = spy
        try:
            self.assertEqual(self._run(kiosk=True), 0)
        finally:
            desktop.App = real_app
        control = seen["app"].window_control
        self.assertEqual(control("fullscreen", None), {"fullscreen": False, "supported": True},
                         "a kiosk launch starts fullscreen, so the first press turns it off")

    def test_a_kiosk_launch_does_not_reuse_a_running_non_kiosk_service(self):
        """`rommarcade kiosk` forces kiosk only in its own process.

        Reusing `/` from an already-running desktop service opens the library
        window fullscreen instead of the cabinet page; the request has to start
        its own service so `kiosk_forced` reaches the page.
        """
        seen = {}
        real_app = desktop.App

        def spy(config=None):
            app = real_app(config)
            seen["app"] = app
            return app

        desktop.App = spy
        try:
            with mock.patch.object(desktop, "_existing_base", return_value="http://127.0.0.1:8790"):
                code = desktop.run(port=_free_port(), reuse=True, kiosk=True, fallback_to_browser=False)
        finally:
            desktop.App = real_app
        self.assertEqual(code, 0)
        self.assertIn("app", seen, "the kiosk launch reused the existing non-kiosk service")
        self.assertTrue(seen["app"].kiosk_forced)
        window = self.fake.windows[-1]
        self.assertTrue(window.kwargs["fullscreen"])
        self.assertNotEqual(window.url, "http://127.0.0.1:8790")

    def test_the_service_is_forced_into_kiosk_for_a_kiosk_launch(self):
        seen = {}
        real_app = desktop.App

        def spy(config=None):
            app = real_app(config)
            seen["app"] = app
            return app

        desktop.App = spy
        try:
            self.assertEqual(self._run(kiosk=True), 0)
        finally:
            desktop.App = real_app
        self.assertTrue(seen["app"].kiosk_forced)

    def test_geometry_is_remembered_on_resize(self):
        self.assertEqual(self._run(), 0)
        window = self.fake.windows[-1]
        window._maximized = False
        window.width = 1512
        window.height = 982
        window.x = 40
        window.y = 60
        window.events.resized.fire()
        # Flush instead of sleeping: the debounce is the product's business and
        # the timer landing after tearDown is the flake (#156).  This asserts the
        # write a resize produces, not the timing of a thread.
        self.assertTrue(window.geometry_saver.flush(), "a resize must arm a write")
        saved = ConfigStore().get().get("web", {}).get("window", {})
        self.assertEqual(saved.get("width"), 1512, saved)
        self.assertEqual(saved.get("height"), 982)
        self.assertEqual((saved.get("x"), saved.get("y")), (40, 60))
        self.assertFalse(saved.get("maximized"))
        # And the geometry is on disk, not only in memory.
        self.assertTrue(os.path.exists(config_path()))

    def test_closing_writes_the_pending_geometry_instead_of_dropping_it(self):
        # The debounce is 0.6 s and the process exits on close, so a close used
        # to discard the last move.  Closing flushes.
        self.assertEqual(self._run(), 0)
        window = self.fake.windows[-1]
        window.width, window.height = 1288, 742
        window.x, window.y = 12, 34
        window.events.resized.fire(1288, 742)
        window.events.moved.fire(12, 34)
        window.events.closing.fire()
        saved = ConfigStore().get().get("web", {}).get("window", {})
        self.assertEqual(saved.get("width"), 1288, saved)
        self.assertEqual((saved.get("x"), saved.get("y")), (12, 34))

    def test_a_cancelled_write_never_lands_after_the_test(self):
        # #156's cause, held still: cancel leaves nothing armed, and a timer
        # firing into a removed directory is the failure that moved one test
        # downstream.
        self.assertEqual(self._run(), 0)
        window = self.fake.windows[-1]
        saver = window.geometry_saver
        window.events.resized.fire()
        saver.cancel()
        window.width, window.height = 1600, 900
        window.events.resized.fire()
        saver.cancel()
        self.assertFalse(saver.flush(), "nothing is pending after cancel")
        self.assertEqual(ConfigStore().get().get("web", {}).get("window", {}), {})
        # And the close still goes: a cancelled write is not a vetoed close.
        # Binding `flush` here is what left every Wayland window unclosable
        # (#377), because its False answer is pywebview's cancel signal.
        window.events.closing.fire()
        self.assertFalse(window.events.closing.vetoed, "a cancelled write must not cancel the close")

    def test_a_false_closing_handler_would_veto_the_close(self):
        # The fake has to be able to express pywebview's veto or the rows below
        # prove nothing: `Event.set` reports True when any handler returns
        # False, and GTK's `close_window` then keeps the window mapped.
        self.assertEqual(self._run(), 0)
        window = self.fake.windows[-1]
        window.events.closing.__iadd__(lambda *_: False)
        window.events.closing.fire()
        self.assertTrue(window.events.closing.vetoed,
                        "the fake cannot express the cancel path #377 was")

    def test_the_closing_handler_permits_the_close_with_nothing_pending(self):
        # On Wayland no resize or move save is ever armed, so `flush` answered
        # False on every close and the window refused to go (#377).  The bound
        # handler must return no value at all in that state.
        self.assertEqual(self._run(), 0)
        window = self.fake.windows[-1]
        returns = window.events.closing.fire()
        self.assertTrue(all(value is None for value in returns),
                        f"every closing handler must return nothing (got {returns!r})")
        self.assertIsNone(window.geometry_saver.on_closing(),
                          "the bound handler must return, and return nothing")
        self.assertFalse(window.events.closing.vetoed)
        self.assertEqual(ConfigStore().get().get("web", {}).get("window", {}), {},
                         "no write was pending, so none is written")

    def test_the_closing_handler_permits_the_close_and_still_writes(self):
        self.assertEqual(self._run(), 0)
        window = self.fake.windows[-1]
        window.width, window.height = 1560, 900
        window.x, window.y = 8, 16
        window.events.resized.fire(1560, 900)
        window.events.moved.fire(8, 16)
        window.events.closing.fire()
        self.assertFalse(window.events.closing.vetoed,
                         "a pending write must not turn the close into a veto")
        saved = ConfigStore().get().get("web", {}).get("window", {})
        self.assertEqual(saved.get("width"), 1560, saved)
        self.assertEqual((saved.get("x"), saved.get("y")), (8, 16))

    def test_a_close_before_the_page_loads_exits_instead_of_falling_back(self):
        # #378: a close in the first second looks exactly like a page that never
        # painted, so the shell opened a browser and parked in a loop no close
        # could end.  `closing` then `closed` is the WM close; `closed` alone is
        # the titlebar's destroy on a backend that skips the cancelable event.
        # Both mean the operator asked for the window to go.
        for events in (("closing", "closed"), ("closed",)):
            with self.subTest(events=events):
                self.fake = ClosedBeforeLoadedWebview(events)
                sys.modules["webview"] = self.fake
                opened: list = []
                real_browser = desktop.webbrowser
                desktop.webbrowser = types.SimpleNamespace(open=opened.append)
                try:
                    code, lines = self._run_and_log()
                finally:
                    desktop.webbrowser = real_browser
                self.assertEqual(code, 0)
                self.assertEqual(opened, [], "a closed window is not a page that never painted")
                self.assertTrue(any("closed before the page loaded" in line for line in lines),
                                lines)
                # The cleanup ran rather than the fallback: only the exit path
                # forgets the remembered port, and the fallback's loop never
                # returns to it.
                self.assertFalse(os.path.exists(desktop._port_file()),
                                 "the fallback loop was entered instead of the cleanup")

    def test_a_close_after_the_page_loaded_exits_without_the_browser_fallback(self):
        # #387: the #378 change turned `if fallback_to_browser and not
        # showed["loaded"]:` into a bare `elif fallback_to_browser:`, so every
        # close after `loaded` parked the process and opened a browser tab.
        # That is the normal desktop close on every platform.
        for events in (("closing", "closed"), ("closed",)):
            with self.subTest(events=events):
                self.fake = LoadedThenClosedWebview(events)
                sys.modules["webview"] = self.fake
                opened: list = []
                real_browser = desktop.webbrowser
                real_sleep = desktop.time.sleep
                desktop.webbrowser = types.SimpleNamespace(open=opened.append)
                # On the buggy tree this close entered the fallback loop, which
                # has no exit; make the first sleep break the loop so the row
                # fails on its assertions instead of hanging the job.
                desktop.time.sleep = lambda seconds: (_ for _ in ()).throw(KeyboardInterrupt)
                try:
                    code, lines = self._run_and_log()
                finally:
                    desktop.webbrowser, desktop.time.sleep = real_browser, real_sleep
                self.assertEqual(code, 0)
                self.assertEqual(opened, [], "a close after load opened a browser tab")
                self.assertFalse(any("never showed" in line for line in lines), lines)
                self.assertFalse(os.path.exists(desktop._port_file()),
                                 "the fallback loop was entered instead of the cleanup")

    def test_the_browser_fallback_is_endable_by_a_signal(self):
        # #378's other half: the loop behind the browser fallback had no exit
        # condition, so ending that process took SIGKILL.  A person's SIGTERM
        # must end the loop, let the cleanup run, and not be left installed.
        opened: list = []
        ticks: list = []
        seen: dict = {}
        before = signal.getsignal(signal.SIGTERM)
        real_browser, real_sleep = desktop.webbrowser, desktop.time.sleep

        def tick(seconds):
            if threading.current_thread() is not threading.main_thread():
                real_sleep(0.01)  # updates/downloads threads keep their own sleep
                return
            ticks.append(1)
            handler = signal.getsignal(signal.SIGTERM)
            seen["handler"] = handler
            if callable(handler):
                handler(signal.SIGTERM, None)
            if len(ticks) > 3:
                raise KeyboardInterrupt("the signal did not end the fallback loop")

        desktop.webbrowser = types.SimpleNamespace(open=opened.append)
        desktop.time.sleep = tick
        try:
            code, lines = self._run_and_log()
        finally:
            desktop.webbrowser, desktop.time.sleep = real_browser, real_sleep
        self.assertEqual(code, 0)
        self.assertEqual(len(opened), 1, "the fallback still serves the browser")
        self.assertTrue(callable(seen.get("handler")),
                        "no SIGTERM handler was installed: the fallback cannot be ended")
        self.assertEqual(len(ticks), 1, "the loop kept sleeping after SIGTERM")
        self.assertTrue(any("signal 15" in line for line in lines), lines)
        self.assertEqual(signal.getsignal(signal.SIGTERM), before,
                         "the handler outlived the fallback")
        self.assertFalse(os.path.exists(desktop._port_file()), "the cleanup never ran")

    def test_closing_never_asks_the_window_for_geometry(self):
        # Measured on a seat: the main thread parked in `gtk.get_size` under
        # `on_closing`, so POST /api/window/close answered 200 and the process
        # stayed up.  The resized/moved events already carry the numbers; the
        # close path must write those and touch no getter.
        class BlockingWebview(FakeWebview):
            def create_window(self, title, url, **kwargs):
                window = BlockingGeometryWindow(title, url, **kwargs)
                self.windows.append(window)
                return window

        view = BlockingWebview()
        self.fake = view
        sys.modules["webview"] = view
        self.assertEqual(self._run(), 0)
        window = view.windows[-1]
        window.events.resized.fire(1288, 742)
        window.events.moved.fire(12, 34)
        window.events.closing.fire()
        self.assertFalse(window.events.closing.vetoed)
        saved = ConfigStore().get().get("web", {}).get("window", {})
        self.assertEqual((saved.get("width"), saved.get("height")), (1288, 742), saved)
        self.assertEqual((saved.get("x"), saved.get("y")), (12, 34), saved)
        self.assertEqual(window.reads, [], "the closing path asked the main loop it blocks")

    def test_a_close_after_the_debounce_landed_arms_nothing(self):
        # The debounce timer used to leave `_timer` set after it wrote, so the
        # close re-ran `save()` -- and that second save is what asked GTK for
        # the size from the main loop.  A write that already landed is not
        # pending, and the close must see that.
        self.assertEqual(self._run(), 0)
        window = self.fake.windows[-1]
        window.width, window.height = 1200, 800
        window.x, window.y = 30, 40
        window.events.resized.fire()
        saver = window.geometry_saver
        saver._fire(saver._timer)  # what the debounce timer calls
        saved = ConfigStore().get().get("web", {}).get("window", {})
        self.assertEqual((saved.get("width"), saved.get("height")), (1200, 800), saved)
        self.assertFalse(saver.flush(), "a write that already landed is not pending")
        self.assertFalse(window.events.closing.vetoed)

    def test_the_update_shutdown_closes_without_asking_the_window_anything(self):
        # `_shut_down()` destroys the window, which on GTK is the same
        # `close_window` -> `closing.set()` path as the titlebar close.  On the
        # seat that path only ended because of the 5 s `os._exit(0)` backstop;
        # the handlers must return on their own and touch no geometry getter.
        class DestroyingWindow(BlockingGeometryWindow):
            destroyed = 0

            def destroy(self):
                type(self).destroyed += 1
                self.events.closing.fire()

        window = DestroyingWindow("RomMArcade", "http://127.0.0.1:1", width=1200, height=800)
        saver = desktop.GeometrySaver(ConfigStore(), window)
        saver.bind()
        window.events.resized.fire(1200, 800)
        window.events.moved.fire(30, 40)
        view = types.SimpleNamespace(windows=[window])
        with mock.patch.object(desktop.threading, "Timer") as timer, \
                mock.patch.dict(sys.modules, {"gi": None, "gi.repository": None}):
            desktop._shut_down(view)
        self.assertEqual(DestroyingWindow.destroyed, 1)
        self.assertFalse(window.events.closing.vetoed, "the close was vetoed, not permitted")
        self.assertEqual(window.reads, [], "the shutdown asked the main loop it blocks")
        saved = ConfigStore().get().get("web", {}).get("window", {})
        self.assertEqual((saved.get("width"), saved.get("height")), (1200, 800), saved)
        self.assertEqual((saved.get("x"), saved.get("y")), (30, 40), saved)
        self.assertTrue(timer.return_value.start.called, "the backstop stays armed")
        saver.cancel()

    def test_a_loaded_page_that_ends_without_a_close_event_exits(self):
        # Fourth state of (loaded, closed): the page painted and the loop
        # returned with no close event at all.  With the `loaded` guard this is
        # the ordinary exit; without it the fallback opens a tab and parks.
        self.fake = LoadedNoCloseWebview()
        sys.modules["webview"] = self.fake
        opened: list = []
        real_browser = desktop.webbrowser
        desktop.webbrowser = types.SimpleNamespace(open=opened.append)
        try:
            code, lines = self._run_and_log()
        finally:
            desktop.webbrowser = real_browser
        self.assertEqual(code, 0)
        self.assertEqual(opened, [], "a page that painted is not a page that never showed")
        self.assertFalse(any("never showed" in line for line in lines), lines)
        self.assertFalse(os.path.exists(desktop._port_file()), "the cleanup never ran")

    def test_a_window_filling_the_screen_is_stored_as_maximized(self):
        self.assertEqual(self._run(), 0)
        window = self.fake.windows[-1]
        window.width, window.height = 1920, 1080   # what a maximized window reports
        window.events.resized.fire()
        self.assertTrue(window.geometry_saver.flush(), "a resize must arm a write")
        saved = ConfigStore().get().get("web", {}).get("window", {})
        self.assertTrue(saved.get("maximized"), saved)
        self.assertNotIn("width", saved, "storing the screen size would undo the maximise next launch")

    def test_a_window_filling_the_working_area_is_stored_as_maximized(self):
        # On a 1280x800 screen the working area is 1280x752: a 1280x700 window
        # fills it while staying well short of the screen bounds (#558).
        store = ConfigStore()
        window = types.SimpleNamespace(width=1280, height=700, x=0, y=0)
        saver = desktop.GeometrySaver(store, window, (1280, 752))
        saver._on_resized(1280, 700)
        if saver._timer is not None:
            saver._timer.cancel()
        saver._timer = None
        saver.save(live=False)
        saved = store.get()["web"]["window"]
        self.assertTrue(saved.get("maximized"), saved)
        self.assertNotIn("width", saved)

    def test_a_clamped_restored_window_is_stored_as_restored(self):
        store = ConfigStore()
        window = types.SimpleNamespace(width=1088, height=640, x=120, y=40)
        saver = desktop.GeometrySaver(store, window, (1280, 752))
        saver._on_resized(1088, 640)
        saver._on_moved(120, 40)
        if saver._timer is not None:
            saver._timer.cancel()
        saver._timer = None
        saver.save(live=False)
        saved = store.get()["web"]["window"]
        self.assertFalse(saved.get("maximized"), saved)
        self.assertEqual((saved["width"], saved["height"]), (1088, 640))
        self.assertEqual((saved["x"], saved["y"]), (120, 40))


class SmallDisplayWindowTests(unittest.TestCase):
    def test_a_default_window_is_clamped_inside_the_working_area(self):
        kwargs = desktop._window_kwargs({}, (1280, 752))
        self.assertEqual((kwargs["width"], kwargs["height"]), (1088, 640))
        kwargs = desktop._window_kwargs({}, (1366, 728))
        self.assertEqual((kwargs["width"], kwargs["height"]), (1161, 640))
        # A display big enough for the 1440x900 default keeps it.
        kwargs = desktop._window_kwargs({}, (1920, 1040))
        self.assertEqual((kwargs["width"], kwargs["height"]), (1440, 900))

    def test_the_working_area_frame_wins_over_the_screen_bounds(self):
        fake = types.SimpleNamespace(screens=[FakeScreen(1280, 800, frame=FakeWorkingArea(0, 0, 1280, 752))])
        self.assertEqual(desktop._screen_size(fake), (1280, 752))
        plain = types.SimpleNamespace(screens=[FakeScreen(1280, 800)])
        self.assertEqual(desktop._screen_size(plain), (1280, 800))
        self.assertIsNone(desktop._screen_size(types.SimpleNamespace(screens=[])))


class MissingWebviewTests(unittest.TestCase):
    def test_a_missing_dependency_is_a_message_not_a_traceback(self):
        saved = sys.modules.pop("webview", None)
        try:
            sys.modules["webview"] = None  # type: ignore[assignment]  # CPython: a None entry forces ImportError
            self.assertEqual(desktop.run(port=_free_port(), reuse=False), 2)
        finally:
            if saved is None:
                sys.modules.pop("webview", None)
            else:
                sys.modules["webview"] = saved


if __name__ == "__main__":
    unittest.main()


class WaylandGeometryTests(unittest.TestCase):
    """Wayland saves and passes no x/y; X11 keeps position memory (#391)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="rommarcade-wayland-geometry-")
        self._env = {key: os.environ.get(key) for key in ("ROMARCADE_HOME", "HOME")}
        os.environ["ROMARCADE_HOME"] = os.path.join(self.tmp, "home")
        os.environ["HOME"] = os.path.join(self.tmp, "user")
        os.makedirs(os.environ["HOME"], exist_ok=True)

    def tearDown(self):
        for key, value in self._env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _save(self, session: str) -> dict:
        window = types.SimpleNamespace(width=1200, height=800, x=60, y=40)
        saver = desktop.GeometrySaver(ConfigStore(), window)
        with mock.patch.dict(os.environ, {"XDG_SESSION_TYPE": session}, clear=False):
            saver._on_resized(1200, 800)
            saver._on_moved(60, 40)
            if saver._timer is not None:
                saver._timer.cancel()
            saver._timer = None  # the events armed a debounce timer; write now
            saver.save(live=False)
        return ConfigStore().get().get("web", {}).get("window", {})

    def test_a_wayland_save_writes_no_x_or_y(self):
        saved = self._save("wayland")
        self.assertEqual((saved.get("width"), saved.get("height")), (1200, 800))
        self.assertNotIn("x", saved)
        self.assertNotIn("y", saved)

    def test_an_x11_save_still_writes_x_and_y(self):
        saved = self._save("x11")
        self.assertEqual((saved.get("x"), saved.get("y")), (60, 40))
        self.assertEqual((saved.get("width"), saved.get("height")), (1200, 800))

    def test_wayland_launch_ignores_a_saved_position(self):
        data = {"web": {"window": {"width": 1200, "height": 800, "x": 60, "y": 40}}}
        with mock.patch.dict(os.environ, {"XDG_SESSION_TYPE": "wayland"}, clear=False):
            kwargs = desktop._window_kwargs(data)
        self.assertNotIn("x", kwargs)
        self.assertNotIn("y", kwargs)
        self.assertEqual((kwargs["width"], kwargs["height"]), (1200, 800))

    def test_x11_launch_reopens_at_the_seeded_position(self):
        data = {"web": {"window": {"width": 1200, "height": 800, "x": 60, "y": 40}}}
        with mock.patch.dict(os.environ, {"XDG_SESSION_TYPE": "x11"}, clear=False):
            kwargs = desktop._window_kwargs(data)
        self.assertEqual((kwargs["x"], kwargs["y"]), (60, 40))


class FramelessGateTests(unittest.TestCase):
    """A frameless window that cannot be moved must not be reachable by config.

    The rule is enforced where the window is created, not where the strip is
    drawn: X11 has no drag path yet, so the frame stays until it does.
    """

    def test_x11_refuses_frameless_until_the_drag_handler_exists(self):
        with mock.patch.dict(os.environ, {"XDG_SESSION_TYPE": "x11"}, clear=False):
            os.environ.pop("ROMARCADE_WINDOW_EXPERIMENT", None)
            self.assertFalse(desktop._x11_drag_available())
            self.assertFalse(desktop._frameless_supported())

    def test_wayland_refuses(self):
        with mock.patch.dict(os.environ, {"XDG_SESSION_TYPE": "wayland"}, clear=False):
            self.assertFalse(desktop._frameless_supported())

    def test_windows_allows_a_frameless_window(self):
        # Windows has no XDG_SESSION_TYPE or DISPLAY: the old fallback read it
        # as "cannot drag" and left the native title bar on every Windows home.
        with mock.patch.object(desktop.sys, "platform", "win32"), \
                mock.patch.dict(os.environ, {}, clear=True):
            self.assertTrue(desktop._frameless_supported())
            kwargs = desktop._window_kwargs({"web": {"window": {"frameless": True}}})
            self.assertTrue(kwargs.get("frameless"))
            self.assertIs(kwargs.get("easy_drag"), False)

    def test_a_fresh_windows_home_defaults_to_frameless(self):
        # #529 was inert for every Windows home: nothing writes
        # web.window.frameless, so a missing key must mean frameless on win32.
        with mock.patch.object(desktop.sys, "platform", "win32"), \
                mock.patch.dict(os.environ, {}, clear=True):
            for data in ({"web": {"window": {}}}, {}):
                kwargs = desktop._window_kwargs(data)
                self.assertTrue(kwargs.get("frameless"), data)
                self.assertIs(kwargs.get("easy_drag"), False, data)
            framed = desktop._window_kwargs({"web": {"window": {"frameless": False}}})
            self.assertNotIn("frameless", framed)
            self.assertNotIn("easy_drag", framed)

    def test_a_fresh_x11_or_wayland_home_stays_framed(self):
        for session in ("x11", "wayland"):
            with mock.patch.object(desktop.sys, "platform", "linux"), \
                    mock.patch.dict(os.environ, {"XDG_SESSION_TYPE": session}, clear=True):
                kwargs = desktop._window_kwargs({"web": {"window": {}}})
                self.assertNotIn("frameless", kwargs, session)

    def test_pywebview_drag_region_is_the_topbar_band(self):
        fake = types.SimpleNamespace(settings={})
        desktop._use_topbar_drag(fake)
        self.assertEqual(fake.settings["DRAG_REGION_SELECTOR"], "[data-drag-region]")

    def test_the_experiment_override_opens_it_for_a_harness(self):
        with mock.patch.dict(os.environ, {"XDG_SESSION_TYPE": "x11", "ROMARCADE_WINDOW_EXPERIMENT": "1"}, clear=False):
            self.assertTrue(desktop._frameless_supported())
        # The override is env-only: the config flag alone still cannot do it.
        with mock.patch.dict(os.environ, {"XDG_SESSION_TYPE": "x11"}, clear=False):
            os.environ.pop("ROMARCADE_WINDOW_EXPERIMENT", None)
            kwargs = desktop._window_kwargs({"web": {"window": {"frameless": True}}})
            self.assertNotIn("frameless", kwargs)

    def test_a_frameless_window_from_the_override_still_says_it_cannot_move(self):
        with mock.patch.dict(os.environ, {"XDG_SESSION_TYPE": "x11", "ROMARCADE_WINDOW_EXPERIMENT": "1"}, clear=False):
            kwargs = desktop._window_kwargs({"web": {"window": {"frameless": True}}})
            self.assertTrue(kwargs.get("frameless"))
            # movable is derived separately and stays false: no handler, no drag.
            self.assertFalse(desktop._x11_drag_available())


class WindowFullscreenEnforcementTests(unittest.TestCase):
    """A fullscreen the compositor or WM dropped is put back (#528)."""

    def _gi(self) -> dict[str, types.ModuleType]:
        gi = types.ModuleType("gi")
        repository = types.ModuleType("gi.repository")

        class FakeGdk:
            class WindowState:
                FULLSCREEN = 64

        class FakeGLib:
            @staticmethod
            def idle_add(fn):
                fn()
                return 1

        repository.Gdk = FakeGdk  # type: ignore[attr-defined]
        repository.GLib = FakeGLib  # type: ignore[attr-defined]
        gi.repository = repository  # type: ignore[attr-defined]
        return {"gi": gi, "gi.repository": repository}

    def test_gtk_native_fullscreen_reenters_when_the_wm_dropped_it(self):
        native_state = {"state": 0}
        calls: list[str] = []

        class FakeGdkWindow:
            def get_state(self):
                return native_state["state"]

        class FakeGtkWindow:
            def get_window(self):
                return FakeGdkWindow()

            def fullscreen(self):
                calls.append("fullscreen")
                native_state["state"] = 64

            def unfullscreen(self):
                calls.append("unfullscreen")
                native_state["state"] = 0

        window = types.SimpleNamespace(native=FakeGtkWindow())
        state = {"fullscreen": True}
        with mock.patch.dict(sys.modules, self._gi()):
            self.assertTrue(desktop._set_window_fullscreen(window, True, state))
        self.assertEqual(calls, ["fullscreen"])
        self.assertTrue(state["fullscreen"])

    def test_gtk_native_fullscreen_already_on_is_not_reapplied(self):
        calls: list[str] = []

        class FakeGdkWindow:
            def get_state(self):
                return 64

        class FakeGtkWindow:
            def get_window(self):
                return FakeGdkWindow()

            def fullscreen(self):
                calls.append("fullscreen")

            def unfullscreen(self):
                calls.append("unfullscreen")

        window = types.SimpleNamespace(native=FakeGtkWindow())
        with mock.patch.dict(sys.modules, self._gi()):
            self.assertTrue(desktop._set_window_fullscreen(window, True, {"fullscreen": True}))
        self.assertEqual(calls, [])

    def test_winforms_stale_fullscreen_flag_toggles_off_and_on(self):
        class FakeForm:
            def __init__(self, window_state: str):
                self.is_fullscreen = True
                self.WindowState = window_state
                self.toggles = 0

            def toggle_fullscreen(self):
                self.toggles += 1
                self.is_fullscreen = not self.is_fullscreen

        form = FakeForm("Normal")
        window = types.SimpleNamespace(native=form)
        state = {"fullscreen": True}
        self.assertTrue(desktop._set_window_fullscreen(window, True, state))
        self.assertEqual(form.toggles, 2, "leave the stale flag, then enter again")
        self.assertTrue(form.is_fullscreen)
        self.assertTrue(state["fullscreen"])

        already = FakeForm("Maximized")
        self.assertTrue(desktop._set_window_fullscreen(
            types.SimpleNamespace(native=already), True, {"fullscreen": True}))
        self.assertEqual(already.toggles, 0)

        leaving = FakeForm("Maximized")
        self.assertTrue(desktop._set_window_fullscreen(
            types.SimpleNamespace(native=leaving), False, {"fullscreen": True}))
        self.assertEqual(leaving.toggles, 1)
        self.assertFalse(leaving.is_fullscreen)
