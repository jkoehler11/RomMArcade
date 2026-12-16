"""The RomM surfaces on a game page: similar games, metadata, patching.

The fake client is injected the way `test_notes_achievements` does it: the real
App methods run against a stand-in that answers only the calls under test.
"""

from __future__ import annotations

import os
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rommarcade.romm import RomMError
from rommarcade.server import (
    App,
    _age_rating_rows,
    _hero_candidates,
    _igdb_card_rows,
    PATCH_DISK_RESERVE,
)


ROM = {
    "id": 415,
    "name": "Shenmue II",
    "platform_slug": "dc",
    "platform_fs_slug": "dreamcast",
    "fs_size_bytes": 4096,
    "metadatum": {
        "genres": ["Adventure", "Role-playing (RPG)"],
        "franchises": ["Shenmue"],
        "collections": ["Shenmue"],
        "companies": ["Microsoft Game Studios", "Sega", "Sega AM2"],
        "developers": [],
        "publishers": [],
        "game_modes": ["Single player"],
        "age_ratings": ["12", "MA 15+", "T", "ESRB:M"],
        "player_count": "1",
        "first_release_date": 997056000000,
    },
    "igdb_metadata": {
        "age_ratings": [
            {"rating": "12", "category": "PEGI"},
            {"rating": "MA 15+", "category": "ACB"},
            {"rating": "T", "category": "ESRB"},
        ],
        "similar_games": [
            {"id": 1217, "name": "Shenmue", "slug": "shenmue",
             "type": "similar", "cover_url": "https://images.igdb.com/a.jpg"},
            {"id": 11542, "name": "Shenmue III", "slug": "shenmue-iii",
             "type": "similar", "cover_url": ""},
        ],
    },
    "hltb_metadata": {"main_story": 72000, "main_story_count": 10},
    "files": [
        {"id": 133338, "file_name": "Shenmue II (PAL)(Disc 1 of 4).chd",
         "file_size_bytes": 4096, "is_top_level": True, "category": "game"},
        {"id": 133400, "file_name": "Translation.ips",
         "file_size_bytes": 16, "is_top_level": True, "category": "patch"},
    ],
}


class _Config:
    def __init__(self):
        self.data = {"active_server": "srv", "servers": [
            {"id": "srv", "url": "http://romm", "auth": "token", "name": "RomM"}]}

    def get(self):
        return self.data


class _Response:
    def __init__(self, payload: bytes, headers: dict[str, str] | None = None):
        self.headers = headers if headers is not None else {"Content-Length": str(len(payload))}
        self._chunks = [payload] if payload else []
        self.closed = False

    def read(self, amount: int = -1):
        return self._chunks.pop(0) if self._chunks else b""

    def close(self):
        self.closed = True


class _Client:
    def __init__(self, *, similar=None, similar_error=None, igdb=None,
                 heartbeat=None, heartbeat_error=None, response=None,
                 patch_error=None):
        self.similar_rows = similar if similar is not None else []
        self.similar_error = similar_error
        self.igdb_row = igdb
        self.heartbeat_row = heartbeat if heartbeat is not None else {}
        self.heartbeat_error = heartbeat_error
        self.response = response
        self.patch_error = patch_error
        self.calls = []
        self.patch_call = None

    def similar_roms(self, rom_id, limit=12):
        self.calls.append(("similar", rom_id, limit))
        if self.similar_error:
            raise self.similar_error
        return self.similar_rows

    def rom_by_igdb(self, igdb_id):
        self.calls.append(("igdb", igdb_id))
        return self.igdb_row

    def heartbeat(self):
        if self.heartbeat_error:
            raise self.heartbeat_error
        return self.heartbeat_row

    def patch_rom(self, file_id, **kwargs):
        self.patch_call = (file_id, kwargs)
        if self.patch_error:
            raise self.patch_error
        return self.response


class _State:
    def install_for(self, rom_id):
        return None


