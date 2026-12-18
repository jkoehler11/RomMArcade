"""Two writers on one config/state file: the Tauri core and the sidecar.

Phase 5 (#270) moves config and state reads and writes into the Rust core
while the Python sidecar still serves emulation.  Both read the same files, so
a store that loaded its copy once must notice another writer's save instead of
answering from (and saving back) that stale copy.  These tests pin that
behaviour; the bridge goes away with the sidecar in Phase 7 (#272).
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rommarcade.config import ConfigStore  # noqa: E402
from rommarcade.state import StateStore  # noqa: E402


class ConfigReloadTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "config.json")

    def test_a_store_reads_a_server_written_by_another_store(self) -> None:
        sidecar = ConfigStore(self.path)
        core = ConfigStore(self.path)
        self.assertEqual(sidecar.get()["servers"], [])
        core.add_server("http://nas:7676", {"mode": "none"}, "NAS")
        data = sidecar.get()
        self.assertEqual([server["url"] for server in data["servers"]], ["http://nas:7676"])
        self.assertEqual(data["active_server"], data["servers"][0]["id"])
        self.assertEqual(sidecar.active_server()["name"], "NAS")

    def test_a_mutation_after_an_external_write_keeps_both_changes(self) -> None:
        sidecar = ConfigStore(self.path)
        core = ConfigStore(self.path)
        core.add_server("http://nas:7676", {"mode": "none"}, "NAS")
        sidecar.update({"ui": {"scale": 1.25}})
        with open(self.path, encoding="utf-8") as handle:
            stored = json.load(handle)
        self.assertEqual([server["url"] for server in stored["servers"]], ["http://nas:7676"])
        self.assertEqual(stored["ui"]["scale"], 1.25)

    def test_own_save_is_not_read_back_as_a_foreign_change(self) -> None:
        store = ConfigStore(self.path)
        store.update({"ui": {"scale": 1.5}})
        stamp = store._stamp
        self.assertEqual(store.get()["ui"]["scale"], 1.5)
        self.assertEqual(store._stamp, stamp)


class StateReloadTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "state.json")
        self.rom = {"id": 42, "name": "Test Game", "platform_slug": "nes"}

    def test_installs_and_history_written_elsewhere_are_visible(self) -> None:
        sidecar = StateStore(self.path)
        core = StateStore(self.path)
        installed = os.path.join(self.tmp.name, "Test Game.nes")
        with open(installed, "wb") as handle:
            handle.write(b"rom")
        core.record_install(self.rom, installed, 3, "nes")
        core.mark_played(self.rom, "nes")
        rows = sidecar.installs()
        self.assertEqual([row["rom_id"] for row in rows], [42])
        self.assertEqual(sidecar.install_for(42)["path"], installed)
        self.assertEqual([row["rom_id"] for row in sidecar.history()], [42])

    def test_a_sidecar_write_after_a_core_install_keeps_the_install(self) -> None:
        sidecar = StateStore(self.path)
        core = StateStore(self.path)
        installed = os.path.join(self.tmp.name, "Test Game.nes")
        with open(installed, "wb") as handle:
            handle.write(b"rom")
        core.record_install(self.rom, installed, 3, "nes")
        sidecar.record_playtime(self.rom, 1000.0, 120)
        with open(self.path, encoding="utf-8") as handle:
            stored = json.load(handle)
        self.assertIn("42", stored["installs"])
        self.assertEqual(stored["playtime"]["42"]["played_secs"], 120)

    def test_playtime_written_elsewhere_is_read_by_the_other_store(self) -> None:
        sidecar = StateStore(self.path)
        core = StateStore(self.path)
        core.record_playtime(self.rom, 1000.0, 90)
        self.assertEqual(sidecar.playtime_summary(42)["played_secs"], 90)
        self.assertTrue(sidecar.has_playtime(42))


class SidecarConfigReloadTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = mock.patch.dict(
            os.environ, {"ROMARCADE_HOME": self.tmp.name, "HOME": self.tmp.name}
        )
        self.env.start()
        self.addCleanup(self.env.stop)
        from rommarcade.server import App

        self.app = App()
        self.addCleanup(self.app.downloads.shutdown)

    def test_an_external_config_write_reloads_and_clears_caches(self) -> None:
        self.assertEqual(self.app.config.get()["servers"], [])
        self.app._cache["platforms"] = (0.0, {"platforms": []})
        core = ConfigStore()
        core.add_server("http://nas:7676", {"mode": "none"}, "NAS")
        with mock.patch.object(self.app, "_warm_platforms", lambda: None), \
                mock.patch.object(self.app.emulibrary, "refresh", lambda: None):
            status, _headers, payload = self.app.dispatch("GET", "/api/servers", {}, None, {})
        self.assertEqual(status, 200, payload)
        self.assertEqual([row["name"] for row in payload["servers"]], ["NAS"])
        self.assertNotIn("platforms", self.app._cache)
        self.assertEqual(self.app.config.active_server()["name"], "NAS")


if __name__ == "__main__":
    unittest.main()
