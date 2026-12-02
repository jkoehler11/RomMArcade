"""The Jukebox: RomM's music rows, the proxies that serve them, and the uploads."""
import base64
import struct
import threading
import unittest

from rommarcade import music
from rommarcade.romm import RomMError
from rommarcade.server import App, StreamBody


class ParamsTests(unittest.TestCase):
    def test_only_known_filters_are_forwarded(self):
        params = music.music_params({
            "rom_id": "404", "limit": "50", "offset": "0", "search": "hyrule",
            "album": "", "artist": None, "nonsense": "x",
        })
        self.assertEqual(params, {"rom_id": 404, "limit": 50, "offset": 0, "search": "hyrule"})

    def test_platform_ids_arrive_as_a_repeated_parameter(self):
        self.assertEqual(music.music_params({"platform_ids": ["28", "6"]})["platform_ids"], [28, 6])
        self.assertEqual(music.music_params({"platform_ids": "28,6"})["platform_ids"], [28, 6])
        self.assertNotIn("platform_ids", music.music_params({"platform_ids": "x"}))

    def test_a_bad_number_is_dropped_not_sent(self):
        self.assertNotIn("year", music.music_params({"year": "abc"}))
        self.assertEqual(music.music_params({"min_duration": "12.5"})["min_duration"], 12.5)


class TrackShapeTests(unittest.TestCase):
    ROW = {
        "rom_file_id": 133900, "rom_id": 404, "file_name": "02 - Main Theme.mp3",
        "title": "Main Theme", "artist": "Koji Kondo", "album": "Crazy Taxi OST",
        "genre": "Soundtrack", "year": 1999, "track": 2, "disc": None,
        "duration_seconds": 95.5, "has_embedded_cover": True, "is_favorite": False,
        "game_name": "Crazy Taxi (USA)", "game_genres": ["Racing"],
        "platform_id": 28, "platform_slug": "dreamcast", "platform_name": "Dreamcast",
        "added_at": "2026-12-02T09:00:00Z",
        "stream_url": "/api/roms/133900/files/content/02%20-%20Main%20Theme.mp3",
        "cover_url": "/assets/romm/resources/roms/28/404/soundtrack/02.mp3/cover.jpg",
        "game_cover_url": "/assets/romm/resources/roms/28/404/cover.jpg",
    }

    def test_a_tagged_track_keeps_its_tags(self):
        row = music.track(dict(self.ROW))
        self.assertEqual(row["title"], "Main Theme")
        self.assertEqual(row["artist"], "Koji Kondo")
        self.assertEqual(row["group"], "Crazy Taxi OST")
        self.assertEqual(row["duration"], 95.5)
        self.assertEqual(row["stream"], "/api/music/stream/133900")
        self.assertEqual(row["cover"], "/api/music/cover/133900")
        self.assertTrue(row["has_cover"])
        self.assertEqual(row["_stream_url"], self.ROW["stream_url"],
                         "the RomM path stays server-side")

    def test_an_untagged_file_shows_its_name(self):
        row = music.track({"rom_file_id": 5, "file_name": "05 Beach.spc", "title": None,
                           "album": None, "game_name": "Sonic 2"})
        self.assertEqual(row["title"], "05 Beach.spc")
        self.assertEqual(row["group"], "Sonic 2", "an untagged track still needs a group")
        self.assertIsNone(row["duration"])

    def test_a_game_cover_stands_in_for_missing_album_art(self):
        row = music.track({**self.ROW, "cover_url": None})
        self.assertTrue(row["has_cover"])
        self.assertEqual(row["_cover_url"], self.ROW["game_cover_url"])

    def test_pages_keep_their_counters(self):
        page = music.track_page({"items": [dict(self.ROW)], "total": 9, "limit": 1, "offset": 2})
        self.assertEqual((page["total"], page["limit"], page["offset"]), (9, 1, 2))

    def test_a_soundtrack_file_reports_whether_it_is_playable(self):
        meta = {"title": "Main Theme", "artist": "Koji Kondo", "duration_seconds": 12.0,
                "has_embedded_cover": True}
        row = music.soundtrack_file({"file_id": 77, "file_name": "01 - Main Theme.flac",
                                     "file_size_bytes": 2048, "track_meta": meta})
        self.assertTrue(row["playable"])
        self.assertTrue(row["tagged"])
        self.assertEqual(row["stream"], "/api/music/stream/77")
        notes = music.soundtrack_file({"file_id": 78, "file_name": "cover.jpg",
                                       "file_size_bytes": 10, "track_meta": None})
        self.assertFalse(notes["playable"])
        self.assertFalse(notes["tagged"])
        self.assertEqual(notes["title"], "cover")


