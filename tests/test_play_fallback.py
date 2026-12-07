"""A stale native refusal must not outrank a live catalogue plan."""
import unittest
from unittest import mock

from rommarcade.emulibrary import EmuLibraryService

try:  # the app runs with the emulibrary checkout on PYTHONPATH; a bare test run may not
    import emulibrary.core.launch  # noqa: F401
    HAVE_EMULIBRARY = True
except Exception:  # noqa: BLE001
    HAVE_EMULIBRARY = False


@unittest.skipUnless(HAVE_EMULIBRARY, "emulibrary is not on PYTHONPATH")


class LaunchPlanFallbackTests(unittest.TestCase):
    def _service(self):
        return EmuLibraryService.__new__(EmuLibraryService)

    def test_a_missing_core_falls_back_to_another_installed_emulator(self):
        service = self._service()
        catalogue_plan = {"platform": "new-nintendo-3ds", "emulator": "retroarch",
                          "emulator_name": "RetroArch", "available": False,
                          "reason": "CORE_REQUIRED", "message": "no core"}
        alternative = {"platform": "new-nintendo-3ds", "emulator": "azahar",
                       "available": True, "command": ["azahar.exe", "game.3ds"]}
        with mock.patch.object(service, "_native", None, create=True), \
             mock.patch.object(service, "_catalog", object(), create=True), \
             mock.patch.object(service, "_env", lambda *a, **k: object()), \
             mock.patch.object(service, "_platform_id", lambda value: value), \
             mock.patch.object(service, "log", lambda *a, **k: None, create=True), \
             mock.patch("emulibrary.core.launch.build_launch_plan",
                        side_effect=[catalogue_plan, alternative]) as planner:
            result = service.launch_plan("new-nintendo-3ds", None, "/games/x.3ds")
        self.assertTrue(result.get("available"))
        self.assertEqual(result.get("emulator"), "azahar")
        self.assertEqual(planner.call_count, 2)

    def test_the_live_refusal_is_returned_instead_of_the_native_one(self):
        service = self._service()
        native_refusal = {"available": False, "reason": "EMULATOR_NOT_INSTALLED",
                          "message": "RetroArch is not installed for launch"}
        catalogue_plan = {"platform": "saturn", "available": False, "reason": "CORE_REQUIRED",
                          "message": "a core is required"}
        with mock.patch.object(service, "_native", object(), create=True), \
             mock.patch.object(service, "_native_call", return_value=native_refusal, create=True), \
             mock.patch.object(service, "_catalog", object(), create=True), \
             mock.patch.object(service, "_env", lambda *a, **k: object()), \
             mock.patch.object(service, "_platform_id", lambda value: value), \
             mock.patch.object(service, "log", lambda *a, **k: None, create=True), \
             mock.patch("emulibrary.core.launch.build_launch_plan", return_value=catalogue_plan):
            result = service.launch_plan("saturn", "retroarch", "/games/x.cue")
        self.assertEqual(result.get("reason"), "CORE_REQUIRED")


if __name__ == "__main__":
    unittest.main()
