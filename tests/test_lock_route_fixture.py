"""The lock routes' bodies, asserted against a fixture generated from dispatch.

The rule this encodes: **if a route answers a fact, the field exists in the body
at the level the caller reads.**  #294's route answered `lock.authorized`, the
client type said `authorized?`, and the consumer read top-level — every test
passed and the caller never saw the fact.  A fixture generated from a live
dispatch cannot drift from the route; a hand-written one drifts in exactly the
way it exists to prevent.

`frontend/tests/routeParity.spec.ts` reads the same file from the consumer side.
Regenerate with:

    python3 tests/fixtures/generate_lock_routes.py
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rommarcade import kiosk as kiosk_policy
from rommarcade.config import ConfigStore
from rommarcade.server import App

PIN = "1234"
FIXTURE = os.path.join(ROOT, "tests", "fixtures", "lock_routes.json")

# Every route in the family needs an entry, both shapes; a route added without
# one fails here rather than skipping.
EXPECTED = {
    "lock.status",
    "lock.unlock",
    "lock.lock",
    "lock.refusal.1",
    "lock.refusal.2",
    "lock.refusal.3",
    "lock.refusal.locked",
}

COUNT_FIELDS = ("attempts", "retry_after", "attempts_left")
CLOCK_FIELDS = ("expires_in", "locked_until", "idle_seconds", "unlock_minutes", "started", "web_port")


def _shape(node):
    if isinstance(node, dict):
        out = {}
        for key, value in node.items():
            out[key] = "number" if key in COUNT_FIELDS or key in CLOCK_FIELDS else _shape(value)
        return out
    if isinstance(node, list):
        return ["…"] if node else []
    return type(node).__name__


class LockRouteFixtureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="rommarcade-fixture-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _app(self, name: str) -> App:
        store = ConfigStore(os.path.join(self.tmp, name))
        secret = kiosk_policy.hash_pin(PIN)
        store.set_kiosk_secret(secret["pin_salt"], secret["pin_hash"])
        store.update({"lock": {"enabled": True}})
        return App(store)

    def _live(self) -> dict:
        app = self._app("a.json")
        out = {}

        def record(name, method, path, body=None, headers=None):
            status, hdrs, payload = app.dispatch(method, path, {}, body or {}, headers or {})
            out[name] = {"method": method, "path": path, "status": status, "body": _shape(payload)}
            return status, hdrs, payload

        # Only the lock's own slice: the rest of /api/status carries build and
        # hardware facts that are not part of this family's shape.
        _s, _h, status_payload = app.dispatch("GET", "/api/status", {}, None, {})
        out["lock.status"] = {
            "method": "GET", "path": "/api/status", "status": _s,
            "body": {key: _shape(status_payload[key]) for key in ("lock", "kiosk")},
        }
        _status, headers, _payload = record("lock.unlock", "POST", "/api/kiosk/unlock", {"pin": PIN})
        cookie = headers.get("Set-Cookie", "").split(";")[0]
        record("lock.lock", "POST", "/api/kiosk/lock", {}, {"Cookie": cookie})

        ladder = self._app("b.json")
        for attempt in (1, 2, 3):
            status, _headers, payload = ladder.dispatch("POST", "/api/kiosk/unlock", {}, {"pin": "9999"})
            out[f"lock.refusal.{attempt}"] = {
                "method": "POST", "path": "/api/kiosk/unlock",
                "status": status, "body": _shape(payload),
            }
        status, _headers, payload = ladder.dispatch("POST", "/api/kiosk/unlock", {}, {"pin": PIN})
        out["lock.refusal.locked"] = {
            "method": "POST", "path": "/api/kiosk/unlock",
            "status": status, "body": _shape(payload),
        }
        return out

    def test_the_committed_fixture_matches_the_routes(self):
        with open(FIXTURE, encoding="utf-8") as handle:
            committed = json.load(handle)
        live = self._live()
        if committed != live:
            self.fail(
                "lock_routes.json is stale — regenerate it with:\n"
                "    python3 tests/fixtures/generate_lock_routes.py\n"
                f"routes that differ: {sorted(set(committed) ^ set(live)) or 'same routes, different bodies'}"
            )

    def test_every_route_in_the_family_has_an_entry(self):
        with open(FIXTURE, encoding="utf-8") as handle:
            committed = json.load(handle)
        self.assertEqual(set(committed), EXPECTED, "a lock route has no fixture entry")

    def test_a_refusal_carries_no_session_fact(self):
        # The property #295 introduced deliberately: `authorized: false` on a
        # refusal is an answer about the lock rather than a failed attempt.
        with open(FIXTURE, encoding="utf-8") as handle:
            committed = json.load(handle)
        for name in ("lock.refusal.1", "lock.refusal.2", "lock.refusal.3", "lock.refusal.locked"):
            body = committed[name]["body"]
            for absent in ("lock", "kiosk", "authorized"):
                self.assertNotIn(absent, body, name)

    def test_the_ladder_is_2_1_absent_absent(self):
        with open(FIXTURE, encoding="utf-8") as handle:
            committed = json.load(handle)
        self.assertIn("attempts_left", committed["lock.refusal.1"]["body"])
        self.assertIn("attempts_left", committed["lock.refusal.2"]["body"])
        # Omitted from the third attempt on: the counter only resets on a
        # correct PIN, so `0` would read as "a fresh three are coming".
        self.assertNotIn("attempts_left", committed["lock.refusal.3"]["body"])
        self.assertNotIn("attempts_left", committed["lock.refusal.locked"]["body"])
