"""Kiosk mode: the PIN, the write gate, and per-device platform visibility.

The point of these tests is that the gate lives on the service.  A browser-side
check would pass a DOM assertion and fail a `curl`, so every assertion here
talks to the real HTTP API with no page involved.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rommarcade import __version__ as app_version
from rommarcade import kiosk as kiosk_policy
from rommarcade.kiosk import pin_matches
from rommarcade.config import ConfigStore, config_path
from rommarcade.server import App, Handler, Server
from tests.test_integration import FakeRomM, TOKEN

PIN = "1234"


class KioskTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="rommarcade-kiosk-")
        cls.fake = ThreadingHTTPServer(("127.0.0.1", 0), FakeRomM)
        cls.fake_port = cls.fake.server_address[1]
        threading.Thread(target=cls.fake.serve_forever, daemon=True).start()

        os.environ["ROMARCADE_HOME"] = os.path.join(cls.tmp, "home")
        os.environ["HOME"] = os.path.join(cls.tmp, "user")
        os.makedirs(os.path.join(os.environ["HOME"], ".var/app/org.libretro.RetroArch/config/retroarch/cores"), exist_ok=True)
        open(os.path.join(os.environ["HOME"], ".var/app/org.libretro.RetroArch/config/retroarch/cores/mesen_libretro.so"), "w").close()

        cls.emu = os.path.join(cls.tmp, "Emulation")
        for sub in ("roms/nes", "roms/switch", "bios", "tools/launchers"):
            os.makedirs(os.path.join(cls.emu, sub), exist_ok=True)
        launcher = os.path.join(cls.emu, "tools/launchers/retroarch.sh")
        with open(launcher, "w") as handle:
            handle.write("#!/bin/sh\nexit 0\n")
        os.chmod(launcher, 0o755)

        cls.store = ConfigStore()
        cls.store.add_server(f"http://127.0.0.1:{cls.fake_port}", {"mode": "token", "token": TOKEN})
        cls.store.update({"emulation": {"enabled": True}})
        cls.app = App(cls.store)
        cls.httpd = Server(("127.0.0.1", 0), Handler, cls.app)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.app.downloads.shutdown()
        cls.fake.shutdown()
        cls.fake.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)
        os.environ.pop("ROMARCADE_HOME", None)

    # -- helpers ----------------------------------------------------------
    def call(self, path, method="GET", body=None, cookie=None):
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Content-Type": "application/json"}
        if cookie:
            headers["Cookie"] = cookie
        request = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                return response.status, json.loads(response.read() or b"{}"), response.headers
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read() or b"{}"), exc.headers

    def post_bytes(self, path, data, cookie=None):
        headers = {"Content-Type": "application/octet-stream"}
        if cookie:
            headers["Cookie"] = cookie
        request = urllib.request.Request(self.base + path, data=data, method="POST", headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                return response.status, json.loads(response.read() or b"{}"), response.headers
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read() or b"{}"), exc.headers

    def get_text(self, path):
        with urllib.request.urlopen(self.base + path, timeout=20) as response:
            return response.status, response.read().decode("utf-8", "replace")

    def reset(self):
        """Back to a plain install: kiosk off, nothing hidden."""
        cfg = self.store.get()
        self.store.update(
            {
                "lock": {
                    "enabled": False,
                    "platforms": [],
                    "failed_attempts": 0,
                    "locked_until": 0,
                    "pin_salt": cfg.get("lock", {}).get("pin_salt", ""),
                    "pin_hash": cfg.get("lock", {}).get("pin_hash", ""),
                },
                "platforms": {"hidden": []},
                "hardware": {"tier": "desktop"},
            }
        )
        self.app.operator.revoke_all()
        self.app.kiosk_forced = False
        self.app._cache_clear()

    def enable_kiosk(self):
        self.reset()
        status, payload, _ = self.call("/api/kiosk/enable", "POST", {"pin": PIN})
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["kiosk"]["enabled"])
        return payload

    def unlock(self):
        status, payload, headers = self.call("/api/kiosk/unlock", "POST", {"pin": PIN})
        self.assertEqual(status, 200, payload)
        cookie = headers.get("Set-Cookie") or ""
        self.assertIn(kiosk_policy.OPERATOR_COOKIE, cookie)
        return cookie.split(";", 1)[0]

    # -- the PIN ----------------------------------------------------------
    def test_pin_is_hashed_and_never_written_plain(self):
        """The stored pair is *that* PIN's hash, and no value in the file is the PIN.

        A substring scan over the JSON was the old form: it reds about 1 run in
        2,300 because the 32-hex salt can contain four digits by chance, and it
        passes if the PIN were stored verbatim in the hash field — the very bug
        it was guarding against.  Positive and negative proof instead.
        """
        self.enable_kiosk()
        kiosk = self.store.get()["lock"]
        self.assertTrue(kiosk["pin_hash"], "the PIN is stored as a hash")
        self.assertTrue(kiosk["pin_salt"], "with a salt")
        self.assertTrue(pin_matches(PIN, kiosk["pin_salt"], kiosk["pin_hash"]),
                        "the stored pair is this PIN's hash")
        self.assertFalse(pin_matches(PIN + "-not", kiosk["pin_salt"], kiosk["pin_hash"]),
                         "and not the hash of a constant")

        # No scalar anywhere in the document equals the PIN.  Structural, so a
        # URL that happens to contain the digits is not a failure.
        with open(config_path(), "r", encoding="utf-8") as handle:
            document = json.load(handle)

        def scalars(node):
            if isinstance(node, dict):
                for value in node.values():
                    yield from scalars(value)
            elif isinstance(node, list):
                for value in node:
                    yield from scalars(value)
            else:
                yield node

        leaked = [value for value in scalars(document) if str(value) == PIN]
        self.assertEqual(leaked, [], "the PIN itself is not stored, only its salt and hash")

    def test_pin_never_reaches_the_browser(self):
        self.enable_kiosk()
        status, payload, _ = self.call("/api/config")
        self.assertEqual(status, 200)
        kiosk = payload["config"]["lock"]
        self.assertNotIn("pin_hash", kiosk)
        self.assertNotIn("pin_salt", kiosk)
        self.assertTrue(kiosk["has_pin"])

    def test_enable_requires_a_four_digit_pin(self):
        self.reset()
        for bad in ("", "123", "12345", "abcd"):
            status, payload, _ = self.call("/api/kiosk/enable", "POST", {"pin": bad})
            self.assertEqual(status, 400, (bad, payload))
        self.assertFalse(self.store.get()["lock"]["enabled"])

    def test_config_write_cannot_enable_kiosk_without_a_pin(self):
        self.reset()
        cfg = self.store.get()
        # Clearing the hash is a filesystem-level act (a fresh install, or an
        # operator deleting it); the browser cannot do it, hence set_kiosk_secret.
        self.store.set_kiosk_secret("", "")
        status, payload, _ = self.call("/api/config", "PUT", {"lock": {"enabled": True}})
        self.assertEqual(status, 400, payload)
        self.assertIn("PIN", payload["error"])
        self.store.set_kiosk_secret(cfg["lock"]["pin_salt"], cfg["lock"]["pin_hash"])

    def test_config_write_cannot_set_or_clear_the_pin(self):
        self.enable_kiosk()
        cookie = self.unlock()
        status, payload, _ = self.call(
            "/api/config", "PUT", {"lock": {"pin_hash": "", "pin_salt": ""}}, cookie=cookie
        )
        self.assertEqual(status, 200, payload)
        self.assertTrue(self.store.get()["lock"]["pin_hash"])

    # -- the write gate ---------------------------------------------------
    def test_every_write_is_refused_without_the_pin(self):
        self.enable_kiosk()
        for path, method, body in (
            ("/api/config", "PUT", {"ui": {"view": "list"}}),
            ("/api/installs/180/uninstall", "POST", {}),
            ("/api/emulation/install", "POST", {"platform": "nes", "emulator": "retroarch"}),
            ("/api/bios/repair", "POST", {}),
            ("/api/updates", "DELETE", None),
        ):
            status, payload, _ = self.call(path, method, body)
            self.assertEqual(status, 403, (path, payload))
            self.assertTrue(payload.get("kiosk"))

    def test_streamed_uploads_are_refused_without_the_pin(self):
        """The two routes the handler streams run before `dispatch()`.

        A game upload and a BIOS upload are relayed straight to RomM without a
        JSON body, so the gate in `_api` never saw them: a cabinet could put a
        game in the library and queue a scan.  The refusal must come before the
        body is read, and the socket must close, or the browser keeps pushing a
        few hundred megabytes into a connection nobody is reading.
        """
        self.enable_kiosk()
        body = b"NES\x1a" + b"\x00" * 4092
        status, payload, headers = self.post_bytes(
            "/api/platforms/nes/upload?name=cabinet-1796881614.nes", body
        )
        self.assertEqual(status, 403, payload)
        self.assertTrue(payload.get("kiosk"), payload)
        self.assertEqual(
            (headers.get("Connection") or "").lower(), "close",
            "the body is still on the wire; the answer has to end the connection",
        )

        status, payload, headers = self.post_bytes(
            "/api/firmware/upload-stream?platform_id=15&name=scph1001.bin", body
        )
        self.assertEqual(status, 403, payload)
        self.assertTrue(payload.get("kiosk"), payload)
        self.assertEqual((headers.get("Connection") or "").lower(), "close")

    def test_a_streamed_upload_gets_through_once_the_pin_is_in(self):
        """The gate, not the route: the same request succeeds when unlocked."""
        self.enable_kiosk()
        cookie = self.unlock()
        body = b"NES\x1a" + b"\x00" * 4092
        status, payload, _ = self.post_bytes(
            "/api/platforms/nes/upload?name=cabinet-1796881614.nes", body, cookie=cookie
        )
        self.assertNotEqual(status, 403, payload)

    def test_launching_is_still_allowed(self):
        self.enable_kiosk()
        # 409 (not installed) is the route working; 403 is the kiosk refusing it.
        status, _payload, _ = self.call("/api/play", "POST", {"rom_id": 180})
        self.assertNotEqual(status, 403)

    def test_the_window_can_still_be_resized_on_a_cabinet(self):
        """F11 is not a settings write: the pin gate must not catch it.

        There is no window in this test (the API is served headless), so the
        answer is the 409 from the missing shell -- 403 would mean the kiosk
        refused a key that changes nothing.
        """
        self.enable_kiosk()
        status, payload, _ = self.call("/api/window/fullscreen", "POST", {})
        self.assertEqual(status, 409, payload)
        self.assertIn("browser", payload["error"])

    def test_unlock_then_write(self):
        self.enable_kiosk()
        self.assertEqual(self.call("/api/config", "PUT", {"ui": {"view": "list"}})[0], 403)
        cookie = self.unlock()
        status, payload, _ = self.call("/api/config", "PUT", {"ui": {"view": "list"}}, cookie=cookie)
        self.assertEqual(status, 200, payload)
        self.assertEqual(self.store.get()["ui"]["view"], "list")

    def test_wrong_pin_counts_and_then_locks(self):
        self.enable_kiosk()
        status, payload, _ = self.call("/api/kiosk/unlock", "POST", {"pin": "9999"})
        self.assertEqual(status, 401)
        self.assertEqual(payload["attempts"], 1)
        self.assertEqual(payload["attempts_left"], 2)
        for expected in (2, 3):
            status, payload, _ = self.call("/api/kiosk/unlock", "POST", {"pin": "9999"})
            self.assertEqual(status, 401)
            self.assertEqual(payload["attempts"], expected)
        status, payload, _ = self.call("/api/kiosk/unlock", "POST", {"pin": "9999"})
        self.assertEqual(status, 429)
        self.assertGreaterEqual(payload["retry_after"], 25)
        # The lock survives a correct PIN until it expires: that is the point of
        # persisting the counter.
        status, _payload, _ = self.call("/api/kiosk/unlock", "POST", {"pin": PIN})
        self.assertEqual(status, 429)

    def test_lockout_is_persisted_across_restarts(self):
        self.enable_kiosk()
        for _ in range(4):
            self.call("/api/kiosk/unlock", "POST", {"pin": "9999"})
        reloaded = ConfigStore()
        self.assertGreater(reloaded.get()["lock"]["locked_until"], 0)

    def test_disable_needs_the_pin_and_relocks_nothing(self):
        self.enable_kiosk()
        status, _payload, _ = self.call("/api/kiosk/disable", "POST", {"pin": "9999"})
        self.assertEqual(status, 401)
        self.assertTrue(self.store.get()["lock"]["enabled"])
        status, payload, _ = self.call("/api/kiosk/disable", "POST", {"pin": PIN})
        self.assertEqual(status, 200, payload)
        self.assertFalse(self.store.get()["lock"]["enabled"])
        self.assertEqual(self.call("/api/config", "PUT", {"ui": {"view": "grid"}})[0], 200)

    def test_enable_wrong_pin_returns_401_and_keeps_the_secret(self):
        self.enable_kiosk()
        status, payload, _ = self.call("/api/kiosk/disable", "POST", {"pin": PIN})
        self.assertEqual(status, 200, payload)
        before = dict(self.store.get()["lock"])
        self.assertFalse(before["enabled"])

        # "Enter the PIN to confirm" verifies the existing PIN; it must not
        # replace it with the confirmation attempt (#512).
        status, payload, _ = self.call("/api/kiosk/enable", "POST", {"pin": "0000"})
        self.assertEqual(status, 401, payload)
        self.assertEqual(payload["attempts"], 1)
        self.assertEqual(payload["attempts_left"], 2)
        self.assertEqual(payload["retry_after"], 0)
        self.assertIn("Wrong PIN", payload["error"])
        lock = self.store.get()["lock"]
        self.assertFalse(lock["enabled"])
        self.assertEqual(lock["failed_attempts"], 1)
        self.assertEqual(lock["pin_salt"], before["pin_salt"])
        self.assertEqual(lock["pin_hash"], before["pin_hash"])

        # The shared ladder advances on a second wrong enable attempt.
        status, payload, _ = self.call("/api/kiosk/enable", "POST", {"pin": "0000"})
        self.assertEqual(status, 401, payload)
        self.assertEqual(payload["attempts"], 2)
        self.assertEqual(self.store.get()["lock"]["failed_attempts"], 2)

        # The original PIN still unlocks, and a correct enable keeps it too.
        status, payload, _ = self.call("/api/kiosk/unlock", "POST", {"pin": PIN})
        self.assertEqual(status, 200, payload)
        self.assertEqual(self.store.get()["lock"]["failed_attempts"], 0)
        status, payload, _ = self.call("/api/kiosk/enable", "POST", {"pin": PIN})
        self.assertEqual(status, 200, payload)
        after = self.store.get()["lock"]
        self.assertTrue(after["enabled"])
        self.assertEqual(after["pin_salt"], before["pin_salt"])
        self.assertEqual(after["pin_hash"], before["pin_hash"])

    def test_enable_without_a_pin_stores_one_and_turns_it_on(self):
        self.reset()
        self.store.set_kiosk_secret("", "")
        self.app._cache_clear()
        status, payload, _ = self.call("/api/kiosk/enable", "POST", {"pin": PIN})
        self.assertEqual(status, 200, payload)
        lock = self.store.get()["lock"]
        self.assertTrue(lock["enabled"])
        self.assertTrue(pin_matches(PIN, lock["pin_salt"], lock["pin_hash"]))

    def test_forced_kiosk_cannot_be_switched_off(self):
        self.reset()
        self.app.kiosk_forced = True
        try:
            status, payload, _ = self.call("/api/config", "PUT", {"lock": {"enabled": False}})
            self.assertEqual(status, 403, payload)
            self.assertTrue(self.app.kiosk_enabled())
        finally:
            self.app.kiosk_forced = False

    # -- platform visibility ----------------------------------------------
    def test_hidden_platform_disappears_everywhere(self):
        self.reset()
        self.store.update({"platforms": {"hidden": ["nes"]}})
        self.app._cache_clear()

        status, payload, _ = self.call("/api/platforms")
        slugs = {p["fs_slug"] for p in payload["platforms"]}
        self.assertNotIn("nes", slugs)
        self.assertIn("switch", slugs)

        status, payload, _ = self.call("/api/roms?limit=50")
        self.assertTrue(payload["items"])
        self.assertTrue(all(rom["platform_fs_slug"] != "nes" for rom in payload["items"]))

        self.assertEqual(self.call("/api/roms/180")[0], 404)
        self.assertEqual(self.call("/api/play", "POST", {"rom_id": 180})[0], 404)

    def test_all_platforms_needs_the_operator_when_kiosk_is_on(self):
        self.reset()
        self.store.update({"platforms": {"hidden": ["nes"]}})
        self.app._cache_clear()
        # A desktop install has no stranger at the keyboard: the settings list
        # is ordinary.  A kiosk does, so the full list is behind the PIN.
        self.assertEqual(self.call("/api/platforms?all=1")[0], 200)

        self.enable_kiosk()
        self.store.update({"platforms": {"hidden": ["nes"]}})
        self.app._cache_clear()
        self.assertEqual(self.call("/api/platforms?all=1")[0], 403)
        cookie = self.unlock()
        status, payload, _ = self.call("/api/platforms?all=1", cookie=cookie)
        self.assertEqual(status, 200)
        by = {p["fs_slug"]: p for p in payload["platforms"]}
        self.assertTrue(by["nes"]["hidden"])
        self.assertFalse(by["switch"]["hidden"])

    def test_kiosk_allowlist_wins(self):
        self.enable_kiosk()
        self.store.update({"lock": {"platforms": ["switch"]}})
        self.app._cache_clear()
        status, payload, _ = self.call("/api/platforms")
        self.assertEqual([p["fs_slug"] for p in payload["platforms"]], ["switch"])
        self.assertEqual(self.call("/api/roms/180")[0], 404)

    def test_hidden_beats_allowlist(self):
        self.enable_kiosk()
        self.store.update({"lock": {"platforms": ["switch"]}, "platforms": {"hidden": ["switch"]}})
        self.app._cache_clear()
        status, payload, _ = self.call("/api/platforms")
        self.assertEqual(payload["platforms"], [])

    def test_hardware_suggestion_flags_heavy_platforms(self):
        self.reset()
        cookie = None
        self.store.update({"hardware": {"tier": "pi4"}})
        self.app._cache_clear()
        # `all=1` is the settings list; on a desktop install it needs no unlock.
        status, payload, _ = self.call("/api/platforms?all=1", cookie=cookie)
        self.assertEqual(status, 200, payload)
        by = {p["fs_slug"]: p for p in payload["platforms"]}
        self.assertEqual(by["nes"]["required_tier"], "pi4")
        self.assertFalse(by["nes"]["too_heavy"])
        self.assertEqual(by["switch"]["required_tier"], "desktop")
        self.assertTrue(by["switch"]["too_heavy"])

        self.store.update({"hardware": {"tier": "desktop"}})
        self.app._cache_clear()
        status, payload, _ = self.call("/api/platforms?all=1")
        by = {p["fs_slug"]: p for p in payload["platforms"]}
        self.assertFalse(by["switch"]["too_heavy"])

    def test_deep_links_still_work_on_a_cabinet(self):
        """RomM's Play button on a phone is how a game starts from elsewhere."""
        self.enable_kiosk()
        status, payload, _ = self.call(
            "/api/deeplink", "POST", {"url": "rommarcade://play?rom=180&name=1942"}
        )
        self.assertEqual(status, 200, payload)

    def test_idle_seconds_is_reported_and_clamped(self):
        self.enable_kiosk()
        status, payload, _ = self.call("/api/kiosk")
        self.assertEqual(payload["kiosk"]["idle_seconds"], 120)
        cookie = self.unlock()
        self.call("/api/config", "PUT", {"lock": {"idle_seconds": 99999}}, cookie=cookie)
        self.assertEqual(self.app.kiosk_idle_seconds(), 3600)
        self.call("/api/config", "PUT", {"lock": {"idle_seconds": 0}}, cookie=cookie)
        self.assertEqual(self.app.kiosk_idle_seconds(), 0)

    def test_status_reports_kiosk_and_hardware(self):
        self.enable_kiosk()
        status, payload, _ = self.call("/api/status")
        self.assertEqual(status, 200)
        self.assertTrue(payload["kiosk"]["enabled"])
        self.assertTrue(payload["kiosk"]["has_pin"])
        self.assertIn("tier", payload["hardware"])
        self.assertNotIn("pin_hash", payload["kiosk"])

    # -- the cabinet page --------------------------------------------------
    # Kiosk mode is a document, not a route in the app: a cabinet should never
    # parse the library, the settings or the download tray to start a game.
    def test_the_cabinet_page_is_served_at_its_own_path(self):
        for path in ("/kiosk", "/kiosk.html"):
            status, body = self.get_text(path)
            self.assertEqual(status, 200, path)
            # The cabinet has its own entry chunk; it must not pull the library
            # app chunk (routes, settings, tray) to start a game.
            self.assertIn("/assets/kiosk-", body, path)
            self.assertNotIn("/assets/app-", body, path)

    def test_the_cabinet_assets_exist(self):
        _, page = self.get_text("/kiosk")
        entry = re.search(r'src="([^"]*kiosk-[^"]*\.js)"', page)
        self.assertIsNotNone(entry)
        status, body = self.get_text(entry.group(1))
        self.assertEqual(status, 200)
        self.assertIn("data-kiosk-item", body)
        # It talks to the service directly, not through the old ES modules.
        self.assertNotIn("./api.js", body)
        css_links = re.findall(r'href="([^"]*\.css)"', page)
        self.assertTrue(css_links)
        styles = ""
        for href in css_links:
            status, body = self.get_text(href)
            self.assertEqual(status, 200, href)
            styles += body
        self.assertIn(".kiosk-tile", styles)

    def test_the_library_app_does_not_carry_the_cabinet_surface(self):
        _, page = self.get_text("/")
        entry = re.search(r'src="([^"]*app-[^"]*\.js)"', page)
        self.assertIsNotNone(entry)
        status, body = self.get_text(entry.group(1))
        self.assertEqual(status, 200)
        self.assertNotIn("data-kiosk-item", body)
        self.assertNotIn("kiosk-wall", body)
        # It does still know where a locked cabinet belongs.
        self.assertIn("/kiosk", body)

    def test_status_says_whether_an_operator_is_unlocked(self):
        self.enable_kiosk()
        status, payload, _ = self.call("/api/status")
        self.assertEqual(status, 200)
        self.assertFalse(payload["kiosk"]["authorized"])
        cookie = self.unlock()
        status, payload, _ = self.call("/api/status", cookie=cookie)
        self.assertEqual(status, 200)
        self.assertTrue(payload["kiosk"]["authorized"])


