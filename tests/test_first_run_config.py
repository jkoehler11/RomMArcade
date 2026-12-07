"""An emulator that has never been configured must not open its wizard on Play."""
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from rommarcade.emulibrary import EmuLibraryService

try:
    import emulibrary.core.configrender  # noqa: F401
    HAVE_EMULIBRARY = True
except Exception:  # noqa: BLE001
    HAVE_EMULIBRARY = False


@unittest.skipUnless(HAVE_EMULIBRARY, "emulibrary is not on PYTHONPATH")
class FirstRunDetectionTests(unittest.TestCase):
    def _service(self):
        service = EmuLibraryService.__new__(EmuLibraryService)
        service.log = lambda *_a, **_k: None  # type: ignore[attr-defined]
        return service

    def test_a_missing_config_file_counts_as_a_first_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = os.path.join(tmp, "PCSX2.ini")
            spec = SimpleNamespace(config_targets=[SimpleNamespace(id="pcsx2-ini")])
            entry = {"settings": {"files": [{"target": "pcsx2-ini"}]}}
            with mock.patch("emulibrary.core.configrender.resolve_target",
                            return_value={"path": missing}):
                self.assertTrue(self._service()._config_needs_first_run(spec, entry, object()))

    def test_a_completed_setup_is_left_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "PCSX2.ini")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("[UI]\nSetupWizardIncomplete = false\n")
            spec = SimpleNamespace(config_targets=[SimpleNamespace(id="pcsx2-ini")])
            entry = {"settings": {"files": [{"target": "pcsx2-ini"}]}}
            with mock.patch("emulibrary.core.configrender.resolve_target",
                            return_value={"path": path}):
                self.assertFalse(self._service()._config_needs_first_run(spec, entry, object()))

    def test_an_unfinished_wizard_counts_as_a_first_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "PCSX2.ini")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("[UI]\nSetupWizardIncomplete = true\n")
            spec = SimpleNamespace(config_targets=[SimpleNamespace(id="pcsx2-ini")])
            entry = {"settings": {"files": [{"target": "pcsx2-ini"}]}}
            with mock.patch("emulibrary.core.configrender.resolve_target",
                            return_value={"path": path}):
                self.assertTrue(self._service()._config_needs_first_run(spec, entry, object()))


if __name__ == "__main__":
    unittest.main()
