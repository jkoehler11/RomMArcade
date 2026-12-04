"""Azahar's pad profile: written for the pad that is actually connected."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from rommarcade import inputs

GUID = "030081b85e0400008e02000014010000"

FIXTURE = """[Controls]
controller_hotkey_maptype=0
controller_hotkey_maptype\\default=false
profile=1
profile\\default=false
profiles\\1\\button_a="code:88,engine:keyboard"
profiles\\1\\button_a\\default=false
profiles\\1\\button_b="button:0,engine:sdl,guid:030079f6de280000ff11000001000000,port:0"
profiles\\1\\button_b\\default=false
profiles\\1\\name=Default
profiles\\1\\name\\default=false
profiles\\1\\input_maptype=2
profiles\\1\\input_maptype\\default=true
profiles\\2\\button_a="button:1,engine:sdl,guid:030079f6de280000ff11000001000000,port:0"
profiles\\2\\button_a\\default=false
profiles\\2\\name=SD-Default
profiles\\2\\name\\default=false
profiles\\size=2
[Core]
cpu_clock_percentage=100
"""


def pad(name="Xbox 360 Controller", guid=GUID, index=0):
    return {"index": index, "name": name, "guid": guid}


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.config = self.root / "qt-config.ini"
        self.config.write_text(FIXTURE)
        self.data = self.root / "data"

    def with_pad(self, pads):
        patcher = mock.patch("rommarcade.inputs.pads", return_value=pads)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_profile_written_for_another_pad_is_not_ready(self):
        self.with_pad([pad()])
        status = inputs.azahar_input_status(self.config)
        self.assertFalse(status["ready"])
        self.assertIn("does not bind", status["reason"])

    def test_the_connected_pads_guid_is_the_one_written(self):
        self.with_pad([pad()])
        result = inputs.ensure_azahar_pad(self.config, data_root=self.data)
        self.assertTrue(result["changed"])
        text = self.config.read_text()
        profile = inputs._read_config(self.config)[1]
        index = next(i for i in inputs._profile_indexes(profile)
                     if inputs._profile_field(profile, i, "name") == inputs.PROFILE_NAME)
        self.assertEqual(inputs._profile_field(profile, index, "button_a"),
                         f"button:1,engine:sdl,guid:{GUID},port:0")
        self.assertEqual(inputs._profile_field(profile, index, "circle_pad"),
                         f"axis_x:0,axis_y:1,deadzone:0.100000,engine:sdl,guid:{GUID},port:0")
        self.assertEqual(profile.get("profile"), str(index - 1), "the new profile is selected")
        self.assertEqual(profile.get("profiles\\size"), str(index))
        self.assertIn("[Core]", text, "the rest of the file is untouched")
        self.assertIn("profiles\\1\\name=Default", text, "existing profiles are kept as they were")
        self.assertIn('profiles\\2\\name=SD-Default', text)
        self.assertEqual(profile.get("profiles\\1\\button_a"), "code:88,engine:keyboard")

    def test_only_our_profile_and_the_selection_change(self):
        self.with_pad([pad()])
        inputs.ensure_azahar_pad(self.config, data_root=self.data)
        old_lines = FIXTURE.splitlines()
        new_lines = self.config.read_text().splitlines()
        old_rest = [line for line in old_lines
                    if not line.startswith("profiles\\") and not line.startswith("profile")]
        new_rest = [line for line in new_lines
                    if not line.startswith("profiles\\") and not line.startswith("profile")]
        self.assertEqual(old_rest, new_rest,
                         "every key this module does not own is left where it was")

    def test_a_second_launch_does_not_rewrite_a_working_config(self):
        self.with_pad([pad()])
        inputs.ensure_azahar_pad(self.config, data_root=self.data)
        before = self.config.read_text()
        again = inputs.ensure_azahar_pad(self.config, data_root=self.data)
        self.assertFalse(again["changed"])
        self.assertTrue(again["ready"])
        self.assertEqual(before, self.config.read_text())

    def test_without_sdl_the_profile_binds_the_first_port(self):
        self.with_pad([])
        inputs.ensure_azahar_pad(self.config, data_root=self.data)
        keys = inputs._read_config(self.config)[1]
        index = next(i for i in inputs._profile_indexes(keys)
                     if inputs._profile_field(keys, i, "name") == inputs.PROFILE_NAME)
        self.assertEqual(inputs._profile_field(keys, index, "button_b"),
                         "button:0,engine:sdl,port:0")
        self.assertNotIn("guid:", inputs._profile_field(keys, index, "button_b"))

    def test_the_users_choice_of_another_profile_is_respected(self):
        self.with_pad([pad()])
        inputs.ensure_azahar_pad(self.config, data_root=self.data)
        # The person picks their own profile in Azahar afterwards.
        keys = inputs._read_config(self.config)[1]
        ours = next(i for i in inputs._profile_indexes(keys)
                    if inputs._profile_field(keys, i, "name") == inputs.PROFILE_NAME)
        text = self.config.read_text().replace("profile=" + str(ours - 1), "profile=0")
        self.config.write_text(text)
        result = inputs.ensure_azahar_pad(self.config, data_root=self.data)
        self.assertFalse(result["changed"], "a deliberate choice is not undone on every launch")
        self.assertTrue(result.get("user_choice"))

    def test_a_pad_swap_is_rebound_without_being_asked(self):
        self.with_pad([pad()])
        inputs.ensure_azahar_pad(self.config, data_root=self.data)
        self.with_pad([pad("8BitDo Pro 2", guid="0300c82f9f1e0000ff11000001000000")])
        status = inputs.azahar_input_status(self.config)
        self.assertFalse(status["ready"], "the old pad's GUID no longer matches")
        result = inputs.ensure_azahar_pad(self.config, data_root=self.data)
        self.assertTrue(result["changed"], "the launch hook rebinds the pad that is here now")
        keys = inputs._read_config(self.config)[1]
        index = next(i for i in inputs._profile_indexes(keys)
                     if inputs._profile_field(keys, i, "name") == inputs.PROFILE_NAME)
        self.assertIn("0300c82f9f1e0000ff11000001000000",
                      inputs._profile_field(keys, index, "button_a"))

    def test_a_config_without_controls_is_left_alone(self):
        self.config.write_text("[Core]\ncpu_clock_percentage=100\n")
        self.with_pad([pad()])
        result = inputs.ensure_azahar_pad(self.config, data_root=self.data)
        self.assertFalse(result["changed"])

    def test_a_missing_config_is_reported_not_created(self):
        target = self.root / "nope.ini"
        self.with_pad([pad()])
        result = inputs.ensure_azahar_pad(target, data_root=self.data)
        self.assertFalse(result["changed"])
        self.assertFalse(target.exists())
        self.assertIn("first launch", result["reason"])

    def test_the_backup_is_written_once_and_never_over_it(self):
        self.with_pad([pad()])
        inputs.ensure_azahar_pad(self.config, data_root=self.data)
        backup = self.config.with_name(self.config.name + ".rommarcade.bak")
        self.assertTrue(backup.is_file())
        first = backup.read_text()
        inputs.ensure_azahar_pad(self.config, force=True, data_root=self.data)
        self.assertEqual(first, backup.read_text(), "the original is the thing worth keeping")

    def test_only_azahar_and_rpcs3_are_touched_at_launch(self):
        self.with_pad([pad()])
        self.assertEqual(inputs.prepare_for_launch("dolphin", data_root=self.data), {})
        self.assertTrue(inputs.prepare_for_launch("azahar", data_root=self.data,
                                                  config_path=self.config)["changed"])


RPCS3_KEYBOARD = """Player 1 Input:
  Handler: Keyboard
  Device: Keyboard
  Config:
    Cross: "\\"Enter\\""
  Buddy Device: Keyboard

