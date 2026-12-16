"""The first-close-to-tray notice flag persists through `/api/config` (#480).

The frontend writes `{"ui": {"tray_notice_seen": true}}` after showing the
one-time notice.  `ui` is a free-form section merged by `ConfigStore.update`;
this row proves the key survives a PUT, keeps the other `ui` keys, and is on
disk for the next launch (the frontend reads it from `/api/config`).
"""
from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from unittest import mock

from rommarcade import __version__
from rommarcade.config import ConfigStore
from rommarcade.server import App


class TrayNoticeFlagTests(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="rommarcade-tray-notice-")
        self.addCleanup(shutil.rmtree, self.home, True)
        self.patch = mock.patch.dict(os.environ, {"ROMARCADE_HOME": self.home})
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def test_ui_flag_round_trips_and_keeps_the_other_ui_keys(self):
        store = ConfigStore()
        # The boot stamps `ui.last_seen_version` with the running version, so the
        # earlier value here is one the app is meant to replace; the PUT below
        # must leave that stamped version alone while merging its own ui key.
        store.update({"ui": {"theme": "arcade", "last_seen_version": "0.0.0-old", "density": "ten-foot"}})
        app = App(store)
        try:
            status, _headers, payload = app.dispatch(
                "PUT", "/api/config", {}, {"ui": {"tray_notice_seen": True}}
            )
        finally:
            app.downloads.shutdown()
            app.updates.stop()
        self.assertEqual(status, 200)
        self.assertIs(payload["config"]["ui"]["tray_notice_seen"], True)
        self.assertEqual(payload["config"]["ui"]["theme"], "arcade")
        self.assertEqual(payload["config"]["ui"]["last_seen_version"], __version__)
        self.assertEqual(payload["config"]["ui"]["density"], "ten-foot")

        reread = ConfigStore().get()
        self.assertIs(reread["ui"]["tray_notice_seen"], True, "flag must be on disk for the next launch")


if __name__ == "__main__":
    unittest.main()