class PinPolicyTests(unittest.TestCase):
    def test_digits_only_and_exact_length(self):
        self.assertTrue(kiosk_policy.valid_pin("0000"))
        # A JSON client that sends the number instead of the string is being
        # read the same way, not silently accepted as something else.
        self.assertTrue(kiosk_policy.valid_pin(1234))
        for bad in ("", "123", "12345", "12a4", " 1234", None, 12345, 123):
            self.assertFalse(kiosk_policy.valid_pin(bad), bad)

    def test_hash_is_salted(self):
        first = kiosk_policy.hash_pin("1234")
        second = kiosk_policy.hash_pin("1234")
        self.assertNotEqual(first["pin_hash"], second["pin_hash"])
        self.assertTrue(kiosk_policy.pin_matches("1234", first["pin_salt"], first["pin_hash"]))

    def test_backoff_ladder(self):
        self.assertEqual(kiosk_policy.backoff_seconds(0), 0)
        self.assertEqual(kiosk_policy.backoff_seconds(3), 30)
        self.assertEqual(kiosk_policy.backoff_seconds(99), kiosk_policy.MAX_BACKOFF)

    def test_operator_session_expires(self):
        session = kiosk_policy.OperatorSession(unlock_minutes=1)
        token = session.grant()
        self.assertTrue(session.valid(token))
        session._tokens[token] = 0  # slide it into the past
        self.assertFalse(session.valid(token))
        self.assertFalse(session.valid(""))


