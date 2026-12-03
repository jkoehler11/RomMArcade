"""The core gate: an installed emulator is not the same as a runnable launch.

RetroArch is one app that runs a platform through a libretro core, so
`launcher_ready` promised Play on a machine with the app and no core.  These
tests pin the provider answer (present / missing with an alternative / missing
with nothing else) and the field's trip through the public mapping.
"""

from __future__ import annotations

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rommarcade.emulibrary import EmuLibraryService
from rommarcade.server import _public_mapping


def service(cores_result):
    """An adapter with the one method `_core_fields` reads, and no catalogue."""
    adapter = object.__new__(EmuLibraryService)
    adapter.log = lambda _message: None
    adapter.cores = lambda platform, emulator="retroarch": cores_result
    return adapter


NEO = {"id": "retroarch", "name": "RetroArch", "installed": True}
DUCK = {"id": "duckstation", "name": "DuckStation", "installed": True}


class CoreFields(unittest.TestCase):
    def test_non_retroarch_launcher_is_ready(self):
        adapter = service({"supported": False})
        fields = adapter._core_fields("psx", "duckstation", [DUCK])
        self.assertTrue(fields["core_ready"])
        self.assertFalse(fields["core_required"])
        self.assertEqual(fields["core_missing"], [])

    def test_present_core_is_ready(self):
        adapter = service({
            "supported": True, "core_required": True,
            "platform_core": "mednafen_saturn_libretro", "missing": ["kronos_libretro"],
        })
        fields = adapter._core_fields("saturn", "retroarch", [NEO])
        self.assertTrue(fields["core_ready"])
        self.assertTrue(fields["core_required"])
        self.assertEqual(fields["core_missing"], [])

    def test_missing_core_with_no_alternative_is_not_ready(self):
        adapter = service({
            "supported": True, "core_required": True,
            "platform_core": "", "missing": ["mednafen_saturn_libretro"],
        })
        fields = adapter._core_fields("saturn", "retroarch", [NEO])
        self.assertFalse(fields["core_ready"])
        self.assertEqual(fields["core_missing"], ["mednafen_saturn_libretro"])

    def test_missing_core_with_another_installed_emulator_stays_ready(self):
        # The person can switch the platform to DuckStation from the page, so
        # the launch is not impossible and Play must not be disabled.
        adapter = service({
            "supported": True, "core_required": True,
            "platform_core": "", "missing": ["mednafen_psx_libretro"],
        })
        fields = adapter._core_fields("psx", "retroarch", [NEO, DUCK])
        self.assertTrue(fields["core_ready"])
        self.assertEqual(fields["core_missing"], ["mednafen_psx_libretro"])

    def test_another_emulator_that_is_not_installed_is_no_alternative(self):
        adapter = service({
            "supported": True, "core_required": True,
            "platform_core": "", "missing": ["mednafen_psx_libretro"],
        })
        fields = adapter._core_fields("psx", "retroarch", [NEO, {**DUCK, "installed": False}])
        self.assertFalse(fields["core_ready"])

    def test_a_core_scan_failure_does_not_block_play(self):
        adapter = object.__new__(EmuLibraryService)
        adapter.log = lambda _message: None

        def boom(platform, emulator="retroarch"):
            raise RuntimeError("no catalogue")

        adapter.cores = boom
        fields = adapter._core_fields("saturn", "retroarch", [NEO])
        self.assertTrue(fields["core_ready"])


class PublicMapping(unittest.TestCase):
    def test_core_gate_survives_the_public_trim(self):
        mapping = _public_mapping({
            "platform": "saturn", "launcher": "retroarch", "launcher_ready": True,
            "core": "", "core_ready": False, "core_required": True,
            "core_missing": ["mednafen_saturn_libretro"],
        })
        self.assertFalse(mapping["core_ready"])
        self.assertTrue(mapping["core_required"])
        self.assertEqual(mapping["core_missing"], ["mednafen_saturn_libretro"])

    def test_old_providers_default_to_ready(self):
        mapping = _public_mapping({"platform": "nes", "launcher": "retroarch", "launcher_ready": True})
        self.assertTrue(mapping["core_ready"])
        self.assertEqual(mapping["core_missing"], [])


if __name__ == "__main__":
    unittest.main()
