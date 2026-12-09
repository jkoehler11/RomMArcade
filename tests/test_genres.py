"""Genres: the filter's facet, the genre parameter, and the home rows."""
import unittest

from rommarcade.server import App, HttpError


def _rom(rom_id, name, platform, genres, created):
    return {
        "id": rom_id,
        "name": name,
        "platform_id": 13 if platform == "nes" else 22,
        "platform_slug": platform,
        "platform_fs_slug": platform,
        "platform_display_name": platform.upper(),
        "fs_size_bytes": 10,
        "created_at": created,
        "files": [{"file_name": f"{name}.zip", "file_size_bytes": 10, "is_top_level": True,
                   "category": "game"}],
        "metadatum": {"genres": list(genres)},
    }


ROM_STREET = _rom(1, "Street Fighter II", "nes", ["Fighting"], "2026-01-01T00:00:00Z")
ROM_KOMBAT = _rom(2, "Mortal Kombat", "nes", ["Fighting"], "2026-02-01T00:00:00Z")
ROM_TEKKEN = _rom(5, "Tekken", "snes", ["Fighting"], "2026-03-01T00:00:00Z")
ROM_FINAL = _rom(3, "Final Fantasy", "snes", ["Role-playing (RPG)"], "2026-04-01T00:00:00Z")
ROM_CHRONO = _rom(4, "Chrono Trigger", "snes", ["Role-playing (RPG)"], "2026-05-01T00:00:00Z")
ROM_MANA = _rom(7, "Secret of Mana", "snes", ["Role-playing (RPG)"], "2026-06-01T00:00:00Z")
ROM_SONIC = _rom(6, "Sonic", "snes", ["Platform"], "2026-07-01T00:00:00Z")
ROMS = [ROM_STREET, ROM_KOMBAT, ROM_TEKKEN, ROM_FINAL, ROM_CHRONO, ROM_MANA, ROM_SONIC]

PLATFORMS = {
    "nes": {"id": 13, "slug": "nes", "fs_slug": "nes", "display_name": "NES"},
    "snes": {"id": 22, "slug": "snes", "fs_slug": "snes", "display_name": "SNES"},
}


class _State:
    def __init__(self, history=None):
        self.entries = list(history or [])

    def history(self, limit=12):
        return [dict(entry) for entry in self.entries[:limit]]

    def install_for(self, rom_id):
        return None


class _App:
    """Only the App methods these reads touch, over an in-memory library."""

    roms = App.roms
    enrich_rom = App.enrich_rom
    _shelf_roms = App._shelf_roms
    genre_facet = App.genre_facet
    genre_shelves = App.genre_shelves
    _collection_grid = App._collection_grid

    def __init__(self, roms=None, history=None):
        self._roms = [dict(rom) for rom in (ROMS if roms is None else roms)]
        self.state = _State(history)
        self._cache = {}

    def library_roms(self):
        return [dict(rom) for rom in self._roms]

    def visibility_sets(self):
        return set(), set()

    def resolve_platform(self, key):
        found = PLATFORMS.get(str(key or "").lower())
        if not found:
            raise HttpError(404, "No such platform.")
        return dict(found)

    def favorite_ids(self):
        return set()

    def play_next_ids(self):
        return set()

    def log(self, message):
        pass


class GenrePayloadTests(unittest.TestCase):
    def test_a_list_row_carries_its_genres(self):
        app = _App()
        data = app.roms(None, "", 50, 0, "name")
        street = next(row for row in data["items"] if row["id"] == 1)
        self.assertEqual(street["genres"], ["Fighting"])
        self.assertEqual(street["name"], "Street Fighter II")

    def test_genres_are_read_from_whichever_shape_romm_sent(self):
        shaped = _rom(9, "Ninja Gaiden", "nes", [], "")
        shaped["metadatum"] = {"genres": [{"name": "Action"}, "Platform"]}
        app = _App(roms=[shaped])
        row = app.roms(None, "", 10, 0, "name")["items"][0]
        self.assertEqual(row["genres"], ["Action", "Platform"])