class _App:
    enrich_rom = App.enrich_rom
    # The favorites and Play Next sets need the collections API; these tests
    # are about the metadata blocks, so empty sets are the honest stand-in.
    favorite_ids = staticmethod(lambda: set())
    play_next_ids = staticmethod(lambda: set())
    rom_similar = App.rom_similar
    rom_by_igdb = App.rom_by_igdb
    patcher_capabilities = App.patcher_capabilities
    _patch_folder = App._patch_folder
    rom_patch = App.rom_patch
    _upload_body = staticmethod(App._upload_body)

    def __init__(self, client, rom=None, mapping=None, upload=None, library=None):
        self.config = _Config()
        self.state = _State()
        self._client = client
        self._cache = {}
        self._lock = threading.RLock()
        self._rom = rom or dict(ROM)
        if mapping is not None:
            self._rom = dict(self._rom, mapping={"dir": mapping})
        self._upload = upload
        self.upload_calls = []
        self._library = library if library is not None else []

    def library_roms(self):
        return self._library

    def client(self, server=None):
        return self._client

    def active_server(self):
        return self.config.get()["servers"][0]

    def log(self, message):
        pass

    def resolve_platform(self, value):
        from rommarcade.server import HttpError
        raise HttpError(404, "no mapping")

    def _cache_get(self, key, ttl):
        return self._cache.get(key)

    def _cache_set(self, key, value):
        self._cache[key] = value
        return value

    def rom_detail(self, rom_id, use_cache=True):
        return dict(self._rom)

    def upload_rom(self, platform_key, file_name, total_size, reader, folder=""):
        content = reader.read()
        self.upload_calls.append((platform_key, file_name, total_size, content))
        return self._upload or {"file": file_name, "bytes": total_size}


class AgeRatingTests(unittest.TestCase):
    def test_provider_rows_label_the_merged_list(self):
        rows = _age_rating_rows(ROM)
        self.assertEqual([row["label"] for row in rows],
                         ["PEGI: 12", "ACB: MA 15+", "ESRB: T", "ESRB: M"])

    def test_a_duplicate_rating_consumes_the_queue_in_order(self):
        rom = dict(ROM, metadatum=dict(ROM["metadatum"], age_ratings=["T", "T"]),
                   igdb_metadata={"age_ratings": [
                       {"rating": "T", "category": "ESRB"},
                       {"rating": "T", "category": "CERO"},
                   ]})
        self.assertEqual([row["label"] for row in _age_rating_rows(rom)],
                         ["ESRB: T", "CERO: T"])

    def test_screenscraper_supplies_the_category_when_igdb_does_not(self):
        rom = {"metadatum": {"age_ratings": ["16"]},
               "igdb_metadata": {"age_ratings": []},
               "ss_metadata": {"age_ratings": [{"rating": "16", "category": "PEGI"}]}}
        self.assertEqual(_age_rating_rows(rom)[0]["label"], "PEGI: 16")

    def test_an_unknown_rating_keeps_its_raw_text(self):
        rom = {"metadatum": {"age_ratings": ["Everyone"]}}
        self.assertEqual(_age_rating_rows(rom)[0],
                         {"rating": "Everyone", "category": "", "label": "Everyone"})

    def test_igdb_cards_are_bounded(self):
        rows = _igdb_card_rows(ROM["igdb_metadata"]["similar_games"])
        self.assertEqual(rows[0], {"igdb_id": 1217, "name": "Shenmue",
                                   "slug": "shenmue",
                                   "cover_url": "https://images.igdb.com/a.jpg"})
        self.assertEqual(rows[1]["igdb_id"], 11542)


class EnrichTests(unittest.TestCase):
    def test_detail_carries_metadata_and_file_ids(self):
        fields = _App(_Client()).enrich_rom(dict(ROM), detail=True)
        self.assertEqual(fields["companies"], ["Microsoft Game Studios", "Sega", "Sega AM2"])
        self.assertEqual(fields["age_ratings"][2]["label"], "ESRB: T")
        self.assertEqual(fields["hltb"]["main_story"], 72000)
        self.assertEqual(fields["files"][0]["id"], 133338)
        self.assertEqual(fields["files"][0]["category"], "game")
        self.assertEqual(fields["similar_igdb"][0]["igdb_id"], 1217)
        self.assertEqual(fields["release_year"], 2001)
        self.assertEqual(fields["patch_folder"], "")

    def test_a_missing_metadata_block_is_empty_not_none(self):
        fields = _App(_Client()).enrich_rom({"id": 1}, detail=True)
        self.assertEqual(fields["age_ratings"], [])
        self.assertEqual(fields["hltb"], {})
        self.assertEqual(fields["similar_igdb"], [])


