"""Local play-time tracking: sessions, totals and reset."""
import json
import os
import sys
import tempfile
import threading
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rommarcade.state import StateStore
from rommarcade.server import App


class PlaytimeStateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = StateStore(os.path.join(self.tmp.name, "state.json"))
        self.rom = {"id": 7, "name": "Wind Waker"}
        self.now = 1_800_000_000

    def test_a_session_counts_in_totals_and_recent_windows(self):
        self.store.record_playtime(self.rom, self.now - 2 * 86400, 120, self.now - 2 * 86400 + 120)
        self.store.record_playtime(self.rom, self.now - 10 * 86400, 30, self.now - 10 * 86400 + 30)
        summary = self.store.playtime_summary(7, now=self.now)
        self.assertEqual(summary["played_secs"], 150)
        self.assertEqual(summary["sessions"], 2)
        self.assertEqual(summary["longest"], 120)
        self.assertEqual(summary["week_secs"], 120)
        self.assertEqual(summary["month_secs"], 150)
        self.assertEqual(summary["recent"], sorted(summary["recent"]))
        self.assertEqual(len(summary["recent"]), 2)
        self.assertTrue(self.store.has_playtime(7))
        self.assertFalse(self.store.has_playtime(8))

    def test_short_sessions_add_time_without_becoming_a_session(self):
        self.store.record_playtime(self.rom, self.now - 5, 5, self.now)
        summary = self.store.playtime_summary(7, now=self.now)
        self.assertEqual(summary["played_secs"], 5)
        self.assertEqual(summary["sessions"], 0)
        self.store.record_playtime(self.rom, self.now - 10, 10, self.now)
        summary = self.store.playtime_summary(7, now=self.now)
        self.assertEqual(summary["played_secs"], 15)
        self.assertEqual(summary["sessions"], 1)
        self.assertEqual(summary["longest"], 10)

    def test_sessions_are_capped_and_old_ones_leave_the_recent_window(self):
        for index in range(510):
            started = self.now - 1000 + index
            self.store.record_playtime(self.rom, started, 10, started + 10)
        summary = self.store.playtime_summary(7, now=self.now)
        self.assertEqual(summary["played_secs"], 5100)
        self.assertEqual(summary["sessions"], 500)
        self.assertEqual(len(summary["recent"]), 500)
        self.assertEqual(summary["month_secs"], 5000)

    def test_reset_clears_time_and_last_played_but_not_other_games(self):
        other = {"id": 8, "name": "Other"}
        self.store.mark_played(self.rom, "gc")
        self.store.mark_played(other, "gc")
        self.store.record_playtime(self.rom, self.now - 100, 100, self.now)
        self.store.record_playtime(other, self.now - 50, 50, self.now)
        result = self.store.reset_playtime(7)
        self.assertEqual(result["played_secs"], 0)
        self.assertFalse(self.store.has_playtime(7))
        self.assertEqual([row["rom_id"] for row in self.store.history()], [8])
        self.assertTrue(self.store.has_playtime(8))

    def test_a_legacy_state_file_without_playtime_loads_and_keeps_it(self):
        path = os.path.join(self.tmp.name, "legacy.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"installs": {}, "history": [{"rom_id": 7, "played_at": "x"}]}, handle)
        store = StateStore(path)
        self.assertFalse(store.has_playtime(7))
        store.record_playtime(self.rom, self.now - 60, 60, self.now)
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual(data["playtime"]["7"]["played_secs"], 60)
        self.assertEqual(data["history"], [{"rom_id": 7, "played_at": "x"}])

    def test_bad_stored_sessions_are_ignored(self):
        path = os.path.join(self.tmp.name, "bad.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"playtime": {"7": {"played_secs": 100, "last_played": self.now,
                                           "sessions": [[0, 10], ["x", 5], [self.now - 20, 20], "nope"]}}}, handle)
        store = StateStore(path)
        summary = store.playtime_summary(7, now=self.now)
        self.assertEqual(summary["sessions"], 1)
        self.assertEqual(summary["longest"], 20)
        self.assertEqual(summary["recent"], [[self.now - 20, 20]])


class PlaytimeWatcherTests(unittest.TestCase):
    class _Process:
        def __init__(self):
            self.done = threading.Event()

        def wait(self):
            self.done.wait(2)
            return 0

    def test_a_finished_process_records_its_session(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        app = App.__new__(App)
        app.state = StateStore(os.path.join(tmp.name, "state.json"))
        app.log = lambda _message: None
        process = self._Process()
        started = time.time() - 40
        app.watch_playtime_after_play(process, {"id": 12, "name": "Game"}, started)
        process.done.set()
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and not app.state.has_playtime(12):
            time.sleep(0.01)
        summary = app.state.playtime_summary(12)
        self.assertTrue(app.state.has_playtime(12))
        self.assertGreaterEqual(summary["played_secs"], 35)
        self.assertEqual(summary["sessions"], 1)


if __name__ == "__main__":
    unittest.main()
