"""A URL the client cannot use is refused at save, and cannot brick a boot.

A space inside the host used to survive `normalize_url`, get stored, and then
raise `http.client.InvalidURL` on the first request.  `InvalidURL` is not an
`OSError`, so nothing turned it into "server unreachable", `dispatch()` fell
through to its generic handler, and `/api/status` answered 500 on every boot.
The shell boots on that call, so the window showed the fatal card and the router
— Settings included — never mounted.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from rommarcade.config import (  # noqa: E402
    ConfigError,
    ConfigStore,
    config_path,
    normalize_url,
)
from rommarcade import search  # noqa: E402
from rommarcade.server import App  # noqa: E402


class NormalizedUrlTests(unittest.TestCase):
    def test_a_space_in_the_host_is_refused(self):
        for raw in ("http://my nas:8080", "my nas:8080", "http://my nas:8080/romm"):
            with self.subTest(raw=raw):
                with self.assertRaises(ConfigError) as caught:
                    normalize_url(raw)
                self.assertIn("spaces", str(caught.exception))

    def test_control_characters_are_refused(self):
        # `urlsplit` deletes tabs and newlines instead of rejecting them, which
        # would glue two host-name fragments into one.
        for raw in ("http://my\tnas:8080", "http://my\nnas:8080", "http://nas:8080/\x00"):
            with self.subTest(raw=raw):
                with self.assertRaises(ConfigError) as caught:
                    normalize_url(raw)
                self.assertIn("control characters", str(caught.exception))

    def test_a_bad_port_is_a_sentence_not_a_traceback(self):
        with self.assertRaises(ConfigError):
            normalize_url("http://nas:http")

    def test_an_encoded_space_is_still_a_url(self):
        self.assertEqual(normalize_url("http://nas:8080/rom%20m"), "http://nas:8080/rom%20m")

    def test_a_raw_space_in_the_path_is_refused(self):
        # The base URL is used as-is; only a path this app builds is quoted.
        with self.assertRaises(ConfigError) as caught:
            normalize_url("http://127.0.0.1:9/ro mm")
        self.assertIn("%20", str(caught.exception))

    def test_a_raw_space_in_the_query_is_refused(self):
        with self.assertRaises(ConfigError):
            normalize_url("http://nas:8080/?a=b c")

    def test_one_sentence_for_a_space_anywhere(self):
        # "Path" was wrong when the space sat in the query, and "use %20" asked
        # the reader to know how an address is parsed.  One rule, one sentence.
        expected = "The server URL can't contain spaces. Replace each space with %20."
        for raw in ("http://my nas:8080", "http://127.0.0.1:9/ro mm", "http://nas:8080/?a=b c"):
            with self.subTest(raw=raw):
                with self.assertRaises(ConfigError) as caught:
                    normalize_url(raw)
                self.assertEqual(str(caught.exception), expected)

    def test_an_empty_host_label_is_refused(self):
        # `http://romm..local:7676` passes `urlsplit` and raises
        # UnicodeEncodeError inside `idna`, before a socket exists (#200).
        for raw in ("romm..local:7676", "http://romm..local:7676",
                    "http://.local:7676", "http://romm..local:7676/romm"):
            with self.subTest(raw=raw):
                with self.assertRaises(ConfigError) as caught:
                    normalize_url(raw)
                self.assertIn("empty part", str(caught.exception))

    def test_a_trailing_dot_is_still_a_host(self):
        # A fully-qualified name is legal; only an empty label is not.
        self.assertEqual(normalize_url("http://romm.local.:7676"), "http://romm.local.:7676")


class StoredProfileTests(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="rommarcade-url-guard-")
        self.addCleanup(shutil.rmtree, self.home, True)
        patcher = mock.patch.dict(os.environ, {"ROMARCADE_HOME": self.home})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_working_server_can_be_added_past_a_broken_stored_profile(self):
        # The reader whose bad address caused the 500 opens settings and adds a
        # good one; the duplicate check normalised the broken profile and raised
        # the same sentence back at them (#200).
        store = ConfigStore()
        store.add_server("http://192.168.86.30:7676", {"mode": "none"}, "nas")
        with open(config_path(), "r", encoding="utf-8") as handle:
            saved = json.load(handle)
        saved["servers"][0]["url"] = "http://romm..local:7676"
        with open(config_path(), "w", encoding="utf-8") as handle:
            json.dump(saved, handle)
        reloaded = ConfigStore()
        added = reloaded.add_server("http://192.168.86.30:7676", {"mode": "none"}, "fixed")
        self.assertEqual(added["url"], "http://192.168.86.30:7676")
        self.assertEqual(len(reloaded.get()["servers"]), 2, "a new profile, not a silent rewrite")

    def test_a_rejected_save_leaves_the_stored_profile_alone(self):
        store = ConfigStore()
        good = store.add_server("http://192.168.86.30:7676", {"mode": "none"}, "nas")
        with self.assertRaises(ConfigError):
            store.add_server("http://my nas:8080", {"mode": "none"}, "broken")
        with open(config_path(), "r", encoding="utf-8") as handle:
            saved = json.load(handle)
        self.assertEqual([server["url"] for server in saved["servers"]],
                         ["http://192.168.86.30:7676"])
        self.assertEqual(saved["active_server"], good["id"])

    def test_a_rejected_update_leaves_the_stored_profile_alone(self):
        store = ConfigStore()
        good = store.add_server("http://192.168.86.30:7676", {"mode": "none"}, "nas")
        with self.assertRaises(ConfigError):
            store.update_server(good["id"], {"url": "http://my nas:8080"})
        self.assertEqual((store.active_server() or {})["url"], "http://192.168.86.30:7676")


class BootWithAStoredBadUrl(unittest.TestCase):
    """The issue's boot: a profile written before the guard existed."""

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="rommarcade-url-boot-")
        self.addCleanup(shutil.rmtree, self.home, True)
        patcher = mock.patch.dict(os.environ, {"ROMARCADE_HOME": self.home})
        patcher.start()
        self.addCleanup(patcher.stop)
        store = ConfigStore()
        store.add_server("http://192.168.86.30:7676", {"mode": "none"}, "nas")
        with open(config_path(), "r", encoding="utf-8") as handle:
            saved = json.load(handle)
        saved["servers"][0]["url"] = "http://my nas:8080"
        with open(config_path(), "w", encoding="utf-8") as handle:
            json.dump(saved, handle)

    def app(self) -> App:
        app = App(ConfigStore())
        self.addCleanup(app.downloads.shutdown)
        self.addCleanup(app.updates.stop)
        return app

    def test_status_and_config_answer_an_unreachable_server(self):
        app = self.app()

        status, _, payload = app.dispatch("GET", "/api/config", {}, None)
        self.assertEqual(status, 200)
        self.assertFalse(payload["status"]["reachable"])
        self.assertIn("spaces", payload["status"]["error"])

        status, _, payload = app.dispatch("GET", "/api/status", {}, None)
        self.assertEqual(status, 200, "the boot call must not 500 on a URL it cannot use")
        self.assertFalse(payload["server"]["reachable"])
        self.assertIn("spaces", payload["server"]["error"])

    def test_a_save_with_a_space_answers_400_and_writes_nothing(self):
        app = self.app()
        with open(config_path(), "rb") as handle:
            before = handle.read()
        status, _, payload = app.dispatch(
            "PUT", "/api/config", {},
            {"server": {"url": "http://my nas:8080", "name": "broken"}},
        )
        self.assertEqual(status, 400)
        self.assertIn("spaces", payload["error"])
        with open(config_path(), "rb") as handle:
            self.assertEqual(handle.read(), before, "a refused save must not touch config.json")

    def test_test_shows_the_same_sentence(self):
        app = self.app()
        status, _, payload = app.dispatch(
            "POST", "/api/config/test", {}, {"url": "http://my nas:8080"}
        )
        self.assertEqual(status, 400)
        self.assertIn("spaces", payload["error"])
        self.assertNotIn("InvalidURL", payload["error"])


