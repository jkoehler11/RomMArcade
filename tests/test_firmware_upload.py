"""BIOS uploads: a PS3 system update is 206 MB and must not stop at 64 MB.

RPCS3 installs its firmware from Sony's PS3UPDAT.PUP.  The upload used to read
the whole file into memory and refuse anything over 64 MB, so the one file the
platform needs could not be sent from the UI at all.
"""

import os
import tempfile
import unittest

from rommarcade.config import ConfigError
from rommarcade.server import FIRMWARE_UPLOAD_LIMIT
from rommarcade.server import App as ServerApp


class Client:
    def __init__(self):
        self.calls = []

    def upload_firmware_file(self, platform_id, file_name, path):
        self.calls.append((platform_id, file_name, path, os.path.getsize(path)))
        return {"uploaded": 1, "firmware": []}


class App:
    """Only the pieces the firmware upload path needs."""

    _firmware_action = ServerApp._firmware_action
    upload_firmware_path = ServerApp.upload_firmware_path

    def __init__(self, client):
        self._client = client

    def client(self, server=None):
        return self._client

    def _cache_clear(self):
        pass

    def firmware(self, platform_id):
        return []


class FirmwareUploadTests(unittest.TestCase):
    def test_a_ps3_update_is_streamed_from_its_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "PS3UPDAT.PUP")
            with open(path, "wb") as handle:
                handle.truncate(70 * 1024 * 1024)  # a sparse 70 MB file
            client = Client()
            result, firmware = App(client).upload_firmware_path(40, "PS3UPDAT.PUP", path)
            self.assertEqual(client.calls, [(40, "PS3UPDAT.PUP", path, 70 * 1024 * 1024)])
            self.assertEqual(result["uploaded"], 1)
            self.assertEqual(firmware, [])

    def test_an_empty_file_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "PS3UPDAT.PUP")
            open(path, "wb").close()
            with self.assertRaises(ConfigError):
                App(Client()).upload_firmware_path(40, "PS3UPDAT.PUP", path)

    def test_a_file_past_the_bound_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "PS3UPDAT.PUP")
            with open(path, "wb") as handle:
                handle.truncate(FIRMWARE_UPLOAD_LIMIT + 1)  # sparse
            with self.assertRaises(ConfigError):
                App(Client()).upload_firmware_path(40, "PS3UPDAT.PUP", path)


if __name__ == "__main__":
    unittest.main()
