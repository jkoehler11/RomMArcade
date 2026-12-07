"""Dolphin's NKit warning must not be what the user sees after pressing Play."""
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from rommarcade.emulibrary import EmuLibraryService
from rommarcade.server import _is_nkit_image

try:
    import emulibrary.core.configrender  # noqa: F401
    HAVE_EMULIBRARY = True
except Exception:  # noqa: BLE001
    HAVE_EMULIBRARY = False


class NkitDetectionTests(unittest.TestCase):
    def test_nkit_images_are_recognised(self):
        for name in ("Game (USA).nkit.iso", "Game.nkit.gcz", "Game.nkit.rvz", "GAME.NKIT.ISO"):
            self.assertTrue(_is_nkit_image(name), name)

    def test_plain_disc_images_are_not(self):
        for name in ("Game.iso", "Game.rvz", "Game.gcz", "Game.nkit.ISO.bak", ""):
            self.assertFalse(_is_nkit_image(name), name)


@unittest.skipUnless(HAVE_EMULIBRARY, "emulibrary is not on PYTHONPATH")
class EnsureSettingTests(unittest.TestCase):
    def _service(self):
        service = EmuLibraryService.__new__(EmuLibraryService)
        service.log = lambda *_a, **_k: None  # type: ignore[attr-defined]
        return service

    def _write_via(self, ini_path, section="Interface", key="SkipNKitWarning", value="True"):
        service = self._service()
        catalog = SimpleNamespace(emulators={"dolphin": SimpleNamespace(
            id="dolphin", config_targets=[SimpleNamespace(id="dolphin-ini")], find_emulator=None)},
            find_emulator=lambda value: None)
        service._catalog = catalog
        service._env = lambda *a, **k: object()
        with mock.patch("emulibrary.core.configrender.resolve_target",
                        return_value={"path": ini_path}):
            return service.ensure_emulator_setting("dolphin", section, key, value, target_id="dolphin-ini")

    def test_the_key_is_added_to_an_empty_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "Dolphin.ini")
            result = self._write_via(path)
            self.assertTrue(result["changed"])
            with open(path, encoding="utf-8") as handle:
                self.assertIn("[Interface]\nSkipNKitWarning = True", handle.read())

    def test_an_existing_section_gains_the_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "Dolphin.ini")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("[Interface]\nTheme = Dark\n\n[Display]\nFullscreen = True\n")
            self._write_via(path)
            text = open(path, encoding="utf-8").read()
            self.assertIn("SkipNKitWarning = True", text)
            self.assertIn("Theme = Dark", text)
            self.assertIn("[Display]\nFullscreen = True", text)

    def test_an_already_correct_file_is_left_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "Dolphin.ini")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("[Interface]\nSkipNKitWarning = True\n")
            result = self._write_via(path)
            self.assertFalse(result["changed"])


if __name__ == "__main__":
    unittest.main()
