"""An upload RomM leaves as a legacy row is named as a snapshot straight after.

RomM files saves as channels (one playthrough of one ROM file) holding a current
save and a history of snapshots. A slot upload is filed into a channel but only
adopted as its snapshot when the channel already has a current save it can take,
so the first upload of a game lands as a legacy row — "Older client" in RomM's
UI — until a snapshot names it. One `copy_of` push does that, and the server
copies the bytes it already holds.
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rommarcade.romm import RomMError
from rommarcade.saves import LocalSave, SaveSyncService, SyncState

CHANNEL = "01a232ef-9bfd-7787-bf48-d7d72716ad56"

ROM = {
    "id": 404,
    "name": "Crazy Taxi",
    "platform_fs_slug": "dreamcast",
    "files": [
        {"id": 133324, "file_name": "track03.bin", "category": "game"},
        {"id": 133323, "file_name": "Crazy Taxi (USA).chd", "category": "game"},
    ],
}


class FakeClient:
    def __init__(self, upload=None, channel=None, push_result=None, push_error=None,
                 channel_error=None):
        self.upload = upload or {"id": 7, "content_hash": "abc", "channel_id": CHANNEL}
        self.channel = {"id": CHANNEL, "label": "default", "current": None} if channel is None else channel
        self.push_result = push_result if push_result is not None else {
            "id": 91, "channel_id": CHANNEL}
        self.push_error = push_error
        self.channel_error = channel_error
        self.pushes = []
        self.uploads = 0
        self.rom_calls = 0
        self.channel_calls = 0

    def upload_save(self, rom_id, data, **kwargs):
        self.uploads += 1
        return dict(self.upload)

    def push_snapshot(self, rom_file_id, **kwargs):
        self.pushes.append({"rom_file_id": rom_file_id, **kwargs})
        if self.push_error is not None:
            raise self.push_error
        return dict(self.push_result)

    def rom(self, rom_id):
        self.rom_calls += 1
        return dict(ROM)

    def json(self, method, path, params=None, body=None, timeout=None):
        if path == "/api/channels":
            self.channel_calls += 1
            if self.channel_error is not None:
                raise self.channel_error
            return [self.channel] if self.channel else []
        raise AssertionError(f"unexpected call {method} {path}")


class SnapshotAfterUploadTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.service = SaveSyncService(config=_Config(), log=lambda message: None)
        self.service.state = SyncState(os.path.join(tempfile.mkdtemp(), "state.json"))
        self.path = os.path.join(self.root, "T40301N_00_vmu_save_A1.bin")
        with open(self.path, "wb") as handle:
            handle.write(b"VMU" * 100)

    def item(self, slot="autosave"):
        return {"do": "upload", "slot": slot,
                "local": LocalSave(path=self.path, name=os.path.basename(self.path),
                                   size=os.path.getsize(self.path), hash="localhash")}

    def mapping(self):
        return {"launcher": "flycast", "core": "flycast"}

    def upload(self, client, item=None):
        return self.service._upload(client, "server", 404, item or self.item(),
                                    {"device_id": "dev-1"}, self.mapping(),
                                    overwrite=False, rom=ROM)

    def test_the_first_upload_of_a_game_becomes_its_first_snapshot(self):
        """A channel with no current holds only legacy rows — the reported case."""
        client = FakeClient()
        self.upload(client)
        self.assertEqual(len(client.pushes), 1)
        push = client.pushes[0]
        self.assertEqual(push["save_id"], 7)
        self.assertEqual(push["rom_file_id"], 133323, "the file a channel keys to")
        self.assertEqual(push["label"], "default")
        self.assertEqual(push["channel_id"], CHANNEL,
                         "the snapshot must attach to the channel the upload landed in; a "
                         "label alone makes a second channel with the same name")
        self.assertEqual(push["device_id"], "dev-1")
        self.assertEqual(push["emulator"], "flycast")

    def test_an_upload_the_server_adopted_is_not_pushed_again(self):
        client = FakeClient(channel={"id": CHANNEL, "label": "default",
                                     "current": {"id": 90, "save": {"id": 7}}})
        self.upload(client)
        self.assertEqual(client.pushes, [],
                         "the server already made the upload the channel's snapshot")

    def test_a_channel_that_kept_another_save_is_left_alone(self):
        """The bridge declined (hardcore, a neutral current, another emulator)."""
        client = FakeClient(channel={"id": CHANNEL, "label": "default",
                                     "current": {"id": 90, "save": {"id": 5}}})
        self.upload(client)
        self.assertEqual(client.pushes, [],
                         "forcing a branch would be worse than RomM's own rule")

    def test_a_sidecar_files_under_its_own_channel(self):
        client = FakeClient(upload={"id": 7, "channel_id": ""})
        self.upload(client, self.item(slot="autosave-rtc"))
        self.assertEqual(client.pushes[0]["label"], "autosave-rtc")
        self.assertIsNone(client.pushes[0]["channel_id"], "no channel to attach to, so name one")

    def test_a_server_without_channels_is_asked_once(self):
        client = FakeClient(channel_error=RomMError("no route", 404))
        self.upload(client)
        self.upload(client)
        self.assertEqual(client.channel_calls, 1, "a 404 is remembered, not retried")
        self.assertEqual(client.uploads, 2, "the upload itself still happened")

    def test_a_refused_snapshot_never_fails_the_upload(self):
        client = FakeClient(push_error=RomMError("channel moved", 409))
        item = self.item()
        self.upload(client, item)
        self.assertEqual(item["save_id"], 7, "the save is on the server either way")
        self.assertNotIn("snapshot", item)

    def test_a_conflict_is_about_one_state_so_the_next_upload_still_tries(self):
        client = FakeClient(push_error=RomMError("conflict", 409))
        self.upload(client)
        self.upload(client)
        self.assertEqual(len(client.pushes), 2)

    def test_the_loader_file_wins_over_a_track(self):
        client = FakeClient()
        self.assertEqual(self.service._rom_file_id(client, ROM), 133323)
        self.assertEqual(client.rom_calls, 0, "the rom detail already carries its files")

    def test_a_rom_without_files_asks_the_server_once(self):
        client = FakeClient()
        bare = {key: value for key, value in ROM.items() if key != "files"}
        self.assertEqual(self.service._rom_file_id(client, bare), 133323)
        self.assertEqual(client.rom_calls, 1)
        self.service._rom_file_id(client, bare)
        self.assertEqual(client.rom_calls, 1, "the rom file is looked up once, then remembered")


class _Config:
    def get(self):
        return {"save_sync": {}}

    def update(self, payload):
        pass

    def set_save_bindings(self, rom_id, ids):
        pass


if __name__ == "__main__":
    unittest.main()