class BootWithAnEmptyLabelUrl(unittest.TestCase):
    """#200: an empty DNS label used to 500 the boot route with the codec's words."""

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="rommarcade-url-boot-")
        self.addCleanup(shutil.rmtree, self.home, True)
        patcher = mock.patch.dict(os.environ, {"ROMARCADE_HOME": self.home})
        patcher.start()
        self.addCleanup(patcher.stop)
        store = ConfigStore()
        store.add_server("http://192.168.86.30:7676", {"mode": "none"}, "nas")
        with open(config_path(), "r", encoding="utf-8") as handle:
            saved = json.load(handle)
        saved["servers"][0]["url"] = "http://romm..local:7676"
        with open(config_path(), "w", encoding="utf-8") as handle:
            json.dump(saved, handle)

    def test_boot_answers_a_sentence_not_a_500(self):
        app = App(ConfigStore())
        self.addCleanup(app.downloads.shutdown)
        self.addCleanup(app.updates.stop)
        status, _, payload = app.dispatch("GET", "/api/status", {}, None)
        self.assertEqual(status, 200, "a stored bad URL must not 500 the boot call")
        self.assertFalse(payload["server"]["reachable"])
        self.assertIn("empty part", payload["server"]["error"])
        self.assertNotIn("codec", payload["server"]["error"])
        # One vocabulary: the boot answer names the cause the same way the
        # search panel and the library card do (#251).
        self.assertEqual(payload["server"]["cause"], "not_configured")

    def test_search_says_not_configured_for_every_type(self):
        app = App(ConfigStore())
        self.addCleanup(app.downloads.shutdown)
        self.addCleanup(app.updates.stop)
        status, _, payload = app.dispatch("GET", "/api/search", {"q": ["chrono"]}, None)
        self.assertEqual(status, 200)
        self.assertEqual(payload["source"], "local")
        self.assertEqual(set(payload["unavailable"]), set(search.TYPES),
                         "a profile that cannot be parsed is not one type's problem")
        self.assertEqual(set(payload["unavailable"].values()), {"not_configured"})


