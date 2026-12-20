"""Fullscreen flags per emulator, and where they land in the command.

The flags were read off each emulator's own `--help` on a real machine. This file
pins the part that is easy to get wrong: position.  `xemu` takes its disc as
`-dvd_path <file>`, so a flag appended to the end of the command becomes the value
of `-dvd_path` and the game never loads.
"""

from __future__ import annotations

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import json
from pathlib import Path

from rommarcade import launching

NATIVE = Path(ROOT) / "rommarcade" / "native"


class FailureHintTests(unittest.TestCase):
    """A launch that dies should say the useful thing, not just the true one."""

    def test_a_split_mame_set_names_its_parent(self):
        hint = launching.failure_hint("mame", "633e08.10g NOT FOUND\n633p08.10g NOT FOUND")
        self.assertIn("parent", hint)
        self.assertIn("merged", hint)

    def test_other_emulators_get_no_advice(self):
        self.assertEqual(launching.failure_hint("retroarch", "mesen_libretro.so NOT FOUND"), "")
        self.assertEqual(launching.failure_hint("mame", "Segmentation fault"), "")
        self.assertEqual(launching.failure_hint("mame", ""), "")


class BundleDataTests(unittest.TestCase):
    """What the shipped catalogue has to say for a cabinet to launch a game.

    The data is generated upstream and copied here, so this is the check that a
    re-vendor actually carried the part a Pi needs: the core directory a
    distribution installs into, and a device that is not "some Linux desktop".
    """

    def test_retroarch_looks_in_the_distribution_core_directory(self):
        data = json.loads((NATIVE / "launch.json").read_text(encoding="utf-8"))
        dirs = data["emulators"]["retroarch"]["linux"]["core"]["dirs"]
        self.assertIn("{libretro_dir}", dirs)
        self.assertIn("/usr/lib/aarch64-linux-gnu/libretro", dirs)

    def test_a_raspberry_pi_is_a_device(self):
        data = json.loads((NATIVE / "devices.json").read_text(encoding="utf-8"))
        devices = {item["id"]: item for item in data["devices"]}
        self.assertIn("raspberry-pi-4", devices)
        self.assertIn("raspberry-pi-5", devices)
        self.assertIn("Raspberry Pi", devices["raspberry-pi-4"]["match"]["dmi_vendor"])

    def test_the_bundled_native_core_is_the_pinned_one(self):
        """The data and the native core ship together, so they must agree.

        1.0.2's data promised {libretro_dir} and 1.0.1's native core could not
        expand it, which shipped a release whose Pi support did not work. The
        core reports its own version; this pins it to the dependency.
        """
        try:
            from emulibrary import __version__ as pinned  # what pyproject.toml pins
        except ImportError:
            self.skipTest("emulibrary is not installed")
        native = Path(ROOT) / "rommarcade" / "native"
        found = None
        for name in ("libemulibrary.so", "libemulibrary.dylib", "emulibrary.dll"):
            path = native / name
            if path.is_file():
                # The version string is written into the binary by CMake.
                found = pinned.encode() in path.read_bytes()
                break
        self.assertTrue(native.is_dir())
        if found is not None:
            self.assertTrue(found, f"the bundled native core is not {pinned}")

    def test_the_catalogue_ships_ps4_with_both_emulators(self):
        """PS4 and its two launchers travel with the app, not only upstream.

        The bundle has shipped a catalogue older than its code before, so this
        pins the row the platform page reads: the default, the alternative and
        the launch contract that keeps shadPS5 out of the game folder.
        """
        catalog = json.loads((NATIVE / "catalog.json").read_text(encoding="utf-8"))
        platforms = {item["id"]: item for item in catalog["platforms"]}
        ps4 = platforms["ps4"]
        self.assertEqual(ps4["default_emulator"], "shadps5")
        self.assertEqual(ps4["emulator_ids"], ["shadps5", "rpcs4"])
        launch = json.loads((NATIVE / "launch.json").read_text(encoding="utf-8"))
        self.assertEqual(launch["emulators"]["shadps5"]["linux"]["select"], "eboot")
        self.assertEqual(launch["emulators"]["shadps5"]["linux"]["cwd"], "{data_home}/shadps5")
        self.assertEqual(launch["emulators"]["rpcs4"]["linux"]["args"], [])

    def test_the_catalogue_ships_ps5_and_switch_2(self):
        """RomM's PS5 and Switch 2 rows resolve to a launcher, not an empty card."""
        catalog = json.loads((NATIVE / "catalog.json").read_text(encoding="utf-8"))
        platforms = {item["id"]: item for item in catalog["platforms"]}
        self.assertEqual(platforms["ps5"]["default_emulator"], "shadps5")
        self.assertEqual(platforms["switch-2"]["default_emulator"], "eden")
        launch = json.loads((NATIVE / "launch.json").read_text(encoding="utf-8"))
        self.assertEqual(launch["emulators"]["eden"]["linux"]["args"], ["{rom_path}"])

    def test_ps3_asks_for_the_update_file_it_can_use(self):
        """PS3 firmware is Sony's PUP; dev_flash is what RPCS3 makes from it."""
        bios = json.loads((NATIVE / "bios.json").read_text(encoding="utf-8"))
        group = next(item for item in bios["groups"] if item["id"] == "ps3-firmware")
        self.assertEqual(group["mode"], "any_of")
        names = [item["name"] for item in group["files"]]
        self.assertIn("PS3UPDAT.PUP", names)
        update = next(item for item in group["files"] if item["name"] == "PS3UPDAT.PUP")
        self.assertIn("PS3UPDATE.PUP", update.get("aliases", []))
        # dev_flash is evidence, not a second file to supply: the requirement
        # list names the update file the person can actually put on disk.
        dev_flash = next(item for item in group["files"] if item["name"] == "dev_flash")
        self.assertFalse(dev_flash.get("required", True))

    def test_raspberry_pi_os_is_documented(self):
        data = json.loads((NATIVE / "os.json").read_text(encoding="utf-8"))
        distros = {item["id"] for item in data["families"]["linux"]["distros"]}
        self.assertIn("raspbian", distros)


