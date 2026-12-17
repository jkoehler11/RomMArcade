"""Another web page cannot drive the local service.

The service is plain HTTP on the user's machine, and any page in their browser
can send it requests.  Before this guard, a cross-site `text/plain` POST was
parsed as JSON and acted on, a `PUT /api/config` under a rebound domain name
rewrote config.json (including the path `highscores` runs as a program), and
every answer carried `Access-Control-Allow-Origin: *`, so any page could read
the library and settings.
"""

from __future__ import annotations

import http.client
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from rommarcade import request_guard  # noqa: E402
from rommarcade.config import ConfigStore, default_config  # noqa: E402
from rommarcade.server import App, Handler, Server  # noqa: E402


class HostTests(unittest.TestCase):
    def test_addresses_that_mean_this_machine_are_allowed(self):
        for host in ("127.0.0.1:8790", "localhost:8790", "LOCALHOST", "[::1]:8790",
                     "192.168.1.20:8790", "10.0.0.5", "app.localhost:5173", None, ""):
            with self.subTest(host=host):
                self.assertTrue(request_guard.host_allowed(host))

    def test_a_foreign_name_is_refused(self):
        # What the browser sends after a rebinding attack.
        for host in ("evil.example:8790", "evil.example", "127.0.0.1.nip.io:8790",
                     "localhost.evil.example:8790", "[evil]:8790"):
            with self.subTest(host=host):
                self.assertFalse(request_guard.host_allowed(host))

    def test_listed_names_are_allowed(self):
        self.assertTrue(request_guard.host_allowed("Arcade.Home.Arpa.:8790", ["arcade.home.arpa"]))
        self.assertFalse(request_guard.host_allowed("other.home.arpa:8790", ["arcade.home.arpa"]))

    def test_this_computers_own_name_is_a_local_name(self):
        with mock.patch("socket.gethostname", return_value="MyDeck.lan"):
            names = request_guard.local_names("0.0.0.0")
        self.assertTrue({"mydeck.lan", "mydeck", "mydeck.local"} <= names)
        self.assertNotIn("0.0.0.0", names)


class OriginTests(unittest.TestCase):
    def test_a_program_without_origin_is_allowed(self):
        self.assertTrue(request_guard.origin_allowed(None, "127.0.0.1:8790"))

    def test_the_apps_own_page_is_allowed(self):
        cases = [
            ("http://127.0.0.1:8790", "127.0.0.1:8790"),
            ("http://localhost:5173", "localhost:5173"),  # the Vite dev proxy keeps Host
            ("http://[::1]:8790", "[::1]:8790"),
            ("http://mydeck.local", "mydeck.local"),
            ("http://mydeck.local:80", "mydeck.local"),
        ]
        for origin, host in cases:
            with self.subTest(origin=origin):
                self.assertTrue(request_guard.origin_allowed(origin, host))

    def test_another_page_is_refused(self):
        cases = [
            ("https://evil.example", "127.0.0.1:8790"),
            ("http://127.0.0.1:9999", "127.0.0.1:8790"),  # another local app
            ("http://localhost:8790", "127.0.0.1:8790"),
            ("null", "127.0.0.1:8790"),
            ("", "127.0.0.1:8790"),
            ("tauri://localhost", "127.0.0.1:8790"),
            ("http://127.0.0.1:8790", None),
        ]
        for origin, host in cases:
            with self.subTest(origin=origin, host=host):
                self.assertFalse(request_guard.origin_allowed(origin, host))


class ContentTypeTests(unittest.TestCase):
    def test_types_a_page_can_send_without_a_preflight(self):
        for value in ("text/plain", "text/plain;charset=UTF-8", "Application/X-WWW-Form-Urlencoded",
                      "multipart/form-data; boundary=x"):
            with self.subTest(value=value):
                self.assertTrue(request_guard.simple_content_type(value))
        for value in ("application/json", "application/json; charset=utf-8", "", None,
                      "application/octet-stream"):
            with self.subTest(value=value):
                self.assertFalse(request_guard.simple_content_type(value))


class DefaultBindTests(unittest.TestCase):
    def test_a_new_config_listens_on_loopback_only(self):
        self.assertEqual(default_config()["web"]["bind"], "127.0.0.1")
        self.assertTrue(request_guard.is_loopback("127.0.0.1"))
        self.assertTrue(request_guard.is_loopback("localhost"))
        self.assertTrue(request_guard.is_loopback("::1"))
        self.assertFalse(request_guard.is_loopback("0.0.0.0"))
        self.assertFalse(request_guard.is_loopback("192.168.1.20"))


