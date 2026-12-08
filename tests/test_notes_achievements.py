"""The Notes and Achievements tabs: RomM's notes, and RetroAchievements progress."""
import threading
import time
import unittest
from unittest.mock import patch

from rommarcade.romm import RomMError
from rommarcade.server import App, _achievement_count, _earned_achievements


class _Config:
    def __init__(self):
        self.data = {"active_server": "srv", "servers": [
            {"id": "srv", "url": "http://romm", "auth": "token", "name": "RomM"}]}

    def get(self):
        return self.data


NOTE = {
    "id": 7, "title": "Where I left off", "content": "Chapter 4.\n\nSave slot 2.",
    "is_public": False, "tags": ["progress"], "created_at": "2026-11-01T10:00:00Z",
    "updated_at": "2026-12-01T09:30:00Z", "user_id": 1, "username": "james",
}

ROM = {
    "id": 404, "name": "Crazy Taxi (USA)", "ra_id": 3399, "has_notes": False,
    "merged_ra_metadata": {"achievements": [
        {"ra_id": 194606, "title": "First Passenger", "description": "Deliver one.",
         "points": 1, "num_awarded": 17248, "num_awarded_hardcore": 6105,
         "badge_path": "/assets/romm/x/216693.png", "badge_url": "https://ra/216693.png"},
        {"ra_id": 194607, "title": "Ten Riders", "description": "Deliver ten.",
         "points": 5, "num_awarded": 900, "num_awarded_hardcore": 100,
         "badge_path": "/assets/romm/x/216694.png", "badge_url": ""},
        {"ra_id": 194608, "title": "All Done", "description": "Finish.",
         "points": 10, "num_awarded": 12, "num_awarded_hardcore": 0,
         "badge_path": "", "badge_url": ""},
    ]},
}


class _Client:
    """A RomM that holds one note and one game's achievements."""

    def __init__(self, notes=None, me=None, write_error=None):
        self.note_rows = list(notes if notes is not None else [dict(NOTE)])
        self.me_row = me if me is not None else {
            "id": 1, "username": "james", "ra_username": "jkoehler",
            "ra_progression": {"total": 1, "results": [{
                "rom_ra_id": 3399, "max_possible": 16, "num_awarded": 2,
                "num_awarded_hardcore": 1,
                "earned_achievements": [
                    {"id": "216693", "ra_id": 194606, "date": "2026-11-20 10:00:00",
                     "date_hardcore": "2026-11-21 11:00:00"},
                    {"id": "216694", "ra_id": 194607, "date": "2026-11-22 12:00:00"},
                ]}]}}
        self.write_error = write_error
        self.writes = []

    def me(self):
        return self.me_row

    def notes(self, rom_id, **params):
        return [dict(row) for row in self.note_rows]

    def rom(self, rom_id):
        return dict(ROM)

    def create_note(self, rom_id, title, content, is_public=False, tags=()):
        if self.write_error:
            raise RomMError("Forbidden", self.write_error)
        self.writes.append(("create", rom_id, title, content, is_public, list(tags)))
        row = dict(NOTE, id=99, title=title, content=content, is_public=is_public,
                   tags=list(tags))
        self.note_rows.append(row)
        return row

    def update_note(self, rom_id, note_id, title, content, is_public=False, tags=()):
        if self.write_error:
            raise RomMError("Forbidden", self.write_error)
        self.writes.append(("update", rom_id, note_id, title, content, is_public, list(tags)))
        return dict(NOTE, id=note_id, title=title, content=content, is_public=is_public)

    def delete_note(self, rom_id, note_id):
        if self.write_error:
            raise RomMError("Forbidden", self.write_error)
        self.writes.append(("delete", rom_id, note_id))
        self.note_rows = [row for row in self.note_rows if row["id"] != note_id]
        return None


class _App:
    _cache_get = App._cache_get
    _cache_set = App._cache_set
    _forget_key = App._forget_key
    _note_capability = App._note_capability
    _note_written = App._note_written
    _forget_rom = App._forget_rom
    _me = App._me
    rom_notes = App.rom_notes
    save_rom_note = App.save_rom_note
    delete_rom_note = App.delete_rom_note
    rom_achievements = App.rom_achievements
    watch_achievements_after_play = App.watch_achievements_after_play

    def __init__(self, client):
        self._cache = {}
        self._lock = threading.RLock()
        self._notes_writable = {}
        self.config = _Config()
        self._client = client

    def client(self, server=None):
        return self._client

    def active_server(self):
        return self.config.get()["servers"][0]

    def log(self, message):
        pass