class _Client:
    def __init__(self, tracks=(), stats=None, games=(), playlists=(), rom_files=(),
                 me=None, write_error=None, scan_error=None):
        self.track_rows = list(tracks)
        self.stats = stats if stats is not None else {"total_tracks": len(self.track_rows),
                                                      "total_duration_seconds": 61.0}
        self.game_rows = list(games)
        self.playlist_rows = list(playlists)
        self.rom_rows = list(rom_files)
        self.me_row = me or {"id": 1, "username": "james"}
        self.write_error = write_error
        self.scan_error = scan_error
        self.calls = []
        self.uploaded = {}

    def music_stats(self):
        return dict(self.stats)

    def music_tracks(self, **params):
        self.calls.append(("tracks", params))
        return {"items": [dict(row) for row in self.track_rows], "total": len(self.track_rows),
                "limit": params.get("limit", 50), "offset": params.get("offset", 0)}

    def music_favorites(self, **params):
        return self.music_tracks(**params)

    def music_facet(self, kind, **params):
        self.calls.append(("facet", kind, params))
        if kind == "games":
            return {"items": [dict(row) for row in self.game_rows], "total": len(self.game_rows),
                    "limit": 60, "offset": 0}
        return {"items": [{"value": "Koji Kondo", "count": 2}], "total": 1, "limit": 50, "offset": 0}

    def music_playlists(self):
        return [dict(row) for row in self.playlist_rows]

    def music_playlist_tracks(self, playlist_id, **params):
        return {"items": [dict(row) for row in self.track_rows], "total": len(self.track_rows),
                "limit": 50, "offset": 0}

    def rom_soundtracks(self, rom_id):
        return [dict(row) for row in self.rom_rows]

    def upload_rom_soundtrack(self, rom_id, file_name, content):
        if self.write_error:
            raise RomMError("Forbidden", self.write_error)
        self.calls.append(("upload", rom_id, file_name, len(content)))
        self.uploaded[file_name] = content
        return {}

    def delete_rom_soundtrack(self, rom_id, file_id):
        if self.write_error:
            raise RomMError("Forbidden", self.write_error)
        self.calls.append(("delete", rom_id, file_id))
        return None

    def scan(self, rom_ids=None, platform_ids=None, scan_type="quick"):
        if self.scan_error:
            raise RomMError("Forbidden", self.scan_error)
        self.calls.append(("scan", list(rom_ids or [])))
        return {"task_id": "1"}

    def set_music_favorite(self, ids, favorite=True):
        self.calls.append(("favorite", list(ids), favorite))

    def open(self, path, params=None, timeout=None, headers=None):
        self.calls.append(("open", path, dict(headers or {})))
        return _Response()


class _Response:
    status = 206

    class headers:  # noqa: N801 - mimics urllib's message object
        @staticmethod
        def get(key, default=None):
            return {"Content-Length": "1024",
                    "Content-Range": "bytes 0-1023/4096",
                    "Content-Type": "audio/mpeg"}.get(key, default)

    def __init__(self):
        self.chunks = [b"a" * 512, b"b" * 512]
        self.closed = False

    def read(self, size=-1):
        return self.chunks.pop(0) if self.chunks else b""

    def close(self):
        self.closed = True


