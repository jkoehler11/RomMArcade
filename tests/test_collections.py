"""Collections: RomM's rows, the covers, and the writes that change them."""
import threading
import unittest

from rommarcade.romm import RomMError
from rommarcade.server import App


class _Client:
    """A stand-in for RomMClient that records what it was asked to do."""

    def __init__(self, collections=None, smart=None, forbidden=False, roms=None, virtual=None):
        self._collections = collections or []
        self._smart = smart or []
        self._virtual = virtual or []
        self.forbidden = forbidden
        self.roms_page = roms
        self.calls = []

    def collections(self):
        self.calls.append(("collections",))
        if self.forbidden:
            raise RomMError("Forbidden", 403)
        return [dict(row) for row in self._collections]

    def smart_collections(self):
        self.calls.append(("smart",))
        return [dict(row) for row in self._smart]

    def virtual_collections(self, kind="collection"):
        self.calls.append(("virtual", kind))
        return [dict(row) for row in self._virtual]

    def collection_roms(self, collection_id, **kwargs):
        self.calls.append(("collection_roms", collection_id, kwargs))
        return self.roms_page or {"items": [], "total": 0}

    def create_collection(self, name, description="", rom_ids=None, is_public=False):
        self.calls.append(("create", name, description, list(rom_ids or []), is_public))
        row = dict(COLLECTION)
        row.update({"id": 9, "name": name, "description": description,
                    "rom_ids": [int(v) for v in (rom_ids or [])], "rom_count": len(rom_ids or [])})
        return row

    def update_collection(self, collection_id, **kwargs):
        self.calls.append(("update", collection_id, kwargs))
        row = dict(COLLECTION)
        row.update({"name": kwargs.get("name") or COLLECTION["name"]})
        return row

    def add_collection_roms(self, collection_id, rom_ids):
        self.calls.append(("add", collection_id, list(rom_ids)))
        return {}

    def remove_collection_roms(self, collection_id, rom_ids):
        self.calls.append(("remove", collection_id, list(rom_ids)))
        return {}

    def delete_collection(self, collection_id):
        self.calls.append(("delete", collection_id))
        return {}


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
    _music_server = App._music_server
    collections_snapshot = App.collections_snapshot
    _collection_row = App._collection_row
    collection_roms = App.collection_roms
    virtual_collection_roms = App.virtual_collection_roms
    _collection_grid = App._collection_grid
    virtual_collections = App.virtual_collections
    _virtual_row = App._virtual_row
    create_collection = App.create_collection
    update_collection = App.update_collection
    collection_membership = App.collection_membership
    delete_collection = App.delete_collection

    def __init__(self, client):
        self._cache = {}
        self._lock = threading.RLock()
        self.config = _Config()
        self._client = client
        self.library = []

    def client(self, server=None):
        return self._client

    def active_server(self):
        return self.config.get()["servers"][0]

    def library_roms(self):
        return [dict(row) for row in self.library]

    def visibility_sets(self):
        return set(), set()

    def enrich_rom(self, rom):
        return dict(rom)

    def log(self, message):
        pass


COLLECTION = {
    "id": 4, "name": "Driving games", "description": "Arcade racers",
    "rom_ids": [404, 409, 416], "rom_count": 3,
    "path_cover_small": "/assets/romm/resources/collections/4/cover/small.png",
    "path_covers_small": ["/assets/a.png", "/assets/b.png", "/assets/c.png"],
    "is_public": False, "is_favorite": False, "is_virtual": False, "is_smart": False,
    "owner_username": "james", "created_at": "2026-11-01T10:00:00Z",
    "updated_at": "2026-11-20T10:00:00Z",
}

VIRTUAL = {
    "id": "eyJuYW1lIjogIkRvbmtleSBLb25nIENvdW50cnkiLCAidHlwZSI6ICJjb2xsZWN0aW9uIn0=",
    "name": "Donkey Kong Country", "description": "Games in this franchise",
    "rom_ids": [404, 500], "type": "collection",
    "path_covers_small": ["/assets/a.png", "/assets/b.png"],
    "path_cover_large": "/assets/romm/resources/virtual/cover/big.png",
    "is_public": True, "is_favorite": False, "is_virtual": True, "is_smart": False,
    "created_at": "2026-11-01T10:00:00Z", "updated_at": "2026-11-20T10:00:00Z",
}

ROM = {
    "id": 404, "name": "Crazy Taxi", "platform_id": 28, "fs_size_bytes": 100,
    "created_at": "2026-01-01T00:00:00Z", "platform_slug": "dreamcast",
}


