"""Install state must update cached answers without rebuilding the platform list.

A finished install or an uninstall changes only: one game's ``installed``
object, its platform's folder existence and installed count, and the search
pool.  Rebuilding the platform list instead is slow (each platform with BIOS
scans its BIOS directories) and blocks every game detail that resolves a
mapping through it, so the game page's Play / Uninstall buttons stayed stale
for seconds after the job finished.
"""
import os
import tempfile
import threading
import time
import unittest

from rommarcade.server import App


class _State:
    def __init__(self):
        self.entries = {}

    def installs(self):
        return list(self.entries.values())

    def install_for(self, rom_id):
        return self.entries.get(int(rom_id))


class _Config:
    def get(self):
        return {"active_server": "srv"}


class InstallStateCacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.nes_dir = os.path.join(self.tmp.name, "roms", "nes")
        os.makedirs(self.nes_dir)
        self.app = App.__new__(App)
        self.app._lock = threading.RLock()
        self.app._cache = {}
        self.app._search_index = object()
        self.app.config = _Config()
        self.app.state = _State()
        self.app.state.entries[180] = {
            "rom_id": 180, "name": "1942", "platform": "nes", "path": os.path.join(self.nes_dir, "1942.zip"),
        }
        platforms = [{
            "id": 1, "slug": "nes", "fs_slug": "nes",
            "local": {"platform": "nes", "path": self.nes_dir, "exists": False, "installed_count": 0},
        }, {
            "id": 2, "slug": "snes", "fs_slug": "snes",
            "local": {"platform": "snes", "path": os.path.join(self.tmp.name, "roms", "snes"),
                      "exists": False, "installed_count": 0},
        }]
        self.platforms = platforms
        self.library = [{"id": 180, "name": "1942"}]
        self.detail = {
            "id": 180, "name": "1942", "platform_fs_slug": "nes", "installed": None,
            "mapping": {"platform": "nes", "exists": False},
        }
        self.sibling = {
            "id": 181, "name": "Contra", "platform_fs_slug": "nes", "installed": None,
            "mapping": {"platform": "nes", "exists": False},
        }
        self.other = {
            "id": 190, "name": "F-Zero", "platform_fs_slug": "snes", "installed": None,
            "mapping": {"platform": "snes", "exists": True},
        }
        now = time.time()
        self.app._cache["platforms"] = (now, self.platforms)
        self.app._cache["library"] = (now, self.library)
        self.app._cache["rom:srv:180"] = (now, self.detail)
        self.app._cache["rom:srv:181"] = (now, self.sibling)
        self.app._cache["rom:srv:190"] = (now, self.other)

    def test_install_patches_counts_exists_and_details_in_place(self):
        self.app._install_state_changed(180, "nes")
        self.assertIs(self.app._cache["platforms"][1], self.platforms)
        self.assertIs(self.app._cache["library"][1], self.library)
        nes = self.platforms[0]["local"]
        self.assertEqual(nes["installed_count"], 1)
        self.assertTrue(nes["exists"])
        self.assertFalse(self.platforms[1]["local"]["exists"])
        self.assertEqual(self.app._cache["rom:srv:180"][1]["installed"]["rom_id"], 180)
        self.assertTrue(self.app._cache["rom:srv:180"][1]["mapping"]["exists"])
        self.assertTrue(self.sibling["mapping"]["exists"])
        self.assertIsNone(self.sibling["installed"])
        self.assertIsNone(self.other["installed"])
        self.assertIsNone(self.app._search_index)

    def test_uninstall_patches_counts_and_installed_back(self):
        self.app.state.entries.clear()
        os.rmdir(self.nes_dir)
        self.app._install_state_changed(180, "nes")
        nes = self.platforms[0]["local"]
        self.assertEqual(nes["installed_count"], 0)
        self.assertFalse(nes["exists"])
        self.assertIsNone(self.detail["installed"])
        self.assertFalse(self.detail["mapping"]["exists"])
        self.assertFalse(self.sibling["mapping"]["exists"])


if __name__ == "__main__":
    unittest.main()