class _Config:
    def __init__(self):
        self.data = {"active_server": "srv", "servers": [
            {"id": "srv", "url": "http://romm", "auth": "token", "name": "RomM"}]}

    def get(self):
        return self.data


class _App:
    _cache_get = App._cache_get
    _cache_set = App._cache_set
    _forget_key = App._forget_key
    _forget_rom = App._forget_rom
    _music_index_tracks = App._music_index_tracks
    _music_entry = App._music_entry
    _music_server = App._music_server
    music_home = App.music_home
    music_tracks = App.music_tracks
    music_favorites = App.music_favorites
    music_facets = App.music_facets
    music_playlists = App.music_playlists
    music_playlist_tracks = App.music_playlist_tracks
    music_stream = App.music_stream
    music_cover = App.music_cover
    rom_soundtracks = App.rom_soundtracks
    upload_rom_soundtrack = App.upload_rom_soundtrack
    delete_rom_soundtrack = App.delete_rom_soundtrack
    rescan_rom = App.rescan_rom
    _rescan = App._rescan
    _soundtrack_capability = App._soundtrack_capability
    _soundtrack_changed = App._soundtrack_changed
    _soundtrack_body = staticmethod(App._soundtrack_body)
    inspect_soundtrack = App.inspect_soundtrack
    retag_rom_soundtracks = App.retag_rom_soundtracks

    def __init__(self, client):
        self._cache = {}
        self._lock = threading.RLock()
        self._music_index = {}
        self._soundtrack_writable = {}
        self.config = _Config()
        self._client = client
        self.logs = []

    def client(self, server=None):
        return self._client

    def active_server(self):
        return self.config.get()["servers"][0]

    def log(self, message):
        self.logs.append(message)


ROW = TrackShapeTests.ROW


class SoundtrackTagTests(unittest.TestCase):
    """What RomM shows is the file's own tag: nothing fixes a bad rip on the way in."""

    def test_the_file_name_becomes_the_title_and_track(self):
        from rommarcade.server import soundtrack_tags_from_name

        self.assertEqual(soundtrack_tags_from_name("01. Change The World (Main Menu).flac"),
                         {"title": "Change The World (Main Menu)", "track": "1"})
        self.assertEqual(soundtrack_tags_from_name("07 - Ride Out.mp3")["track"], "7")
        self.assertEqual(soundtrack_tags_from_name("Ten in 2010.flac"),
                         {"title": "Ten in 2010"})
        tags = soundtrack_tags_from_name("03 Song.flac", album="Crazy Taxi", year="1999",
                                        artist="Sega")
        self.assertEqual(tags["album"], "Crazy Taxi")
        self.assertEqual(tags["year"], "1999")
        self.assertEqual(tags["artist"], "Sega")

    def test_a_two_disc_set_is_read_as_disc_and_track(self):
        from rommarcade.server import soundtrack_tags_from_name

        tags = soundtrack_tags_from_name("1-02 - Funky Radio.flac", album="Jet Grind Radio")
        self.assertEqual((tags["disc"], tags["track"], tags["title"]), ("1", "2", "Funky Radio"))
        tags = soundtrack_tags_from_name("CD2/03 - Slow.flac")
        self.assertEqual((tags["disc"], tags["track"], tags["title"]), ("2", "3", "Slow"))
        tags = soundtrack_tags_from_name("Disc 1 - 07 - Sneakman.flac")
        self.assertEqual((tags["disc"], tags["track"], tags["title"]), ("1", "7", "Sneakman"))

    def test_a_title_that_starts_with_its_number_is_not_numbered_twice(self):
        from rommarcade.server import soundtrack_tags_from_name

        # "01 - 1 - Let Mom Sleep" is what the old rename produced.
        tags = soundtrack_tags_from_name("01 - 1 - Let Mom Sleep.flac")
        self.assertEqual(tags["title"], "Let Mom Sleep")

    def test_two_discs_never_share_a_file_name(self):
        from rommarcade.audiotags import cleaned_name

        first = cleaned_name("x.flac", 1, "Let Mom Sleep", disc=1)
        second = cleaned_name("x.flac", 1, "Funky Radio", disc=2)
        self.assertEqual(first, "1-01 - Let Mom Sleep.flac")
        self.assertEqual(second, "2-01 - Funky Radio.flac")
        self.assertEqual(cleaned_name("x.flac", 3, "Solo", disc=None), "03 - Solo.flac")

    def test_an_upload_writes_the_tags_and_renames_into_track_order(self):
        from rommarcade import audiotags

        client = _Client(rom_files=[])
        app = _App(client)
        # A minimal but valid FLAC stream: one Vorbis-comment block, then audio.
        block = struct.pack("<I", 3) + b"ref" + struct.pack("<I", 0)
        source = b"fLaC" + bytes([0x80 | 4]) + len(block).to_bytes(3, "big") + block + b"audio-bytes"
        app.upload_rom_soundtrack(404, {
            "file_name": "01. Track.flac",
            "content": base64.b64encode(source).decode(),
            "tags": {"title": "Track", "track": "1", "album": "Crazy Taxi"},
            "rename": True,
        })
        upload = next(call for call in client.calls if call[0] == "upload")
        self.assertEqual(upload[2], "01 - Track.flac", "renamed into track order")
        sent = client.uploaded["01 - Track.flac"]
        tags = audiotags.read_tags("01 - Track.flac", sent)
        self.assertEqual(tags["title"], "Track")
        self.assertEqual(tags["album"], "Crazy Taxi")
        self.assertTrue(sent.endswith(b"audio-bytes"), "the audio is kept")


