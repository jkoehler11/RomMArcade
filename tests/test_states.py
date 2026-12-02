"""Save states: which folder they come from, and what the panel is told."""
import os
import tempfile
import unittest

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
    def test_the_provider_s_own_state_folder_beats_the_emudeck_shape(self):
        mapping = {"dir": "nes", "launcher": "retroarch", "states_root": "/emu/retroarch/states"}
        self.assertEqual(state_root_for("/Emulation", mapping), "/emu/retroarch/states")

    def test_without_a_hint_the_emudeck_layout_is_used(self):
        root = state_root_for("/Emulation", {"dir": "nes", "launcher": "retroarch"})
        self.assertTrue(root.endswith(os.path.join("retroarch", "states")), root)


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
        data = list_states(ROM, {"states_root": self.root}, "/Emulation", Client(), None)
        self.assertTrue(data["supported"])
        self.assertEqual(data["root"], self.root)
        self.assertEqual([item["name"] for item in data["local"]],
                         ["Legend of Zelda, The (USA).state"])

    def test_another_game_s_state_in_the_same_folder_is_not_listed(self):
        with open(os.path.join(self.root, "Contra (USA).state"), "wb") as handle:
            handle.write(b"OTHER" * 16)
        data = list_states(ROM, {"states_root": self.root}, "/Emulation", type("C", (), {
            "states": lambda self, rom_id=None: [],
        })(), None)
        self.assertEqual([item["name"] for item in data["local"]],
                         ["Legend of Zelda, The (USA).state"])


if __name__ == "__main__":
    unittest.main()