class HeroArtworkTests(unittest.TestCase):
    def detail(self, **extra):
        return _App(_Client()).enrich_rom(dict(ROM, **extra), detail=True)

    def test_a_screenshot_is_the_banner_when_no_wide_art_exists(self):
        fields = self.detail(merged_screenshots=[
            "/assets/romm/resources/roms/1/415/screenshots/0.jpg",
            "/assets/romm/resources/roms/1/415/screenshots/1.jpg",
        ])
        self.assertEqual(fields["hero"], "/api/hero/415")
        self.assertEqual(fields["hero_source"], "screenshot")
        candidates = _hero_candidates(dict(
            ROM, merged_screenshots=["/assets/romm/resources/roms/1/415/screenshots/0.jpg"]
        ))
        self.assertEqual(candidates, [(
            "screenshot", "/assets/romm/resources/roms/1/415/screenshots/0.jpg"
        )])

    def test_romm_artwork_slot_wins_over_a_screenshot(self):
        fields = self.detail(
            resolved_artwork=[
                {"slot": "fanart", "url": "/assets/romm/resources/roms/1/415/fanart/fanart.png?ts=1"},
                {"slot": "cover", "url": "/assets/romm/resources/roms/1/415/cover/big.png"},
            ],
            merged_screenshots=["/assets/romm/resources/roms/1/415/screenshots/0.jpg"],
        )
        self.assertEqual(fields["hero_source"], "fanart")
        self.assertEqual(_hero_candidates(dict(
            ROM,
            resolved_artwork=[{"slot": "fanart", "url": "/assets/romm/resources/roms/1/415/fanart/fanart.png?ts=1"}],
        )), [("fanart", "/assets/romm/resources/roms/1/415/fanart/fanart.png?ts=1")])

    def test_a_hero_slot_beats_fanart_and_video_entries_are_skipped(self):
        rom = dict(ROM, resolved_artwork=[
            {"slot": "hero", "url": "/assets/romm/resources/roms/1/415/hero/video.webm", "is_video": True},
            {"slot": "fanart", "url": "/assets/romm/resources/roms/1/415/fanart/fanart.png"},
            {"slot": "hero", "url": "/assets/romm/resources/roms/1/415/hero/hero.png"},
        ])
        self.assertEqual(_hero_candidates(rom)[0],
                         ("hero", "/assets/romm/resources/roms/1/415/hero/hero.png"))

    def test_screenscraper_fanart_is_used_from_its_stored_path_or_url(self):
        stored = self.detail(ss_metadata={"fanart_path": "roms/13/415/fanart/fanart.png"})
        self.assertEqual(stored["hero_source"], "fanart")
        self.assertEqual(_hero_candidates(dict(
            ROM, ss_metadata={"fanart_path": "roms/13/415/fanart/fanart.png"},
        )), [("fanart", "/assets/romm/resources/roms/13/415/fanart/fanart.png")])
        remote = "https://neoclone.screenscraper.fr/api2/mediaJeu.php?devid=x&media=fanart"
        fields = self.detail(ss_metadata={"fanart_url": remote})
        self.assertEqual(fields["hero_source"], "fanart")
        self.assertEqual(_hero_candidates(dict(ROM, ss_metadata={"fanart_url": remote})),
                         [("fanart", remote)])

    def test_the_cover_is_only_named_once_the_wide_art_runs_out(self):
        with_cover = self.detail(path_cover_large="/assets/roms/13/415/cover/big.png")
        self.assertEqual(with_cover["hero"], "")
        self.assertEqual(with_cover["hero_source"], "cover")
        bare = self.detail(path_cover_large="", url_cover="")
        self.assertEqual(bare["hero"], "")
        self.assertEqual(bare["hero_source"], "")


