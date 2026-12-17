"""Command line entry point: `rommarcade serve`, `open`, `status`."""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import threading
import time
import urllib.error
import urllib.request

from . import PRODUCT, PRODUCT_TAGLINE, __version__
from ._build import COMMIT
from .config import ConfigStore, config_dir, data_dir, normalize_url
from .deeplink import parse_deeplink
from . import request_guard
from .server import run
from .sidecar import run as run_sidecar


def _local_base() -> str:
    try:
        with open(os.path.join(data_dir(), "desktop-port"), "r", encoding="utf-8") as handle:
            port = int(handle.read().strip() or 0)
        if port:
            return f"http://127.0.0.1:{port}"
    except (OSError, ValueError):
        pass
    cfg = ConfigStore().get()
    port = int(cfg.get("web", {}).get("port") or 8790)
    return f"http://127.0.0.1:{port}"


def _request_json(method: str, url: str, body: dict | None = None, timeout: float = 5.0):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read()
    return json.loads(raw.decode()) if raw else {}


def cmd_app(args: argparse.Namespace) -> int:
    from .desktop import run as run_desktop

    return run_desktop(port=int(args.port or 0), debug=bool(args.debug), reuse=not args.no_reuse)


def cmd_kiosk(args: argparse.Namespace) -> int:
    """Open the window in Big Picture: fullscreen, no way out without the PIN."""
    from .desktop import run as run_desktop

    cfg = ConfigStore()
    platforms = [part.strip().lower() for part in str(args.platform or "").split(",") if part.strip()]
    if platforms:
        # The CLI is operator action (they own the disk), so a curated set named
        # here is persisted rather than forgotten at the next launch.
        cfg.update({"lock": {"platforms": platforms}})
        print(f"{PRODUCT}: kiosk shows {', '.join(platforms)}")
    kiosk = cfg.get().get("lock") or {}
    if not kiosk.get("pin_hash"):
        print(
            f"{PRODUCT}: no kiosk PIN is set yet. Set one in Settings, Kiosk, before\n"
            "leaving this machine unattended; without it the mode is not a lock.",
            file=sys.stderr,
        )
    return run_desktop(port=int(args.port or 0), debug=bool(args.debug), reuse=not args.no_reuse, kiosk=True)


def cmd_serve(args: argparse.Namespace) -> int:
    cfg = ConfigStore()
    data = cfg.get()
    host = args.host or data.get("web", {}).get("bind") or "127.0.0.1"
    port = int(args.port or data.get("web", {}).get("port") or 8790)
    if args.open_url:
        try:
            target = parse_deeplink(args.open_url)
        except Exception as exc:  # noqa: BLE001
            print(f"{PRODUCT}: {exc}", file=sys.stderr)
            return 2
        # The server owns the queue file; pushing through the HTTP API after it
        # starts keeps one writer.
        args._target = target  # type: ignore[attr-defined]

    stop = threading.Event()

    def _stop(signum, frame):  # noqa: ARG001
        stop.set()

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    if getattr(args, "_target", None):
        # Give the service a moment to bind, then hand the target to it.
        def _push():
            deadline = time.time() + 15
            while time.time() < deadline and not stop.is_set():
                try:
                    _request_json("POST", _local_base() + "/api/deeplink", {"url": args.open_url})
                    return
                except (urllib.error.URLError, OSError, json.JSONDecodeError):
                    time.sleep(0.25)

        threading.Thread(target=_push, daemon=True).start()

    from .server import App, Server, Handler

    app = App(cfg)
    httpd = Server((host, port), Handler, app)
    print(f"{PRODUCT} {__version__} — {PRODUCT_TAGLINE}")
    print(f"Listening on http://{host}:{port}  (config: {config_dir()})")
    if not request_guard.is_loopback(host):
        # The API has no login: off loopback, every device that can reach this
        # port can browse, install, launch and change settings.
        print(
            f"{PRODUCT}: {host} is reachable from other computers, and RomMArcade has no\n"
            "login. Only do this on a network you trust; reach it by IP address or this\n"
            "computer's name, or list other names under web.allowed_hosts in config.json.",
            file=sys.stderr,
        )
    app.log(f"{PRODUCT} {__version__} listening on http://{host}:{port}")
    app.updates.start()
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    while not stop.is_set():
        stop.wait(0.5)
    httpd.shutdown()
    app.updates.stop()
    app.downloads.shutdown()
    app.emulibrary.close()
    httpd.server_close()
    app.log(f"{PRODUCT} stopped")
    return 0


def cmd_sidecar(args: argparse.Namespace) -> int:
    """Run the headless child service the Tauri shell supervises.

    ``--port 0`` means "ask the OS"; the port actually bound is published in
    the ready file, never assumed to be 8790.
    """
    return run_sidecar(
        port=int(args.port),
        ready_file=str(args.ready_file or ""),
        watch_stdin=not bool(args.no_stdin_watch),
    )


def cmd_open(args: argparse.Namespace) -> int:
    try:
        target = parse_deeplink(args.url)
    except Exception as exc:  # noqa: BLE001
        print(f"{PRODUCT}: {exc}", file=sys.stderr)
        return 2
    base = _local_base()
    try:
        _request_json("POST", base + "/api/deeplink", {"url": args.url})
        print(f"Handed to the running RomMArcade: rom {target['rom']}")
        return 0
    except (urllib.error.URLError, OSError):
        print(
            f"{PRODUCT} is not answering on {base}. Start the desktop app with `rommarcade app`.",
            file=sys.stderr,
        )
        return 2


