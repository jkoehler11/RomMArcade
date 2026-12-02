"""Emulator update inventory: what is behind its upstream release, and by how much."""
import unittest
from unittest import mock

from rommarcade.emulator_updates import EmulatorUpdates


def install(kind, **extra):
    row = {"kind": kind, "app_id": None, "version": None, "branch": None,
           "scope": "user", "path": None}
    row.update(extra)
    return row


def emulator(eid, name, installs, installed=True):
    return {"id": eid, "name": name, "installed": installed, "installs": installs}


class FakeService:
    """The part of EmuLibraryService an update check reads."""

    def __init__(self, rows, host_os="linux/arch/rolling"):
        self.rows = rows
        self.host_os = host_os
        self.jobs = []

    def emulators(self, platform=None):
        return {"host_os": self.host_os, "count": len(self.rows), "emulators": self.rows}

    def update_flatpak(self, emulator, app_id, dry_run=False):
        job = {"id": "job_1", "emulator": emulator, "method_id": "flatpak-update",
               "state": "queued", "dry_run": dry_run, "app_id": app_id}
        self.jobs.append(job)
        return job


class CheckTests(unittest.TestCase):
    def check(self, rows, pending):
        service = FakeService(rows)
        updates = EmulatorUpdates(service, lambda message: None)
        with mock.patch("rommarcade.emulator_updates._pending_flatpaks",
                        return_value=(pending, "")):
            return service, updates.check(force=True)

    def test_a_flatpak_behind_its_remote_is_an_update(self):
        rows = [emulator("retroarch", "RetroArch",
                         [install("flatpak", app_id="org.libretro.RetroArch",
                                  version="1.22.2", branch="stable")])]
        _, data = self.check(rows, {"org.libretro.RetroArch": {
            "version": "1.23.0", "branch": "stable", "origin": "flathub"}})
        self.assertEqual(data["count"], 1)
        row = data["updates"][0]
        self.assertEqual(row["emulator"], "retroarch")
        self.assertEqual(row["current_version"], "1.22.2")
        self.assertEqual(row["latest_version"], "1.23.0")
        self.assertTrue(row["can_update"])

    def test_a_flatpak_already_current_is_not_an_update(self):
        rows = [emulator("retroarch", "RetroArch",
                         [install("flatpak", app_id="org.libretro.RetroArch",
                                  version="1.23.0")])]
        _, data = self.check(rows, {})
        self.assertEqual(data["updates"], [])
        self.assertEqual(data["count"], 0)

    def test_a_system_flatpak_is_reported_but_not_offered(self):
        rows = [emulator("ppsspp", "PPSSPP",
                         [install("flatpak", app_id="org.ppsspp.PPSSPP",
                                  version="1.20", scope="system")])]
        _, data = self.check(rows, {"org.ppsspp.PPSSPP": {"version": "1.21"}})
        self.assertEqual(data["updates"], [])
        self.assertEqual(len(data["system"]), 1)
        self.assertIn("package manager", data["system"][0]["reason"])

    def test_appimages_and_native_installs_are_named_not_guessed(self):
        rows = [emulator("duckstation", "DuckStation",
                         [install("appimage", path="/home/x/Applications/DuckStation.AppImage")]),
                emulator("mame", "MAME", [install("native", path="/usr/bin/mame")])]
        _, data = self.check(rows, {})
        self.assertEqual([row["emulator"] for row in data["manual"]], ["duckstation"])
        self.assertEqual([row["emulator"] for row in data["system"]], ["mame"])
        self.assertIn("download its latest release", data["manual"][0]["reason"])

    def test_a_second_build_of_a_listed_emulator_is_not_a_finding(self):
        rows = [emulator("dolphin", "Dolphin",
                         [install("flatpak", app_id="org.DolphinEmu.dolphin-emu", version="2609b"),
                          install("native", path="/usr/bin/dolphin-emu")])]
        _, data = self.check(rows, {"org.DolphinEmu.dolphin-emu": {"version": ""}})
        self.assertEqual([row["emulator"] for row in data["updates"]], ["dolphin"])
        self.assertEqual(data["system"], [])
        _, current = self.check(rows, {})
        self.assertEqual(current["updates"], [])
        self.assertEqual(current["system"], [], "the Flatpak is the build in play, not the system copy")

    def test_two_variants_of_one_emulator_are_one_update(self):
        rows = [emulator("xemu", "xemu",
                         [install("flatpak", app_id="app.xemu.xemu", version="0.8.1"),
                          install("appimage", path="/home/x/Applications/xemu.AppImage")])]
        _, data = self.check(rows, {"app.xemu.xemu": {"version": "0.8.2"}})
        self.assertEqual(data["count"], 1)
        self.assertEqual(data["updates"][0]["kind"], "flatpak")

    def test_without_flatpak_the_check_says_why_and_still_lists_the_inventory(self):
        service = FakeService([emulator("mame", "MAME", [install("native", path="/usr/bin/mame")])],
                              host_os="windows/windows/11")
        updates = EmulatorUpdates(service, lambda message: None)
        with mock.patch("rommarcade.emulator_updates.shutil.which", return_value=None):
            data = updates.check(force=True)
        self.assertTrue(data["supported"])
        self.assertEqual(data["error"], "")
        self.assertEqual(data["system"][0]["emulator"], "mame")

    def test_a_flatpak_failure_is_reported_not_treated_as_current(self):
        rows = [emulator("retroarch", "RetroArch",
                         [install("flatpak", app_id="org.libretro.RetroArch")])]
        service = FakeService(rows)
        updates = EmulatorUpdates(service, lambda message: None)
        with mock.patch("rommarcade.emulator_updates.shutil.which", return_value="/usr/bin/flatpak"), \
                mock.patch("rommarcade.emulator_updates._run",
                           return_value=(1, "", "network unreachable")):
            data = updates.check(force=True)
        self.assertEqual(data["updates"], [])
        self.assertIn("network unreachable", data["error"])


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.rows = [emulator("retroarch", "RetroArch",
                              [install("flatpak", app_id="org.libretro.RetroArch",
                                       version="1.22.2")])]
        self.service = FakeService(self.rows)
        self.updates = EmulatorUpdates(self.service, lambda message: None)
        self.calls = 0

        def pending():
            self.calls += 1
            return {"org.libretro.RetroArch": {"version": "1.23.0"}}, ""

        patcher = mock.patch("rommarcade.emulator_updates._pending_flatpaks", side_effect=pending)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_summary_is_free_before_any_check(self):
        summary = self.updates.summary()
        self.assertFalse(summary["checked"])
        self.assertEqual(self.calls, 0)

    def test_a_check_is_cached_and_force_runs_it_again(self):
        first = self.updates.check()
        again = self.updates.check()
        forced = self.updates.check(force=True)
        self.assertEqual(first["count"], 1)
        self.assertEqual(again["count"], 1)
        self.assertEqual(forced["count"], 1)
        self.assertEqual(self.calls, 2, "the unforced second call must reuse the answer")
        self.assertTrue(self.updates.summary()["checked"])

    def test_a_play_press_never_waits_for_a_cold_check(self):
        self.assertIsNone(self.updates.for_emulator("retroarch", allow_check=False))
        self.assertEqual(self.calls, 0)
        self.updates.check()
        self.assertIsNotNone(self.updates.for_emulator("retroarch", allow_check=False))

    def test_for_emulator_checks_once_when_cold(self):
        row = self.updates.for_emulator("retroarch")
        self.assertIsNotNone(row)
        self.assertIsNone(self.updates.for_emulator("not-an-emulator"))
        self.assertEqual(self.calls, 1, "a second answer must come from the cache")


class ApplyTests(unittest.TestCase):
    def setUp(self):
        rows = [emulator("retroarch", "RetroArch",
                         [install("flatpak", app_id="org.libretro.RetroArch",
                                  version="1.22.2")])]
        self.service = FakeService(rows)
        self.updates = EmulatorUpdates(self.service, lambda message: None)
        patcher = mock.patch("rommarcade.emulator_updates._pending_flatpaks",
                             return_value=({"org.libretro.RetroArch": {"version": "1.23.0"}}, ""))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_an_update_starts_the_library_job(self):
        job = self.updates.update("retroarch")
        self.assertEqual(job["state"], "queued")
        self.assertEqual(self.service.jobs[0]["app_id"], "org.libretro.RetroArch")

    def test_an_emulator_with_nothing_pending_is_a_lookup_error(self):
        with self.assertRaises(LookupError):
            self.updates.update("dolphin")

    def test_a_missing_name_is_a_value_error(self):
        with self.assertRaises(ValueError):
            self.updates.update("")


if __name__ == "__main__":
    unittest.main()
