"""Native desktop shell for RomMArcade.

The app is the same local service and UI as `rommarcade serve`, but it runs in
a native webview window instead of a browser tab.  That keeps one codebase for
Linux, macOS and Windows: the OS supplies the webview, the Python side supplies
RomM and EmuDeck.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import urllib.error
import urllib.request

from . import PRODUCT, PRODUCT_TAGLINE, __version__
from .config import ConfigStore, config_dir, data_dir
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


def _window_kwargs(data: dict) -> dict:
    """The saved window geometry, or something sane for a big display.

    A hard-coded 1440x900 on a 1080p or 4K cabinet leaves dead space on two
    sides, which is what "it does not show all the way" was.
    """
    window = (data.get("web") or {}).get("window") or {}
    kwargs: dict = {
        "width": int(window.get("width") or 1440),
        "height": int(window.get("height") or 900),
        "min_size": (1000, 640),
        "confirm_close": False,
        "text_select": True,
    }
    for key in ("x", "y"):
        value = window.get(key)
        if isinstance(value, int):
            kwargs[key] = value
    if window.get("fullscreen"):
        kwargs["fullscreen"] = True
    return kwargs


def _geometry_saver(cfg: ConfigStore, window) -> None:  # noqa: ANN001 - pywebview window
    """Persist size and position, debounced, so the next launch opens here."""

    pending: dict[str, threading.Timer] = {}

    def save(*_args) -> None:
        try:
            state: dict = {}
            maximized = bool(getattr(window, "maximized", False))
            if maximized:
                # A maximized window reports the screen size; storing that as the
                # restore size would make the next launch open at screen size and
                # never look maximized again.
                state["maximized"] = True
            else:
                state["maximized"] = False
                for key in ("x", "y", "width", "height"):
                    value = getattr(window, key, None)
                    if isinstance(value, int) and value > 0:
                        state[key] = value
            if getattr(window, "fullscreen", False):
                state["fullscreen"] = True
            cfg.update({"web": {"window": state}})
        except Exception:  # noqa: BLE001 - never let geometry kill the app
            pass

    def later(*_args) -> None:
        timer = pending.get("t")
        if timer:
            timer.cancel()
        timer = threading.Timer(0.6, save)
        timer.daemon = True
        pending["t"] = timer
        timer.start()

    for name in ("resized", "moved", "maximized", "restored", "closing"):
        try:
            getattr(window.events, name).__iadd__(later)
        except Exception:  # noqa: BLE001 - a backend without that event still runs
            pass


def run(port: int = 0, debug: bool = False, reuse: bool = True, kiosk: bool = False) -> int:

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
    window_kwargs = _window_kwargs(data)
    fullscreen = bool(kiosk or window_kwargs.pop("fullscreen", False))

    def open_window(url: str):
        window = webview.create_window(
            PRODUCT,
            url,
            fullscreen=fullscreen,
            **window_kwargs,
        )
        _geometry_saver(cfg, window)

        def after_start() -> None:
            # A restore size on a bigger screen reads as "it does not fill the
            # window"; maximize unless the operator sized it deliberately.
            saved = (data.get("web") or {}).get("window") or {}
            if not fullscreen and saved.get("maximized", True):
                try:
                    window.maximize()
                except Exception:  # noqa: BLE001 - a backend without it still runs
                    pass

        return window, after_start

    existing = _existing_base() if reuse else ""
    if existing:
        print(f"{PRODUCT} {__version__} — opening {existing}")
        window, after_start = open_window(existing)
        webview.start(after_start, debug=debug)
        return 0

    host = "127.0.0.1"
    wanted = int(port or data.get("web", {}).get("port") or 8790)
    app = App(cfg)
    if kiosk:
        # For this process only: the persisted flag is what the PIN unlocks, and
        # a launch flag must never become a way to clear it.
        app.kiosk_forced = True
        app.log("kiosk: forced on for this launch")
    app.exit_hook = lambda: _shut_down(webview)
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
    try:
        webview.start(after_start, debug=debug)
    except Exception as exc:  # noqa: BLE001 - no display, broken webview, etc.
        print(f"{PRODUCT}: the desktop window could not open: {exc}", file=sys.stderr)
        return 2
    finally:
        httpd.shutdown()
        httpd.server_close()
        app.updates.stop()
        app.downloads.shutdown()
        app.emulibrary.close()
        _forget_port(actual)
        app.log(f"{PRODUCT} desktop closed")
    return 0
