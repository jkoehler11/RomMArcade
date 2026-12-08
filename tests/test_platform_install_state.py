"""A platform row must agree with the detector the Emulators page uses.

The native core's `platform_mapping` was written for Linux install roots: on
Windows it answers `not_installed` for every emulator with no install path, so a
game page said "PCSX2 is not installed" while the Emulators page -- the catalogue
detector -- listed the same PCSX2 by path.  Detection is what Play uses, so its
answer has to win in the platform row too.
"""
import unittest
from unittest import mock

from rommarcade.emulibrary import EmuLibraryService


def _spec(emulator_id: str):
    return type("Spec", (), {"id": emulator_id, "name": emulator_id.upper()})()


def _detected(emulator_id: str, installed: bool, path: str = ""):
    installs = [{"variant": "native", "kind": "native", "path": path}] if installed else []
    return {
        "id": emulator_id,
        "name": emulator_id.upper(),
        "installed": installed,
        "install_state": "installed" if installed else "not_installed",
        "preferred_variant": "native" if installed else "",
        "installs": installs,
        "install_methods": [],
        "launcher_ids": [emulator_id],
        "homepage": "https://example.invalid/",
    }


def _native_mapping(emulator_id: str, installed: bool, path: str = ""):
    """What the shipped core answers on Windows: nothing installed, nothing found."""
    return {
        "platform": "ps2",
        "slug": "ps2",
        "name": "PlayStation 2",
        "dir": "ps2",
        "path": "C:/Users/build/EmuLibrary/roms/ps2",
        "exists": True,
        "launcher": emulator_id,
        "launcher_name": emulator_id.upper(),
        "launcher_path": path,
        "launcher_ready": installed,
        "launcher_url": "https://example.invalid/",
        "core": "",
        "core_ready": True,
        "core_missing": [],
        "core_required": False,
        "emulator_choice": "",
        "emulators": [{
            "id": emulator_id,
            "name": emulator_id.upper(),
            "installed": installed,
            "install_state": "installed" if installed else "not_installed",
            "installs": ([{"variant": "native", "kind": "native", "path": path}]
                         if installed else []),
            "install_methods": [],
            "homepage": "https://example.invalid/",
        }],
        "installed_count": 1 if installed else 0,
        "bios_required": [],
        "bios_missing": [],
        "bios_status": [{"name": "scph39001.bin", "status": "present", "path": "/bios"}],
        "bios_folder": "C:/Users/build/EmuLibrary/bios",
        "states_root": "",
        "storage_status": [],
        "storage_missing": [],
        "storage_folder": "",
    }


class NativeMappingInstallStateTests(unittest.TestCase):
    def _mapping(self, native, detected):
        service = EmuLibraryService.__new__(EmuLibraryService)
        with mock.patch.object(service, "_load", return_value=True, create=True), \
             mock.patch.object(service, "_native", object(), create=True), \
             mock.patch.object(service, "_native_call", return_value=native, create=True), \
             mock.patch.object(service, "_emulators_for", return_value=[_spec(detected["id"])]), \
             mock.patch.object(service, "_detect", return_value=detected), \
             mock.patch.object(service, "state_dir", return_value="", create=True), \
             mock.patch.object(service, "log", lambda *a, **k: None, create=True):
            mapping = service.platform_mapping("ps2")
        self.assertIsNotNone(mapping)
        return mapping or {}

    def test_a_missed_install_is_reported_as_installed(self):
        path = r"C:\Program Files\PCSX2\pcsx2-qt.exe"
        mapping = self._mapping(_native_mapping("pcsx2", False),
                                _detected("pcsx2", True, path))
        self.assertTrue(mapping["launcher_ready"])
        self.assertEqual(mapping["launcher_path"], path)
        self.assertEqual(mapping["installed_count"], 1)
        self.assertTrue(mapping["emulators"][0]["installed"])
        self.assertEqual(mapping["emulators"][0]["install_state"], "installed")

    def test_a_build_the_disk_does_not_have_is_reported_missing(self):
        mapping = self._mapping(_native_mapping("pcsx2", True, r"C:\old\pcsx2.exe"),
                                _detected("pcsx2", False))
        self.assertFalse(mapping["launcher_ready"])
        self.assertEqual(mapping["launcher_path"], "")
        self.assertEqual(mapping["installed_count"], 0)
        self.assertFalse(mapping["emulators"][0]["installed"])

    def test_the_remembered_emulator_choice_is_not_overwritten(self):
        mapping = self._mapping(_native_mapping("pcsx2", False), _detected("pcsx2", True,
                                                                           r"C:\pcsx2.exe"))
        self.assertEqual(mapping["emulator_choice"], "")


if __name__ == "__main__":
    unittest.main()
