"""A deliberately bad backend, for the boot-overlay cases.

    python3 boot_proxy.py --port 8898 --target 8791 --mode delay --delay 8
    python3 boot_proxy.py --port 8898 --target 8791 --mode fail

delay: every /api/ request is held for --delay seconds, then forwarded - or,
with --only, only the paths under those prefixes. `--only /api/music` is what a
view skeleton needs: delaying /api/status as well holds the app in its boot
overlay, so the frame you photograph is the overlay and the skeleton is never on
screen. The overlay is the wrong subject.
fail:  every /api/ request answers 503 immediately.
hang:  every /api/ request is accepted and never answered.

Static assets pass straight through, so the app boots and the shell renders -
which is exactly the state Q11 is about: the page is up, the API is not.
"""
from __future__ import annotations

import argparse
import http.server
import time
import urllib.error
import urllib.request

MODE = "delay"
ONLY: tuple[str, ...] = ()
DELAY = 8.0
TARGET = "http://127.0.0.1:8791"
LOG = ""


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, _format, *args):  # keep the console readable, quiet
        pass

    def _serve(self, method: str):
        if LOG:
            with open(LOG, "a", encoding="utf-8") as handle:
                handle.write(f"{time.time():.3f} {method} {self.path}\n")
        if not self.path.startswith("/api/"):
            self._proxy(method, None)
            return
        if ONLY and not any(self.path.startswith(prefix) for prefix in ONLY):
            # Everything else answers normally: the shell has booted, so a
            # skeleton (or its absence) is what the next frame shows.
            self._proxy(method, None)
            return
        if MODE == "hang":
            # Accept the request and never answer it: the case a timeout exists
            # for. ThreadingHTTPServer keeps the static assets flowing.
            time.sleep(3600)
            return
        if MODE == "fail":
            body = b'{"error":"backend is down (boot_proxy fail mode)"}'
            self.send_response(503)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if method != "HEAD":
                self.wfile.write(body)
            return
        time.sleep(DELAY)
        length = int(self.headers.get("Content-Length") or 0)
        payload = self.rfile.read(length) if length else None
        self._proxy(method, payload)

    def _proxy(self, method: str, payload: bytes | None):
        req = urllib.request.Request(TARGET + self.path, data=payload, method=method)
        for key in ("Content-Type", "Accept", "Authorization"):
            if self.headers.get(key):
                req.add_header(key, self.headers[key])
        try:
            with urllib.request.urlopen(req, timeout=60) as upstream:
                body = upstream.read()
                self.send_response(upstream.status)
                for key, value in upstream.headers.items():
                    if key.lower() in ("transfer-encoding", "connection", "content-length"):
                        continue
                    self.send_header(key, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if method != "HEAD":
                    self.wfile.write(body)
        except urllib.error.HTTPError as exc:
            body = exc.read()
            self.send_response(exc.code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except Exception:  # noqa: BLE001
            self.send_response(502)
            self.send_header("Content-Length", "0")
            self.end_headers()

    def do_GET(self):
        self._serve("GET")

    def do_POST(self):
        self._serve("POST")

    def do_HEAD(self):
        self._serve("HEAD")


def main() -> None:
    global MODE, DELAY, TARGET, LOG, ONLY
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8898)
    ap.add_argument("--target", type=int, default=8791)
    ap.add_argument("--mode", choices=["delay", "fail", "hang"], default="delay")
    ap.add_argument("--delay", type=float, default=8.0)
    ap.add_argument("--only", default="",
                    help="comma-separated path prefixes to hold; empty holds every /api/ call")
    ap.add_argument("--log", default="")
    args = ap.parse_args()
    MODE, DELAY = args.mode, args.delay
    ONLY = tuple(part.strip() for part in args.only.split(",") if part.strip())
    LOG = args.log
    TARGET = f"http://127.0.0.1:{args.target}"
    http.server.ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
