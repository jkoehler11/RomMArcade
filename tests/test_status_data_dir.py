"""The About card's Data fact comes from `/api/status` (#472).

The dialog used to hardcode `~/.local/share/rommarcade`, which is wrong on
Windows (`%LOCALAPPDATA%\\RomMArcade`) and for any Linux home with a custom
`XDG_DATA_HOME`.  The service already computes the path in `data_dir()`, and
now publishes it so the card renders what the sidecar actually uses.
"""
from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from unittest import mock

from rommarcade.config import ConfigStore, data_dir
from rommarcade.server import App


class StatusDataDirTests(unittest.TestCase):
    def test_status_reports_the_computed_data_dir_for_two_homes(self):
        homes = [tempfile.mkdtemp(prefix="rommarcade-data-a-"), tempfile.mkdtemp(prefix="rommarcade-data-b-")]
        for home in homes:
            self.addCleanup(shutil.rmtree, home, True)
        seen: list[str] = []
        for home in homes:
            with mock.patch.dict(os.environ, {"ROMARCADE_HOME": home}):
                app = App(ConfigStore())
                try:
                    status, _headers, payload = app.dispatch("GET", "/api/status", {}, None)
                finally:
                    app.downloads.shutdown()
                    app.updates.stop()
                self.assertEqual(status, 200)
                self.assertEqual(payload["data_dir"], os.path.abspath(home))
                self.assertEqual(payload["data_dir"], data_dir())
                seen.append(payload["data_dir"])
        self.assertNotEqual(seen[0], seen[1], "the Data fact must follow the computed directory, not a constant")


if __name__ == "__main__":
    unittest.main()
