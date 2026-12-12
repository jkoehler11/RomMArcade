"""Regenerate `lock_routes.json` from a live dispatch.

The fixture is generated rather than written by hand: a hand-written copy drifts
from the route in exactly the way the fixture exists to prevent.  Run from the
repository root:

    python3 tests/fixtures/generate_lock_routes.py

`tests/test_lock_route_fixture.py` fails when the committed file is stale, and
`frontend/tests/routeParity.spec.ts` reads the same file from the caller's side.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from rommarcade import kiosk as kiosk_policy
from rommarcade.config import ConfigStore
from rommarcade.server import App

PIN = "1234"
TARGET = os.path.join(ROOT, "tests", "fixtures", "lock_routes.json")
COUNT_FIELDS = ("attempts", "retry_after", "attempts_left")
CLOCK_FIELDS = ("expires_in", "locked_until", "idle_seconds", "unlock_minutes", "started", "web_port")


def shape(node):
    """The body's shape: field names, and which ones are numbers.

    Values are clocks and counts, so the fixture records structure rather than a
    single run's numbers.
    """
    if isinstance(node, dict):
        return {
            key: "number" if key in COUNT_FIELDS or key in CLOCK_FIELDS else shape(value)
            for key, value in node.items()
        }
    if isinstance(node, list):
        return ["…"] if node else []
    return type(node).__name__


def main() -> int:
    tmp = tempfile.mkdtemp(prefix="rommarcade-fixture-gen-")
    try:
        def app_for(name):
            store = ConfigStore(os.path.join(tmp, name))
            secret = kiosk_policy.hash_pin(PIN)
            store.set_kiosk_secret(secret["pin_salt"], secret["pin_hash"])
            store.update({"lock": {"enabled": True}})
            return App(store)

        app = app_for("a.json")
        out = {}

        def record(name, method, path, body=None, headers=None):
            status, hdrs, payload = app.dispatch(method, path, {}, body or {}, headers or {})
            out[name] = {"method": method, "path": path, "status": status, "body": shape(payload)}
            return status, hdrs, payload

        # Only the lock's own slice: the rest of /api/status carries build and
        # hardware facts that are not part of this family's shape.
        _s, _h, status_payload = app.dispatch("GET", "/api/status", {}, None, {})
        out["lock.status"] = {
            "method": "GET", "path": "/api/status", "status": _s,
            "body": {key: shape(status_payload[key]) for key in ("lock", "kiosk")},
        }
        _status, headers, _payload = record("lock.unlock", "POST", "/api/kiosk/unlock", {"pin": PIN})
        cookie = headers.get("Set-Cookie", "").split(";")[0]
        record("lock.lock", "POST", "/api/kiosk/lock", {}, {"Cookie": cookie})

        ladder = app_for("b.json")
        for attempt in (1, 2, 3):
            status, _headers, payload = ladder.dispatch("POST", "/api/kiosk/unlock", {}, {"pin": "9999"})
            out[f"lock.refusal.{attempt}"] = {
                "method": "POST", "path": "/api/kiosk/unlock",
                "status": status, "body": shape(payload),
            }
        status, _headers, payload = ladder.dispatch("POST", "/api/kiosk/unlock", {}, {"pin": PIN})
        out["lock.refusal.locked"] = {
            "method": "POST", "path": "/api/kiosk/unlock",
            "status": status, "body": shape(payload),
        }

        with open(TARGET, "w", encoding="utf-8") as handle:
            json.dump(out, handle, indent=2, sort_keys=True)
            handle.write("\n")
        print(f"wrote {TARGET}")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
