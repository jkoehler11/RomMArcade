"""The list view's columns and sort vocabulary.

RomM's gallery list is a table of merged metadata: release date, rating,
HowLongToBeat length, languages and regions alongside the size and the date
added.  Those fields must be on every list row (not only the detail page) and
the header columns must be genuine server sorts with missing values last.
"""
import unittest

from rommarcade.server import App, HttpError, _sort_params


def _rom(rom_id, name, platform, created, **extra):
    meta = {
        "genres": [],
        "first_release_date": 631152000000 + rom_id * 1000,
        "average_rating": 5.0 + rom_id,
    }
    meta.update(extra.pop("metadatum", {}))
    row = {
        "id": rom_id,
        "name": name,
        "platform_id": 13 if platform == "nes" else 22,
        "platform_slug": platform,
        "platform_fs_slug": platform,
        "platform_display_name": platform.upper(),
        "fs_size_bytes": rom_id * 100,
        "created_at": created,
        "fs_name": f"{name}.zip",
        "languages": ["English"],
        "regions": ["USA"],
        "files": [{"file_name": f"{name}.zip", "file_size_bytes": 10,
                   "is_top_level": True, "category": "game"}],
        "metadatum": meta,
        "hltb_metadata": {"main_story": 3600 * rom_id} if rom_id % 2 else {},
        **extra,
    }
    return row


PLATFORMS = {
    "nes": {"id": 13, "slug": "nes", "fs_slug": "nes", "display_name": "NES"},
    "snes": {"id": 22, "slug": "snes", "fs_slug": "snes", "display_name": "SNES"},
}


class _State:
    def install_for(self, rom_id):
        return None


class _App:
    roms = App.roms
    enrich_rom = App.enrich_rom
    _collection_grid = App._collection_grid

    def __init__(self, roms):
        self._roms = [dict(rom) for rom in roms]
        self.state = _State()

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


class EnrichColumnsTests(unittest.TestCase):
    def test_list_rows_carry_the_table_columns_without_detail(self):
        rom = _rom(1, "ActRaiser", "snes", "2026-02-14T06:34:07+00:00",
                   languages=["English", "Japanese"], regions=["USA", "Europe"],
                   metadatum={"first_release_date": 631152000000,
                              "average_rating": 8.4},
                   hltb_metadata={"main_story": 72000})
        row = _App([rom]).roms(None, "", 10, 0, "name")["items"][0]
        self.assertEqual(row["fs_name"], "ActRaiser.zip")
        self.assertEqual(row["created_at"], "2026-02-14T06:34:07+00:00")
        self.assertEqual(row["first_release_date"], 631152000000)
        self.assertEqual(row["average_rating"], 8.4)
        self.assertEqual(row["hltb_main_story"], 72000)
        self.assertEqual(row["languages"], ["English", "Japanese"])
        self.assertEqual(row["regions"], ["USA", "Europe"])

    def test_missing_and_odd_metadata_shapes_are_empty_not_an_error(self):
        rom = _rom(2, "DoaE 2.0", "nes", "2026-02-14T00:00:00+00:00")
        rom["metadatum"] = {"first_release_date": None, "average_rating": None}
        rom["hltb_metadata"] = None
        rom["languages"] = None
        rom["regions"] = ["USA"]
        row = _App([rom]).roms(None, "", 10, 0, "name")["items"][0]
        self.assertIsNone(row["first_release_date"])
        self.assertIsNone(row["average_rating"])
        self.assertIsNone(row["hltb_main_story"])
        self.assertEqual(row["languages"], [])
        self.assertEqual(row["regions"], ["USA"])

    def test_rating_and_release_accept_numeric_strings_and_seconds(self):
        rom = _rom(3, "Chrono Trigger", "snes", "")
        rom["metadatum"] = {"first_release_date": 631152000, "average_rating": "9.1"}
        row = _App([rom]).roms(None, "", 10, 0, "name")["items"][0]
        self.assertEqual(row["first_release_date"], 631152000000)
        self.assertEqual(row["average_rating"], 9.1)


class ListSortTests(unittest.TestCase):
    def cells(self, data):
        return [(row["name"], row["first_release_date"], row["average_rating"],
                 row["hltb_main_story"]) for row in data["items"]]

    def test_the_header_keys_are_the_server_vocabulary(self):
        self.assertEqual(_sort_params("released"), ("released", "desc"))
        self.assertEqual(_sort_params("released_asc"), ("released", "asc"))
        self.assertEqual(_sort_params("rating"), ("rating", "desc"))
        self.assertEqual(_sort_params("rating_asc"), ("rating", "asc"))
        self.assertEqual(_sort_params("length"), ("length", "desc"))
        self.assertEqual(_sort_params("length_asc"), ("length", "asc"))
        self.assertEqual(_sort_params("title_desc"), ("name", "desc"))
        self.assertEqual(_sort_params("platform_desc"), ("platform", "desc"))

    def test_released_sorts_dates_with_missing_last_either_way(self):
        roms = [
            _rom(1, "Old", "nes", "", metadatum={"first_release_date": 631152000000}),
            _rom(2, "None", "nes", "", metadatum={"first_release_date": None}),
            _rom(3, "New", "snes", "", metadatum={"first_release_date": 1262304000000}),
        ]
        app = _App(roms)
        desc = app.roms(None, "", 10, 0, "released")["items"]
        self.assertEqual([row["name"] for row in desc], ["New", "Old", "None"])
        asc = app.roms(None, "", 10, 0, "released_asc")["items"]
        self.assertEqual([row["name"] for row in asc], ["Old", "New", "None"])

    def test_rating_and_length_sort_with_missing_last(self):
        roms = [
            _rom(1, "Mid", "nes", "", metadatum={"average_rating": 7.5},
                 hltb_metadata={"main_story": 36000}),
            _rom(2, "None", "nes", "", metadatum={"average_rating": None},
                 hltb_metadata={}),
            _rom(3, "Top", "snes", "", metadatum={"average_rating": 9.2},
                 hltb_metadata={"main_story": 72000}),
        ]
        app = _App(roms)
        self.assertEqual([row["name"] for row in app.roms(None, "", 10, 0, "rating")["items"]],
                         ["Top", "Mid", "None"])
        self.assertEqual([row["name"] for row in app.roms(None, "", 10, 0, "rating_asc")["items"]],
                         ["Mid", "Top", "None"])
        self.assertEqual([row["name"] for row in app.roms(None, "", 10, 0, "length")["items"]],
                         ["Top", "Mid", "None"])
        self.assertEqual([row["name"] for row in app.roms(None, "", 10, 0, "length_asc")["items"]],
                         ["Mid", "Top", "None"])

    def test_platform_desc_keeps_missing_last_and_names_ordered_inside(self):
        roms = [
            _rom(1, "Zed", "snes", ""),
            _rom(2, "Alpha", "nes", ""),
            _rom(3, "Missing", "", ""),
            _rom(4, "Beta", "snes", ""),
        ]
        roms[2]["platform_display_name"] = ""
        items = _App(roms).roms(None, "", 10, 0, "platform_desc")["items"]
        self.assertEqual([row["name"] for row in items], ["Beta", "Zed", "Alpha", "Missing"])


if __name__ == "__main__":
    unittest.main()