class InternalErrorBodyTests(unittest.TestCase):
    """A UI-facing 500 is a code and a sentence, never the exception's text."""

    def test_the_body_carries_no_exception_text(self):
        class Boom(App):
            def _api(self, *args, **kwargs):
                raise RuntimeError("cannot open /home/james/secret.txt")

        app = Boom.__new__(Boom)
        app.log = lambda message: None
        status, headers, payload = app.dispatch("GET", "/api/anything", {}, None)
        self.assertEqual(status, 500)
        self.assertEqual(headers["Content-Type"], "application/json")
        self.assertEqual(payload["code"], "internal_error")
        self.assertEqual(payload["error"], "RomMArcade hit an internal error.")
        self.assertNotIn("secret", payload["error"])
        self.assertNotIn("RuntimeError", payload["error"])
        # ux: the captured body named the credential file, so assert the class
        # of leak, not the one path: no separator and no `token` anywhere.
        self.assertNotIn(os.sep, payload["error"])
        self.assertNotIn("/", payload["error"])
        self.assertNotIn("token", payload["error"].lower())


if __name__ == "__main__":
    unittest.main()


class StatusNamesTheCause(unittest.TestCase):
    """`/api/status` carries `cause`, computed by `search.cause_of` (#251).

    The sidebar, the header chip and the library card used to word one failure
    three ways because only two of them keyed on the same input.  One field, one
    row of copy.
    """

    def _app(self, url: str):
        home = tempfile.mkdtemp(prefix="rommarcade-cause-")
        self.addCleanup(shutil.rmtree, home, True)
        patcher = mock.patch.dict(os.environ, {"ROMARCADE_HOME": home})
        patcher.start()
        self.addCleanup(patcher.stop)
        store = ConfigStore()
        store.add_server(url, {"mode": "none"}, "box")
        app = App(ConfigStore())
        self.addCleanup(app.downloads.shutdown)
        self.addCleanup(app.updates.stop)
        return app

    def test_a_refused_connection_is_offline(self):
        app = self._app("http://127.0.0.1:1")
        status, _, payload = app.dispatch("GET", "/api/status", {}, None)
        self.assertEqual(status, 200)
        self.assertFalse(payload["server"]["reachable"])
        self.assertEqual(payload["server"]["cause"], "offline")

    def test_a_reachable_server_has_no_cause(self):
        with mock.patch("rommarcade.server.RomMClient") as client:
            client.return_value.probe.return_value = {"version": "5.4.1", "user": None, "platforms": 3}
            app = self._app("http://127.0.0.1:8890")
            _, _, payload = app.dispatch("GET", "/api/status", {}, None)
        self.assertTrue(payload["server"]["reachable"])
        self.assertEqual(payload["server"]["cause"], "")