class JukeboxApiTests(unittest.TestCase):
    def test_home_reports_totals_and_the_album_list(self):
        client = _Client(
            tracks=[ROW], games=[{"rom_id": 404, "name": "Crazy Taxi", "platform_name": "Dreamcast",
                                  "platform_slug": "dreamcast", "platform_id": 28, "count": 1,
                                  "cover_url": "/assets/x.jpg"}],
            playlists=[{"id": 2, "name": "Driving", "track_count": 3, "is_public": True,
                        "owner_username": "james"}])
        home = _App(client).music_home()
        self.assertEqual(home["tracks"], 1)
        self.assertEqual(home["games"][0]["name"], "Crazy Taxi")
        self.assertEqual(home["games"][0]["cover"], "/api/cover/404?size=small")
        self.assertEqual(home["playlists"][0]["tracks"], 3)

    def test_listing_tracks_remembers_where_romm_keeps_them(self):
        app = _App(_Client(tracks=[ROW]))
        page = app.music_tracks({"rom_id": "404"})
        self.assertEqual(page["items"][0]["title"], "Main Theme")
        entry = app._music_entry(133900)
        self.assertEqual(entry["stream"], ROW["stream_url"])
        self.assertEqual(entry["cover"], ROW["cover_url"])

    def test_a_stream_forwards_range_and_reports_a_partial(self):
        client = _Client(tracks=[ROW])
        app = _App(client)
        app.music_tracks({"rom_id": "404"})
        status, headers, body = app.music_stream(133900, "bytes=0-1023")
        self.assertEqual(status, 206)
        self.assertIsInstance(body, StreamBody)
        self.assertEqual(headers["Content-Range"], "bytes 0-1023/4096")
        self.assertEqual(headers["Accept-Ranges"], "bytes")
        self.assertEqual(body.length, 1024)
        self.assertIn(("open", ROW["stream_url"], {"Range": "bytes=0-1023"}), client.calls)

    def test_a_stream_for_a_track_never_listed_says_so(self):
        with self.assertRaises(Exception) as caught:
            _App(_Client()).music_stream(1)
        self.assertIn("open the album again", str(caught.exception))

    def test_playlists_and_facets_pass_through(self):
        app = _App(_Client(tracks=[ROW], playlists=[{"id": 2, "name": "Driving"}]))
        self.assertEqual(app.music_playlists()["items"][0]["name"], "Driving")
        self.assertEqual(app.music_playlist_tracks(2, {"limit": "5"})["items"][0]["title"], "Main Theme")
        self.assertEqual(app.music_facets("albums", {})["items"][0]["value"], "Koji Kondo")
        with self.assertRaises(Exception):
            app.music_facets("nonsense", {})


