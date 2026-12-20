"""Emulator update inventory: what is behind its upstream release, and by how much."""
import hashlib
import json
import tempfile
import unittest
import urllib.error
from email.message import Message
from pathlib import Path
from unittest import mock

from rommarcade import emulator_updates
from rommarcade.emulator_updates import (AlreadyCurrent, EmulatorUpdates, _is_newer,
                                         _sha256, installed_appimage_version)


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
        self.appimage_jobs = []

    def emulators(self, platform=None):
        return {"host_os": self.host_os, "count": len(self.rows), "emulators": self.rows}

    def update_flatpak(self, emulator, app_id, dry_run=False):
        job = {"id": "job_1", "emulator": emulator, "method_id": "flatpak-update",
               "state": "queued", "dry_run": dry_run, "app_id": app_id}
        self.jobs.append(job)
        return job

    def update_appimage(self, emulator, *, path, url, sha256, version="", dry_run=False):
        job = {"id": "job_2", "emulator": emulator, "method_id": "appimage-update",
               "state": "queued", "dry_run": dry_run}
        self.appimage_jobs.append({"emulator": emulator, "path": path, "url": url,
                                   "sha256": sha256, "version": version, "job": job})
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

    def test_a_missing_appimage_is_named_not_guessed(self):
        rows = [emulator("duckstation", "DuckStation",
                         [install("appimage", path="/home/x/Applications/DuckStation.AppImage")]),
                emulator("mame", "MAME", [install("native", path="/usr/bin/mame")])]
        _, data = self.check(rows, {})
        self.assertEqual([row["emulator"] for row in data["manual"]], ["duckstation"])
        self.assertEqual([row["emulator"] for row in data["system"]], ["mame"])
        self.assertIn("not on disk", data["manual"][0]["reason"])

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


