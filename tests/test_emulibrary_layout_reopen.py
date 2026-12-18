"""The native EmuLibrary handle snapshots the layout config at creation.

Phase 6 (#271) lets the Rust core write `layout.set`.  The Python sidecar
still serves the Python-library emulation routes, so its handle has to reopen
when the file changes underneath it, and not reopen for its own writes.
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rommarcade.config import ConfigStore  # noqa: E402
from rommarcade.emulibrary import EmuLibraryService  # noqa: E402


class LayoutReopenTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        home = os.path.join(self.tmp.name, "home")
        self.env = mock.patch.dict(
            os.environ,
            {
                "HOME": home,
                "ROMARCADE_HOME": os.path.join(self.tmp.name, "app"),
                "XDG_CONFIG_HOME": os.path.join(home, ".config"),
                "XDG_DATA_HOME": os.path.join(home, ".local", "share"),
            },
        )
        self.env.start()
        self.addCleanup(self.env.stop)
        self.logs: list[str] = []
        self.svc = EmuLibraryService(ConfigStore(), self.logs.append)
        self.addCleanup(self.svc.close)

    def open_svc(self) -> bool:
        if not self.svc._load() or self.svc._native is None:
            self.skipTest("the native EmuLibrary core is not available in this run")
        return True

    def native_config(self) -> dict[str, str]:
        return {
            "home": str(Path.home()),
            "data_dir": str(self.svc._native_data_root),
            "config_file": str(Path.home() / ".config" / "emulibrary" / "config.json"),
            "state_dir": str(self.svc._state_dir),
        }

    def test_a_layout_written_by_another_handle_is_reopened(self) -> None:
        self.open_svc()
        self.assertTrue(self.svc.layout().get("root"))
        from rommarcade.native_emulibrary import NativeLibrary, find_library

        path = find_library()
        self.assertIsNotNone(path)
        other = NativeLibrary(path=path, config=self.native_config())
        self.addCleanup(other.close)
        target = os.path.join(self.tmp.name, "Elsewhere")
        other.call("layout.set", {"preset": "portable", "root": target, "create": True})

        layout = self.svc.layout()
        self.assertEqual(layout.get("root"), target)
        self.assertIn(
            True,
            ["reopening the native core" in line for line in self.logs],
        )

    def test_own_layout_write_does_not_reopen_the_handle(self) -> None:
        self.open_svc()
        self.svc.layout()
        before = self.svc._native
        target = os.path.join(self.tmp.name, "OwnWrite")
        result = self.svc.set_layout({"preset": "portable", "root": target}, create=True)
        self.assertEqual(result.get("root"), target)
        self.assertIs(self.svc._native, before)
        self.assertEqual(self.svc.layout().get("root"), target)
        self.assertNotIn(
            True,
            ["reopening the native core" in line for line in self.logs],
        )


if __name__ == "__main__":
    unittest.main()
