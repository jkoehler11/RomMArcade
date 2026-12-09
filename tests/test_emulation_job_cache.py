"""An emulator that just landed must not leave the game page saying it did not.

`rom_detail` caches the enriched game — mapping included — for two minutes, so a
game page answers `launcher_ready`/`core_ready` out of that entry.  Installing a
core or uninstalling an emulator drops it in the handler that made the change;
an emulator *install* is a background job, and its completion is only observed
by the job poll.  Before this, the poll returned the finished job while the
cached mapping still said "not installed", so the page kept offering Install
until the TTL expired.
"""

from __future__ import annotations

import os
import sys
import threading
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rommarcade.server import App


class _App:
    """The cache and the job poll, without an App, a RomM server or a disk."""

    _cache_get = App._cache_get
    _cache_set = App._cache_set
    _note_emulation_job = App._note_emulation_job
    _cache_forget_mappings = App._cache_forget_mappings
    emulibrary_job = App.emulibrary_job
    emulibrary_jobs = App.emulibrary_jobs

    def __init__(self, *jobs):
        self._lock = threading.RLock()
        self._cache: dict[str, tuple[float, object]] = {}
        self._emulation_done_seen: set[str] = set()
        self.warm_calls = 0
        self.rows = list(jobs)
        self.emulibrary = types.SimpleNamespace(
            job=lambda job_id: next(row for row in self.rows if row.get("id") == job_id),
            jobs=lambda limit=25: list(self.rows),
        )

    def require_emulibrary(self):
        return {"enabled": True, "provider": "emulibrary"}

    def _warm_platforms(self):
        self.warm_calls += 1

    def log(self, message):
        pass


def _job(state: str, job_id: str = "job-1"):
    return {"id": job_id, "state": state, "emulator": "retroarch", "progress": 100}


class EmulationJobCacheTests(unittest.TestCase):
    def seed(self, app):
        """A game page answered while the emulator was still missing."""
        app._cache_set("rom:srv:415", {"id": 415, "mapping": {"launcher_ready": False}})
        app._cache_set("platforms", [{"slug": "saturn", "local": {"launcher_ready": False}}])
        # RomM's library does not change when an emulator is installed.
        app._cache_set("library", [{"id": 415}])
        self.assertIsNotNone(app._cache_get("rom:srv:415", 120))

    def test_a_running_job_leaves_the_cached_game_alone(self):
        app = _App(_job("installing"))
        self.seed(app)
        app.emulibrary_job("job-1")
        self.assertIsNotNone(app._cache_get("rom:srv:415", 120))
        self.assertEqual(app.warm_calls, 0)

    def test_a_finished_install_drops_the_cached_game_and_platforms(self):
        app = _App(_job("succeeded"))
        self.seed(app)
        app.emulibrary_job("job-1")
        self.assertIsNone(app._cache_get("rom:srv:415", 120))
        self.assertIsNone(app._cache_get("platforms", 60))
        # The library itself is kept: an emulator is not a game.
        self.assertIsNotNone(app._cache_get("library", 120))
        self.assertEqual(app.warm_calls, 1)

    def test_a_failed_install_also_drops_it(self):
        # A failed Flatpak install can still leave a binary on disk; the page
        # must ask again instead of repeating a verdict from before the attempt.
        app = _App(_job("failed"))
        self.seed(app)
        app.emulibrary_job("job-1")
        self.assertIsNone(app._cache_get("rom:srv:415", 120))

    def test_polling_a_finished_job_again_does_not_drop_the_cache_forever(self):
        app = _App(_job("succeeded"))
        app.emulibrary_job("job-1")
        app._cache_set("rom:srv:415", {"id": 415, "mapping": {"launcher_ready": True}})
        app.emulibrary_job("job-1")
        self.assertIsNotNone(app._cache_get("rom:srv:415", 120))
        self.assertEqual(app.warm_calls, 1)

    def test_the_job_list_reports_the_same_completion(self):
        app = _App(_job("succeeded"))
        self.seed(app)
        app.emulibrary_jobs()
        self.assertIsNone(app._cache_get("rom:srv:415", 120))

    def test_the_poll_still_answers_the_job(self):
        app = _App(_job("succeeded"))
        self.assertEqual(app.emulibrary_job("job-1")["state"], "succeeded")


if __name__ == "__main__":
    unittest.main()