class AppImageTests(unittest.TestCase):
    """An AppImage is compared against the release its emulator publishes."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.appimage = self.root / "azahar.AppImage"
        self.appimage.write_bytes(b"an older azahar build")
        self.data = self.root / "data"

    def row(self):
        return emulator("azahar", "Azahar", [install("appimage", path=str(self.appimage))])

    def release(self, digest="", tag="2127.1", name="azahar.AppImage"):
        asset = {"name": name, "browser_download_url": f"https://example.invalid/{name}",
                 "size": 9, "digest": f"sha256:{digest}" if digest else ""}
        return {"tag_name": tag, "published_at": "2026-11-29T21:38:39Z", "assets": [asset]}

    def check(self, release, code="", detail="", version=("2127.0.1", "log")):
        service = FakeService([self.row()])
        updates = EmulatorUpdates(service, lambda message: None, data_dir=str(self.data))
        patcher = mock.patch("rommarcade.emulator_updates.latest_release",
                             return_value=(release, code, detail))
        patcher.start()
        self.addCleanup(patcher.stop)
        version_patcher = mock.patch("rommarcade.emulator_updates.installed_appimage_version",
                                     return_value=version)
        version_patcher.start()
        self.addCleanup(version_patcher.stop)
        return service, updates, updates.check(force=True)

    def test_an_appimage_behind_its_release_is_an_update(self):
        _, _, data = self.check(self.release(digest="a" * 64))
        self.assertEqual(data["count"], 1)
        row = data["updates"][0]
        self.assertEqual(row["kind"], "appimage")
        self.assertEqual(row["current_version"], "2127.0.1")
        self.assertEqual(row["latest_version"], "2127.1")
        self.assertEqual(row["asset_sha256"], "a" * 64)
        self.assertEqual(row["asset"], "azahar.AppImage")
        self.assertTrue(row["can_update"])
        self.assertFalse(row["version_unknown"])

    def test_an_appimage_on_its_latest_release_is_current(self):
        _, _, data = self.check(self.release(digest="a" * 64), version=("2127.1", "log"))
        self.assertEqual(data["updates"], [])
        self.assertEqual(data["manual"], [])

    def test_a_newer_local_build_is_not_offered_a_downgrade(self):
        _, _, data = self.check(self.release(digest="a" * 64), version=("2127.9", "log"))
        self.assertEqual(data["updates"], [])

    def test_the_latest_release_bytes_mean_current_whatever_the_build_calls_itself(self):
        # Azahar's log still names the build it last ran; after an update the
        # file is the new one, so its digest has to settle the question.
        digest = hashlib.sha256(self.appimage.read_bytes()).hexdigest()
        _, _, data = self.check(self.release(digest=digest), version=("2127.0.1", "log"))
        self.assertEqual(data["updates"], [])

    def test_a_release_without_a_checksum_is_never_downloaded(self):
        _, _, data = self.check(self.release(digest=""))
        self.assertEqual(data["updates"], [])
        self.assertEqual(len(data["manual"]), 1)
        self.assertIn("SHA-256", data["manual"][0]["reason"])

    def test_an_unreadable_build_is_offered_without_inventing_a_version(self):
        _, _, data = self.check(self.release(digest="a" * 64), version=("", ""))
        row = data["updates"][0]
        self.assertEqual(row["current_version"], "")
        self.assertTrue(row["version_unknown"])
        self.assertEqual(row["latest_version"], "2127.1")

    def test_a_feed_that_cannot_be_read_is_a_failed_check_not_an_owner(self):
        # A read failure is not "Updated outside RomMArcade": nothing was
        # updated.  The row carries the cause code and machine detail, and the
        # page owns the sentence (#505).
        _, _, data = self.check(None, code="rate_limited", detail="HTTP 403: rate limit exceeded")
        self.assertEqual(data["updates"], [])
        self.assertEqual(data["manual"], [], "no ownership banner for a check failure")
        self.assertEqual(data["failed"], [{
            "emulator": "azahar", "name": "Azahar", "kind": "appimage",
            "path": str(self.appimage), "can_update": False,
            "reason_code": "rate_limited", "detail": "HTTP 403: rate limit exceeded",
        }])

    def test_a_repository_without_a_release_is_a_failure_without_detail(self):
        _, _, data = self.check(None, code="no_release", detail="")
        self.assertEqual(data["manual"], [])
        self.assertEqual(data["failed"][0]["reason_code"], "no_release")
        self.assertEqual(data["failed"][0]["detail"], "")

    def test_an_unreadable_feed_keeps_the_exception_only_in_detail(self):
        _, _, data = self.check(None, code="feed_unreadable",
                                detail="URLError: <urlopen error [SSL: CERTIFICATE_VERIFY_FAILED]>")
        row = data["failed"][0]
        self.assertEqual(row["reason_code"], "feed_unreadable")
        self.assertIn("CERTIFICATE_VERIFY_FAILED", row["detail"])
        self.assertNotIn("reason", row, "no sentence is built server-side")

    def test_updating_an_appimage_asks_the_library_for_a_verified_download(self):
        service, updates, _ = self.check(self.release(digest="b" * 64))
        job = updates.update("azahar")
        self.assertEqual(job["method_id"], "appimage-update")
        sent = service.appimage_jobs[0]
        self.assertEqual(sent["path"], str(self.appimage))
        self.assertEqual(sent["sha256"], "b" * 64)
        self.assertEqual(sent["version"], "2127.1")
        self.assertEqual(sent["url"], "https://example.invalid/azahar.AppImage")

    def test_the_state_file_remembers_the_digest_between_checks(self):
        _, _, first = self.check(self.release(digest="a" * 64))
        self.assertEqual(first["count"], 1)
        self.assertTrue((self.data / "emulator-appimages.json").is_file(), "digest cache written")

    def test_new_bytes_do_not_keep_the_old_builds_version(self):
        # An install replaces the file; the version read from the old one says
        # nothing about the new one, and keeping it makes the same update appear
        # for ever after it was installed.
        before = self.appimage.stat()
        state = {"files": {str(self.appimage): {
            "size": before.st_size, "mtime": int(before.st_mtime),
            "sha256": "a" * 64, "version": "2127.0.1",
        }}}
        self.appimage.write_bytes(b"a newer azahar build, and then some")
        _, record = _sha256(self.appimage, state)
        self.assertNotIn("version", record)
        self.assertEqual(record["size"], self.appimage.stat().st_size)


class VersionTests(unittest.TestCase):
    def test_version_comparison_ignores_a_leading_v_and_padding(self):
        self.assertTrue(_is_newer("2127.1", "2127.0.1"))
        self.assertFalse(_is_newer("2127.0.1", "2127.1"))
        self.assertFalse(_is_newer("2.6", "2.6"))
        self.assertTrue(_is_newer("v2.9.207", "2.9.199"))
        self.assertIsNone(_is_newer("latest", "2.6"))
        self.assertIsNone(_is_newer("2.6", ""))

    def test_an_installed_version_is_read_from_the_emulator_log(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "azahar_log.txt"
            log.write_text(
                "[   0.3] Config <Info> StartCommunication\n"
                "[   0.3] Frontend <Info> GMainWindow: Azahar Version: 2127.0.1 | HEAD-fd4c9ab\n"
            )
            feed = {"logs": [(str(log), r"Azahar Version:\s*([0-9][0-9.]*)")]}
            version, source = installed_appimage_version(Path("/nonexistent.AppImage"), feed,
                                                         {"files": {}})
        self.assertEqual(version, "2127.0.1")
        self.assertEqual(source, "log")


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

    def test_a_newer_check_from_the_desktop_shell_is_adopted(self):
        with tempfile.TemporaryDirectory() as folder:
            updates = EmulatorUpdates(None, lambda _line: None, data_dir=folder)
            shared = Path(folder) / "emulator-updates.json"
            shared.write_text(json.dumps({
                "count": 1, "checked_at": "now", "updates": [{"emulator": "cemu"}],
            }), encoding="utf-8")
            self.assertEqual(updates.summary()["count"], 1)
            row = updates.for_emulator("cemu", allow_check=False)
            self.assertEqual(row, {"emulator": "cemu"})
            # The shell removes the file when an install changes the answer.
            shared.unlink()
            updates.invalidate()
            self.assertIsNone(updates.for_emulator("cemu", allow_check=False))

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

    def test_a_stale_row_says_it_is_already_current(self):
        # The dialog can be a few seconds behind the disk; that is not a failure
        # and it must not read like one.
        with self.assertRaises(AlreadyCurrent) as caught:
            self.updates.update("dolphin")
        self.assertIn("already on its latest release", str(caught.exception))

    def test_a_second_click_does_not_start_a_second_download(self):
        self.updates.update("retroarch")
        with self.assertRaises(PermissionError):
            self.updates.update("retroarch")
        self.assertEqual(len(self.service.jobs), 1)

    def test_a_missing_name_is_a_value_error(self):
        with self.assertRaises(ValueError):
            self.updates.update("")


class FeedTests(unittest.TestCase):
    """latest_release answers a cause code and keeps the exception in detail."""

    def setUp(self):
        emulator_updates._FEED_CACHE.clear()
        self.addCleanup(emulator_updates._FEED_CACHE.clear)

    def test_a_rate_limit_is_a_code_with_the_http_line_in_detail(self):
        error = urllib.error.HTTPError("https://api.github.com/x", 403, "rate limit exceeded", Message(), None)
        with mock.patch("rommarcade.emulator_updates._github", side_effect=error):
            release, code, detail = emulator_updates.latest_release("o/r")
        self.assertIsNone(release)
        self.assertEqual(code, "rate_limited")
        self.assertEqual(detail, "HTTP 403: rate limit exceeded")

    def test_an_http_error_is_unreadable_with_its_status_in_detail(self):
        error = urllib.error.HTTPError("https://api.github.com/x", 502, "Bad Gateway", Message(), None)
        with mock.patch("rommarcade.emulator_updates._github", side_effect=error):
            _, code, detail = emulator_updates.latest_release("o/r")
        self.assertEqual(code, "feed_unreadable")
        self.assertIn("HTTP 502", detail)

    def test_a_transport_error_is_unreadable_and_names_the_exception_only_in_detail(self):
        with mock.patch("rommarcade.emulator_updates._github",
                        side_effect=urllib.error.URLError("[SSL: CERTIFICATE_VERIFY_FAILED]")):
            _, code, detail = emulator_updates.latest_release("o/r")
        self.assertEqual(code, "feed_unreadable")
        self.assertIn("URLError", detail)
        self.assertIn("CERTIFICATE_VERIFY_FAILED", detail)

    def test_a_missing_release_is_its_own_code(self):
        with mock.patch("rommarcade.emulator_updates._github", return_value={"message": "Not Found"}):
            release, code, detail = emulator_updates.latest_release("o/r")
        self.assertIsNone(release)
        self.assertEqual((code, detail), ("no_release", ""))

    def test_the_failure_is_cached_with_its_code(self):
        error = urllib.error.HTTPError("https://api.github.com/x", 429, "Too Many Requests", Message(), None)
        with mock.patch("rommarcade.emulator_updates._github", side_effect=error) as github:
            first = emulator_updates.latest_release("o/r")
            second = emulator_updates.latest_release("o/r")
        self.assertEqual(first, second)
        self.assertEqual(github.call_count, 1)


if __name__ == "__main__":
    unittest.main()