def cmd_status(args: argparse.Namespace) -> int:  # noqa: ARG001
    base = _local_base()
    try:
        status = _request_json("GET", base + "/api/status")
    except (urllib.error.URLError, OSError, json.JSONDecodeError) as exc:
        print(f"{PRODUCT} is not running ({exc}).")
        return 1
    server = status.get("server") or {}
    print(f"{status.get('product')} {status.get('version')}")
    if server.get("configured"):
        state = "reachable" if server.get("reachable") else "unreachable"
        print(f"Server: {server.get('url')} ({state}, {server.get('version') or 'unknown version'})")
        if server.get("user"):
            print(f"User:   {server['user'].get('username')} ({server['user'].get('role')})")
    else:
        print("Server: not configured yet")
    emulation = status.get("emulation") or {}
    if emulation:
        provider = emulation.get("provider") or "off"
        library = emulation.get("emulibrary") or {}
        detail = f"EmuLibrary {library.get('version')}" if provider == "emulibrary" and library.get("available") else ""
        if emulation.get("reason"):
            detail = emulation.get("reason")
        print(f"Emulators: {provider}{(' — ' + detail) if detail else ''}")
    pending = status.get("emulator_updates") or {}
    if pending.get("checked"):
        count = int(pending.get("count") or 0)
        print(f"Emulator updates: {count} available" if count else "Emulator updates: up to date")
    update = status.get("update") or {}
    if update.get("available"):
        print(f"Update:  {update.get('latest')} is available (this copy is {update.get('current')})")
    elif update.get("latest"):
        print(f"Update:  up to date ({update.get('current')})")
    print(f"Active downloads: {status.get('downloads', 0)}")
    return 0


def cmd_where(args: argparse.Namespace) -> int:  # noqa: ARG001
    print(f"config: {config_dir()}")
    print(f"data:   {data_dir()}")
    return 0


def version_line() -> str:
    """The one line that names a build: `RomMArcade 0.19.1 (abc1234)`.

    The version comes first and `__version__` is never appended to, so the
    updater's comparison and the `USER_AGENT` RomM sees are untouched.  A
    source checkout has no stamp and prints the bare version.
    """
    return f"{PRODUCT} {__version__}" + (f" ({COMMIT})" if COMMIT else "")


def cmd_version(args: argparse.Namespace) -> int:  # noqa: ARG001
    print(version_line())
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rommarcade", description=f"{PRODUCT} — {PRODUCT_TAGLINE}")
    parser.add_argument("--version", action="version", version=version_line())
    sub = parser.add_subparsers(dest="command")

    app_cmd = sub.add_parser("app", aliases=["desktop"], help="open RomMArcade in a native desktop window")
    app_cmd.add_argument("--port", type=int, default=0, help="local port; 0 picks a free one")
    app_cmd.add_argument("--debug", action="store_true", help="enable the webview debug console")
    app_cmd.add_argument("--no-reuse", action="store_true", help="always start a new local service")
    app_cmd.set_defaults(func=cmd_app)

    sidecar = sub.add_parser("sidecar", help="run the local service as a headless child process")
    sidecar.add_argument("--port", type=int, default=0, help="local port; 0 picks a free one")
    sidecar.add_argument("--ready-file", default="", help="write {port, pid, version, build} here when listening")
    sidecar.add_argument("--no-stdin-watch", action="store_true", help="do not exit when stdin closes")
    sidecar.set_defaults(func=cmd_sidecar)

    serve = sub.add_parser("serve", help="run the local service without a window (headless)")
    serve.add_argument("--host", default="", help="address to listen on (default 127.0.0.1; 0.0.0.0 opens it to the network)")
    serve.add_argument("--port", type=int, default=0)
    serve.add_argument("--open-url", default="", help="queue a rommarcade:// URL at startup")
    serve.set_defaults(func=cmd_serve)

    kiosk_cmd = sub.add_parser("kiosk", help="open the window in Big Picture (fullscreen, PIN to leave)")
    kiosk_cmd.add_argument("--port", type=int, default=0, help="local port; 0 picks a free one")
    kiosk_cmd.add_argument("--debug", action="store_true", help="enable the webview debug console")
    kiosk_cmd.add_argument("--no-reuse", action="store_true", help="always start a new local service")
    kiosk_cmd.add_argument("--platform", default="", help="comma-separated platform slugs to show")
    kiosk_cmd.set_defaults(func=cmd_kiosk)

    open_cmd = sub.add_parser("open", help="hand a rommarcade:// URL to the running service")
    open_cmd.add_argument("url")
    open_cmd.set_defaults(func=cmd_open)

    status = sub.add_parser("status", help="print the running service's status")
    status.set_defaults(func=cmd_status)

    where = sub.add_parser("where", help="print config and data directories")
    where.set_defaults(func=cmd_where)

    version = sub.add_parser("version", help="print the version")
    version.set_defaults(func=cmd_version)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "command", None):
        args = parser.parse_args(["app"])
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
