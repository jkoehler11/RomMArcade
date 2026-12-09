"""Play Next: the queue is a plain RomM collection, created on first use."""
import threading
import unittest

from rommarcade.romm import RomMError
from rommarcade.server import App, HttpError

PLAY_NEXT = {
    "id": 12, "name": "Play Next", "description": "Queued from RomMArcade",
    "rom_ids": [404], "rom_count": 1,
    "is_public": False, "is_favorite": False, "is_virtual": False, "is_smart": False,
    "owner_username": "james", "user_id": 7,
    "created_at": "2026-12-01T10:00:00Z", "updated_at": "2026-12-02T10:00:00Z",
}
OTHER_QUEUE = {**PLAY_NEXT, "id": 13, "owner_username": "someone", "user_id": 99}

ROM = {
    "id": 404, "name": "Crazy Taxi", "platform_id": 28, "fs_size_bytes": 100,
    "created_at": "2026-01-01T00:00:00Z", "platform_slug": "dreamcast",
    "platform_fs_slug": "dreamcast",
    "metadatum": {"genres": ["Racing"]},
}
ROM_TWO = {**ROM, "id": 409, "name": "Sonic Adventure", "created_at": "2026-02-01T00:00:00Z"}


class _Client:
    """A stand-in for RomMClient: a mutable collection list and its writes."""

    def __init__(self, collections=None, smart=None, create_status=None, me=None):
        # A row's rom_ids is a list the writer mutates, so every copy is its own.
        self._collections = [{**row, "rom_ids": list(row.get("rom_ids") or [])}
                             for row in (collections or [])]
        self._smart = [{**row, "rom_ids": list(row.get("rom_ids") or [])}
                       for row in (smart or [])]
        self.create_status = create_status
        self.me_row = me if me is not None else {"id": 7, "username": "james"}
        self.calls = []
        self.created = 0

    def collections(self):
        return [dict(row) for row in self._collections]

    def smart_collections(self):
        return [dict(row) for row in self._smart]

    def me(self):
        return dict(self.me_row)

    def create_collection(self, name, description="", rom_ids=None, is_public=False,
                          is_favorite=False):
        self.calls.append(("create", name, description))
        if self.create_status:
            raise RomMError("conflict", self.create_status)
        self.created += 1
        row = dict(PLAY_NEXT)
        row.update({"id": 50 + self.created, "name": name, "description": description,
                    "rom_ids": [], "rom_count": 0})
        self._collections.append(row)
        return row

    def add_collection_roms(self, collection_id, rom_ids):
        self.calls.append(("add", collection_id, list(rom_ids)))
        row = next((item for item in self._collections if item["id"] == collection_id), None)
        if row is None:
            raise RomMError("no such collection", 404)
        for value in rom_ids:
            if value not in row["rom_ids"]:
                row["rom_ids"].append(value)
        row["rom_count"] = len(row["rom_ids"])
        return {}

    def remove_collection_roms(self, collection_id, rom_ids):
        self.calls.append(("remove", collection_id, list(rom_ids)))
        row = next((item for item in self._collections if item["id"] == collection_id), None)
        if row is None:
            raise RomMError("no such collection", 404)
        row["rom_ids"] = [value for value in row["rom_ids"] if value not in rom_ids]
        row["rom_count"] = len(row["rom_ids"])
        return {}


class _ForbiddenClient(_Client):
    """A token paired before collections existed: reads answer 403."""

    def collections(self):
        raise RomMError("forbidden", 403)


class _AdoptingClient(_Client):
    """The row appears between the read and the create, so create answers 409."""

    def create_collection(self, name, description="", rom_ids=None, is_public=False,
                          is_favorite=False):
        self.calls.append(("create", name, description))
        self._collections.append({**PLAY_NEXT, "rom_ids": list(PLAY_NEXT["rom_ids"])})
        raise RomMError("conflict", 409)


class _Config:
    def __init__(self):
        self.data = {"active_server": "srv", "servers": [
            {"id": "srv", "url": "http://romm", "auth": "token", "name": "RomM"}]}

    def get(self):
        return self.data


class _App:
    _cache_get = App._cache_get
    _cache_set = App._cache_set
    _cache_forget = App._cache_forget
    collections_snapshot = App.collections_snapshot
    _collection_row = App._collection_row
    _collection_grid = App._collection_grid
    _me = App._me
    play_next = App.play_next
    play_next_ids = App.play_next_ids
    set_play_next = App.set_play_next

    def __init__(self, client, roms=None):
        self._cache = {}
        self._lock = threading.RLock()
        self.config = _Config()
        self._client = client
        self.library = [dict(rom) for rom in (roms if roms is not None else [ROM, ROM_TWO])]
        self.forgotten = []

    def client(self, server=None):
        return self._client

    def active_server(self):
        return self.config.get()["servers"][0]

    def _music_server(self):
        return "srv"

    def library_roms(self):
        return [dict(row) for row in self.library]

    def visibility_sets(self):
        return set(), set()

    def enrich_rom(self, rom, detail=False):
        return dict(rom)

    def _forget_rom(self, rom_id):
        self.forgotten.append(int(rom_id))

    def log(self, message):
        pass