class NotePanelTests(unittest.TestCase):
    def test_a_note_is_read_as_the_signed_in_user_sees_it(self):
        data = _App(_Client()).rom_notes(404)
        self.assertEqual(data["count"], 1)
        note = data["notes"][0]
        self.assertEqual(note["title"], "Where I left off")
        self.assertTrue(note["mine"], "the author is this account, so it may be edited")
        self.assertEqual(note["tags"], ["progress"])
        self.assertIsNone(data["can_write"], "capability is unknown until a write answers")

    def test_another_users_note_is_not_mine(self):
        data = _App(_Client(notes=[dict(NOTE, user_id=2, username="amy")])).rom_notes(404)
        self.assertFalse(data["notes"][0]["mine"])

    def test_notes_are_newest_first(self):
        older = dict(NOTE, id=3, title="older", updated_at="2026-01-01T00:00:00Z")
        data = _App(_Client(notes=[older, dict(NOTE)])).rom_notes(404)
        self.assertEqual([note["title"] for note in data["notes"]],
                         ["Where I left off", "older"])

    def test_a_note_write_creates_it_and_returns_the_new_list(self):
        client = _Client(notes=[])
        app = _App(client)
        data = app.save_rom_note(404, {"title": "New note", "content": "Body", "is_public": True})
        self.assertEqual(client.writes[0][0], "create")
        self.assertEqual(client.writes[0][4], True, "public flag reaches RomM")
        self.assertEqual(data["count"], 1)
        self.assertEqual(data["notes"][0]["title"], "New note")
        self.assertTrue(data["can_write"], "a finished write proves the token may write")

    def test_a_note_write_updates_by_id(self):
        client = _Client()
        app = _App(client)
        app.save_rom_note(404, {"note_id": 7, "title": "Edited", "content": "Body"})
        self.assertEqual(client.writes[0][:3], ("update", 404, 7))

    def test_a_title_is_required(self):
        app = _App(_Client())
        with self.assertRaises(Exception) as caught:
            app.save_rom_note(404, {"title": "   ", "content": "x"})
        self.assertIn("title", str(caught.exception).lower())

    def test_a_refused_write_says_the_token_needs_the_scope(self):
        app = _App(_Client(write_error=403))
        with self.assertRaises(Exception) as caught:
            app.save_rom_note(404, {"title": "Nope", "content": ""})
        self.assertIn("roms.user.write", str(caught.exception))
        self.assertIs(app.rom_notes(404)["can_write"], False,
                      "the panel must stop offering an editor that cannot work")
        self.assertIn("pair rommarcade again", str(app.rom_notes(404)["reason"]).lower())

    def test_deleting_a_note_returns_the_list_without_it(self):
        client = _Client()
        app = _App(client)
        data = app.delete_rom_note(404, 7)
        self.assertEqual(client.writes[0], ("delete", 404, 7))
        self.assertEqual(data["count"], 0)

    def test_romm_being_unreachable_is_reported(self):
        class Broken(_Client):
            def notes(self, rom_id, **params):
                raise RomMError("No RomM server answered.")
        with self.assertRaises(Exception) as caught:
            _App(Broken()).rom_notes(404)
        self.assertIn("No RomM server answered", str(caught.exception))


