"""Dolphin's NKit warning must not be what the user sees after pressing Play."""
import unittest

from rommarcade.emulibrary import _config_missing_settings
from rommarcade.server import _is_nkit_image


class NkitDetectionTests(unittest.TestCase):
    def test_nkit_images_are_recognised(self):
        for name in ("Game (USA).nkit.iso", "Game.nkit.gcz", "Game.nkit.rvz", "GAME.NKIT.ISO"):
            self.assertTrue(_is_nkit_image(name), name)

    def test_plain_disc_images_are_not(self):
        for name in ("Game.iso", "Game.rvz", "Game.gcz", "Game.nkit.ISO.bak", ""):
            self.assertFalse(_is_nkit_image(name), name)


class MissingSettingsTests(unittest.TestCase):
    def test_a_key_inside_a_section_is_looked_for_there(self):
        text = "[Analytics]\nID = abc\n\n[Interface]\nSkipNKitWarning = True\n"
        self.assertFalse(_config_missing_settings(text, {"Interface": {"SkipNKitWarning": "True"}}))

    def test_a_file_holding_only_an_analytics_id_is_not_configured(self):
        text = "[Analytics]\nID = abc\n"
        self.assertTrue(_config_missing_settings(text, {"Interface": {"SkipNKitWarning": "True"}}))

    def test_a_key_holding_another_value_needs_work(self):
        text = "[Interface]\nSkipNKitWarning = False\n"
        self.assertTrue(_config_missing_settings(text, {"Interface": {"SkipNKitWarning": "True"}}))

    def test_a_flat_config_file_is_understood(self):
        text = 'video_driver = "gl"\naudio_driver = "xaudio"\n'
        self.assertFalse(_config_missing_settings(text, {"video_driver": "gl"}))
        self.assertTrue(_config_missing_settings(text, {"video_driver": "vulkan"}))


if __name__ == "__main__":
    unittest.main()