class SimilarTests(unittest.TestCase):
    def test_rows_are_mapped_for_cards(self):
        client = _Client(similar=[{
            "rom": {"id": 414, "name": "Shenmue", "platform_display_name": "Dreamcast",
                    "platform_slug": "dc", "path_cover_large": "/a.jpg"},
            "score": 0.795234,
            "reasons": [{"facet": "collection", "value": "Shenmue"},
                        {"facet": "igdb", "value": "similar"}],
        }])
        data = _App(client).rom_similar(415)
        self.assertFalse(data["unsupported"])
        self.assertEqual(data["items"][0]["id"], 414)
        self.assertEqual(data["items"][0]["score"], 0.7952)
        self.assertEqual(data["items"][0]["reasons"][0]["facet"], "collection")

    def test_a_second_read_comes_from_the_cache(self):
        client = _Client(similar=[])
        app = _App(client)
        app.rom_similar(415)
        app.rom_similar(415)
        self.assertEqual(len(client.calls), 1)

    def test_a_server_without_the_index_degrades_to_igdb(self):
        client = _Client(similar_error=RomMError("Not Found", 404))
        data = _App(client).rom_similar(415)
        self.assertTrue(data["unsupported"])
        self.assertEqual(data["items"], [])

    def test_a_row_the_shelf_refused_opens_the_playable_sibling(self):
        # RomM indexed a save file (940) as a game; the shelf only keeps the
        # real ROM (752), so the card must point at the ROM.
        client = _Client(similar=[{
            "rom": {"id": 940, "name": "Banjo-Kazooie", "platform_slug": "n64",
                    "platform_display_name": "Nintendo 64",
                    "sibling_roms": [{"id": 752, "name": "Banjo-Kazooie"}]},
            "score": 0.2763,
            "reasons": [{"facet": "developer", "value": "Rare"}],
        }])
        library = [{"id": 752, "name": "Banjo-Kazooie", "platform_slug": "n64",
                    "platform_display_name": "Nintendo 64",
                    "path_cover_large": "/assets/romm/resources/roms/11/752/cover/big.png"}]
        data = _App(client, library=library).rom_similar(685)
        self.assertEqual([item["id"] for item in data["items"]], [752])
        self.assertTrue(data["items"][0]["cover"])
        self.assertEqual(data["items"][0]["score"], 0.2763)

    def test_a_row_with_no_playable_sibling_is_dropped(self):
        client = _Client(similar=[{
            "rom": {"id": 940, "name": "Banjo-Kazooie", "platform_slug": "n64",
                    "sibling_roms": [{"id": 147, "name": "Banjo-Kazooie"}]},
            "score": 0.2,
            "reasons": [],
        }])
        library = [{"id": 500, "name": "Conker's Bad Fur Day", "platform_slug": "n64"}]
        data = _App(client, library=library).rom_similar(685)
        self.assertEqual(data["items"], [])

    def test_a_sibling_with_another_title_is_not_substituted(self):
        client = _Client(similar=[{
            "rom": {"id": 900, "name": "Super Mario RPG", "platform_slug": "snes",
                    "sibling_roms": [{"id": 901, "name": "Super Mario All-Stars"}]},
            "score": 0.2,
            "reasons": [],
        }])
        library = [{"id": 901, "name": "Super Mario All-Stars", "platform_slug": "snes"}]
        data = _App(client, library=library).rom_similar(10)
        self.assertEqual(data["items"], [])

    def test_two_rows_for_one_game_paint_one_card(self):
        client = _Client(similar=[
            {"rom": {"id": 940, "name": "Banjo-Kazooie", "platform_slug": "n64",
                     "sibling_roms": [{"id": 752, "name": "Banjo-Kazooie"}]},
             "score": 0.27, "reasons": []},
            {"rom": {"id": 752, "name": "Banjo-Kazooie", "platform_slug": "n64"},
             "score": 0.25, "reasons": []},
        ])
        library = [{"id": 752, "name": "Banjo-Kazooie", "platform_slug": "n64",
                    "path_cover_large": "/b.png"}]
        data = _App(client, library=library).rom_similar(685)
        self.assertEqual([item["id"] for item in data["items"]], [752])
        self.assertEqual(data["items"][0]["score"], 0.27)

    def test_igdb_lookup_returns_the_local_id_and_caches_it(self):
        client = _Client(igdb={"id": 414, "name": "Shenmue"})
        app = _App(client)
        self.assertEqual(app.rom_by_igdb(1217), {"id": 414, "name": "Shenmue"})
        self.assertEqual(app.rom_by_igdb(1217), {"id": 414, "name": "Shenmue"})
        self.assertEqual(len(client.calls), 1)

    def test_igdb_lookup_answers_none_when_the_game_is_not_here(self):
        self.assertIsNone(_App(_Client(igdb=None)).rom_by_igdb(9999))

    def test_patcher_capabilities_come_from_the_heartbeat(self):
        client = _Client(heartbeat={"ROM_PATCHER": {"SUPPORTED_EXTENSIONS": [".bps", ".ips"]}})
        self.assertEqual(_App(client).patcher_capabilities()["extensions"], [".bps", ".ips"])

    def test_a_failed_heartbeat_answers_an_empty_list(self):
        client = _Client(heartbeat_error=RomMError("down"))
        self.assertEqual(_App(client).patcher_capabilities()["extensions"], [])


class PatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = self.tmp.name
        os.makedirs(os.path.join(self.folder), exist_ok=True)

    def tearDown(self):
        self.tmp.cleanup()

    def _app(self, client, **kwargs):
        return _App(client, mapping=self.folder, **kwargs)

    def test_a_library_patch_is_applied_and_written_atomically(self):
        response = _Response(b"patched-bytes", {"Content-Length": "13",
                                                 "X-Patch-Validated": "true"})
        client = _Client(response=response)
        data = self._app(client).rom_patch(415, {"file_id": 133338, "patch_file_id": 133400})
        self.assertIsNotNone(client.patch_call)
        assert client.patch_call is not None
        self.assertEqual(client.patch_call[0], 133338)
        self.assertEqual(client.patch_call[1]["patch_file_id"], 133400)
        self.assertIsNone(client.patch_call[1]["patch_file"])
        final = os.path.join(self.folder, "Shenmue II (PAL)(Disc 1 of 4) (patched-Translation).chd")
        self.assertEqual(data["file"], final)
        with open(final, "rb") as handle:
            self.assertEqual(handle.read(), b"patched-bytes")
        self.assertTrue(data["validated"])
        self.assertFalse(os.path.exists(final + ".part"))
        self.assertFalse(os.path.exists(os.path.join(self.folder, ".Shenmue II (PAL)(Disc 1 of 4) (patched-Translation).chd.part")))
        self.assertTrue(response.closed)

    def test_an_uploaded_patch_travels_as_a_file_part(self):
        response = _Response(b"x", {"Content-Length": "1", "X-Patch-Validated": "true"})
        client = _Client(response=response)
        self._app(client).rom_patch(415, {
            "file_id": 133338,
            "patch": {"file_name": "fix.ips", "content": "UEFUQ0g="},
            "output_name": "Custom",
        })
        self.assertIsNotNone(client.patch_call)
        assert client.patch_call is not None
        self.assertEqual(client.patch_call[1]["patch_file"], ("fix.ips", b"PATCH"))
        self.assertIsNone(client.patch_call[1]["patch_file_id"])
        self.assertTrue(client.patch_call[1]["output_file_name"].endswith("Custom"))

    def test_exactly_one_patch_source_is_required(self):
        for body in ({"file_id": 133338},
                     {"file_id": 133338, "patch_file_id": 133400,
                      "patch": {"file_name": "x.ips", "content": "UA=="}}):
            with self.assertRaises(Exception) as caught:
                self._app(_Client(response=_Response(b"x"))).rom_patch(415, body)
            self.assertIn("exactly one", str(caught.exception).lower())

    def test_a_base_file_from_another_game_is_refused(self):
        with self.assertRaises(Exception) as caught:
            self._app(_Client()).rom_patch(415, {"file_id": 999, "patch_file_id": 133400})
        self.assertIn("belongs to this title", str(caught.exception))

    def test_a_patch_file_outside_this_game_is_refused(self):
        with self.assertRaises(Exception) as caught:
            self._app(_Client()).rom_patch(415, {"file_id": 133338, "patch_file_id": 133338})
        self.assertIn("patch files", str(caught.exception))

    def test_a_path_in_the_output_name_is_reduced_to_its_basename(self):
        response = _Response(b"x", {"Content-Length": "1", "X-Patch-Validated": "true"})
        data = self._app(_Client(response=response)).rom_patch(415, {
            "file_id": 133338, "patch_file_id": 133400, "output_name": "../../evil",
        })
        self.assertEqual(os.path.basename(data["file"]), "evil.chd")
        self.assertEqual(os.path.dirname(data["file"]), self.folder)

    def test_an_existing_output_is_never_overwritten(self):
        name = "Shenmue II (PAL)(Disc 1 of 4) (patched-Translation).chd"
        with open(os.path.join(self.folder, name), "wb") as handle:
            handle.write(b"old")
        with self.assertRaises(Exception) as caught:
            self._app(_Client(response=_Response(b"new"))).rom_patch(
                415, {"file_id": 133338, "patch_file_id": 133400})
        self.assertIn("already exists", str(caught.exception))

    def test_the_validation_header_is_surfaced(self):
        response = _Response(b"x", {"Content-Length": "1", "X-Patch-Validated": "false"})
        data = self._app(_Client(response=response)).rom_patch(
            415, {"file_id": 133338, "patch_file_id": 133400})
        self.assertFalse(data["validated"])

    def test_a_short_disk_refuses_before_streaming(self):
        response = _Response(b"x", {"Content-Length": "999999999"})
        with mock.patch("rommarcade.server.shutil.disk_usage",
                        return_value=types.SimpleNamespace(free=PATCH_DISK_RESERVE)):
            with self.assertRaises(Exception) as caught:
                self._app(_Client(response=response)).rom_patch(
                    415, {"file_id": 133338, "patch_file_id": 133400})
        self.assertIn("free space", str(caught.exception))

    def test_an_empty_response_leaves_no_part_file(self):
        response = _Response(b"", {"Content-Length": "0"})
        with self.assertRaises(Exception) as caught:
            self._app(_Client(response=response)).rom_patch(
                415, {"file_id": 133338, "patch_file_id": 133400})
        self.assertIn("empty", str(caught.exception))
        self.assertEqual([name for name in os.listdir(self.folder) if name.endswith(".part")], [])

    def test_add_to_romm_streams_the_written_file_into_the_uploader(self):
        response = _Response(b"patched", {"Content-Length": "7", "X-Patch-Validated": "true"})
        app = self._app(_Client(response=response))
        app.rom_patch(415, {"file_id": 133338, "patch_file_id": 133400, "add_to_romm": True})
        self.assertEqual(app.upload_calls[0][0], "dreamcast")
        self.assertEqual(app.upload_calls[0][3], b"patched")

    def test_a_one_member_archive_supplies_its_member_name(self):
        rom = dict(ROM, files=[
            {"id": 133338, "file_name": "Game.zip", "file_size_bytes": 10,
             "category": "game", "archive_members": ["Game.sfc"]},
            {"id": 133400, "file_name": "Fix.ips", "file_size_bytes": 10, "category": "patch"},
        ])
        response = _Response(b"x", {"Content-Length": "1", "X-Patch-Validated": "true"})
        client = _Client(response=response)
        _App(client, rom=rom, mapping=self.folder).rom_patch(
            415, {"file_id": 133338, "patch_file_id": 133400})
        self.assertIsNotNone(client.patch_call)
        assert client.patch_call is not None
        self.assertEqual(client.patch_call[1]["archive_member"], "Game.sfc")

    def test_a_romm_refusal_keeps_its_status(self):
        client = _Client(patch_error=RomMError("Unsupported patch format '.chd'", 400))
        with self.assertRaises(Exception) as caught:
            self._app(client).rom_patch(415, {"file_id": 133338, "patch_file_id": 133400})
        self.assertIn("Unsupported patch format", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