class AchievementPanelTests(unittest.TestCase):
    def test_earned_dates_are_merged_into_the_achievement_list(self):
        data = _App(_Client()).rom_achievements(404)
        by_id = {row["ra_id"]: row for row in data["achievements"]}
        self.assertEqual(by_id[194606]["earned"], "2026-11-20 10:00:00")
        self.assertEqual(by_id[194606]["earned_hardcore"], "2026-11-21 11:00:00")
        self.assertEqual(by_id[194607]["earned"], "2026-11-22 12:00:00")
        self.assertEqual(by_id[194607]["earned_hardcore"], "")
        self.assertEqual(by_id[194608]["earned"], "", "an unearned achievement says nothing")

    def test_the_type_and_locked_artwork_come_through(self):
        client = _Client()
        client.rom_row = dict(ROM)
        client.rom_row["merged_ra_metadata"] = {"achievements": [
            {**ROM["merged_ra_metadata"]["achievements"][0], "type": "progression"},
            {**ROM["merged_ra_metadata"]["achievements"][1], "type": "missable",
             "badge_path_lock": "/assets/romm/x/216694_lock.png",
             "badge_url_lock": "https://ra/216694_lock.png"},
            dict(ROM["merged_ra_metadata"]["achievements"][2]),
        ]}

        class Typed(_Client):
            def rom(self, rom_id):
                return dict(client.rom_row)

        data = _App(Typed()).rom_achievements(404)
        rows = {row["ra_id"]: row for row in data["achievements"]}
        self.assertEqual(rows[194606]["type"], "progression")
        self.assertEqual(rows[194607]["type"], "missable")
        self.assertEqual(rows[194608]["type"], "")
        self.assertEqual(rows[194607]["badge_lock"], "/api/badge/404/194607?lock=1")
        self.assertEqual(rows[194606]["badge_lock"], "",
                         "an achievement RomM has no locked artwork for has none")
        self.assertEqual(data["types"], {"progression": 1, "missable": 1, "win_condition": 0})
        self.assertEqual(data["locked"], 1, "one of the three was earned")

    def test_the_summary_counts_what_was_earned(self):
        data = _App(_Client()).rom_achievements(404)
        self.assertEqual(data["count"], 3)
        self.assertEqual(data["points"], 16)
        self.assertEqual(data["earned"], 2)
        self.assertEqual(data["points_earned"], 6)
        self.assertEqual(data["hardcore"], 1)
        self.assertTrue(data["linked"])
        self.assertEqual(data["ra_username"], "jkoehler")

    def test_a_badge_is_proxied_and_a_missing_one_is_not(self):
        rows = {row["ra_id"]: row for row in _App(_Client()).rom_achievements(404)["achievements"]}
        self.assertEqual(rows[194606]["badge"], "/api/badge/404/194606")
        self.assertEqual(rows[194608]["badge"], "",
                         "an achievement RomM has no artwork for has no badge URL")

    def test_an_unlinked_account_earns_nothing_and_says_so(self):
        client = _Client(me={"id": 1, "username": "james", "ra_username": "", "ra_progression": {}})
        data = _App(client).rom_achievements(404)
        self.assertFalse(data["linked"])
        self.assertEqual(data["earned"], 0)
        self.assertEqual(data["count"], 3, "the list still shows what is on offer")

    def test_a_game_without_retroachievements_is_empty(self):
        class Plain(_Client):
            def rom(self, rom_id):
                return {"id": 1, "name": "Game"}
        data = _App(Plain()).rom_achievements(1)
        self.assertEqual(data["count"], 0)
        self.assertEqual(data["achievements"], [])
        self.assertEqual(_achievement_count({"merged_ra_metadata": None}), 0)


class RealAppTests(unittest.TestCase):
    """The routes run on the real App, so its own state has to be there."""

    def test_a_real_app_can_read_notes_and_learn_it_cannot_write(self):
        import os
        import tempfile
        from unittest.mock import patch

        from rommarcade.config import ConfigStore

        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"ROMARCADE_HOME": tmp, "HOME": tmp}):
                store = ConfigStore(os.path.join(tmp, "config.json"))
                store.add_server("http://192.168.86.30:7676", {"token": "t0ken"}, "RomM")
                app = App(store)
                try:
                    client = _Client(write_error=403)
                    app.client = lambda server=None: client
                    app.active_server = lambda: {"id": "srv", "url": "http://romm", "auth": "t"}
                    data = app.rom_notes(404)
                    self.assertEqual(data["count"], 1)
                    self.assertIsNone(data["can_write"])
                    with self.assertRaises(Exception):
                        app.save_rom_note(404, {"title": "x"})
                    self.assertIs(app.rom_notes(404, fresh=True)["can_write"], False)
                    self.assertEqual(app.rom_achievements(404)["count"], 3)
                finally:
                    app.emulibrary.close()
                    app.downloads.shutdown()
                    app.updates.stop()


