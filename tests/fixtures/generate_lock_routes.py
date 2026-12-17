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
import re
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SERVER = os.path.join(ROOT, "rommarcade", "server.py")
sys.path.insert(0, ROOT)

from rommarcade import kiosk as kiosk_policy
from rommarcade.config import ConfigStore
from rommarcade.server import App

PIN = "1234"
TARGET = os.path.join(ROOT, "tests", "fixtures", "lock_routes.json")
COUNT_FIELDS = ("attempts", "retry_after", "attempts_left")
CLOCK_FIELDS = ("expires_in", "locked_until", "idle_seconds", "unlock_minutes", "started", "web_port")


def family_routes() -> tuple[str, ...]:
    """Every `/api/kiosk…` route the server dispatches, read from its own source.

    Derived rather than listed: a hand-written set of names is the same memory
    as the fixture it checks, so a new route would appear in neither and agree
    with itself (#303).
    """
    source = open(SERVER, encoding="utf-8").read()
    paths = set(re.findall(r'"/(?:api/kiosk[^"]*)"', source))
    return tuple(sorted(path.strip('"') for path in paths))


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


def build(tmp: str) -> dict:
    """The fixture's contents, from a live dispatch.  Used by the writer and by
    the test that asserts the committed file is not stale."""
    if True:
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
        # The config save, with the live operator token: the timing card reads
        # the lock state the write produced from these keys (#291).  Only the
        # lock slice is recorded; `config` is the whole document and carries no
        # lock fact the card reads.
        save_status, _save_headers, save_payload = app.dispatch(
            "PUT", "/api/config", {}, {"lock": {"idle_seconds": 120}}, {"Cookie": cookie}
        )
        out["config.save"] = {
            "method": "PUT", "path": "/api/config", "status": save_status,
            "body": {key: shape(save_payload[key]) for key in ("lock", "kiosk")},
        }
        record("lock.lock", "POST", "/api/kiosk/lock", {}, {"Cookie": cookie})

        # The gate refusal, and the two routes that are refused by it before a
        # PIN is ever compared.  `disable` is the exit path, so it reaches the
        # ladder instead — same family, opposite accounting, and only one of
        # them is a guess.
        # The gate a person meets most: every gated write, not just the kiosk
        # family.  Same raise, so same body — and the row that would catch a
        # route-specific sentence splitting them.
        record("gate.config", "PUT", "/api/config", {"ui": {"theme": "arcade"}})
        record("lock.enable.gate", "POST", "/api/kiosk/enable", {"pin": PIN})
        record("lock.pin.gate", "POST", "/api/kiosk/pin", {"current": PIN, "pin": "9999"})
        # A fresh cabinet: the exit route's first wrong PIN, not the fourth of
        # a ladder some other route already climbed.
        exit_app = app_for("c.json")
        status, _headers, payload = exit_app.dispatch("POST", "/api/kiosk/disable", {}, {"pin": "9999"})
        out["lock.disable.wrong"] = {
            "method": "POST", "path": "/api/kiosk/disable",
            "status": status, "body": shape(payload),
        }
        record("lock.kiosk.status", "GET", "/api/kiosk")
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

        return out


def main() -> int:
    tmp = tempfile.mkdtemp(prefix="rommarcade-fixture-gen-")
    try:
        out = build(tmp)
        with open(TARGET, "w", encoding="utf-8") as handle:
            json.dump(out, handle, indent=2, sort_keys=True)
            handle.write("\n")
        print(f"wrote {TARGET}")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
