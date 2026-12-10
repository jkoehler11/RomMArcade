"""The reachability cache: keyed by server, and never caches a failure.

The boot overlay's "Try again" calls /api/status without a fresh flag, so a
cached failure is a button that cannot re-probe for twenty seconds. Switching
servers used to keep showing the old server's name and reachability for the
same window.
"""

from __future__ import annotations

import os
import sys
import threading
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from rommarcade.server import App  # noqa: E402


class FakeClient:
    """Stands in for RomMClient: probe() answers or raises, and counts calls."""

    calls: list[str] = []
    answers: dict[str, object] = {}

    def __init__(self, server, timeout=None):
        self.server = server

    def probe(self):
        name = self.server["name"]
        FakeClient.calls.append(name)
        answer = FakeClient.answers.get(name)
        if isinstance(answer, Exception):
            raise answer
        return answer or {"version": "0.0.0", "user": None, "platforms": 1}


class FakeConfig:
    def __init__(self, server):
        self._server = server

    def active_server(self):
        return self._server


class ReachabilityCache(unittest.TestCase):
    def setUp(self):
        FakeClient.calls = []
        FakeClient.answers = {}
        self.app = App.__new__(App)
        self.app._reachability = None
        self.app._lock = threading.RLock()
        self.app.client = FakeClient

    def use(self, name):
        server = {"id": name, "name": name, "url": f"http://{name}"}
        self.app.config = FakeConfig(server)
        return server

    def test_a_failure_is_not_cached(self):
        from rommarcade.romm import RomMError

        FakeClient.answers = {"dead": RomMError("connection refused")}
        self.use("dead")
        first = self.app.server_status()
        self.assertFalse(first["reachable"])
        self.assertEqual(FakeClient.calls, ["dead"])

        # "Try again" must re-probe immediately, not re-render the failure.
        FakeClient.answers = {}
        second = self.app.server_status()
        self.assertTrue(second["reachable"], "retry read the cached failure")
        self.assertEqual(FakeClient.calls, ["dead", "dead"])

    def test_an_http_refusal_keeps_its_status(self):
        # The settings line words a 401 from this code; without it a refused
        # token read as a bad address.
        from rommarcade.romm import RomMError

        FakeClient.answers = {"locked": RomMError("The RomM server refused those credentials.", 401)}
        self.use("locked")
        info = self.app.server_status()
        self.assertFalse(info["reachable"])
        self.assertEqual(info["error_code"], 401)

        FakeClient.answers = {"dead": RomMError("No RomM server answered at http://dead.")}
        self.use("dead")
        self.assertEqual(self.app.server_status()["error_code"], 0)

    def test_switching_server_does_not_reuse_the_previous_answer(self):
        from rommarcade.romm import RomMError

        FakeClient.answers = {"old": RomMError("connection refused")}
        self.use("old")
        self.assertFalse(self.app.server_status()["reachable"])

        self.use("new")
        switched = self.app.server_status()
        self.assertTrue(switched["reachable"])
        self.assertEqual(switched["name"], "new")
        self.assertEqual(switched["id"], "new")

    def test_a_success_is_cached(self):
        self.use("live")
        self.app.server_status()
        self.app.server_status()
        self.assertEqual(FakeClient.calls, ["live"], "a healthy probe was repeated")


if __name__ == "__main__":
    unittest.main()
