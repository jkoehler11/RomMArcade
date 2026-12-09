"""The game page's Files tab: RomM's database check, and removing a ROM.

RomM verifies a game, not a file, and its file route leaves a rom with no files
behind — so the two behaviours worth pinning are how the verification is put
next to each file, and that removing a game's last ROM removes the game rather
than orphaning the row.
"""

from __future__ import annotations

import os
import sys
import threading
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rommarcade.config import ConfigError
from rommarcade.romm import RomMError
from rommarcade.server import App, HttpError, _detail_files, _rom_verified_by

GAME_SHA1 = "a" * 40
HACK_SHA1 = "b" * 40


def _file(file_id: int, name: str, category: str = "game", **extra) -> dict:
    row = {
        "id": file_id,
        "file_name": name,
        "file_size_bytes": 1024,
        "is_top_level": True,
        "category": category,
        "missing_from_fs": False,
    }
    row.update(extra)
    return row


def _rom(**extra) -> dict:
    rom = {
        "id": 7,
        "name": "Chrono Trigger",
        "platform_slug": "snes",
        "platform_fs_slug": "snes",
        "sha1_hash": GAME_SHA1,
        "hasheous_metadata": {"nointro_match": True},
        "files": [_file(70, "Chrono Trigger.sfc", sha1_hash=GAME_SHA1)],
    }
    rom.update(extra)
    return rom


class DetailFilesTests(unittest.TestCase):
    def test_a_matched_game_marks_its_file_verified(self):
        rows = _detail_files(_rom())
        self.assertTrue(rows[0]["verified"])
        self.assertEqual(rows[0]["verified_by"], ["No-Intro"])
        self.assertTrue(rows[0]["is_rom"])
        self.assertTrue(rows[0]["last_rom"])
        self.assertEqual(rows[0]["hashes"], {"sha1": GAME_SHA1})

    def test_an_unmatched_game_marks_its_file_unverified(self):
        rows = _detail_files(_rom(hasheous_metadata={}))
        self.assertFalse(rows[0]["verified"])
        self.assertEqual(rows[0]["verified_by"], [])
        self.assertFalse(_rom_verified_by(_rom(hasheous_metadata={})))

    def test_retroachievements_counts_through_the_merged_metadata(self):
        rom = _rom(hasheous_metadata={}, merged_ra_metadata={"hash_match": True})
        self.assertEqual(_rom_verified_by(rom), ["RetroAchievements"])
        self.assertTrue(_detail_files(rom)[0]["verified"])

    def test_mame_and_redump_each_report_two_flags(self):
        rom = _rom(hasheous_metadata={"mame_arcade_match": True,
                                      "mame_redump_match": True})
        self.assertEqual(_rom_verified_by(rom), ["Redump", "MAME"])

    def test_media_rows_are_not_roms_and_carry_no_check(self):
        rom = _rom(files=[
            _file(70, "Chrono Trigger.sfc", sha1_hash=GAME_SHA1),
            _file(71, "Manual.pdf", "manual"),
            _file(72, "Patch.ips", "patch"),
        ])
        rows = {row["file_name"]: row for row in _detail_files(rom)}
        self.assertFalse(rows["Manual.pdf"]["is_rom"])
        self.assertFalse(rows["Manual.pdf"]["verified"])
        self.assertEqual(rows["Manual.pdf"]["verified_by"], [])
        # A patch is applied over the game, not a second ROM: the game file is
        # still the only one, so removing it is removing the game.
        self.assertFalse(rows["Patch.ips"]["is_rom"])
        self.assertTrue(rows["Chrono Trigger.sfc"]["last_rom"])
        self.assertFalse(rows["Patch.ips"]["last_rom"])

    def test_only_the_file_whose_hash_matched_is_verified(self):
        rom = _rom(files=[
            _file(70, "Chrono Trigger.sfc", sha1_hash=GAME_SHA1),
            _file(71, "Chrono Trigger (Hack).sfc", "hack", sha1_hash=HACK_SHA1),
        ])
        rows = {row["file_name"]: row for row in _detail_files(rom)}
        self.assertTrue(rows["Chrono Trigger.sfc"]["verified"])
        self.assertFalse(rows["Chrono Trigger (Hack).sfc"]["verified"])
        # Two ROMs: neither removal takes the game with it.
        self.assertFalse(rows["Chrono Trigger.sfc"]["last_rom"])
        self.assertFalse(rows["Chrono Trigger (Hack).sfc"]["last_rom"])

    def test_a_folder_whose_hashes_are_accumulated_marks_its_files(self):
        # RomM stores a folder's hashes as its files' put together, so no single
        # file matches; the folder as a whole is what the scan matched.
        rom = _rom(has_multiple_files=True, sha1_hash="f" * 40, files=[
            _file(70, "Disc 1.chd", sha1_hash=GAME_SHA1),
            _file(71, "Disc 2.chd", sha1_hash=HACK_SHA1),
        ])
        rows = _detail_files(rom)
        self.assertTrue(all(row["verified"] for row in rows))

    def test_an_archive_is_identified_by_its_largest_member(self):
        rom = _rom(files=[
            _file(70, "Chrono Trigger.zip", sha1_hash="c" * 40, archive_members=[
                {"name": "Readme.txt", "size": 10, "sha1_hash": "d" * 40},
                {"name": "Chrono Trigger.sfc", "size": 4096, "sha1_hash": GAME_SHA1},
            ]),
        ])
        self.assertTrue(_detail_files(rom)[0]["verified"])

    def test_the_detail_payload_carries_the_rows(self):
        fields = _App(_Client(), _rom()).enrich_rom(_rom(), detail=True)
        self.assertTrue(fields["files"][0]["verified"])
        self.assertEqual(fields["files"][0]["verified_by"], ["No-Intro"])