Player 2 Input:
  Handler: null
  Device: null
  Config: {}
  Buddy Device: null
"""

RPCS3_OTHER_PAD = """Player 1 Input:
  Handler: SDL
  Device: 8BitDo Pro 2 1
  Config: {}
  Buddy Device: ""
"""


class Rpcs3PadTests(unittest.TestCase):
    """RPCS3 plays with the keyboard until a handler is written for the pad."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.config = self.root / "input_configs" / "global" / "Default.yml"
        self.config.parent.mkdir(parents=True)
        self.data = self.root / "data"

    def with_pad(self, pads=None):
        patcher = mock.patch("rommarcade.inputs.pads",
                             return_value=pads if pads is not None else [pad(name="Microsoft X-Box 360 pad")])
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_keyboard_config_is_bound_to_the_connected_pad(self):
        self.config.write_text(RPCS3_KEYBOARD)
        self.with_pad()
        result = inputs.ensure_rpcs3_pad(self.config, data_root=self.data)
        self.assertTrue(result["changed"])
        text = self.config.read_text()
        self.assertIn("Handler: SDL", text)
        self.assertIn("Device: Microsoft X-Box 360 pad 1", text)
        self.assertIn("Cross:", text, "the rest of the block is kept")
        self.assertIn("Player 2 Input:", text)

    def test_a_missing_config_is_created(self):
        self.with_pad()
        result = inputs.ensure_rpcs3_pad(self.config, data_root=self.data)
        self.assertTrue(result["changed"])
        self.assertIn("Player 1 Input:", self.config.read_text())

    def test_a_second_launch_does_not_rewrite_a_working_config(self):
        self.config.write_text(RPCS3_KEYBOARD)
        self.with_pad()
        inputs.ensure_rpcs3_pad(self.config, data_root=self.data)
        first = self.config.read_text()
        again = inputs.ensure_rpcs3_pad(self.config, data_root=self.data)
        self.assertFalse(again["changed"])
        self.assertEqual(first, self.config.read_text())

    def test_a_replace_pad_is_rebound(self):
        self.config.write_text(RPCS3_OTHER_PAD)
        self.with_pad()
        result = inputs.ensure_rpcs3_pad(self.config, data_root=self.data)
        self.assertTrue(result["changed"])
        self.assertIn("Device: Microsoft X-Box 360 pad 1", self.config.read_text())

    def test_another_handler_is_left_alone(self):
        self.config.write_text(RPCS3_OTHER_PAD.replace("Handler: SDL", "Handler: DualShock 4"))
        self.with_pad()
        result = inputs.ensure_rpcs3_pad(self.config, data_root=self.data)
        self.assertFalse(result["changed"])
        self.assertIn("DualShock 4", self.config.read_text())

    def test_no_pad_means_no_change(self):
        self.config.write_text(RPCS3_KEYBOARD)
        self.with_pad(pads=[])
        result = inputs.ensure_rpcs3_pad(self.config, data_root=self.data)
        self.assertFalse(result["changed"])
        self.assertIn("No controller", result["reason"])


if __name__ == "__main__":
    unittest.main()