class ServiceTests(unittest.TestCase):
    """The guard on a real listening service, not just the predicates."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="rommarcade-guard-")
        cls._env = {key: os.environ.get(key) for key in ("ROMARCADE_HOME",)}
        os.environ["ROMARCADE_HOME"] = os.path.join(cls.tmp, "home")
        cls.config_path = os.path.join(cls.tmp, "config.json")
        cls.store = ConfigStore(cls.config_path)
        cls.app = App(cls.store)
        cls.httpd = Server(("127.0.0.1", 0), Handler, cls.app)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.app.downloads.shutdown()
        shutil.rmtree(cls.tmp, ignore_errors=True)
        for key, value in cls._env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            # skip_host so a test can send the Host a rebound page would.
            conn.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
            sent = {"Host": f"127.0.0.1:{self.port}", **(headers or {})}
            for key, value in sent.items():
                if value is not None:
                    conn.putheader(key, value)
            data = body.encode() if isinstance(body, str) else body
            if data is not None:
                conn.putheader("Content-Length", str(len(data)))
            conn.endheaders(data)
            response = conn.getresponse()
            raw = response.read()
            try:
                payload = json.loads(raw) if raw else None
            except ValueError:
                payload = raw  # a static page
            return response.status, dict(response.getheaders()), payload
        finally:
            conn.close()

    def saved_decoder(self):
        with open(self.config_path, encoding="utf-8") as handle:
            return (json.load(handle).get("highscores") or {}).get("decoder")

    def test_the_apps_own_requests_are_answered(self):
        status, headers, payload = self.request("GET", "/api/config")
        self.assertEqual(status, 200)
        self.assertIn("config", payload)
        status, _, _ = self.request(
            "PUT", "/api/config", json.dumps({"highscores": {"decoder": "/own/window"}}),
            {"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{self.port}"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(self.saved_decoder(), "/own/window")

    def test_no_answer_tells_other_pages_they_may_read_it(self):
        _, headers, _ = self.request("GET", "/api/config")
        self.assertNotIn("Access-Control-Allow-Origin", headers)
        _, headers, _ = self.request("GET", "/")
        self.assertNotIn("Access-Control-Allow-Origin", headers)

    def test_a_rebound_domain_is_refused_and_writes_nothing(self):
        before = os.path.exists(self.config_path) and self.saved_decoder()
        status, _, payload = self.request(
            "PUT", "/api/config", json.dumps({"highscores": {"decoder": "/attacker/tool"}}),
            {"Host": f"evil.example:{self.port}", "Origin": f"http://evil.example:{self.port}",
             "Content-Type": "application/json"},
        )
        self.assertEqual(status, 403)
        self.assertEqual(payload["code"], "forbidden_host")
        self.assertEqual(os.path.exists(self.config_path) and self.saved_decoder(), before)
        status, _, payload = self.request("GET", "/api/config", headers={"Host": f"evil.example:{self.port}"})
        self.assertEqual(status, 403)

    def test_a_cross_site_post_is_refused_before_it_runs(self):
        with mock.patch.object(App, "_test_server", side_effect=AssertionError("must not run")):
            status, _, payload = self.request(
                "POST", "/api/config/test", json.dumps({"url": "http://10.0.0.1:1"}),
                {"Origin": "https://evil.example", "Content-Type": "text/plain;charset=UTF-8"},
            )
        self.assertEqual(status, 403)
        self.assertEqual(payload["code"], "forbidden_origin")

    def test_a_streamed_upload_from_another_page_is_refused(self):
        status, _, payload = self.request(
            "POST", "/api/platforms/nes/upload?name=x.nes", b"\x00" * 64,
            {"Origin": "https://evil.example", "Content-Type": "multipart/form-data; boundary=x"},
        )
        self.assertEqual(status, 403)
        self.assertEqual(payload["code"], "forbidden_origin")

    def test_a_simple_body_without_origin_is_refused_on_json_routes(self):
        # An old browser that leaves Origin out still cannot post a form.
        with mock.patch.object(App, "_test_server", side_effect=AssertionError("must not run")):
            status, _, payload = self.request(
                "POST", "/api/config/test", json.dumps({"url": "http://10.0.0.1:1"}),
                {"Content-Type": "text/plain"},
            )
        self.assertEqual(status, 403)
        self.assertEqual(payload["code"], "forbidden_content_type")

    def test_a_program_without_origin_or_content_type_is_answered(self):
        # The rommarcade:// handler and the CLI post JSON with no Origin.
        with mock.patch.object(App, "_test_server", return_value={"ok": True}):
            status, _, payload = self.request(
                "POST", "/api/config/test", json.dumps({"url": "http://10.0.0.1:1"}),
                {"Content-Type": "application/json"},
            )
            self.assertEqual((status, payload), (200, {"ok": True}))
            status, _, _ = self.request("POST", "/api/config/test", json.dumps({"url": "x"}))
            self.assertEqual(status, 200)

    def test_a_name_listed_in_config_is_answered(self):
        host = f"arcade.home.arpa:{self.port}"
        self.assertEqual(self.request("GET", "/api/config", headers={"Host": host})[0], 403)
        self.store.update({"web": {"allowed_hosts": ["arcade.home.arpa"]}})
        try:
            self.assertEqual(self.request("GET", "/api/config", headers={"Host": host})[0], 200)
        finally:
            self.store.update({"web": {"allowed_hosts": []}})


if __name__ == "__main__":
    unittest.main()