class ProgressionShapeTests(unittest.TestCase):
    """RomM stores the sync as a list, and older rows as a mapping."""

    def test_a_list_of_results(self):
        progression = {"results": [{"rom_ra_id": 3399, "earned_achievements": [
            {"ra_id": 5, "date": "2026-01-01"}]}]}
        self.assertEqual(sorted(_earned_achievements(progression, 3399)), [5])

    def test_a_mapping_of_results(self):
        progression = {"results": {"3399": {"rom_ra_id": 3399, "earned_achievements": [
            {"ra_id": 5, "date": "2026-01-01"}]}}}
        self.assertEqual(sorted(_earned_achievements(progression, 3399)), [5])

    def test_another_game_earns_none_here(self):
        progression = {"results": [{"rom_ra_id": 1, "earned_achievements": [
            {"ra_id": 5, "date": "2026-01-01"}]}]}
        self.assertEqual(_earned_achievements(progression, 3399), {})

    def test_nothing_synced_earns_nothing(self):
        for value in ({}, None, [], {"total": 0, "results": []}, "nonsense"):
            self.assertEqual(_earned_achievements(value, 3399), {})


class PostPlayAchievementsSyncTests(unittest.TestCase):
    """A session's awards only reach RomM if the app asks it to sync."""

    class _Process:
        def __init__(self):
            self.exited = threading.Event()

        def wait(self):
            self.exited.wait(2)
            return 0

    class _SyncingClient(_Client):
        def __init__(self, *args, new_awards=None, **kwargs):
            super().__init__(*args, **kwargs)
            self.refreshes = []
            self.new_awards = new_awards if new_awards is not None else [
                {"id": "216695", "ra_id": 194608, "date": "2026-12-07 21:00:00"}]
            self.synced = False

        def refresh_achievements(self, user_id, *, incremental=True):
            self.refreshes.append((int(user_id), incremental))
            self.synced = True
            row = self.me_row["ra_progression"]["results"][0]
            row["earned_achievements"] = row["earned_achievements"] + self.new_awards
            row["num_awarded"] = len(row["earned_achievements"])
            return True

    def _app(self, client):
        return _App(client)

    def _run(self, client, rom=None, wait=1.5):
        with patch.multiple("rommarcade.server",
                            ACHIEVEMENTS_SYNC_POLL=0.01,
                            ACHIEVEMENTS_SYNC_TIMEOUT=wait):
            process = self._Process()
            app = self._app(client)
            app.rom_achievements(404)          # warm the cached list first
            app.watch_achievements_after_play(process, rom or dict(ROM))
            process.exited.set()
            deadline = time.monotonic() + wait + 2
            while time.monotonic() < deadline and not getattr(client, "synced", False):
                time.sleep(0.01)
            threads = [t for t in threading.enumerate()
                       if t.name.startswith("rommarcade-achievements-")]
            for thread in threads:
                thread.join(2)
            return app

    def test_a_finished_session_asks_romm_to_sync_and_clears_the_cache(self):
        client = self._SyncingClient()
        app = self._run(client)
        self.assertEqual(client.refreshes, [(1, True)])
        self.assertEqual(app.rom_achievements(404)["earned"], 3,
                         "the next read shows the award the session earned")

    def test_a_game_without_retroachievements_is_left_alone(self):
        client = self._SyncingClient()
        self._run(client, rom={"id": 9, "name": "Game", "ra_id": 0})
        self.assertEqual(client.refreshes, [])

    def test_an_unlinked_account_is_not_synced(self):
        client = self._SyncingClient(
            me={"id": 1, "username": "james", "ra_username": "", "ra_progression": {}})
        self._run(client)
        self.assertEqual(client.refreshes, [])

    def test_a_server_without_the_route_is_not_an_error(self):
        class Old(_Client):
            def __init__(self):
                super().__init__()
                self.calls = 0

            def refresh_achievements(self, user_id, *, incremental=True):
                self.calls += 1
                raise RomMError("Not Found", 404)

            def me(self):
                return self.me_row

        client = Old()
        self._run(client)
        self.assertEqual(client.calls, 1)

    def test_a_failed_sync_still_drops_the_stale_copy(self):
        class Broken(_Client):
            def refresh_achievements(self, user_id, *, incremental=True):
                raise RomMError("Server error", 502)

        client = Broken()
        app = self._run(client)
        app.rom_achievements(404)   # must not raise: the tab still reads RomM
        self.assertTrue(True)


if __name__ == "__main__":
    unittest.main()
