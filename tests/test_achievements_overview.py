"""The library-wide Achievements overview: RomM's RA metadata plus the account's progress."""
import threading
import unittest

from rommarcade.romm import RomMError
from rommarcade.server import App, HttpError, _progression_results


class _Config:
    def get(self):
        return {"active_server": "srv", "servers": []}


def _rom(ident, name, ra_id=0, points=()):
    rom = {
        "id": ident,
        "name": name,
        "platform_name": "Arcade",
        "platform_fs_slug": "arcade",
        "path_cover_large": "/cover.png" if ident != 3 else "",
        "ra_id": ra_id,
    }
    if points:
        rom["merged_ra_metadata"] = {
            "achievements": [
                {"ra_id": 9000 + ident * 10 + index, "title": f"A{index}", "points": value}
                for index, value in enumerate(points)
            ],
        }
    return rom


class _App:
    _cache_get = App._cache_get
    _cache_set = App._cache_set
    achievements_overview = App.achievements_overview

    def __init__(self, roms, me, error=None):
        self._cache = {}
        self._lock = threading.RLock()
        self.config = _Config()
        self._roms = roms
        self._me_row = me
        self._error = error
        self.library_reads = 0

    def _me(self):
        return self._me_row

    def library_roms(self):
        self.library_reads += 1
        if self._error:
            raise self._error
        return self._roms


def _me(progress_rows, username="jkoehler"):
    return {
        "id": 1,
        "ra_username": username,
        "ra_progression": {"total": len(progress_rows), "results": progress_rows},
    }


class AchievementsOverviewTest(unittest.TestCase):
    def setUp(self):
        self.roms = [
            _rom(1, "Crazy Taxi", 3399, (1, 5, 10)),
            _rom(2, "All Done", 4000, (25,)),
            _rom(3, "Unplayed", 5000, (10, 20)),
            _rom(4, "No Achievements", 0),
        ]
        self.progress = [
            {
                "rom_ra_id": 3399, "max_possible": 16, "num_awarded": 2,
                "num_awarded_hardcore": 1,
                "most_recent_awarded_date": "2026-12-07T23:41:52+00:00",
                "earned_achievements": [
                    {"ra_id": 9010, "date": "2026-12-01"},
                    {"ra_id": 9011, "date": "2026-12-07"},
                ],
            },
            {
                "rom_ra_id": 4000, "max_possible": 1, "num_awarded": 1,
                "num_awarded_hardcore": 1,
                "earned_achievements": [{"ra_id": 9020, "date": "2026-12-02"}],
            },
            {"rom_ra_id": 9999, "max_possible": 5, "num_awarded": 1,
             "earned_achievements": [{"ra_id": 1}]},
        ]

    def test_matches_progress_to_library_games_and_totals_the_trophy_case(self):
        data = _App(self.roms, _me(self.progress)).achievements_overview()

        self.assertTrue(data["linked"])
        self.assertEqual(data["ra_username"], "jkoehler")
        self.assertEqual([row["id"] for row in data["games"]], [2, 1, 3])

        by_id = {row["id"]: row for row in data["games"]}
        taxi = by_id[1]
        self.assertEqual((taxi["earned"], taxi["total"], taxi["hardcore"]), (2, 16, 1))
        self.assertEqual((taxi["points_earned"], taxi["points"]), (6, 16))
        self.assertEqual((taxi["percent"], taxi["completed"]), (13, False))
        self.assertEqual(taxi["last_awarded"], "2026-12-07T23:41:52+00:00")
        self.assertTrue(taxi["cover"])

        self.assertTrue(by_id[2]["completed"])
        self.assertEqual(by_id[2]["percent"], 100)
        self.assertEqual((by_id[3]["earned"], by_id[3]["total"]), (0, 2))
        self.assertFalse(by_id[3]["cover"])
        self.assertNotIn(4, by_id)

        self.assertEqual(data["totals"], {
            "games": 3, "played": 2, "completed": 1,
            "earned": 3, "total": 19, "hardcore": 2,
            "points": 71, "points_earned": 31,
            "percent": 16, "points_percent": 44,
        })

    def test_unlinked_account_lists_sets_with_zero_progress(self):
        data = _App(self.roms, _me([], username="")).achievements_overview()
        self.assertFalse(data["linked"])
        self.assertEqual(data["ra_username"], "")
        self.assertEqual(data["totals"]["earned"], 0)
        # Without progress RomM only supplies each game's own RA metadata count.
        self.assertEqual(data["totals"]["total"], 6)
        self.assertEqual(len(data["games"]), 3)
        self.assertEqual(data["totals"]["played"], 0)

    def test_reads_the_older_mapping_shape_of_results(self):
        rows = _progression_results({"results": {"3399": {"rom_ra_id": 3399, "num_awarded": 1}}})
        self.assertEqual(rows[0]["rom_ra_id"], 3399)
        data = _App(self.roms, {
            "ra_username": "jkoehler",
            "ra_progression": {"results": {"3399": self.progress[0]}},
        }).achievements_overview()
        self.assertEqual(data["games"][0]["id"], 1)
        self.assertEqual(data["games"][0]["earned"], 2)

    def test_library_failure_is_a_bad_gateway_not_an_empty_page(self):
        app = _App([], _me([]), error=RomMError("RomM timed out", 504))
        with self.assertRaises(HttpError) as caught:
            app.achievements_overview()
        self.assertEqual(caught.exception.status, 502)
        self.assertIn("timed out", caught.exception.message)

    def test_caches_the_overview_until_fresh_is_asked(self):
        app = _App(self.roms, _me(self.progress))
        app.achievements_overview()
        app.achievements_overview()
        self.assertEqual(app.library_reads, 1)
        app.achievements_overview(fresh=True)
        self.assertEqual(app.library_reads, 2)


if __name__ == "__main__":
    unittest.main()