if __name__ == "__main__":
    unittest.main()


class LockMigrationTests(unittest.TestCase):
    """A 0.20.x config keeps its lock, its PIN and its curated platform set.

    The three rows here are the ones a boot test hides: the boot row passes on a
    half-migrated writer, an empty allowlist reads as "show everything", and a
    `PUT` naming the new section is the only route-level exercise of the name.
    """

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="rommarcade-lock-migration-")
        self.path = os.path.join(self.tmp, "config.json")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write_v1(self, **kiosk: object) -> dict:
        """A config as 0.20.5 wrote it: version 1, section named `kiosk`."""
        secret = kiosk_policy.hash_pin(PIN)
        salt = secret["pin_salt"]
        digest = secret["pin_hash"]
        section = {
            "enabled": True,
            "pin_salt": salt,
            "pin_hash": digest,
            "pin_set_at": "2026-01-01T00:00:00Z",
            "failed_attempts": 0,
            "locked_until": 0,
            "unlock_minutes": 10,
            "idle_seconds": 120,
            "platforms": ["snes"],
        }
        section.update(kiosk)
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump({"version": 1, "kiosk": section}, handle)
        return section

    def test_a_lock_with_no_pin_does_not_refuse_writes(self):
        """A lock with no key cannot be enforced (#328).

        `_migrate` copies `kiosk.enabled` across and has no rule about
        `pin_hash`, so a v1 file that was enabled before its PIN was written
        arrives enabled and keyless.  The gate used to refuse every write and
        answer "Enter the PIN in Settings" — on a home where Settings has no
        PIN to enter, and which #328 now renders as a cabinet.
        """
        store = ConfigStore(self.path)
        store.update({"lock": {"enabled": True}})
        app = App(store)
        self.assertTrue(app.kiosk_enabled())
        self.assertFalse(app.kiosk_has_pin())
        self.assertTrue(app.writes_allowed(None))
        status, _headers, payload = app.dispatch(
            "PUT", "/api/config", {}, {"ui": {"theme": "dark"}}, {}
        )
        self.assertEqual(status, 200, payload)
        # And the session fact stays false: `authorized` is "a person unlocked
        # this", not "this request may write".  Publishing the gate here made a
        # keyless home report a session that was never created, which is also
        # what told the idle timer an operator was present.
        self.assertFalse(app.kiosk_session(None))
        status, _headers, payload = app.dispatch("GET", "/api/status", {}, None, {})
        self.assertEqual(status, 200)
        # The status payload carries the session under `lock`; there is no
        # top-level copy, so the row reads the field the client reads.
        self.assertFalse(payload["lock"]["authorized"])
        # And leaving works without a PIN to enter (#333): it mints the session
        # the person is entitled to rather than disabling Big Picture, so the
        # mode survives and the desktop still renders.
        status, headers, payload = app.dispatch("POST", "/api/kiosk/unlock", {}, {"pin": ""}, {})
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["lock"]["authorized"])
        # The session arrives as the cookie the browser would keep, which is
        # what the client sends back on the next request.
        token = headers["Set-Cookie"].split(";")[0].split("=", 1)[1]
        self.assertTrue(app.kiosk_session(token))
        # The shell reads `authorized` from the status payload, sent with the
        # cookie the unlock just handed out.
        status, _headers, payload = app.dispatch(
            "GET", "/api/status", {}, None, {"Cookie": f"ra_operator={token}"}
        )
        self.assertTrue(payload["lock"]["authorized"], "the session reaches the shell")
        self.assertTrue(app.kiosk_enabled(), "leaving must not turn Big Picture off")

    def test_an_old_config_boots_locked_with_the_same_pin(self):
        old = self._write_v1()
        store = ConfigStore(self.path)
        store.load()
        lock = store.get()["lock"]
        self.assertNotIn("kiosk", store.get())
        self.assertEqual(store.get()["version"], 2)
        self.assertTrue(lock["enabled"])
        self.assertEqual(lock["pin_salt"], old["pin_salt"])
        self.assertEqual(lock["pin_hash"], old["pin_hash"])
        self.assertTrue(pin_matches(PIN, lock["pin_salt"], lock["pin_hash"]))
        self.assertFalse(pin_matches("9999", lock["pin_salt"], lock["pin_hash"]))

    def test_a_curated_allowlist_survives_non_empty(self):
        self._write_v1()
        store = ConfigStore(self.path)
        store.load()
        app = App(store)
        hidden, allow = app.visibility_sets()
        # Not `assertEqual(allow, {"snes"})`: an empty allowlist means
        # "everything", so the empty case has to fail on its own terms.
        self.assertTrue(allow, "an empty allowlist shows the whole library")
        self.assertEqual(allow, {"snes"})
        self.assertTrue(app.platform_visible("snes"))
        self.assertFalse(app.platform_visible("switch"))

    def test_a_config_put_naming_the_new_section_cannot_touch_the_pin(self):
        old = self._write_v1()
        store = ConfigStore(self.path)
        store.load()
        app = App(store)
        app.config.update({"bigpicture": {"pin_hash": "ATTACKER", "pin_salt": "S", "enabled": True}})
        self.assertEqual(store.get()["lock"]["pin_hash"], old["pin_hash"])
        self.assertEqual(store.get()["lock"]["pin_salt"], old["pin_salt"])
        # And on the section the lock actually lives in.
        app.config.update({"lock": {"pin_hash": "ATTACKER", "platforms": ["all"]}})
        self.assertEqual(store.get()["lock"]["pin_hash"], old["pin_hash"])
        self.assertEqual(store.get()["lock"]["platforms"], ["all"])

    def test_a_wrong_pin_moves_the_counter_and_locks_out(self):
        self._write_v1()
        store = ConfigStore(self.path)
        store.load()
        app = App(store)
        with self.assertRaises(Exception):
            app.kiosk_unlock("9999")
        lock = store.get()["lock"]
        self.assertEqual(lock["failed_attempts"], 1)
        # The counter has to live in the section the reader consults; a writer
        # left on the old key increments nowhere and the backoff never engages.
        for attempt in range(2, 4):
            with self.assertRaises(Exception):
                app.kiosk_unlock("9998")
            lock = store.get()["lock"]
            self.assertEqual(lock["failed_attempts"], attempt)
        self.assertGreater(lock["locked_until"], 0)
        # Let the backoff expire rather than sleeping 30 s.
        store.update({"lock": {"locked_until": 0}})
        app.kiosk_unlock(PIN)
        lock = store.get()["lock"]
        self.assertEqual(lock["failed_attempts"], 0)
        self.assertEqual(lock["locked_until"], 0)

    def test_a_cached_client_sending_the_old_section_still_saves_the_allowlist(self):
        self._write_v1()
        store = ConfigStore(self.path)
        store.load()
        app = App(store)
        token = app.kiosk_unlock(PIN)["token"]
        status, _headers, _payload = app.dispatch(
            "PUT", "/api/config", {}, {"kiosk": {"platforms": ["nes"]}},
            {"Cookie": f"ra_operator={token}"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(store.get()["lock"]["platforms"], ["nes"])
        self.assertNotIn("kiosk", store.get())

    def test_a_downgrade_still_finds_a_locked_cabinet_and_its_backoff(self):
        """The mirror is what protects a rollback, and it has to carry the counter."""
        secret = kiosk_policy.hash_pin(PIN)
        store = ConfigStore(self.path)
        # The PIN can only arrive through the endpoint path, by design.
        store.set_kiosk_secret(secret["pin_salt"], secret["pin_hash"])
        store.update({"lock": {
            "enabled": True, "platforms": ["snes"],
            "failed_attempts": 3, "locked_until": 9_999_999_999,
        }})
        on_disk = json.load(open(self.path, encoding="utf-8"))
        legacy = on_disk["kiosk"]
        # Every field, not the three a person remembers: a rollback that clears
        # the counter hands back a 4-digit PIN rate-limited by nothing.
        self.assertEqual(set(legacy), set(ConfigStore(self.path).get()["lock"]))
        self.assertTrue(legacy["enabled"])
        self.assertEqual(legacy["pin_hash"], secret["pin_hash"])
        self.assertEqual(legacy["platforms"], ["snes"])
        self.assertEqual(legacy["failed_attempts"], 3)
        self.assertEqual(legacy["locked_until"], 9_999_999_999)

    def test_a_re_upgrade_does_not_let_a_downgrades_defaults_unlock_the_cabinet(self):
        """Round trip: 0.20.6 -> 0.20.5 (writes its defaults) -> 0.20.6."""
        secret = kiosk_policy.hash_pin(PIN)
        store = ConfigStore(self.path)
        store.set_kiosk_secret(secret["pin_salt"], secret["pin_hash"])
        store.update({"lock": {"enabled": True, "platforms": ["snes"]}})
        # A downgrade that did not honour the mirror writes its own defaults beside it.
        on_disk = json.load(open(self.path, encoding="utf-8"))
        on_disk["kiosk"] = {"enabled": False, "pin_hash": "", "pin_salt": "", "platforms": [],
                            "failed_attempts": 0, "locked_until": 0}
        json.dump(on_disk, open(self.path, "w", encoding="utf-8"))
        store = ConfigStore(self.path)
        store.load()
        lock = store.get()["lock"]
        self.assertTrue(lock["enabled"], "the re-upgrade ratified an unlock")
        self.assertEqual(lock["platforms"], ["snes"])
        self.assertTrue(pin_matches(PIN, lock["pin_salt"], lock["pin_hash"]))


class HandoverAliasTests(unittest.TestCase):
    """An older bundle against the renamed server still sees its allowlist.

    The cabinet reads its scope from the status payload, so a missing key is not
    a 404 — it is an empty allowlist, and an empty allowlist shows everything.
    """

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="rommarcade-alias-")
        self.path = os.path.join(self.tmp, "config.json")
        secret = kiosk_policy.hash_pin(PIN)
        self.store = ConfigStore(self.path)
        self.store.set_kiosk_secret(secret["pin_salt"], secret["pin_hash"])
        self.store.update({"lock": {"enabled": True, "platforms": ["snes"]}})
        self.app = App(self.store)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _call(self, method, path, body=None, cookie=None):
        headers = {"Cookie": cookie} if cookie else {}
        return self.app.dispatch(method, path, {}, body or {}, headers)

    def test_the_old_status_key_still_carries_a_non_empty_allowlist(self):
        status, _headers, payload = self._call("GET", "/api/status")
        self.assertEqual(status, 200)
        for name in ("kiosk", "lock"):
            section = payload[name]
            # assertTrue first: an empty allowlist is a pass in any set comparison.
            self.assertTrue(section["platforms"], f"{name}.platforms empty on a curated cabinet")
            self.assertEqual(section["platforms"], ["snes"])
            self.assertTrue(section["enabled"])

    def test_the_old_403_flag_still_asks_for_the_pin(self):
        sentinel = object()
        with self.assertRaises(Exception) as caught:
            self.app.refuse_kiosk_write("PUT", "/api/config", sentinel)
        payload = caught.exception.payload()
        self.assertEqual(caught.exception.status, 403)
        # `ApiError` reads `kiosk`, which a bundle in hand mid-update relies on;
        # the sentence names the screen the person is actually on, because the
        # gate is desktop-only. `lock` is the session object everywhere else.
        self.assertTrue(payload["kiosk"])
        self.assertIn("Settings", payload["error"])
        self.assertNotIn("lock", payload)
        self.assertNotIn("pinRequired", payload)

    def test_the_renamed_route_family_opens_the_same_door(self):
        status, headers, _payload = self._call("POST", "/api/lock/unlock", {"pin": PIN})
        self.assertEqual(status, 200)
        cookie = headers.get("Set-Cookie", "").split(";")[0]
        self.assertTrue(cookie.startswith("ra_operator="))
        status, _headers, payload = self._call("GET", "/api/status", cookie=cookie)
        self.assertTrue(payload["lock"]["authorized"])

    def test_masked_config_carries_both_names_with_the_same_allowlist(self):
        masked = self.store.masked()
        self.assertEqual(masked["lock"]["platforms"], ["snes"])
        self.assertEqual(masked["kiosk"]["platforms"], ["snes"])
        self.assertTrue(masked["kiosk"]["has_pin"])
        self.assertNotIn("pin_hash", masked["kiosk"])


class RenameSurfacesTests(unittest.TestCase):
    """The renamed screen: one page at two URLs, and no wildcard route family."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="rommarcade-rename-")
        self.store = ConfigStore(os.path.join(self.tmp, "config.json"))
        self.app = App(self.store)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_both_page_urls_serve_the_cabinet(self):
        for path in ("/kiosk", "/bigpicture"):
            status, headers, body = self.app.dispatch("GET", path, {}, None)
            self.assertEqual(status, 200, path)
            self.assertIn("text/html", headers.get("Content-Type", ""), path)

    def test_a_path_that_only_shares_the_prefix_is_a_404_not_a_pin_request(self):
        # `/api/locks` is not the lock's route family, and an error that asks
        # for a PIN names the wrong cause (#278).
        status, _headers, payload = self.app.dispatch("POST", "/api/locks", {}, {})
        self.assertEqual(status, 404, payload)
        self.assertNotIn("PIN", str(payload.get("error", "")))


class LockAnswerTests(unittest.TestCase):
    """Each side of the lock answers with the fact its own call produced.

    Reading a cache instead means a failed status refresh decides whether the
    cabinet believes it is locked — the cache read #292 removed from the lock
    direction, and the same one on the unlock side (#294).
    """

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="rommarcade-lock-answer-")
        self.store = ConfigStore(os.path.join(self.tmp, "config.json"))
        secret = kiosk_policy.hash_pin(PIN)
        self.store.set_kiosk_secret(secret["pin_salt"], secret["pin_hash"])
        self.store.update({"lock": {"enabled": True, "platforms": ["snes"]}})
        self.app = App(self.store)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_unlock_answers_with_the_session_it_granted(self):
        status, headers, payload = self.app.dispatch("POST", "/api/kiosk/unlock", {}, {"pin": PIN})
        self.assertEqual(status, 200)
        self.assertTrue(payload["lock"]["authorized"])
        self.assertTrue(payload["kiosk"]["authorized"])
        self.assertGreater(payload["expires_in"], 0)
        cookie = headers.get("Set-Cookie", "")
        self.assertIn("ra_operator=", cookie)

    def test_lock_answers_with_the_revocation(self):
        _status, headers, _payload = self.app.dispatch("POST", "/api/kiosk/unlock", {}, {"pin": PIN})
        cookie = headers.get("Set-Cookie", "").split(";")[0]
        status, _headers, payload = self.app.dispatch(
            "POST", "/api/kiosk/lock", {}, {}, {"Cookie": cookie},
        )
        self.assertEqual(status, 200)
        self.assertFalse(payload["lock"]["authorized"])
        self.assertFalse(payload["kiosk"]["authorized"])

    def test_a_wrong_pin_answers_nothing_about_a_session(self):
        status, _headers, payload = self.app.dispatch("POST", "/api/kiosk/unlock", {}, {"pin": "9999"})
        self.assertEqual(status, 401)
        # A refusal must not carry a session fact at all: `authorized: false`
        # here would be read as an answer about the lock rather than a failure.
        self.assertNotIn("authorized", payload)


class OperatorWindowTests(unittest.TestCase):
    """`PUT /api/config` applies a lowered `unlock_minutes` in the same request.

    The setting was live but tightening it only reached the next operator
    write: an existing token kept its grant and `touch()` slid it onto the new
    window afterwards.  Lowering now revokes every live token, raising leaves
    them alone, and the save answers the lock state it produced so the card
    can paint the result without a second read (#291).
    """

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="rommarcade-window-")
        self.store = ConfigStore(os.path.join(self.tmp, "config.json"))
        secret = kiosk_policy.hash_pin(PIN)
        self.store.set_kiosk_secret(secret["pin_salt"], secret["pin_hash"])
        self.store.update({"lock": {"enabled": True, "unlock_minutes": 10}})
        self.app = App(self.store)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _unlock(self) -> str:
        status, headers, payload = self.app.dispatch("POST", "/api/kiosk/unlock", {}, {"pin": PIN})
        self.assertEqual(status, 200, payload)
        return headers.get("Set-Cookie", "").split(";")[0]

    def _put(self, body, cookie):
        return self.app.dispatch("PUT", "/api/config", {}, body, {"Cookie": cookie})

    def test_lowering_the_window_revokes_every_live_token_in_the_same_save(self):
        first = self._unlock()
        second = self._unlock()
        status, _headers, payload = self._put({"lock": {"unlock_minutes": 3}}, first)
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["lock"]["unlock_minutes"], 3)
        self.assertFalse(payload["lock"]["authorized"])
        self.assertFalse(payload["kiosk"]["authorized"])
        self.assertEqual(self.app.operator.window, 180)
        # Every token, not only the one that sent the save, and the next write
        # is refused rather than sliding on the old grant.
        for cookie in (first, second):
            status, _headers, payload = self._put({"lock": {"idle_seconds": 5}}, cookie)
            self.assertEqual(status, 403, payload)
        self.assertEqual(self.app.kiosk_config().get("idle_seconds"), 120)

    def test_raising_the_window_keeps_the_live_token_valid(self):
        cookie = self._unlock()
        status, _headers, payload = self._put({"lock": {"unlock_minutes": 30}}, cookie)
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["lock"]["authorized"])
        self.assertTrue(payload["kiosk"]["authorized"])
        self.assertEqual(self.app.operator.window, 1800)
        status, _headers, payload = self._put({"lock": {"idle_seconds": 5}}, cookie)
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["lock"]["authorized"])

    def test_a_save_that_leaves_the_window_alone_keeps_the_live_token(self):
        cookie = self._unlock()
        status, _headers, payload = self._put({"lock": {"idle_seconds": 5}}, cookie)
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["lock"]["authorized"])
        self.assertEqual(self.app.kiosk_config().get("idle_seconds"), 5)

    def test_a_save_answers_the_lock_state_it_produced(self):
        cookie = self._unlock()
        status, _headers, payload = self._put({"lock": {"idle_seconds": 30}}, cookie)
        self.assertEqual(status, 200, payload)
        lock = payload["lock"]
        self.assertTrue(lock["enabled"])
        self.assertEqual(lock["idle_seconds"], 30)
        self.assertEqual(lock["unlock_minutes"], 10)
        self.assertTrue(lock["authorized"])
        # A clamped write still reports what was stored: 99999 -> 3600.
        status, _headers, payload = self._put({"lock": {"idle_seconds": 99999}}, cookie)
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["lock"]["idle_seconds"], 3600)


class RefusalWordTests(unittest.TestCase):
    """One lock, one set of sentences, composed beside the numbers.

    Rows three and four differ by their first word on purpose: the attempt that
    starts a lockout is still a failed attempt, and the next one is not.
    """

    def test_the_wait_is_whole_human_and_rounded_up(self):
        table = {
            1: "1 second",
            30: "30 seconds",
            59: "59 seconds",
            60: "1 minute",
            61: "2 minutes",
            90: "2 minutes",
            120: "2 minutes",
        }
        for seconds, expected in table.items():
            self.assertEqual(kiosk_policy.human_wait(seconds), expected, seconds)

    def test_a_wait_of_zero_has_no_sentence(self):
        # "Wait 0 seconds" is the sentence contradicting the number.
        with self.assertRaises(ValueError):
            kiosk_policy.human_wait(0)

    def test_the_four_rows(self):
        self.assertEqual(kiosk_policy.refusal_sentence(2, 0), "Wrong PIN. 2 tries left.")
        self.assertEqual(kiosk_policy.refusal_sentence(1, 0), "Wrong PIN. 1 try left.")
        self.assertEqual(
            kiosk_policy.refusal_sentence(0, 30),
            "Wrong PIN. Wait 30 seconds before trying again.",
        )
        self.assertEqual(
            kiosk_policy.refusal_sentence(None, 30),
            "Too many tries. Wait 30 seconds before trying again.",
        )


class RefusalWireTests(unittest.TestCase):
    """The ladder as the wire sends it: 2, 1, 0+wait, then no count at all."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="rommarcade-refusal-")
        self.store = ConfigStore(os.path.join(self.tmp, "config.json"))
        secret = kiosk_policy.hash_pin(PIN)
        self.store.set_kiosk_secret(secret["pin_salt"], secret["pin_hash"])
        self.store.update({"lock": {"enabled": True}})
        self.app = App(self.store)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_the_attempt_that_starts_the_lockout_says_so(self):
        status, _headers, first = self.app.dispatch("POST", "/api/kiosk/unlock", {}, {"pin": "9999"})
        self.assertEqual(status, 401)
        self.assertEqual(first["error"], "Wrong PIN. 2 tries left.")
        self.assertEqual(first["retry_after"], 0)

        status, _headers, second = self.app.dispatch("POST", "/api/kiosk/unlock", {}, {"pin": "9999"})
        self.assertEqual(second["error"], "Wrong PIN. 1 try left.")

        status, _headers, third = self.app.dispatch("POST", "/api/kiosk/unlock", {}, {"pin": "9999"})
        self.assertEqual(status, 401)
        # The row that used to say "try again" while the field was about to die.
        # No count: `0` would read as "a fresh three are coming", and they are not.
        self.assertNotIn("attempts_left", third)
        self.assertGreater(third["retry_after"], 0)
        self.assertTrue(third["error"].startswith("Wrong PIN. Wait "), third["error"])
        self.assertIn("before trying again.", third["error"])

        # ...and the correct PIN is now a lockout body with no count at all.
        status, _headers, locked = self.app.dispatch("POST", "/api/kiosk/unlock", {}, {"pin": PIN})
        self.assertEqual(status, 429)
        self.assertNotIn("attempts_left", locked)
        self.assertTrue(locked["error"].startswith("Too many tries. Wait "), locked["error"])


class WaitClampTests(unittest.TestCase):
    """The countdown is clamped, because its number can come from a clock.

    `backoff_seconds()` tops out at 1800; the 429 path reads a persisted wall
    clock instead, so a dead CMOS battery or a hand-edited config could ask for
    ten thousand years on the one screen whose only remedy is that sentence.
    """

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="rommarcade-wait-")
        self.store = ConfigStore(os.path.join(self.tmp, "config.json"))
        secret = kiosk_policy.hash_pin(PIN)
        self.store.set_kiosk_secret(secret["pin_salt"], secret["pin_hash"])
        self.store.update({"lock": {"enabled": True}})
        self.app = App(self.store)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _lock_until(self, stamp: float) -> dict:
        self.store.update({"lock": {"locked_until": stamp, "failed_attempts": 3}})
        status, _headers, payload = self.app.dispatch("POST", "/api/kiosk/unlock", {}, {"pin": PIN})
        self.assertEqual(status, 429)
        self.assertNotIn("attempts_left", payload)
        return payload

    def test_a_stamp_a_year_ahead_is_repaired_not_refused(self):
        # Clamping the sentence only turns a visible absurdity into an invisible
        # permanent lockout: the 429 returns before any PIN is checked, so the
        # stamp would refuse every attempt forever, politely.
        self.store.update({"lock": {"locked_until": time.time() + 365 * 86400, "failed_attempts": 3}})
        status, _headers, payload = self.app.dispatch("POST", "/api/kiosk/unlock", {}, {"pin": PIN})
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["lock"]["authorized"])
        lock = self.store.get()["lock"]
        self.assertEqual(lock["locked_until"], 0)

    def test_a_repaired_stamp_makes_the_next_miss_the_longest_wait(self):
        # The counter stays at the cap through the repair, so a wrong PIN after
        # it costs thirty minutes rather than a fresh three guesses.  (A correct
        # PIN resets it, which is the one legitimate reset.)
        self.store.update({"lock": {"locked_until": time.time() + 365 * 86400, "failed_attempts": 3}})
        status, _headers, payload = self.app.dispatch("POST", "/api/kiosk/unlock", {}, {"pin": "9999"})
        self.assertEqual(status, 401, payload)
        self.assertEqual(payload["retry_after"], kiosk_policy.MAX_BACKOFF)
        self.assertNotIn("attempts_left", payload)

    def test_a_plausible_wait_is_untouched(self):
        payload = self._lock_until(time.time() + 30)
        self.assertGreater(payload["retry_after"], 0)
        self.assertLessEqual(payload["retry_after"], 31)
        self.assertTrue(payload["error"].startswith("Too many tries. Wait "))


class WhatsNewBootTests(unittest.TestCase):
    """The card's trigger is a boot fact, not a dismissal.

    A cabinet never draws the card, so a dismissal-only write leaves its stored
    version stale and shows the changelog weeks later, when the operator turns
    Big Picture off (#311).
    """

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="rommarcade-whatsnew-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _boot(self, stored: str) -> App:
        store = ConfigStore(os.path.join(self.tmp, "config.json"))
        if stored:
            store.update({"ui": {"last_seen_version": stored}})
        return App(store)

    def test_a_fresh_install_has_nothing_to_announce(self):
        app = self._boot("")
        self.assertEqual(app.previous_version, "")   # no previous version at all
        self.assertEqual(app.config.get()["ui"]["last_seen_version"], app_version)

    def test_an_upgrade_remembers_what_it_found_and_records_the_new_one(self):
        app = self._boot("0.20.5")
        self.assertEqual(app.previous_version, "0.20.5")
        self.assertEqual(app.config.get()["ui"]["last_seen_version"], app_version)

    def test_a_version_one_home_from_the_previous_release_has_a_previous_version(self):
        """The row that seeds nothing, which is what hid the defect (#323).

        A real 0.20.5 config cannot contain `ui.last_seen_version` — the field
        did not exist — so a row that writes it into the fixture passes while
        every actual 0.20.5 home boots as a fresh install and never draws the
        card.  Here the file is written by hand in the 0.20.x shape.
        """
        path = os.path.join(self.tmp, "legacy.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(
                {
                    "version": 1,
                    "kiosk": {"enabled": True, "platforms": ["snes"], "idle_minutes": 2},
                },
                handle,
            )
        app = App(ConfigStore(path))
        self.assertTrue(app.previous_version, "a v1 home is not a fresh install")
        self.assertEqual(app.previous_version, "0.20.5")
        # The card's delta rule compares this value against a release, so it has
        # to parse as a version: a marker like "<0.20.6" turns the first
        # component into NaN and selects no entries, which is the defect this
        # row exists for (#324).
        parts = app.previous_version.split(".")
        self.assertTrue(all(part.isdigit() for part in parts), app.previous_version)
        self.assertNotEqual(app.previous_version, app_version)
        status, _headers, payload = app.dispatch("GET", "/api/status", {}, None, {})
        self.assertEqual(payload["previous_version"], app.previous_version)

    def test_the_same_version_writes_nothing_new(self):
        app = self._boot(app_version)
        self.assertEqual(app.previous_version, app_version)
        self.assertEqual(app.config.get()["ui"]["last_seen_version"], app_version)

    def test_a_cabinet_that_never_dismisses_still_records_the_version(self):
        # Boot records it whether or not a card is ever drawn, which is the
        # whole point: leaving Big Picture must not surface an old changelog.
        store = ConfigStore(os.path.join(self.tmp, "config2.json"))
        store.update({"ui": {"last_seen_version": "0.20.5"}, "lock": {"enabled": True}})
        app = App(store)
        self.assertEqual(app.config.get()["ui"]["last_seen_version"], app_version)
        status, _headers, payload = app.dispatch("GET", "/api/status", {}, None, {})
        self.assertEqual(payload["previous_version"], "0.20.5")
