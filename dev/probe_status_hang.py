"""A server whose /api/status never answers, to see which half of #330 is broken.

Serves the built bundle for everything else, so the cabinet boots; only the
status call hangs.  Not a test, a probe: run it, open /kiosk, watch the screen.
"""
import http.server
import os
import sys
import time

WEB = os.path.join(os.path.dirname(__file__), "..", "rommarcade", "web")


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=WEB, **kwargs)

    def do_GET(self):  # noqa: N802
        if self.path.split("?")[0] == "/api/status":
            self.log_message("status: holding the connection")
            time.sleep(120)
            return
        if self.path.split("?")[0].startswith("/api/"):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b"{}")
            return
        if self.path.split("?")[0] in ("/kiosk", "/kiosk/"):
            self.path = "/kiosk.html"
        elif self.path.split("?")[0] in ("/", ""):
            self.path = "/index.html"
        return super().do_GET()

    def log_message(self, *args, **kwargs):
        return


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8951
    http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
