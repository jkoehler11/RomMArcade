"""Platform sort: the key, the order, and the seam between two pages."""
import unittest

from rommarcade.server import App, HttpError, _sort_params


def _rom(rom_id, name, platform, platform_id, created):
    return {
        "id": rom_id,
        "name": name,
        "platform_id": platform_id,
        "platform_slug": platform,
        "platform_fs_slug": platform,
        "platform_display_name": {
            "nes": "NES",
            "snes": "SNES",
            "genesis": "Genesis",
        }.get(platform, ""),
        "fs_size_bytes": rom_id * 10,
        "created_at": created,
        "files": [{"file_name": f"{name}.zip", "file_size_bytes": 10, "is_top_level": True,
                   "category": "game"}],
        "metadatum": {"genres": []},
    }


# Mixed on purpose: the names do not sort in the same order as their platforms,
# so a sort that only ordered by name would pass a weaker assertion by accident.
ROMS = [
    _rom(1, "Sonic the Hedgehog", "genesis", 9, "2026-01-01T00:00:00Z"),
    _rom(2, "Super Mario World", "snes", 22, "2026-02-01T00:00:00Z"),
    _rom(3, "Battletoads", "nes", 13, "2026-03-01T00:00:00Z"),
    _rom(4, "Zelda II", "nes", 13, "2026-04-01T00:00:00Z"),
    _rom(5, "ActRaiser", "snes", 22, "2026-05-01T00:00:00Z"),
    # No platform name at all: the bucket that has to come last.
    _rom(6, "Mystery Disc", "", 0, "2026-06-01T00:00:00Z"),
]

PLATFORMS = {
    "nes": {"id": 13, "slug": "nes", "fs_slug": "nes", "display_name": "NES"},
    "snes": {"id": 22, "slug": "snes", "fs_slug": "snes", "display_name": "SNES"},
    "genesis": {"id": 9, "slug": "genesis", "fs_slug": "genesis", "display_name": "Genesis"},
}


class _State:
    def history(self, limit=12):
        return []

    def install_for(self, rom_id):
        return None


class _App:
    """Only the App methods these reads touch, over an in-memory library."""

    roms = App.roms
    enrich_rom = App.enrich_rom
    _collection_grid = App._collection_grid

    def __init__(self):
        self._roms = [dict(rom) for rom in ROMS]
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


class SortVocabularyTests(unittest.TestCase):
    def test_platform_is_a_key_the_server_knows(self):
        # An unknown key falls back to name, so a missing row here would make
        # `sort=platform` silently mean "name" and every test below pass by
        # testing the wrong order.
        self.assertEqual(_sort_params("platform"), ("platform", "asc"))
        self.assertEqual(_sort_params("Platform"), ("platform", "asc"))


class PlatformOrderTests(unittest.TestCase):
    def names(self, data):
        return [row["name"] for row in data["items"]]

    def test_platform_then_name_and_no_platform_last(self):
        app = _App()
        data = app.roms(None, "", 50, 0, "platform")
        self.assertEqual(
            self.names(data),
            ["Sonic the Hedgehog", "Battletoads", "Zelda II", "ActRaiser", "Super Mario World", "Mystery Disc"],
        )

    def test_the_platforms_come_out_alphabetical(self):
        app = _App()
        data = app.roms(None, "", 50, 0, "platform")
        seen = []
        for row in data["items"]:
            name = row["platform_name"]
            if name and name not in seen:
                seen.append(name)
        self.assertEqual(seen, ["Genesis", "NES", "SNES"])
        self.assertEqual(data["items"][-1]["platform_name"], "")

    def test_page_two_continues_where_page_one_stopped(self):
        app = _App()
        first = app.roms(None, "", 2, 0, "platform")
        second = app.roms(None, "", 2, 2, "platform")
        third = app.roms(None, "", 2, 4, "platform")
        self.assertEqual(first["total"], 6)
        joined = self.names(first) + self.names(second) + self.names(third)
        self.assertEqual(joined, self.names(app.roms(None, "", 50, 0, "platform")))
        self.assertEqual(len(joined), len(set(joined)))

    def test_a_collection_takes_the_same_order(self):
        app = _App()
        wanted = {"id": 4, "name": "Mixed bag", "rom_ids": [1, 2, 3, 4, 6]}
        data = app._collection_grid(wanted, "platform")
        self.assertEqual(
            [row["name"] for row in data["items"]],
            ["Sonic the Hedgehog", "Battletoads", "Zelda II", "Super Mario World", "Mystery Disc"],
        )

    def test_name_sort_is_untouched_by_the_new_key(self):
        app = _App()
        data = app.roms(None, "", 50, 0, "name")
        self.assertEqual(
            self.names(data),
            ["ActRaiser", "Battletoads", "Mystery Disc", "Sonic the Hedgehog", "Super Mario World", "Zelda II"],
        )


if __name__ == "__main__":
    unittest.main()