class _Client:
    def __init__(self, *, error: RomMError | None = None, whole=None):
        self.error = error
        self.whole = whole if whole is not None else {"successful_items": 1}
        self.calls = []

    def delete_rom_file(self, rom_id, file_id):
        self.calls.append(("file", rom_id, file_id))
        if self.error:
            raise self.error
        return None

    def delete_rom(self, rom_id):
        self.calls.append(("game", rom_id))
        if self.error:
            raise self.error
        return self.whole


class _Config:
    def get(self):
        return {"active_server": "srv"}


class _State:
    def install_for(self, rom_id):
        return None


class _App:
    enrich_rom = App.enrich_rom
    # Not what these tests are about; the flags read from the collections API.
    favorite_ids = staticmethod(lambda: set())
    play_next_ids = staticmethod(lambda: set())
    delete_rom_file = App.delete_rom_file

    def __init__(self, client, rom: dict):
        self.config = _Config()
        self.state = _State()
        self._client = client
        self._cache = {"library": object(), "platforms": object(),
                       "rom:srv:7": object(), "music:home:srv": object()}
        self._lock = threading.RLock()
        self._rom = rom
        self.forgotten = []
        self.warmed = 0
        self.logged = []

    def client(self, server=None):
        return self._client

    def active_server(self):
        return {"id": "srv"}

    def log(self, message):
        self.logged.append(message)

    def resolve_platform(self, value):
        raise HttpError(404, "no mapping")

    def rom_detail(self, rom_id, use_cache=True):
        return self._rom

    def _cache_get(self, key, ttl):
        return self._cache.get(key)

    def _cache_set(self, key, value):
        self._cache[key] = value
        return value

    def _forget_key(self, prefix, rom_id=None):
        self.forgotten.append(prefix)
        for key in [name for name in self._cache if name.startswith(prefix)]:
            self._cache.pop(key, None)

    def _warm_platforms(self):
        self.warmed += 1

    def _soundtrack_changed(self, rom_id):
        self._forget_key("music:", int(rom_id))
        self._forget_rom(int(rom_id))

    def _forget_rom(self, rom_id):
        self._cache.pop(f"rom:srv:{int(rom_id)}", None)


class DeleteFileTests(unittest.TestCase):
    def test_the_last_rom_removes_the_game(self):
        client = _Client()
        app = _App(client, _rom())
        data = app.delete_rom_file(7, 70)
        self.assertEqual(client.calls, [("game", 7)])
        self.assertTrue(data["game_removed"])
        self.assertEqual(data["files_left"], 0)
        self.assertEqual(data["removed"]["file_name"], "Chrono Trigger.sfc")
        # The shelf and the platform counts mention the game; the page's cache
        # and the jukebox rows do too.
        self.assertIn("library", app.forgotten)
        self.assertIn("platforms", app.forgotten)
        self.assertNotIn("rom:srv:7", app._cache)
        self.assertEqual(app.warmed, 1)

    def test_a_second_rom_is_removed_on_its_own(self):
        client = _Client()
        app = _App(client, _rom(files=[
            _file(70, "Chrono Trigger.sfc", sha1_hash=GAME_SHA1),
            _file(71, "Chrono Trigger (Hack).sfc", "hack", sha1_hash=HACK_SHA1),
        ]))
        data = app.delete_rom_file(7, 71)
        self.assertEqual(client.calls, [("file", 7, 71)])
        self.assertFalse(data["game_removed"])
        self.assertEqual(data["files_left"], 1)

    def test_a_media_file_is_refused(self):
        app = _App(_Client(), _rom(files=[
            _file(70, "Chrono Trigger.sfc", sha1_hash=GAME_SHA1),
            _file(71, "Manual.pdf", "manual"),
        ]))
        with self.assertRaises(ConfigError):
            app.delete_rom_file(7, 71)

    def test_a_file_that_is_not_on_the_game_is_a_404(self):
        app = _App(_Client(), _rom())
        with self.assertRaises(HttpError) as caught:
            app.delete_rom_file(7, 999)
        self.assertEqual(caught.exception.status, 404)

    def test_a_token_without_the_delete_grant_explains_itself(self):
        client = _Client(error=RomMError("Forbidden", status=403))
        app = _App(client, _rom())
        with self.assertRaises(ConfigError) as caught:
            app.delete_rom_file(7, 70)
        self.assertIn("roms.write", str(caught.exception))

    def test_a_refused_game_removal_keeps_the_game(self):
        client = _Client(whole={"successful_items": 0,
                                "failed_ids": [7], "errors": ["disk is read-only"]})
        app = _App(client, _rom())
        with self.assertRaises(HttpError) as caught:
            app.delete_rom_file(7, 70)
        self.assertEqual(caught.exception.status, 409)
        self.assertIn("read-only", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
