from __future__ import annotations

import subprocess
import sys
import unittest
from unittest import mock

from rommarcade import procflags

# Stand-ins for what quiet_spawn() builds, so the rule can be checked on Linux
# CI where subprocess.STARTUPINFO does not exist.
HIDDEN = {"creationflags": procflags.CREATE_NO_WINDOW, "startupinfo": object()}
CALLER_INFO = object()


class MergeFlagsTests(unittest.TestCase):
    """A spawned child must never ask for a console window of its own."""

    def _merge(self, creationflags, startupinfo=None):
        with mock.patch.object(procflags, "quiet_spawn", return_value=HIDDEN):
            return procflags.merge_flags(creationflags, startupinfo)

    def test_a_plain_child_gets_no_window(self):
        merged = self._merge(None)
        self.assertEqual(merged["creationflags"], procflags.CREATE_NO_WINDOW)
        self.assertIs(merged["startupinfo"], HIDDEN["startupinfo"])

    def test_the_callers_own_flags_are_kept(self):
        merged = self._merge(0x00000200)
        self.assertEqual(merged["creationflags"],
                         procflags.CREATE_NO_WINDOW | 0x00000200)

    def test_a_detached_child_keeps_its_flags(self):
        """An emulator launch asks for DETACHED_PROCESS and must keep it."""
        merged = self._merge(procflags.DETACHED_PROCESS)
        self.assertEqual(merged["creationflags"], procflags.DETACHED_PROCESS)
        self.assertIsNone(merged["startupinfo"])

    def test_a_callers_startupinfo_is_not_replaced(self):
        merged = self._merge(None, CALLER_INFO)
        self.assertIs(merged["startupinfo"], CALLER_INFO)

    @unittest.skipIf(sys.platform == "win32", "POSIX children inherit the terminal")
    def test_posix_asks_for_nothing(self):
        self.assertEqual(procflags.quiet_spawn(), {})
        self.assertEqual(procflags.merge_flags(0, None),
                         {"creationflags": 0, "startupinfo": None})

    @unittest.skipIf(sys.platform == "win32", "POSIX is a no-op by design")
    def test_posix_leaves_subprocess_alone(self):
        procflags.install_quiet_defaults()
        self.assertFalse(getattr(subprocess.Popen.__init__, "_rommarcade_quiet", False))

    @unittest.skipUnless(sys.platform == "win32", "Windows-only")
    def test_windows_patches_subprocess_once(self):
        procflags.install_quiet_defaults()
        self.assertTrue(getattr(subprocess.Popen.__init__, "_rommarcade_quiet", False))
        first = subprocess.Popen.__init__
        procflags.install_quiet_defaults()
        self.assertIs(subprocess.Popen.__init__, first)


if __name__ == "__main__":
    unittest.main()