class SnapshotTests(unittest.TestCase):
    def test_a_collection_keeps_its_count_and_cover_proxies(self):
        app = _App(_Client(collections=[COLLECTION]))
        data = app.collections_snapshot()
        self.assertTrue(data["can_write"])
        item = data["collections"][0]
        self.assertEqual(item["name"], "Driving games")
        self.assertEqual(item["count"], 3)
        self.assertEqual(item["cover"], "/api/collections/4/cover?smart=0")
        self.assertEqual(item["covers"][0], "/api/collections/4/cover/0?smart=0")
        self.assertEqual(item["rom_ids"], [404, 409, 416])
        self.assertNotIn("path_cover_small", item, "RomM's own paths stay server-side")

    def test_smart_collections_come_back_marked_and_addressed(self):
        smart = {**COLLECTION, "id": 7, "name": "Three players", "is_smart": True}
        smart.pop("path_cover_small", None)
        app = _App(_Client(collections=[COLLECTION], smart=[smart]))
        data = app.collections_snapshot()
        entry = next(item for item in data["collections"] if item["id"] == 7)
        self.assertTrue(entry["is_smart"])
        self.assertEqual(entry["covers"][0], "/api/collections/7/cover/0?smart=1")
        self.assertEqual(entry["cover"], "", "no cover of its own, so the collage is used")

    def test_a_token_without_the_scope_says_so_instead_of_failing(self):
        app = _App(_Client(forbidden=True))
        data = app.collections_snapshot()
        self.assertFalse(data["can_write"])
        self.assertEqual(data["collections"], [])
        self.assertIn("Pair RomMArcade again", data["reason"])

    def test_the_snapshot_is_cached(self):
        client = _Client(collections=[COLLECTION])
        app = _App(client)
        app.collections_snapshot()
        app.collections_snapshot()
        self.assertEqual(len([call for call in client.calls if call[0] == "collections"]), 1)


class VirtualCollectionTests(unittest.TestCase):
    def test_virtual_collections_are_listed_under_their_own_kind(self):
        app = _App(_Client(collections=[COLLECTION], virtual=[VIRTUAL]))
        data = app.virtual_collections("collection")
        entry = next(item for item in data["collections"] if item["is_virtual"])
        self.assertEqual(entry["name"], "Donkey Kong Country")
        self.assertEqual(entry["id"], VIRTUAL["id"], "RomM's string id is kept as-is")
        self.assertEqual(entry["count"], 2)
        self.assertFalse(entry["is_smart"])
        self.assertTrue(entry["cover"].startswith("/api/collections/virtual/cover?id="))
        self.assertTrue(entry["covers"][0].startswith("/api/collections/virtual/cover?id="))
        self.assertIn("index=1", entry["covers"][1])

    def test_a_server_without_the_virtual_endpoint_reads_as_empty(self):
        class OlderClient(_Client):
            def virtual_collections(self, kind="collection"):
                raise RomMError("Unprocessable", 422)

        data = _App(OlderClient(collections=[COLLECTION])).virtual_collections("collection")
        self.assertEqual(data["collections"], [])
        self.assertEqual(data["type"], "collection")

    def test_the_page_asks_for_one_kind_and_learns_which_kinds_exist(self):
        client = _Client(virtual=[VIRTUAL])
        data = _App(client).virtual_collections("genre")
        self.assertEqual(data["type"], "genre")
        self.assertIn("all", data["types"])
        self.assertIn(("virtual", "genre"), client.calls)

    def test_an_unknown_kind_falls_back_to_series(self):
        client = _Client(virtual=[VIRTUAL])
        data = _App(client).virtual_collections("nonsense")
        self.assertEqual(data["type"], "collection")

    def test_a_virtual_collection_reads_its_games_by_string_id(self):
        app = _App(_Client(collections=[COLLECTION], virtual=[VIRTUAL]))
        app.library = [ROM, {**ROM, "id": 500, "name": "Donkey Kong"}, {**ROM, "id": 409, "name": "Other"}]
        page = app.virtual_collection_roms(VIRTUAL["id"], {})
        self.assertEqual([row["id"] for row in page["items"]], [404, 500], "sorted by name")
        self.assertEqual(page["name"], "Donkey Kong Country")

    def test_an_unknown_virtual_id_is_a_404(self):
        app = _App(_Client(collections=[COLLECTION], virtual=[VIRTUAL]))
        with self.assertRaises(Exception) as caught:
            app.virtual_collection_roms("nope", {})
        self.assertEqual(getattr(caught.exception, "status", None), 404)


