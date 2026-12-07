"""BIOS repair: copy what the scan found into the folder the emulator reads."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from rommarcade.emulibrary import EmuLibraryService


class RepairBiosTests(unittest.TestCase):
    def test_a_found_file_is_copied_to_the_emulator_system_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            library = Path(tmp) / "library-bios"
            system = Path(tmp) / "RetroArch-Win64" / "system"
            library.mkdir()
            system.mkdir(parents=True)
            (library / "sega_101.bin").write_bytes(b"0" * 524288)

            service = EmuLibraryService.__new__(EmuLibraryService)  # no catalogue needed
            scan = {"groups": [{"files": [
                {"name": "sega_101.bin", "found": {"path": str(library / "sega_101.bin")}},
            ]}]}
            with mock.patch.object(service, "bios", return_value=scan):
                with mock.patch.object(service, "_retroarch_config_dirs", return_value=[str(system)]):
                    with mock.patch.object(service, "log", lambda *_a, **_k: None, create=True):
                        result = service.repair_bios("saturn", "retroarch")
            self.assertEqual(len(result["copied"]), 1)
            self.assertTrue((system / "sega_101.bin").is_file())
            self.assertEqual(result["copied"][0]["to"], str(system / "sega_101.bin"))

    def test_a_second_file_with_the_same_name_is_left_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            library = Path(tmp) / "library-bios"
            system = Path(tmp) / "system"
            library.mkdir()
            system.mkdir(parents=True)
            (library / "sega_101.bin").write_bytes(b"0" * 524288)
            (system / "sega_101.bin").write_bytes(b"already here")

            service = EmuLibraryService.__new__(EmuLibraryService)
            scan = {"groups": [{"files": [
                {"name": "sega_101.bin", "found": {"path": str(library / "sega_101.bin")}},
            ]}]}
            with mock.patch.object(service, "bios", return_value=scan):
                with mock.patch.object(service, "_retroarch_config_dirs", return_value=[str(system)]):
                    with mock.patch.object(service, "log", lambda *_a, **_k: None, create=True):
                        result = service.repair_bios("saturn", "retroarch")
            self.assertEqual(result["copied"], [])
            self.assertEqual((system / "sega_101.bin").read_bytes(), b"already here")


if __name__ == "__main__":
    unittest.main()