class SoundtrackTabTests(unittest.TestCase):
    FILE = {"file_id": 900, "file_name": "01 - Main Theme.mp3", "file_size_bytes": 4096,
            "track_meta": {"title": "Main Theme", "artist": "Koji Kondo", "duration_seconds": 61.0}}

    def test_a_games_soundtrack_lists_its_files_and_is_playable(self):
        app = _App(_Client(rom_files=[self.FILE]))
        data = app.rom_soundtracks(404)
        self.assertEqual(data["count"], 1)
        self.assertEqual(data["files"][0]["title"], "Main Theme")
        self.assertEqual(data["files"][0]["stream"], "/api/music/stream/900")
        self.assertIsNone(data["can_write"], "capability is unknown until a write answers")
        self.assertEqual(app._music_entry(900)["stream"],
                         "/api/roms/900/files/content/01%20-%20Main%20Theme.mp3")

    def test_a_game_with_no_soundtrack_is_empty_and_says_where_they_go(self):
        data = _App(_Client()).rom_soundtracks(404)
        self.assertEqual(data["count"], 0)
        self.assertEqual(data["folder"], "soundtrack/")

    def test_an_upload_goes_to_romm_and_asks_for_a_scan(self):
        client = _Client(rom_files=[self.FILE])
        app = _App(client)
        data = app.upload_rom_soundtrack(404, {"file_name": "01 - Main Theme.mp3",
                                               "content": "aGVsbG8="})
        self.assertIn(("upload", 404, "01 - Main Theme.mp3", 5), client.calls)
        self.assertIn(("scan", [404]), client.calls)
        self.assertTrue(data["scanned"])
        self.assertTrue(app.rom_soundtracks(404)["can_write"])

    def test_an_upload_needs_an_audio_name(self):
        app = _App(_Client())
        with self.assertRaises(Exception) as caught:
            app.upload_rom_soundtrack(404, {"file_name": "notes.txt", "content": "aGVsbG8="})
        self.assertIn("plays mp3", str(caught.exception))

    def test_a_refused_upload_names_the_scope_and_stops_offering_it(self):
        app = _App(_Client(write_error=403))
        with self.assertRaises(Exception) as caught:
            app.upload_rom_soundtrack(404, {"file_name": "a.mp3", "content": "aGVsbG8="})
        self.assertIn("roms.write", str(caught.exception))
        self.assertIs(app.rom_soundtracks(404)["can_write"], False)
        self.assertIn("pair rommarcade again", app.rom_soundtracks(404)["reason"].lower())

    def test_deleting_removes_the_file_and_forgets_the_track(self):
        client = _Client(rom_files=[])
        app = _App(client)
        app._music_index[900] = {"stream": "/x", "cover": ""}
        app.delete_rom_soundtrack(404, 900)
        self.assertIn(("delete", 404, 900), client.calls)
        self.assertIsNone(app._music_entry(900))

    def test_a_rescan_that_romm_refuses_names_the_scope(self):
        app = _App(_Client(scan_error=403))
        with self.assertRaises(Exception) as caught:
            app.rescan_rom(404)
        self.assertIn("tasks.run", str(caught.exception))

    def test_an_upload_without_the_scan_scope_still_stores_the_file(self):
        app = _App(_Client(scan_error=403))
        data = app.upload_rom_soundtrack(404, {"file_name": "a.mp3", "content": "aGVsbG8="})
        self.assertFalse(data["scanned"], "a missing scan scope must not fail the upload")


if __name__ == "__main__":
    unittest.main()