class CollectionRomsTests(unittest.TestCase):
    def test_only_the_games_in_the_collection_come_back(self):
        app = _App(_Client(collections=[COLLECTION]))
        app.library = [ROM, {**ROM, "id": 500, "name": "Sonic Adventure"},
                       {**ROM, "id": 409, "name": "Jet Grind Radio"}]
        page = app.collection_roms(4, {})
        self.assertEqual([row["id"] for row in page["items"]], [404, 409])
        self.assertEqual(page["total"], 2)
        self.assertEqual(page["name"], "Driving games")

    def test_a_smart_collection_is_read_by_its_own_flag(self):
        smart = {**COLLECTION, "id": 7, "is_smart": True, "rom_ids": [500]}
        app = _App(_Client(collections=[COLLECTION], smart=[smart]))
        app.library = [ROM, {**ROM, "id": 500, "name": "Sonic Adventure"}]
        page = app.collection_roms(7, {"smart": "1"})
        self.assertEqual([row["id"] for row in page["items"]], [500])
        with self.assertRaises(Exception):
            app.collection_roms(7, {})

    def test_an_unknown_collection_is_a_404(self):
        app = _App(_Client(collections=[COLLECTION]))
        with self.assertRaises(Exception) as caught:
            app.collection_roms(99, {})
        self.assertEqual(getattr(caught.exception, "status", None), 404)


class WriteTests(unittest.TestCase):
    def test_creating_names_the_games_to_put_in_it(self):
        client = _Client(collections=[COLLECTION])
        app = _App(client)
        row = app.create_collection({"name": "Racers", "rom_ids": [404, 409]})
        self.assertEqual(row["name"], "Racers")
        self.assertEqual(client.calls[0], ("create", "Racers", "", [404, 409], False))

    def test_a_collection_needs_a_name(self):
        with self.assertRaises(Exception) as caught:
            _App(_Client()).create_collection({"name": "   "})
        self.assertEqual(getattr(caught.exception, "status", None), 400)

    def test_adding_a_game_then_reading_it_back(self):
        client = _Client(collections=[{**COLLECTION, "rom_ids": [404, 409, 416, 500],
                                       "rom_count": 4}])
        app = _App(client)
        row = app.collection_membership(4, {"rom_ids": [500]}, add=True)
        self.assertIn(("add", 4, [500]), client.calls)
        self.assertEqual(row["count"], 4)
        self.assertIsNone(app._cache_get("collections:srv", 40), "the snapshot is dropped after a write")

    def test_removing_a_game(self):
        client = _Client(collections=[{**COLLECTION, "rom_ids": [404, 409]}])
        app = _App(client)
        app.collection_membership(4, {"rom_ids": [416]}, add=False)
        self.assertIn(("remove", 4, [416]), client.calls)

    def test_a_write_without_games_is_refused(self):
        with self.assertRaises(Exception) as caught:
            _App(_Client()).collection_membership(4, {"rom_ids": []}, add=True)
        self.assertEqual(getattr(caught.exception, "status", None), 400)

    def test_renaming_keeps_the_games_it_already_holds(self):
        client = _Client(collections=[COLLECTION])
        app = _App(client)
        app.update_collection(4, {"name": "Racers"})
        kind, ident, kwargs = client.calls[-1]
        self.assertEqual((kind, ident), ("update", 4))
        self.assertEqual(kwargs["name"], "Racers")
        self.assertEqual(kwargs["rom_ids"], [404, 409, 416],
                         "RomM replaces membership on update, so a rename sends it back")

    def test_editing_the_membership_sends_what_was_asked_for(self):
        client = _Client(collections=[COLLECTION])
        app = _App(client)
        app.update_collection(4, {"rom_ids": [404]})
        kwargs = client.calls[-1][2]
        self.assertEqual(kwargs["rom_ids"], [404])
        self.assertIsNone(kwargs["name"])


class FormTests(unittest.TestCase):
    def test_the_multipart_body_carries_lists_as_json(self):
        from rommarcade.romm import RomMClient

        client = RomMClient.__new__(RomMClient)
        body, content_type = client._form({"name": "Racers", "rom_ids": [1, 2]})
        self.assertIn("multipart/form-data; boundary=", content_type)
        self.assertIn(b'name="name"', body)
        self.assertIn(b"Racers", body)
        self.assertIn(b"[1, 2]", body, "RomM parses rom_ids as a JSON array string")
        self.assertTrue(body.endswith(b"--\r\n"))


if __name__ == "__main__":
    unittest.main()