class GenreFilterTests(unittest.TestCase):
    def test_one_genre_narrows_the_list(self):
        app = _App()
        data = app.roms(None, "", 50, 0, "name", genres=["Fighting"])
        self.assertEqual({row["id"] for row in data["items"]}, {1, 2, 5})
        self.assertEqual(data["total"], 3)

    def test_several_genres_are_a_union_not_an_and(self):
        app = _App()
        data = app.roms(None, "", 50, 0, "name", genres=["Fighting", "Platform"])
        self.assertEqual({row["id"] for row in data["items"]}, {1, 2, 5, 6})

    def test_the_genre_match_ignores_case(self):
        app = _App()
        data = app.roms(None, "", 50, 0, "name", genres=["fighting"])
        self.assertEqual(data["total"], 3)

    def test_a_genre_filter_still_pages(self):
        app = _App()
        first = app.roms(None, "", 2, 0, "name", genres=["Fighting"])
        second = app.roms(None, "", 2, 2, "name", genres=["Fighting"])
        self.assertEqual(first["total"], 3)
        self.assertEqual(len(first["items"]), 2)
        self.assertEqual(len(second["items"]), 1)
        self.assertFalse({row["id"] for row in first["items"]} & {row["id"] for row in second["items"]})

    def test_a_collection_rows_accept_the_same_genre(self):
        app = _App()
        collection = {"id": 4, "name": "Mixed bag", "rom_ids": [1, 2, 3, 4]}
        filtered = app._collection_grid(collection, "name", ["Fighting"])
        self.assertEqual({row["id"] for row in filtered["items"]}, {1, 2})
        self.assertEqual(filtered["total"], 2)


class GenreFacetTests(unittest.TestCase):
    def test_counts_come_with_the_labels_and_the_biggest_first(self):
        app = _App()
        data = app.genre_facet()
        self.assertEqual(data["total"], 3)
        self.assertEqual(data["genres"][0], {"name": "Fighting", "count": 3})
        self.assertEqual([row["name"] for row in data["genres"]],
                         ["Fighting", "Role-playing (RPG)", "Platform"])

    def test_the_facet_honours_a_platform(self):
        app = _App()
        data = app.genre_facet("nes")
        self.assertEqual([row["name"] for row in data["genres"]], ["Fighting"])
        self.assertEqual(data["genres"][0]["count"], 2)


class GenreShelfTests(unittest.TestCase):
    def test_the_rows_follow_what_this_machine_plays(self):
        # RPG was played twice and Fighting once, so RPG leads even though the
        # library holds exactly as many of each.
        history = [{"rom_id": 3, "played_at": "2026-07-01T10:00:00Z"},
                   {"rom_id": 4, "played_at": "2026-07-02T10:00:00Z"},
                   {"rom_id": 1, "played_at": "2026-07-03T10:00:00Z"}]
        app = _App(history=history)
        data = app.genre_shelves(limit=4, per=10)
        self.assertEqual(data["basis"], "plays")
        self.assertEqual(data["played"], 3)
        self.assertEqual([row["genre"] for row in data["rows"]],
                         ["Role-playing (RPG)", "Fighting"])
        self.assertEqual([row["plays"] for row in data["rows"]], [2, 1])
        self.assertEqual(data["rows"][0]["title"], "Role-playing (RPG) games")
        self.assertTrue(all(row["total"] >= 3 for row in data["rows"]))

    def test_played_genres_lead_and_the_library_fills_the_rest(self):
        # One play should order the shelf, not shrink it to a single row.
        app = _App(history=[{"rom_id": 6, "played_at": "2026-07-01T10:00:00Z"},
                            {"rom_id": 3, "played_at": "2026-07-02T10:00:00Z"}])
        data = app.genre_shelves(limit=4)
        self.assertEqual(data["basis"], "plays")
        self.assertEqual(data["rows"][0]["genre"], "Role-playing (RPG)")
        self.assertEqual(data["rows"][0]["plays"], 1)
        self.assertGreater(len(data["rows"]), 1, "the library tops the shelf up")
        self.assertTrue(all(row["plays"] == 0 for row in data["rows"][1:]))

    def test_a_genre_with_only_one_game_is_not_a_row_of_its_own(self):
        app = _App(history=[{"rom_id": 6, "played_at": "2026-07-01T10:00:00Z"},
                            {"rom_id": 3, "played_at": "2026-07-02T10:00:00Z"}])
        data = app.genre_shelves(limit=4)
        self.assertNotIn("Platform", [row["genre"] for row in data["rows"]])

    def test_a_machine_that_has_played_nothing_falls_back_to_the_library(self):
        app = _App()
        data = app.genre_shelves()
        self.assertEqual(data["basis"], "library")
        self.assertEqual(data["played"], 0)
        self.assertTrue(data["rows"])
        self.assertTrue(all(row["plays"] == 0 for row in data["rows"]))

    def test_rows_are_newest_first_and_capped(self):
        history = [{"rom_id": 1, "played_at": "2026-07-01T10:00:00Z"}]
        app = _App(history=history)
        data = app.genre_shelves(limit=1, per=2)
        self.assertEqual(len(data["rows"]), 1)
        row = data["rows"][0]
        self.assertEqual(row["genre"], "Fighting")
        self.assertEqual([item["id"] for item in row["items"]], [5, 2])

    def test_history_for_a_game_that_left_the_library_is_ignored(self):
        app = _App(history=[{"rom_id": 999, "played_at": "2026-07-01T10:00:00Z"}])
        data = app.genre_shelves()
        self.assertEqual(data["basis"], "library")
        self.assertEqual(data["played"], 0)


if __name__ == "__main__":
    unittest.main()