class QueueLookupTests(unittest.TestCase):
    def test_no_queue_yet_reads_as_an_empty_play_next(self):
        app = _App(_Client())
        data = app.play_next()
        self.assertEqual(data["id"], 0)
        self.assertEqual(data["name"], "Play Next")
        self.assertEqual(data["ids"], [])
        self.assertTrue(data["can_write"])

    def test_the_queue_is_found_by_name_whatever_its_case(self):
        app = _App(_Client(collections=[{**PLAY_NEXT, "name": "play next"}]))
        self.assertEqual(app.play_next()["id"], 12)

    def test_a_smart_or_virtual_row_with_that_name_is_not_the_queue(self):
        smart = {**PLAY_NEXT, "id": 77, "name": "Play Next", "is_smart": True}
        app = _App(_Client(smart=[smart]))
        self.assertEqual(app.play_next()["id"], 0)

    def test_another_accounts_queue_is_not_used(self):
        app = _App(_Client(collections=[OTHER_QUEUE]))
        self.assertEqual(app.play_next()["id"], 0)

    def test_a_token_that_cannot_list_collections_reads_empty(self):
        app = _App(_ForbiddenClient())
        data = app.play_next()
        self.assertEqual(data["id"], 0)
        self.assertFalse(data["can_write"])


class QueueWriteTests(unittest.TestCase):
    def test_the_first_queue_creates_the_collection_and_adds_the_game(self):
        client = _Client()
        app = _App(client)
        result = app.set_play_next(404, True)

        self.assertTrue(result["created"])
        self.assertTrue(result["queued"])
        self.assertEqual(result["play_next"]["ids"], [404])
        self.assertIn(("create", "Play Next", "Queued from RomMArcade"), client.calls)
        self.assertIn(("add", 51, [404]), client.calls)
        self.assertIn(404, app.forgotten, "the game's cached detail must forget the old flag")

    def test_an_existing_queue_is_reused_not_recreated(self):
        client = _Client(collections=[PLAY_NEXT])
        app = _App(client)
        result = app.set_play_next(409, True)

        self.assertFalse(result["created"])
        self.assertNotIn("create", [call[0] for call in client.calls])
        self.assertEqual(result["play_next"]["ids"], [404, 409])

    def test_unqueueing_takes_the_game_out(self):
        client = _Client(collections=[PLAY_NEXT])
        app = _App(client)
        result = app.set_play_next(404, False)

        self.assertFalse(result["queued"])
        self.assertEqual(result["play_next"]["ids"], [])
        self.assertIn(("remove", 12, [404]), client.calls)

    def test_unqueueing_a_game_from_no_queue_creates_nothing(self):
        client = _Client()
        app = _App(client)
        result = app.set_play_next(404, False)

        self.assertFalse(result["created"])
        self.assertFalse(result["queued"])
        self.assertNotIn("create", [call[0] for call in client.calls])
        self.assertEqual(result["play_next"]["id"], 0)

    def test_a_read_only_token_is_told_what_scope_is_missing(self):
        app = _App(_ForbiddenClient())
        with self.assertRaises(HttpError) as caught:
            app.set_play_next(404, True)
        self.assertEqual(caught.exception.status, 403)
        self.assertIn("collections.write", caught.exception.message)

    def test_a_name_held_by_an_unwritable_collection_explains_itself(self):
        client = _Client(collections=[OTHER_QUEUE], create_status=409)
        app = _App(client)
        with self.assertRaises(HttpError) as caught:
            app.set_play_next(404, True)
        self.assertEqual(caught.exception.status, 409)
        self.assertIn("named Play Next", caught.exception.message)

    def test_a_queue_created_by_another_attempt_is_adopted(self):
        # The create answered 409 because the row appeared between the read and
        # the write: reading once more finds it and the game is queued anyway.
        client = _AdoptingClient(collections=[])
        app = _App(client)
        result = app.set_play_next(409, True)
        self.assertFalse(result["created"])
        self.assertEqual(result["play_next"]["ids"], [404, 409])


class QueueOrderTests(unittest.TestCase):
    def test_the_queue_row_is_marked_and_reads_in_added_order(self):
        # Sonic Adventure was queued before Crazy Taxi, so the row's own order
        # is 409 then 404 even though A-Z would put Crazy Taxi first.
        queue = {**PLAY_NEXT, "rom_ids": [409, 404], "rom_count": 2}
        app = _App(_Client(collections=[queue]))
        snapshot = app.collections_snapshot()
        row = next(item for item in snapshot["collections"] if item["id"] == 12)
        self.assertTrue(row["is_play_next"])

        added = app._collection_grid(row, "added")
        self.assertEqual([item["id"] for item in added["items"]], [409, 404])
        by_name = app._collection_grid(row, "name")
        self.assertEqual([item["id"] for item in by_name["items"]], [404, 409])

    def test_a_normal_collection_is_not_marked(self):
        row = {**PLAY_NEXT, "id": 30, "name": "Driving games", "rom_ids": [404]}
        app = _App(_Client(collections=[row]))
        snapshot = app.collections_snapshot()
        self.assertFalse(snapshot["collections"][0]["is_play_next"])


if __name__ == "__main__":
    unittest.main()
