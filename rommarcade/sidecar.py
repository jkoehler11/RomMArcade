"""Headless sidecar service for the desktop shell.

`rommarcade sidecar` is the local service without a browser tab or a pywebview
window: the Tauri shell spawns it, keeps its stdin pipe open as the parent
liveness channel, and reads the port it actually bound from a ready file.

The ready file is the handshake instead of stdout because a windowed Windows
build (PyInstaller ``console=False``) has no usable stdout.  It is written
atomically, after the listener is bound, as::

    {"port": 51234, "pid": 1234, "version": "...", "build": "...", "log_path": "..."}

``port 0`` asks the OS for a free port and is reported as bound; there is no
fallback to the configured 8790 here, since the shell needs the port that was
actually assigned.
"""

from __future__ import annotations

import json
import math
import os
import signal
import stat
import sys
import threading

from . import PRODUCT, __version__
from ._build import COMMIT

SIDECAR_HOST = "127.0.0.1"


def write_ready_file(path: str, payload: dict) -> None:
    """Write ``payload`` to ``path`` atomically (temp file + ``os.replace``)."""
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    temp = f"{path}.tmp.{os.getpid()}"
    with open(temp, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, sort_keys=True)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temp, path)


def stdin_is_pipe() -> bool:
    """Whether fd 0 is a pipe (so EOF means the parent closed its end)."""
    try:
        mode = os.fstat(0).st_mode
    except OSError:
        return False
    if os.name == "nt":
        # Windows fstat does not carry a POSIX FIFO bit for an anonymous pipe;
        # try the read below instead and let an invalid handle report OSError.
        return True
    return stat.S_ISFIFO(mode) or stat.S_ISSOCK(mode)


def shell_line(line: bytes, operator) -> None:  # noqa: ANN001 - OperatorSession
    """Apply one line from the shell: ``operator <seconds left>``.

    The Rust core owns the Big Picture unlock; this keeps the routes still
    served here on the same session.  Anything unreadable is ignored, which
    leaves the gate as it was.
    """
    word, _, value = line.decode("ascii", "replace").strip().partition(" ")
    if word != "operator":
        return
    try:
        seconds = float(value)
    except ValueError:
        return
    if math.isfinite(seconds):
        operator.share_shell(seconds)


def watch_parent(stop: threading.Event, log, on_line=None) -> None:  # noqa: ANN001 - callables
    """Set ``stop`` when this process's stdin reaches EOF.

    The shell keeps the write end open for as long as it lives, so EOF means
    the shell exited or crashed and no orphan may keep serving.  A failed read
    (for example no stdin handle in a windowed build) disables the watch
    instead of taking the service down.
    """

    def _watch() -> None:
        pending = b""
        try:
            while not stop.is_set():
                chunk = os.read(0, 64)
                if not chunk:
                    log("sidecar: stdin closed by parent, shutting down")
                    stop.set()
                    return
                *lines, pending = (pending + chunk).split(b"\n")
                pending = pending[-64:]
                if on_line is not None:
                    for line in lines:
                        on_line(line)
        except OSError as exc:
            log(f"sidecar: stdin watch unavailable: {exc}")

    threading.Thread(target=_watch, daemon=True, name="rommarcade-stdin-watch").start()


def run(port: int = 0, ready_file: str = "", watch_stdin: bool = True) -> int:
    from .config import ConfigStore
    from .server import App, Handler, Server

    stop = threading.Event()

    def _stop(signum, frame) -> None:  # noqa: ARG001
        stop.set()

    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            signal.signal(sig, _stop)
        except (ValueError, OSError):
            pass

    cfg = ConfigStore()
    # The Tauri shell installs games itself, and reads the same queue file.
    app = App(cfg, owns_downloads=False)
    # The Tauri shell draws its page in WebKitGTK, which plays through the
    # host's GStreamer plugins; arm the gate the pywebview desktop sets so a
    # Linux host without them keeps Play disabled (#520).
    app.jukebox_audio_check = sys.platform.startswith("linux")
    try:
        httpd = Server((SIDECAR_HOST, int(port)), Handler, app)
    except OSError as exc:
        message = f"sidecar: cannot listen on {SIDECAR_HOST}:{port}: {exc}"
        app.log(message)
        print(f"{PRODUCT}: {message}", file=sys.stderr)
        app.downloads.shutdown()
        app.updates.stop()
        app.emulibrary.close()
        return 1

    actual = int(httpd.server_address[1])
    thread = threading.Thread(target=httpd.serve_forever, daemon=True, name="rommarcade-sidecar-http")
    thread.start()
    app.log(f"sidecar: {PRODUCT} {__version__} listening on http://{SIDECAR_HOST}:{actual}")

    if ready_file:
        payload = {
            "port": actual,
            "pid": os.getpid(),
            "version": __version__,
            "build": COMMIT,
            "log_path": app.log_file,
        }
        try:
            write_ready_file(ready_file, payload)
        except OSError as exc:
            message = f"sidecar: cannot write ready file {ready_file}: {exc}"
            app.log(message)
            print(f"{PRODUCT}: {message}", file=sys.stderr)
            httpd.shutdown()
            app.updates.stop()
            app.downloads.shutdown()
            app.emulibrary.close()
            httpd.server_close()
            return 1

    if watch_stdin and stdin_is_pipe():
        watch_parent(stop, app.log, lambda line: shell_line(line, app.operator))

    try:
        while not stop.wait(0.5):
            pass
    finally:
        httpd.shutdown()
        app.updates.stop()
        app.downloads.shutdown()
        app.emulibrary.close()
        httpd.server_close()
        app.log("sidecar: stopped")
    return 0
