"""#68: a cached update answer must record which binary it describes.

After an in-place update the persisted answer belonged to the previous binary,
but it was compared against the new one: an upgrade rendered "Ahead of GitHub",
and a replaced build of the same version rendered a cached "Up to date" — both
for six hours, on the card whose only job is saying whether you are current.
The state now carries `(checked_version, checked_build)`; a mismatch means the
answer is about something else, so no verdict is shown and the check runs now.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from rommarcade.updates import UpdateService  # noqa: E402


class _Release(BaseHTTPRequestHandler):
    payload: dict = {}
    status = 200
    hits = 0

    def log_message(self, *_args) -> None:
        pass

    def do_GET(self) -> None:
        type(self).hits += 1
        body = json.dumps(type(self).payload).encode()
        self.send_response(type(self).status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def _release(version: str, build: str = "") -> dict:
    return {
        "tag_name": f"v{version}",
        "name": f"RomMArcade {version}",
        "html_url": "https://example.invalid/release",
        "published_at": "2026-12-10T00:00:00Z",
        "body": "Notes.",
        "assets": [
            {"name": "RomMArcade-linux-x86_64.AppImage", "size": 10,
             "browser_download_url": "https://example.invalid/app"},
        ],
        "_build": build,
    }


class _Case(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp(prefix="update-state-")
        self.state_path = os.path.join(self.tmp, "update-state.json")
        _Release.payload = _release("0.19.1", "def5678")
        _Release.status = 200
        _Release.hits = 0
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _Release)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def service(self, current: str, build: str) -> UpdateService:
        return UpdateService(
            api_url=f"http://127.0.0.1:{self.port}/latest",
            current=current,
            build=build,
            state_path=self.state_path,
            download_dir=os.path.join(self.tmp, "updates"),
            kind="source",
        )

    def write_state(self, version: str, build: str) -> None:
        with open(self.state_path, "w", encoding="utf-8") as handle:
            json.dump({
                "checked_at": __import__("time").time(),
                "checked_version": version,
                "checked_build": build,
                "release": {"version": version, "build": build, "name": f"RomMArcade {version}"},
                "error": "",
                "dismissed": "",
            }, handle)


class StaleState(_Case):
    def test_a_replaced_build_of_the_same_version_is_not_a_verdict(self) -> None:
        # The quiet one: 0.19.1 built from abc, replaced by 0.19.1 built from def.
        self.write_state("0.19.1", "abc1234")
        service = self.service("0.19.1", "def5678")
        info = service.snapshot()
        self.assertTrue(info["stale"])
        self.assertFalse(info["available"], "a cached 'up to date' must not survive a new build")
        self.assertFalse(info["rebuild"], "and it must not claim a rebuild from an answer about another binary")

    def test_an_upgrade_never_renders_ahead(self) -> None:
        # State written as 0.19.0, launched as 0.19.1.
        self.write_state("0.19.0", "")
        service = self.service("0.19.1", "")
        info = service.snapshot()
        self.assertTrue(info["stale"])
        self.assertFalse(info["ahead"], "'Ahead of GitHub' after an upgrade was #68")

    def test_a_stale_state_checks_now_instead_of_waiting_out_the_ttl(self) -> None:
        self.write_state("0.19.0", "")
        service = self.service("0.19.1", "")
        before = _Release.hits
        info = service.check()
        self.assertEqual(_Release.hits, before + 1, "the 6 h TTL must not stand in front of a stale answer")
        self.assertFalse(info["stale"])
        self.assertEqual(info["current_build"], "")
        with open(self.state_path, encoding="utf-8") as handle:
            state = json.load(handle)
        self.assertEqual(state["checked_version"], "0.19.1")

    def test_a_fresh_state_still_uses_the_cache(self) -> None:
        self.write_state("0.19.1", "def5678")
        service = self.service("0.19.1", "def5678")
        before = _Release.hits
        service.check()
        self.assertEqual(_Release.hits, before, "a matching answer must not re-hit GitHub")
        self.assertFalse(service.snapshot()["stale"])

    def test_a_failed_check_drops_an_answer_about_another_binary(self) -> None:
        self.write_state("0.19.0", "")
        _Release.status = 500
        service = self.service("0.19.1", "")
        info = service.check()
        self.assertTrue(info["error"])
        self.assertIsNone(info["latest"] or None, "a disproved answer must not stay on screen")
        self.assertFalse(info["ahead"])


class Dismissal(_Case):
    def test_dismissing_one_build_does_not_hide_the_next(self) -> None:
        self.write_state("0.19.1", "abc1234")
        service = self.service("0.19.1", "abc1234")
        service._state["release"] = {"version": "0.19.1", "build": "def5678", "name": "0.19.1"}
        first = service.snapshot()
        self.assertTrue(first["available"])
        service.dismiss(first["identity"])
        self.assertTrue(service.snapshot()["dismissed"])

        service._state["release"] = {"version": "0.19.1", "build": "fedcba9", "name": "0.19.1"}
        self.assertFalse(service.snapshot()["dismissed"], "a new build of the same version must speak again")


if __name__ == "__main__":
    unittest.main()
