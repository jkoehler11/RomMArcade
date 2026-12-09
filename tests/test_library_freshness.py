"""A library snapshot must notice games RomM scanned without being asked.

The snapshot is cached for ten minutes, and a scan this app did not queue —
RomM's own web UI, another device, a watched folder — never tells it the library
changed.  The platform page then showed only the games it already knew while the
server's counts had moved on.  These tests pin the cheap revalidation: one entry
count from RomM, throttled, and a rebuild only when the number moved.
"""

from __future__ import annotations

import os
import sys
import threading
import types
import unittest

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

    def roms(self, limit=60, offset=0, with_files=False, **kwargs):
        total = len(self.roms_rows)
        if int(limit) <= 1:
            self.count_calls += 1
            return {"items": self.roms_rows[:1], "total": total}
        self.page_calls += 1
        batch = self.roms_rows[offset: offset + int(limit)]
        return {"items": batch, "total": total}


class _App:
    """The library cache, without RomM sessions, config or a disk."""

    library_roms = App.library_roms
    _library_moved = App._library_moved
    _build_library = App._build_library
    refresh_library = App.refresh_library
    _cache_get = App._cache_get
    _cache_set = App._cache_set
    _cache_forget = App._cache_forget

    def __init__(self, roms: list[dict]):
        self._lock = threading.RLock()
        self._library_lock = threading.Lock()
        self._cache: dict[str, tuple[float, object]] = {}
        self._library_probe_at = 0.0
        self._warm_calls = 0
        self._client = _Client(roms)

    def client(self, server=None, url=None, auth=None, timeout=25.0):
        return self._client

    def _warm_platforms(self):
        self._warm_calls += 1

    def log(self, message):
        pass


class LibraryFreshnessTests(unittest.TestCase):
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

    def test_a_failing_probe_keeps_the_snapshot(self):
        app = _App([game(1)])
        app.library_roms()

        def boom(**kwargs):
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


if __name__ == "__main__":
    unittest.main()
