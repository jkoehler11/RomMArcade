"""Favorites: RomM has no rom-level flag, so a star is collection membership.

The app must find the caller's own favorites collection (another account's
public one is in the same list), create it when the account has none, and move
one rom in or out of it.
"""
import threading
import unittest

from rommarcade.romm import RomMError
from rommarcade.server import App


class _Client:
    def __init__(self, collections=None, me=None, forbidden=False, created_id=9):
        self._collections = [dict(row) for row in (collections or [])]
        self._me = me or {"id": 7, "username": "james", "role": "user"}
        self.forbidden = forbidden
        self.created_id = created_id
        self.calls = []

    def me(self):
        self.calls.append(("me",))
        return dict(self._me)

    def collections(self):
        self.calls.append(("collections",))
        if self.forbidden:
            raise RomMError("Forbidden", 403)
        return [dict(row) for row in self._collections]

    def smart_collections(self):
        self.calls.append(("smart",))
        return []

    def create_collection(self, name, description="", rom_ids=None, is_public=False, is_favorite=False):
        self.calls.append(("create", name, is_favorite))
        row = dict(FAVORITES)
        row.update({"id": self.created_id, "name": name, "rom_ids": [], "rom_count": 0,
                    "is_favorite": bool(is_favorite)})
        self._collections.append(row)
        return dict(row)

    def add_collection_roms(self, collection_id, rom_ids):
        self.calls.append(("add", collection_id, list(rom_ids)))
        return {}

    def remove_collection_roms(self, collection_id, rom_ids):
        self.calls.append(("remove", collection_id, list(rom_ids)))
        return {}


class _Config:
    data = {"active_server": "srv", "servers": [
        {"id": "srv", "url": "http://romm", "auth": "token", "name": "RomM"}]}

    def get(self):
        return self.data


class _App:
    _cache_get = App._cache_get
    _cache_set = App._cache_set
    _cache_forget = App._cache_forget
    _music_server = App._music_server
    _me = App._me
    collections_snapshot = App.collections_snapshot
    _collection_row = App._collection_row
    favorites = App.favorites
    favorite_ids = App.favorite_ids
    set_favorite = App.set_favorite

    def __init__(self, client):
        self._cache = {}
        self._lock = threading.RLock()
        self.config = _Config()
        self._client = client
        self.logs = []

    def client(self, server=None):
        return self._client

    def active_server(self):
        return self.config.get()["servers"][0]

    def _forget_rom(self, rom_id):
        self._cache.pop(f"rom:srv:{int(rom_id)}", None)

    def log(self, message):
        self.logs.append(message)


FAVORITES = {
    "id": 12, "name": "Favorites", "description": "", "rom_ids": [404],
    "rom_count": 1, "is_public": False, "is_favorite": True, "is_virtual": False,
    "is_smart": False, "user_id": 7, "owner_username": "james",
    "created_at": "2026-11-01T10:00:00Z", "updated_at": "2026-11-20T10:00:00Z",
}

OTHER_USER_FAVORITES = dict(FAVORITES, id=31, user_id=9, owner_username="amy",
                            is_public=True, rom_ids=[500])

PLAIN = dict(FAVORITES, id=44, name="Driving games", is_favorite=False,
             rom_ids=[1, 2], rom_count=2)


class FavoritesTests(unittest.TestCase):
    def test_the_users_own_favorites_is_picked_over_another_accounts_public_one(self):
        app = _App(_Client(collections=[OTHER_USER_FAVORITES, FAVORITES, PLAIN]))
        fav = app.favorites()
        self.assertEqual(fav["id"], 12)
        self.assertEqual(fav["name"], "Favorites")
        self.assertEqual(fav["ids"], [404])
        self.assertTrue(fav["can_write"])

    def test_an_account_without_one_gets_a_favorites_collection_on_the_first_star(self):
        app = _App(_Client(collections=[PLAIN]))
        result = app.set_favorite(404, True)

        self.assertEqual(result["favorite"], True)
        self.assertEqual(result["favorites"]["id"], 9)
        self.assertIn(("create", "Favorites", True), app._client.calls)
        self.assertIn(("add", 9, [404]), app._client.calls)
        self.assertTrue(app.logs)

    def test_unstarring_removes_only_that_rom(self):
        app = _App(_Client(collections=[FAVORITES]))
        result = app.set_favorite(404, False)

        self.assertFalse(result["favorite"])
        self.assertIn(("remove", 12, [404]), app._client.calls)
        self.assertNotIn(("create", "Favorites", True), app._client.calls)

    def test_starring_an_existing_collection_adds_without_creating(self):
        app = _App(_Client(collections=[FAVORITES]))
        app.set_favorite(777, True)
        self.assertIn(("add", 12, [777]), app._client.calls)

    def test_a_token_that_cannot_read_collections_stars_nothing_and_still_paints(self):
        client = _Client(collections=[FAVORITES], forbidden=True)
        app = _App(client)
        self.assertEqual(app.favorite_ids(), set())
        snapshot = app.favorites()
        self.assertFalse(snapshot["can_write"])
        with self.assertRaises(Exception) as raised:
            app.set_favorite(404, True)
        self.assertIn("collections.write", str(raised.exception))
        self.assertNotIn(("create", "Favorites", True), client.calls)

    def test_a_toggle_moves_the_star_set_the_very_next_read(self):
        client = _Client(collections=[FAVORITES])
        app = _App(client)
        self.assertEqual(app.favorite_ids(), {404})

        # RomM now holds both roms; the app's own write is what makes that true.
        client._collections[0]["rom_ids"] = [404, 777]
        self.assertEqual(app.favorite_ids(), {404}, "the 40 s cache is still warm")

        app.set_favorite(777, True)
        self.assertEqual(app.favorite_ids(), {404, 777})


if __name__ == "__main__":
    unittest.main()
