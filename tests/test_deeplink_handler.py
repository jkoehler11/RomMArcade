"""The `deeplink` fact on `/api/status` (#467).

The Tauri shell reports its own runtime registration through `app_status`; the
Python service path answers the same shape from the installed `.desktop`
handler, so the About dialog can render a state row without knowing which
install it sits in.  The install type itself rides `runtime`, never sniffed in
the page.
"""
from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from unittest import mock

from rommarcade.config import ConfigStore
from rommarcade.deeplink import handler_status
from rommarcade.server import App


def _handler(mime: str) -> str:
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=RomMArcade URL Handler\n"
        "Exec=/home/user/.local/bin/rommarcade-open %u\n"
        f"MimeType={mime}\n"
        "NoDisplay=true\n"
        "Terminal=false\n"
    )


class HandlerStatusTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="rommarcade-deeplink-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.data_home = os.path.join(self.root, "data")
        self.apps = os.path.join(self.data_home, "applications")
        os.makedirs(self.apps)
        self.system = os.path.join(self.root, "system")
        os.makedirs(os.path.join(self.system, "applications"))
        patcher = mock.patch.dict(
            os.environ,
            {
                "XDG_DATA_HOME": self.data_home,
                "XDG_DATA_DIRS": self.system,
                "ROMARCADE_HOME": os.path.join(self.root, "home"),
            },
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def _write(self, directory: str, name: str, text: str) -> None:
        with open(os.path.join(directory, name), "w", encoding="utf-8") as handle:
            handle.write(text)

    def test_no_handler_is_not_registered_and_has_no_error(self):
        self.assertEqual(handler_status(), {"registered": False, "error": None})

    def test_the_installed_url_handler_is_registered(self):
        self._write(self.apps, "rommarcade-url.desktop", _handler("x-scheme-handler/rommarcade;"))
        self.assertEqual(handler_status(), {"registered": True, "error": None})

    def test_a_tauri_handler_in_the_data_dir_counts_too(self):
        self._write(
            self.apps,
            "rommarcade-tauri-handler.desktop",
            _handler("x-scheme-handler/rommarcade;"),
        )
        self.assertTrue(handler_status()["registered"])

    def test_an_unrelated_desktop_file_is_not_a_handler(self):
        self._write(self.apps, "rommarcade.desktop", _handler("x-scheme-handler/otherapp;"))
        self.assertFalse(handler_status()["registered"])

    def test_status_route_carries_the_shape_and_the_install_type(self):
        self._write(self.apps, "rommarcade-url.desktop", _handler("x-scheme-handler/rommarcade;"))
        app = App(ConfigStore())
        self.addCleanup(app.downloads.shutdown)
        self.addCleanup(app.updates.stop)
        status, _headers, payload = app.dispatch("GET", "/api/status", {}, None)
        self.assertEqual(status, 200)
        self.assertEqual(payload["runtime"], "service")
        self.assertEqual(payload["deeplink"], {"registered": True, "error": None})


if __name__ == "__main__":
    unittest.main()
