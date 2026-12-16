"""A library snapshot must notice games RomM scanned without being asked.

The snapshot is cached for ten minutes, and a scan this app did not queue —
RomM's own web UI, another device, a watched folder — never tells it the library
changed.  The platform page then showed only the games it already knew while the
server's counts had moved on.  These tests pin the cheap revalidation: one entry
count from RomM, throttled, and a rebuild only when the number moved.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rommarcade import server as server_module
from rommarcade.server import App


def game(rom_id: int, platform: str = "genesis") -> dict:
    return {
        "id": rom_id,
        "name": f"Game {rom_id}",
        "platform_slug": platform,
        "platform_fs_slug": platform,
        "fs_size_bytes": 1024,
        "files": [{"file_name": f"Game {rom_id}.bin", "is_top_level": True, "category": "game"}],
    }


class _Client:
    """A RomM that answers the two calls these tests make."""

    def __init__(self, roms: list[dict]):
        self.roms_rows = list(roms)
        self.count_calls = 0
        self.page_calls = 0
        self.page_kwargs: list[dict] = []

    def roms(self, limit=60, offset=0, with_files=False, **kwargs):
        total = len(self.roms_rows)
        if int(limit) <= 1:
            self.count_calls += 1
            return {"items": self.roms_rows[:1], "total": total}
        self.page_calls += 1
        self.page_kwargs.append({**kwargs, "limit": limit, "offset": offset, "with_files": with_files})
        batch = self.roms_rows[offset: offset + int(limit)]
        return {"items": batch, "total": total}


class _App:
    """The library cache, without RomM sessions, config or a disk."""

    library_roms = App.library_roms
    _library_moved = App._library_moved
    _build_library = App._build_library
    _last_library_copy = App._last_library_copy
    _library_snapshot_path = App._library_snapshot_path
    _load_library_snapshot = App._load_library_snapshot
    _save_library_snapshot = App._save_library_snapshot
    refresh_library = App.refresh_library
    roms = App.roms
    _cache_get = App._cache_get
    _cache_set = App._cache_set
    _cache_forget = App._cache_forget

    def __init__(self, roms: list[dict]):
        self._lock = threading.RLock()
        self._library_lock = threading.Lock()
        self._cache: dict[str, tuple[float, object]] = {}
        self._library_probe_at = 0.0
        self._library_stale = ""
        self._warm_calls = 0
        self._client = _Client(roms)

    def client(self, server=None, url=None, auth=None, timeout=25.0):
        return self._client

    def active_server(self):
        return {"id": "test-server"}

    def visibility_sets(self):
        return set(), set()

    def enrich_rom(self, rom):
        return rom

    def _warm_platforms(self):
        self._warm_calls += 1

    def log(self, message):
        pass


class LibraryFreshnessTests(unittest.TestCase):
    def setUp(self):
        self.cache_dir = tempfile.mkdtemp(prefix="rommarcade-cache-")
        self._cache_patch = mock.patch.object(
            server_module, "cache_dir", return_value=self.cache_dir
        )
        self._cache_patch.start()

    def tearDown(self):
        self._cache_patch.stop()
        shutil.rmtree(self.cache_dir, ignore_errors=True)

    def test_a_new_game_is_noticed_between_the_page_and_the_ttl(self):
        app = _App([game(1), game(2)])
        self.assertEqual(len(app.library_roms()), 2)
        self.assertEqual(app._client.page_calls, 1)

        # RomM scanned two more games after the snapshot was built.
        app._client.roms_rows.extend([game(3), game(4)])
        app._library_probe_at = 0.0
        self.assertEqual(len(app.library_roms()), 4)
        self.assertEqual(app._client.page_calls, 2)
        self.assertEqual(app._client.count_calls, 1)

    def test_an_unchanged_library_is_served_from_the_snapshot(self):
        app = _App([game(1), game(2)])
        app.library_roms()
        app._library_probe_at = 0.0
        self.assertEqual(len(app.library_roms()), 2)
        self.assertEqual(app._client.page_calls, 1, "no rebuild when the count is the same")
        self.assertEqual(app._client.count_calls, 1)

    def test_the_count_is_asked_for_at_most_once_per_interval(self):
        app = _App([game(1)])
        app.library_roms()
        for _ in range(5):
            app.library_roms()
        self.assertEqual(app._client.count_calls, 0, "the snapshot was just built")
        app._library_probe_at = 0.0
        app.library_roms()
        app.library_roms()
        app.library_roms()
        self.assertEqual(app._client.count_calls, 1, "one probe, not one per read")

    def test_a_removed_game_also_moves_the_count(self):
        app = _App([game(1), game(2), game(3)])
        self.assertEqual(len(app.library_roms()), 3)
        app._client.roms_rows.pop()
        app._library_probe_at = 0.0
        self.assertEqual(len(app.library_roms()), 2)

    def test_a_snapshot_on_disk_paints_without_paging_romm_again(self):
        app = _App([game(1), game(2)])
        app.library_roms()
        self.assertEqual(app._client.page_calls, 1)

        # A new process with the same server count: serve the saved snapshot
        # instead of paying for the paged scan on the home page.
        restarted = _App([game(9), game(10)])
        restarted._load_library_snapshot()
        items = restarted.library_roms()
        self.assertEqual([row["id"] for row in items], [1, 2])
        self.assertEqual(restarted._client.page_calls, 0,
                         "the saved snapshot answers without scanning RomM")

    def test_a_snapshot_on_disk_is_rebuilt_when_the_count_moves(self):
        app = _App([game(1), game(2)])
        app.library_roms()
        restarted = _App([game(9), game(10), game(11)])
        restarted._load_library_snapshot()
        restarted._library_probe_at = 0.0
        items = restarted.library_roms()
        self.assertEqual([row["id"] for row in items], [9, 10, 11])
        self.assertEqual(restarted._client.page_calls, 1)

    def test_a_large_library_reads_jointly_and_keeps_page_order(self):
        app = _App([game(i) for i in range(1, 1201)])
        rows = app.library_roms()
        self.assertEqual([row["id"] for row in rows], list(range(1, 1201)))
        self.assertEqual(app._client.page_calls, 3)
        self.assertTrue(all(call.get("with_provider_metadata") is False
                            for call in app._client.page_kwargs))

    def test_refresh_rebuilds_the_saved_snapshot(self):
        app = _App([game(1)])
        app.library_roms()
        app._client.roms_rows.append(game(2))
        app.refresh_library()
        restarted = _App([game(1), game(2)])
        restarted._load_library_snapshot()
        self.assertEqual(len(restarted.library_roms()), 2)
        self.assertEqual(restarted._client.page_calls, 0)

    def test_a_failing_probe_keeps_the_snapshot(self):
        app = _App([game(1)])
        app.library_roms()

        def boom(limit=60, offset=0, with_files=False, **kwargs):
            raise server_module.RomMError("offline")

        app._client.roms = boom
        app._library_probe_at = 0.0
        self.assertEqual(len(app.library_roms()), 1)

    def test_the_refresh_button_rebuilds_and_reports_the_count(self):
        app = _App([game(1), game(2)])
        app.library_roms()
        app._client.roms_rows.extend([game(3), game(4), game(5)])
        result = app.refresh_library()
        self.assertTrue(result["ok"])
        self.assertEqual(result["games"], 5)
        self.assertEqual(len(app.library_roms()), 5)
        self.assertEqual(app._warm_calls, 1)

    def test_the_platform_rows_are_dropped_when_the_library_moved(self):
        app = _App([game(1)])
        app.library_roms()
        app._cache_set("platforms", [{"slug": "genesis", "game_count": 1}])
        app._client.roms_rows.append(game(2))
        app._library_probe_at = 0.0
        app.library_roms()
        self.assertIsNone(app._cache_get("platforms", 300), "counts must not survive the rebuild")

    def _expire(self, app) -> None:
        for key in ("library", "library-total"):
            when, value = app._cache[key]
            app._cache[key] = (when - server_module.LIBRARY_TTL - 1, value)

    def test_a_failed_rebuild_serves_the_last_copy_and_marks_it_stale(self):
        # #83: answering [] made "RomM would not answer" look like "the
        # library is empty", and the page asserted it.
        app = _App([game(1), game(2)])
        app.library_roms()

        def boom(limit=60, offset=0, with_files=False, **kwargs):
            raise server_module.RomMError("No RomM server answered at http://romm.")

        app._client.roms = boom
        self._expire(app)

        result = app.roms(None, "", 60, 0, "name")

        self.assertTrue(result["stale"])
        self.assertEqual([rom["id"] for rom in result["items"]], [1, 2], "the last copy is still usable")
        self.assertEqual(result["total"], 2)
        self.assertIn("No RomM server answered", app._library_stale)

    def test_a_failed_first_read_is_an_error_not_an_empty_library(self):
        app = _App([game(1)])

        def boom(limit=60, offset=0, with_files=False, **kwargs):
            raise server_module.RomMError("No RomM server answered at http://romm.")

        app._client.roms = boom

        with self.assertRaises(server_module.RomMError):
            app.roms(None, "", 60, 0, "name")
        self.assertEqual(app._library_stale, "")
        self.assertIsNone(app._cache_get("library", server_module.LIBRARY_TTL))

    def test_a_successful_rebuild_clears_the_stale_mark(self):
        app = _App([game(1)])
        app.library_roms()
        good = app._client.roms

        def boom(limit=60, offset=0, with_files=False, **kwargs):
            raise server_module.RomMError("offline")

        app._client.roms = boom
        self._expire(app)
        self.assertTrue(app.roms(None, "", 60, 0, "name")["stale"])

        app._client.roms = good
        self._expire(app)
        result = app.roms(None, "", 60, 0, "name")
        self.assertFalse(result["stale"])
        self.assertEqual(app._library_stale, "")


class GenesisMdRomTests(unittest.TestCase):
    """A Mega Drive dump is a `.md` file; a Markdown file elsewhere is a readme."""

    def rom(self, platform: str, name: str) -> dict:
        return {"id": 1, "name": "Game", "platform_fs_slug": platform,
                "files": [{"file_name": name, "is_top_level": True, "category": "game"}]}

    def test_a_genesis_md_dump_is_a_game(self):
        self.assertTrue(server_module._is_game_rom(self.rom("genesis", "Sonic the Hedgehog.md")))

    def test_a_genesis_gen_or_smd_dump_still_counts(self):
        self.assertTrue(server_module._is_game_rom(self.rom("genesis", "Sonic.gen")))
        self.assertTrue(server_module._is_game_rom(self.rom("genesis", "Sonic.smd")))

    def test_a_readme_is_not_a_game_on_another_platform(self):
        self.assertFalse(server_module._is_game_rom(self.rom("snes", "README.md")))
        self.assertFalse(server_module._is_game_rom(self.rom("genesis", "README.md")))

    def test_a_save_file_beside_a_genesis_dump_is_not_a_game(self):
        self.assertFalse(server_module._is_game_rom(self.rom("genesis", "Sonic.srm")))


if __name__ == "__main__":
    unittest.main()
