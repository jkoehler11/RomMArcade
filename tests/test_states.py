"""Save states: which folder they come from, and what the panel is told."""
import os
import tempfile
import unittest
from unittest import mock

from rommarcade.retroarch import parse_cfg, resolve_path, savestate_dir_here, savestate_directory
from rommarcade.states import list_states, local_states, state_root_for


ROM = {
    "id": 7,
    "name": "The Legend of Zelda",
    "platform_fs_slug": "nes",
    "file_name": "Legend of Zelda, The (USA).nes",
}


class Client:
    """A RomM that has no save-state API, which is what an older server is."""

    def states(self, rom_id=None):
        raise AssertionError("list_states must not ask RomM when the folder is unknown")


class RootTests(unittest.TestCase):
    def test_the_provider_s_own_state_folder_is_used(self):
        mapping = {"dir": "nes", "launcher": "retroarch", "states_root": "/emu/retroarch/states"}
        self.assertEqual(state_root_for(mapping), "/emu/retroarch/states")

    def test_without_a_hint_or_config_there_is_no_folder(self):
        with mock.patch.dict(os.environ, {"HOME": tempfile.mkdtemp()}):
            self.assertEqual(state_root_for({"dir": "nes", "launcher": "retroarch"}), "")


class NoFolderTests(unittest.TestCase):
    def test_ryujinx_is_named_as_having_no_save_states(self):
        data = list_states(ROM, {"launcher": "ryujinx"}, Client(), None)
        self.assertFalse(data["supported"])
        self.assertIn("Ryujinx does not support save states", data["reason"])


class ListingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        with open(os.path.join(self.root, "Legend of Zelda, The (USA).state"), "wb") as handle:
            handle.write(b"STATE" * 32)
        # A screenshot beside the state, and a half-written one: neither is a state.
        open(os.path.join(self.root, "Legend of Zelda, The (USA).state.png"), "wb").close()
        open(os.path.join(self.root, "Legend of Zelda, The (USA).state1.entry"), "wb").close()

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_state_the_emulator_wrote_is_listed_for_its_game(self):
        found = local_states(self.root, "Legend of Zelda, The (USA)")
        self.assertEqual([item["name"] for item in found],
                         ["Legend of Zelda, The (USA).state"])

    def test_the_panel_reports_the_provider_folder_as_supported(self):
        data = list_states(ROM, {"states_root": self.root}, Client(), None)
        self.assertTrue(data["supported"])
        self.assertEqual(data["root"], self.root)
        self.assertEqual([item["name"] for item in data["local"]],
                         ["Legend of Zelda, The (USA).state"])

    def test_another_game_s_state_in_the_same_folder_is_not_listed(self):
        with open(os.path.join(self.root, "Contra (USA).state"), "wb") as handle:
            handle.write(b"OTHER" * 16)
        data = list_states(ROM, {"states_root": self.root}, type("C", (), {
            "states": lambda self, rom_id=None: [],
        })(), None)
        self.assertEqual([item["name"] for item in data["local"]],
                         ["Legend of Zelda, The (USA).state"])


class RetroArchConfigTests(unittest.TestCase):
    """The emulator's own config outranks any layout a client would guess."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = self.tmp.name
        self.cfg_dir = os.path.join(self.home, ".config", "retroarch")
        os.makedirs(self.cfg_dir)
        self.cfg = os.path.join(self.cfg_dir, "retroarch.cfg")
        patcher = mock.patch.dict(os.environ, {"HOME": self.home})
        patcher.start()
        self.addCleanup(patcher.stop)

    def write_cfg(self, text: str, path: str | None = None) -> str:
        path = path or self.cfg
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def test_a_moved_state_folder_is_read_from_the_config(self):
        states = os.path.join(self.home, "my-states")
        self.write_cfg(f'# moved by hand\nsavestate_directory = "{states}"\n')
        self.assertEqual(savestate_dir_here(), states)

    def test_default_means_the_configured_folder_is_not_known(self):
        self.write_cfg('savestate_directory = "default"\n')
        self.assertEqual(savestate_dir_here(), "")
        self.assertEqual(state_root_for({"dir": "nes", "launcher": "retroarch"}), "")

    def test_a_relative_folder_is_relative_to_the_config_file(self):
        self.write_cfg('savestate_directory = "states-custom"\n')
        self.assertEqual(savestate_dir_here(), os.path.join(self.cfg_dir, "states-custom"))

    def test_the_config_beats_a_guessed_folder(self):
        states = os.path.join(self.home, "elsewhere")
        self.write_cfg(f'savestate_directory = "{states}"\n')
        root = state_root_for({"dir": "nes", "launcher": "retroarch"})
        self.assertEqual(root, states)

    def test_a_comment_or_another_emulator_is_not_mistaken_for_the_setting(self):
        self.write_cfg('savefile_directory = "/saves"\n#savestate_directory = "/old"\n')
        self.assertEqual(savestate_dir_here(), "")

    def test_only_quoted_and_bare_values_are_parsed(self):
        parsed = parse_cfg('a = "one"\nb = two\n\n# c = "three"\nd="four"\n')
        self.assertEqual(parsed, {"a": "one", "b": "two", "d": "four"})

    def test_states_in_a_per_core_subfolder_are_found(self):
        # RetroArch's default is `states/<Core>/<game>.state`; a top-level-only
        # listing reported "no save states" on every default install.
        root = os.path.join(self.home, "states")
        core = os.path.join(root, "Mesen")
        os.makedirs(core)
        with open(os.path.join(core, "1942 (Japan, USA).state"), "wb") as handle:
            handle.write(b"STATE")
        with open(os.path.join(core, "1942 (Japan, USA).state.png"), "wb") as handle:
            handle.write(b"PNG")
        rows = local_states(root, "1942 (Japan, USA)")
        names = [row["name"] for row in rows]
        self.assertEqual(names, ["1942 (Japan, USA).state"])
        self.assertEqual(rows[0]["relative_path"], os.path.join("Mesen", "1942 (Japan, USA).state"))

    def test_a_portable_config_resolves_the_colon_prefix(self):
        # A Windows build keeps retroarch.cfg beside retroarch.exe and writes
        # `savestate_directory = ":\\states"`, meaning "next to this config".
        portable = os.path.join(self.home, "RetroArch-Win64")
        os.makedirs(portable)
        cfg = os.path.join(portable, "retroarch.cfg")
        self.write_cfg('savestate_directory = ":\\states"\nsavefile_directory = ":\\saves"\n', cfg)
        folder, found = savestate_directory([cfg])
        self.assertEqual(found, cfg)
        self.assertEqual(folder, os.path.normpath(os.path.join(portable, "states")))
        self.assertEqual(resolve_path(":\\saves", cfg), os.path.normpath(os.path.join(portable, "saves")))

    def test_the_flatpak_config_is_read_before_the_native_one(self):
        flatpak_dir = os.path.join(self.home, ".var/app/org.libretro.RetroArch/config/retroarch")
        os.makedirs(flatpak_dir)
        self.write_cfg('savestate_directory = "/flatpak/states"\n',
                       os.path.join(flatpak_dir, "retroarch.cfg"))
        self.write_cfg('savestate_directory = "/native/states"\n')
        self.assertEqual(savestate_dir_here(), "/flatpak/states")


if __name__ == "__main__":
    unittest.main()