class FlagTableTests(unittest.TestCase):
    def test_known_emulators_have_flags(self):
        for name in ("retroarch", "duckstation", "dolphin", "cemu", "azahar", "xemu", "ryujinx"):
            self.assertTrue(launching.supports(name), name)

    def test_names_are_normalised(self):
        self.assertEqual(launching.normalise("DuckStation.AppImage"), "duckstation")
        self.assertEqual(launching.normalise("azahar.AppImage"), "azahar")
        self.assertEqual(launching.normalise("RetroArch"), "retroarch")
        self.assertTrue(launching.supports("DuckStation.AppImage"))

    def test_an_unknown_emulator_gets_nothing(self):
        self.assertEqual(launching.flags_for("some-new-emulator"), [])
        self.assertEqual(launching.flags_for(""), [])
        self.assertEqual(launching.flags_for(None), [])


class PlacementTests(unittest.TestCase):
    def test_flag_goes_right_after_the_launcher(self):
        command = ["retroarch", "-L", "mesen.so", "/roms/game.zip"]
        self.assertEqual(
            launching.apply_fullscreen(command, "retroarch", True),
            ["retroarch", "--fullscreen", "-L", "mesen.so", "/roms/game.zip"],
        )

    def test_the_rom_stays_last_for_xemu(self):
        command = ["xemu", "-dvd_path", "/roms/game.iso"]
        result = launching.apply_fullscreen(command, "xemu", True)
        self.assertEqual(result, ["xemu", "-full-screen", "-dvd_path", "/roms/game.iso"])
        self.assertEqual(result[-1], "/roms/game.iso")

    def test_dolphin_gets_a_config_override(self):
        command = ["dolphin-emu", "-e", "/roms/game.rvz"]
        self.assertEqual(
            launching.apply_fullscreen(command, "dolphin", True),
            ["dolphin-emu", "-C", "Dolphin.Display.Fullscreen=True", "-e", "/roms/game.rvz"],
        )

    def test_disabled_changes_nothing(self):
        command = ["retroarch", "-L", "core", "rom"]
        self.assertEqual(launching.apply_fullscreen(command, "retroarch", False), command)

    def test_unknown_emulator_or_empty_command_is_left_alone(self):
        command = ["weird-emu", "rom"]
        self.assertEqual(launching.apply_fullscreen(command, "weird-emu", True), command)
        self.assertEqual(launching.apply_fullscreen([], "retroarch", True), [])

    def test_a_flag_already_present_is_not_added_twice(self):
        command = ["retroarch", "--fullscreen", "-L", "core", "rom"]
        self.assertEqual(launching.apply_fullscreen(command, "retroarch", True), command)

    def test_a_flatpak_command_keeps_its_app_id_first(self):
        command = ["flatpak", "run", "org.libretro.RetroArch", "-L", "core.so", "/roms/game.zip"]
        self.assertEqual(
            launching.apply_fullscreen(command, "retroarch", True),
            ["flatpak", "run", "org.libretro.RetroArch", "--fullscreen", "-L", "core.so", "/roms/game.zip"],
        )

    def test_a_flatpak_emulator_with_a_config_flag(self):
        command = ["flatpak", "run", "org.DolphinEmu.dolphin-emu", "-e", "/roms/game.rvz"]
        self.assertEqual(
            launching.apply_fullscreen(command, "dolphin", True),
            ["flatpak", "run", "org.DolphinEmu.dolphin-emu", "-C",
             "Dolphin.Display.Fullscreen=True", "-e", "/roms/game.rvz"],
        )

    def test_the_launcher_name_may_be_unknown_but_argv0_known(self):
        # A launcher wrapper hands us a shell script; the emulator is what argv[0] runs.
        command = ["/home/x/tools/launchers/retroarch.sh", "-L", "core", "rom"]
        self.assertEqual(
            launching.apply_fullscreen(command, "", True)[1], "--fullscreen"
        )


class SettingTests(unittest.TestCase):
    def test_defaults_to_on(self):
        self.assertTrue(launching.fullscreen_enabled(None, "retroarch"))
        self.assertTrue(launching.fullscreen_enabled({}, "retroarch"))
        self.assertTrue(launching.fullscreen_enabled({}, ""))

    def test_a_named_emulator_can_be_turned_off(self):
        table = {"retroarch": False}
        self.assertFalse(launching.fullscreen_enabled(table, "retroarch"))
        self.assertTrue(launching.fullscreen_enabled(table, "dolphin"), "unnamed emulators stay on")

    def test_the_key_is_matched_however_it_is_written(self):
        table = {"retroarch": False}
        self.assertFalse(launching.fullscreen_enabled(table, "RetroArch"))
        self.assertFalse(launching.fullscreen_enabled(table, "retroarch.sh"))


if __name__ == "__main__":
    unittest.main()
