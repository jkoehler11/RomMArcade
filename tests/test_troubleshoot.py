"""Troubleshoot checks for an installed game."""
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rommarcade import troubleshoot


class TroubleshootTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.game = os.path.join(self.tmp.name, "Wind Waker.iso")
        with open(self.game, "wb") as handle:
            handle.write(b"game")
        self.log = os.path.join(self.tmp.name, "launcher.log")

    def rom(self, **over):
        mapping = {
            "enabled": True,
            "platform": "gc",
            "launcher": "dolphin",
            "launcher_name": "Dolphin",
            "launcher_path": "/usr/bin/dolphin",
            "launcher_ready": True,
            "core": "",
            "core_ready": True,
            "bios_required": ["dsp1.bin"],
            "bios_missing": [],
            "bios_folder": "/bios",
        }
        mapping.update(over.pop("mapping", {}))
        base = {
            "id": 1,
            "name": "Wind Waker",
            "platform_name": "GameCube",
            "platform_fs_slug": "gc",
            "target": self.game,
            "installed": {"path": self.game},
            "mapping": mapping,
        }
        base.update(over)
        return base

    def collect(self, rom, log_path=None):
        with mock.patch.object(troubleshoot.shutil, "disk_usage",
                               return_value=mock.Mock(free=100 * 1024 ** 3)):
            return troubleshoot.collect(rom, log_path or self.log)

    def by_title(self, checks):
        return {row["title"]: row for row in checks}

    def test_a_ready_game_has_no_problems(self):
        checks = self.collect(self.rom())
        self.assertEqual([row["level"] for row in checks if row["level"] in ("bad", "warn")], [])
        titles = self.by_title(checks)
        self.assertIn("Its game files are there", titles)
        self.assertIn("Dolphin is installed", titles)
        self.assertIn("BIOS files are in place", titles)
        self.assertIn("RomMArcade can write to the game folder", titles)

    def test_missing_emulator_core_and_bios_name_the_fix_page(self):
        rom = self.rom(
            platform_name="GameCube",
            platform_fs_slug="gc",
            mapping={
                "launcher": "retroarch",
                "launcher_name": "RetroArch",
                "launcher_ready": True,
                "core": "dolphin",
                "core_ready": False,
                "core_missing": ["dolphin_libretro"],
                "bios_required": ["dsp1.bin"],
                "bios_missing": ["dsp1.bin"],
                "bios_folder": "/bios",
            },
        )
        checks = self.collect(rom)
        titles = self.by_title(checks)
        self.assertEqual(titles["RetroArch has no GameCube core installed"]["level"], "bad")
        self.assertIn("dolphin_libretro", titles["RetroArch has no GameCube core installed"]["detail"])
        self.assertEqual(titles["RetroArch has no GameCube core installed"]["fix"]["to"], "/platform/gc")
        self.assertEqual(titles["RetroArch needs BIOS files"]["level"], "bad")
        self.assertEqual(titles["RetroArch needs BIOS files"]["fix"]["to"], "/platform/gc")

        missing_launcher = self.collect(self.rom(mapping={"launcher_ready": False}))
        row = self.by_title(missing_launcher)["Dolphin is not installed"]
        self.assertEqual(row["level"], "bad")
        self.assertEqual(row["fix"]["to"], "/emulators?platform=gc")

    def test_emulation_off_and_unmapped_platform_are_checks(self):
        off = self.collect(self.rom(mapping={"enabled": False}))
        row = self.by_title(off)["Emulation is off"]
        self.assertEqual(row["level"], "warn")
        self.assertEqual(row["fix"]["to"], "/emulators")

        unmapped = self.collect(self.rom(mapping={"launcher": ""}))
        row = self.by_title(unmapped)["No emulator is mapped for this platform"]
        self.assertEqual(row["level"], "bad")
        self.assertEqual(row["fix"]["to"], "/platform/gc")

    def test_missing_game_file_and_unwritable_folder_are_bad(self):
        gone = self.collect(self.rom(installed={"path": os.path.join(self.tmp.name, "gone.iso")}))
        self.assertEqual(self.by_title(gone)["Its game files aren't there anymore"]["level"], "bad")
        with mock.patch.object(troubleshoot, "_written_ok", return_value=(False, "Permission denied")):
            checks = self.collect(self.rom())
        row = self.by_title(checks)["RomMArcade can't write to the game folder"]
        self.assertEqual(row["level"], "bad")
        self.assertIn("Permission denied", row["detail"])

    def test_nearly_full_drive_is_a_warning(self):
        with mock.patch.object(troubleshoot.shutil, "disk_usage",
                               return_value=mock.Mock(free=512 * 1024 ** 2)):
            checks = troubleshoot.collect(self.rom(), self.log)
        row = self.by_title(checks)["The drive is nearly full"]
        self.assertEqual(row["level"], "warn")
        self.assertIn("0.5 GB free", row["detail"])

    def test_not_installed_is_one_bad_check(self):
        checks = troubleshoot.collect({"id": 1, "name": "Game", "mapping": {}}, self.log)
        self.assertEqual(len(checks), 1)
        self.assertEqual(checks[0]["title"], "The game isn't installed on this machine")
        self.assertEqual(checks[0]["level"], "bad")

    def test_last_launch_log_is_found_by_command_and_a_missing_file_is_flagged(self):
        with open(self.log, "w", encoding="utf-8") as handle:
            handle.write(
                "--- 2026-12-15 10:00:00 rommarcade: retroarch /roms/other.zip\n"
                "other output\n"
                "--- 2026-12-15 11:00:00 rommarcade: dolphin-emu /roms/gc/Wind Waker.iso\n"
                "Cannot open shared object file: libfoo.so\n"
                "line two\n"
            )
        checks = self.collect(self.rom(), self.log)
        titles = self.by_title(checks)
        self.assertEqual(titles["It says something it needs is missing"]["level"], "bad")
        self.assertIn("libfoo.so", titles["It says something it needs is missing"]["detail"])
        log = titles["What it printed last time"]
        self.assertTrue(log["log"])
        self.assertIn("line two", log["detail"])
        self.assertNotIn("other output", log["detail"])
        self.assertEqual(checks[-1]["title"], "What it printed last time")
        self.assertFalse([row for row in checks if row["title"] == "It says something it needs is missing" and "other" in row["detail"]])

    def test_a_game_without_its_own_log_block_shows_no_log_check(self):
        with open(self.log, "w", encoding="utf-8") as handle:
            handle.write("--- 2026-12-15 10:00:00 rommarcade: retroarch /roms/other.zip\nother output\n")
        titles = self.by_title(self.collect(self.rom(), self.log))
        self.assertNotIn("What it printed last time", titles)


if __name__ == "__main__":
    unittest.main()
