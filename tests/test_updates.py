"""Tests for the release check and the self-update path."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from rommarcade import __version__
from rommarcade import updates as updates_mod
from rommarcade.config import ConfigStore
from rommarcade.server import App, Handler, Server
from rommarcade.updates import (
    UpdateError,
    UpdateService,
    MAX_NOTES,
    clean_notes,
    install_plan,
    is_newer,
    asset_arch,
    machine_arch,
    pick_asset,
    retry_text,
    version_key,
)

ASSET_NAME = "RomMArcade-9.9.9-linux-x86_64.AppImage"
ASSET_BYTES = (b"FAKE-APPIMAGE\n" * 400)[:4096]

#: ELF `e_machine` values the update path names, so a fixture says which CPU a
#: download claims rather than carrying a magic number at the call site.
ELF_X86_64 = 0x3E
ELF_AARCH64 = 0xB7


def elf_header(machine: int, *, wide: bool = True) -> bytes:
    """A minimal ELF header claiming `machine`, which is all the guard reads."""
    header = bytearray(64)
    header[0:4] = b"\x7fELF"
    header[4] = 2 if wide else 1
    header[5] = 1  # little-endian, which every architecture here ships as
    header[6] = 1
    header[18:20] = machine.to_bytes(2, "little")
    return bytes(header)



#: `gh release view v0.20.0 --json body -q .body`, unedited: 27 bullets, every
#: one carrying the ` by @user in <url>` tail, and long enough to hit MAX_NOTES.
REAL_0200_BODY = """This release was built from commit `047cc79`.

## What's Changed
* chore(ci): pin Node to the floor the frontend declares (#50) by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/65
* fix(updates): build-aware "Up to date", and a state that records what it describes (#62, #68) by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/64
* docs(evidence): About on the published 0.19.1 asset by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/66
* fix(updates): tie a saved release answer to the build that asked (#68) by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/69
* fix(updates): a failed check gets its own retry clock by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/74
* docs(evidence): the OS sweep, and the real-machine checks behind #72 and #70 by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/78
* fix(kiosk): gate the streamed uploads; humanise the failed update check (#71, #79 item 6) by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/84
* fix(config): a space in the host is refused, not saved by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/73
* docs(ux): the voice standard, and the states for #75, #77 and the update error by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/79
* fix(library): stop re-reading the library on every idle install pulse by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/80
* fix(library): a failed read is not an empty library by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/81
* fix(settings): the server status line follows the server on disk by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/82
* fix(library): a failed ROM read is a stale shelf, not an empty library by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/85
* docs(evidence): #75, #77 and #85 on b6e54cb by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/88
* copy: say the thing, name the next click (C1) + a copy lint that can fail (C0) by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/86
* fix(types): zero typecheck errors, and the ratchet deleted (#48) by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/89
* fix(library): the failed-read page does not also say the arcade is empty by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/90
* chore(release): 0.20.0 by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/91
* ci(release): install the published Windows asset and name the build (#92) by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/93
* fix(updates): a headless install ends "done", not "restarting" for ever by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/95
* fix(updates): the About card offers Reload only where a reload changes something by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/97
* fix(installer): a Windows install puts rommarcade on the user PATH by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/98
* copy(lint): the null glyph is not prose, and 38 ruled edits for #67 by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/101
* copy(c2-c4): the 38 ruled edits, and two strings the dashes hid by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/102
* dev(mock): --patch-unvalidated reaches the patcher's warn state by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/104
* feat(sort): sort by platform, and one heading per platform (#99) by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/106
* test(windows): verify a built installer by running it (#100) by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/103


**Full Changelog**: https://github.com/jkoehler11/RomMArcade/compare/v0.19.1...v0.20.0"""

#: `gh release view v0.20.1 --json body -q .body`, unedited.
REAL_0201_BODY = """This release was built from commit `6dbc698`.

## What's Changed
* fix(release): publish the build identity, and never compare a sha to its stamp (#108) by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/109
* ci(copy): a push to main checks the whole tree by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/107
* dev(mock): --updates renders the About card's five states (#105) by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/111
* docs(release): today's gate, split pre-tag and post-tag (#110) by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/113
* test(updates): the live row gates whatever tag it is pointed at (#108) by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/115
* copy(updates): the rebuild hint says the cause, and the card names the build (#105) by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/116
* chore(release): 0.20.1 by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/117


**Full Changelog**: https://github.com/jkoehler11/RomMArcade/compare/v0.20.0...v0.20.1"""


class FakeGitHub(BaseHTTPRequestHandler):
    """Just enough of the releases API for the updater to work against."""

    protocol_version = "HTTP/1.0"
    release = {}
    asset_bytes = ASSET_BYTES
    hits = 0
    no_length = False
    #: Non-zero makes every request answer with that HTTP status, so a test can
    #: watch a failing check without stopping the listener.
    fail_with = 0

    def log_message(self, format, *args):  # noqa: A002 - matches the base class
        pass

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        type(self).hits += 1
        if type(self).fail_with:
            self.send_response(int(type(self).fail_with))
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.path.split("?")[0].rstrip("/").endswith("/releases/latest"):
            body = json.dumps(type(self).release).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/download/"):
            body = type(self).asset_bytes
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            if not type(self).no_length:
                self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.send_header("Content-Length", "0")
        self.end_headers()


class RecordingUpdates(UpdateService):
    """Skips the real install, and records what would have happened."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.applied: list[tuple[str, bytes]] = []
        self.relaunched: list[list[str]] = []

    def _apply(self, plan, download):  # noqa: ANN001, ANN201 - test double
        with open(download, "rb") as handle:
            self.applied.append((plan["kind"], handle.read()))
        return "test install"

    def _relaunch(self, argv):  # noqa: ANN001, ANN201 - test double
        self.relaunched.append(list(argv))


class UpdateUnitTests(unittest.TestCase):
    def test_versions_compare_numerically(self):
        self.assertTrue(is_newer("0.3.0", "0.2.6"))
        self.assertTrue(is_newer("v0.2.10", "0.2.9"))
        self.assertFalse(is_newer("0.2.6", "0.2.6"))
        self.assertFalse(is_newer("0.1.9", "0.2.0"))
        self.assertEqual(version_key("v1.2.3-beta.4"), (1, 2, 3))
        self.assertEqual(version_key(""), (0,))

    def test_a_name_claiming_another_architecture_is_rejected_not_ranked(self):
        # The install path copies over the running AppImage and then restarts
        # it, so the wrong arch does not degrade the app — it replaces it with a
        # binary this CPU cannot exec.  Upload order must not decide it, and a
        # release carrying only the other arch must offer nothing at all.
        x86 = {"name": "RomMArcade-0.20.3-linux-x86_64.AppImage", "browser_download_url": "x"}
        arm = {"name": "RomMArcade-0.20.3-linux-aarch64.AppImage", "browser_download_url": "a"}
        for machine, want in (("x86_64", x86), ("aarch64", arm), ("arm64", arm)):
            for assets in ([x86, arm], [arm, x86]):
                with self.subTest(machine=machine, order=[a["name"] for a in assets]):
                    self.assertEqual(pick_asset(assets, "linux", machine=machine)["name"], want["name"])
        self.assertIsNone(pick_asset([arm], "linux", machine="x86_64"),
                          "only the foreign arch shipped: offer nothing, not the foreign binary")
        self.assertIsNone(pick_asset([x86], "linux", machine="aarch64"))

    def test_windows_x64_is_not_read_as_arm(self):
        # `x64` is a Windows name and `arm64` contains `64`; a substring match
        # would call the arm build x86 and hand it to an Intel machine.  And
        # `x86` inside `x86_64` must not make a 64-bit build look 32-bit.
        self.assertEqual(asset_arch("RomMArcade-0.20.2-windows-x64-setup.exe"), "x86_64")
        self.assertEqual(asset_arch("RomMArcade-0.20.3-windows-arm64-setup.exe"), "arm64")
        self.assertEqual(asset_arch("RomMArcade-0.20.3-linux-armv7.AppImage"), "arm32")
        self.assertEqual(asset_arch("RomMArcade-0.20.3-linux-x86_64.AppImage"), "x86_64")
        self.assertEqual(asset_arch("RomMArcade-0.20.3-linux-i686.AppImage"), "x86_32")
        self.assertEqual(asset_arch("source.tar.gz"), "")
        self.assertEqual(machine_arch("AMD64"), "x86_64")
        self.assertEqual(machine_arch("aarch64"), "arm64")
        self.assertEqual(machine_arch("armv7l"), "arm32")
        self.assertEqual(machine_arch("riscv64"), "")

    def test_a_machine_we_cannot_name_gets_nothing_that_claims_one(self):
        # A riscv or ppc box can exec neither build, so "first in the list" is
        # the brick again.  An asset that claims nothing is still installable,
        # which keeps the single `…-linux.AppImage` era updating.
        x86 = {"name": "RomMArcade-0.20.3-linux-x86_64.AppImage", "browser_download_url": "1"}
        arm = {"name": "RomMArcade-0.20.3-linux-aarch64.AppImage", "browser_download_url": "2"}
        plain = {"name": "RomMArcade-0.19.1-linux.AppImage", "browser_download_url": "3"}
        for machine in ("riscv64", "ppc64le", "s390x"):
            with self.subTest(machine=machine):
                self.assertIsNone(pick_asset([arm, x86], "linux", machine=machine))
                self.assertEqual(pick_asset([plain, x86], "linux", machine=machine)["name"], plain["name"])

    def test_32_bit_is_not_64_bit(self):
        # An arm64 distribution cannot exec armhf and an x86_64 box cannot exec
        # i686; lumping them by family is the same install-wrong outcome under
        # another name, and armv7 is the token a Pi Zero will add next.
        arm32 = {"name": "RomMArcade-0.20.3-linux-armv7.AppImage", "browser_download_url": "1"}
        x86_32 = {"name": "RomMArcade-0.20.3-linux-i686.AppImage", "browser_download_url": "2"}
        self.assertIsNone(pick_asset([arm32], "linux", machine="aarch64"))
        self.assertIsNone(pick_asset([x86_32], "linux", machine="x86_64"))
        self.assertIsNone(pick_asset([arm32], "linux", machine="x86_64"))

    def test_an_arm_mac_may_run_the_intel_build_through_rosetta(self):
        # README tells Apple Silicon users that Rosetta 2 is their path to an
        # Intel build, and Rosetta is an OS feature rather than qemu, so the
        # updater must not refuse what the docs promise.
        intel = {"name": "RomMArcade-0.20.3-macos-x86_64.pkg", "browser_download_url": "1"}
        native = {"name": "RomMArcade-0.20.3-macos-arm64.pkg", "browser_download_url": "2"}
        self.assertEqual(pick_asset([intel], "darwin", machine="arm64")["name"], intel["name"])
        self.assertEqual(pick_asset([intel, native], "darwin", machine="arm64")["name"], native["name"])
        self.assertIsNone(pick_asset([native], "darwin", machine="x86_64"),
                          "the reverse is not true: an Intel Mac cannot exec arm64")

    def test_a_name_with_no_architecture_still_matches(self):
        # 0.19.x assets carry no arch token; rejecting unnamed names would stop
        # every existing release from updating.
        plain = {"name": "RomMArcade-0.19.1-linux.AppImage", "browser_download_url": "p"}
        self.assertEqual(pick_asset([plain], "linux", machine="aarch64")["name"], plain["name"])

    def test_asset_picking_follows_the_platform(self):
        assets = [
            {"name": "RomMArcade-1.0.0-linux-x86_64.AppImage", "browser_download_url": "l"},
            {"name": "RomMArcade-1.0.0-macos-x86_64.pkg", "browser_download_url": "m"},
            {"name": "RomMArcade-1.0.0-windows-x64-setup.exe", "browser_download_url": "w"},
            {"name": "source.tar.gz", "browser_download_url": "s"},
        ]
        linux = pick_asset(assets, "linux") or {}
        mac = pick_asset(assets, "darwin") or {}
        windows = pick_asset(assets, "win32") or {}
        self.assertEqual(linux.get("name"), assets[0]["name"])
        self.assertEqual(mac.get("name"), assets[1]["name"])
        self.assertEqual(windows.get("name"), assets[2]["name"])
        self.assertIsNone(pick_asset([{"name": "notes.txt", "browser_download_url": "n"}], "linux"))

    def test_notes_drop_the_pages_own_furniture(self):
        """The identity line, the compare link and the ` by @user in <url>` tail.

        Copied from the published `v0.20.1` page.  The live row (#115) is what
        proves the page still says this; this row pins the formatter.
        """
        notes = clean_notes(REAL_0201_BODY)
        self.assertNotIn("built from commit", notes)
        self.assertFalse([line for line in notes.split("\n") if line.startswith("Full Changelog")])
        self.assertNotIn(" by @", notes)
        self.assertNotIn("https://", notes)
        self.assertEqual(notes.split("\n")[0], "What's Changed")
        # 1082 characters and 13 lines in, 467 and 8 out; nothing truncated.
        self.assertEqual((len(notes), notes.count("\n") + 1), (467, 8))

    def test_a_body_that_mentions_the_phrase_keeps_its_lines(self):
        # A PR can be titled after the sentence itself.  A substring search
        # would delete this bullet and the one after it, which is real release
        # notes vanishing because a title quoted the copy.
        body = (
            "This release was built from commit `047cc79`.\n\n"
            "## What's Changed\n"
            "* fix(docs): explain \"built from commit\" in the update notes\n"
            "* fix(library): a failed read is not an empty library\n"
        )
        notes = clean_notes(body)
        self.assertIn("explain \"built from commit\" in the update notes", notes)
        self.assertIn("a failed read is not an empty library", notes)
        self.assertNotIn("This release was built from", notes)

    def test_a_body_that_is_only_the_identity_line_cleans_to_nothing(self):
        # Why the card no longer says "This release has no notes.": an empty
        # string can mean the body held nothing but the identity line.
        self.assertEqual(clean_notes("This release was built from commit `047cc79`.\n"), "")

    def test_the_bold_compare_link_is_dropped_before_the_emphasis_strip(self):
        # `**Full Changelog**: https://…` only matches after the `**` is gone,
        # so the rule has to run in that order (or take the bold form).
        notes = clean_notes("## What's Changed\n* one thing\n\n**Full Changelog**: https://example.com/c\n")
        self.assertNotIn("Full Changelog", notes)
        self.assertNotIn("https://", notes)
        self.assertIn("one thing", notes)

    def test_a_bot_author_tail_is_stripped_too(self):
        # `@dependabot[bot]` stops a bare `[\w-]+` at the bracket, so the tail
        # would survive whole and nothing would look broken.
        body = ("## What's Changed\n"
                "* ci: bump actions/upload-artifact from 4 to 5 by @dependabot[bot] in "
                "https://github.com/jkoehler11/RomMArcade/pull/999\n")
        notes = clean_notes(body)
        self.assertEqual(notes.split("\n")[-1], "\u2022 ci: bump actions/upload-artifact from 4 to 5")

    def test_a_bullet_with_a_link_of_its_own_is_left_alone(self):
        body = "## What's Changed\n* docs: the plan lives at https://example.com/plan\n"
        self.assertIn("https://example.com/plan", clean_notes(body))

    def test_a_long_body_truncates_on_a_line_boundary_never_mid_bullet(self):
        """The real v0.20.0 body hits MAX_NOTES, and a byte cut ended on a bare marker.

        Copied from the published page: 27 bullets, every one carrying the
        ` by @user in <url>` tail this module strips.
        """
        notes = clean_notes(REAL_0200_BODY)
        marker = "\u2026 more in the release notes"
        self.assertLessEqual(len(notes), MAX_NOTES + len(marker) + 1,
                             "the cut is at a line, plus the marker's own line")
        self.assertGreater(len(notes), MAX_NOTES - 120, "the cut keeps the last whole line that fits")
        self.assertFalse(notes.rstrip().endswith("\u2022"), "a dangling bullet marker is not an ending")
        self.assertEqual(notes.split("\n")[-1], marker,
                         "the marker is its own line, and it names where the rest is")
        self.assertNotIn("\u2022\u2026", notes)
        # The rules ran before the cut, so nothing left behind carries furniture.
        self.assertNotIn(" by @", notes)
        self.assertNotIn("https://", notes)
        self.assertFalse([line for line in notes.split("\n") if line.startswith("Full Changelog")])

    def test_notes_are_flattened(self):
        notes = clean_notes(
            "## Highlights\n\n- **Faster** \u2014 *really*\n- Fixed [an issue](https://example.com/x)\n\n"
            "<!-- hidden -->\n![shot](https://example.com/a.png)\n`code`\n"
        )
        self.assertIn("Highlights", notes)
        self.assertIn("\u2022 Faster \u2014 *really*", notes)
        self.assertIn("Fixed an issue", notes)
        self.assertNotIn("<!--", notes)
        self.assertNotIn("![", notes)
        self.assertNotIn("`", notes)

    def test_only_installed_layouts_may_update_themselves(self):
        with tempfile.TemporaryDirectory() as temp:
            root = os.path.join(temp, "rommarcade-desktop")
            os.makedirs(os.path.join(root, "_internal"))
            open(os.path.join(root, "RomMArcade"), "w").close()
            plan = install_plan(kind="bundle", exe=os.path.join(root, "RomMArcade"))
            self.assertTrue(plan["can_install"])
            self.assertEqual(plan["target"], os.path.realpath(root))

            other = os.path.join(temp, "build", "RomMArcade")
            os.makedirs(os.path.dirname(other))
            self.assertFalse(install_plan(kind="bundle", exe=other)["can_install"])

            self.assertFalse(install_plan(kind="source")["can_install"])
            self.assertTrue(install_plan(kind="macos")["can_install"])
            self.assertTrue(install_plan(kind="windows")["can_install"])


class FakeDownloadUpdates(UpdateService):
    """The real install path, with a download that is just a temp file."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.relaunched: list[list[str]] = []

    def _download(self, asset):  # noqa: ANN001, ANN201 - test double
        os.makedirs(self._download_dir, exist_ok=True)
        path = os.path.join(self._download_dir, "fake.AppImage")
        # The install path runs what it downloads before replacing anything, so
        # the fixture has to be something that runs and names a version: a file
        # of arbitrary bytes is exactly what `_verify_appimage` refuses.
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\necho 'RomMArcade 9.9.9 (deadbee)'\n")
        os.chmod(path, 0o755)
        return path

    def _relaunch(self, argv):  # noqa: ANN001, ANN201 - test double
        self.relaunched.append(list(argv))


class HandOver(unittest.TestCase):
    """Where an installed update leaves the process.

    Three outcomes, and they used to share one sentence: a window closes and
    reopens, a source checkout has nothing to relaunch, and a headless service
    has no shell to quit and nothing to start the new copy.  Saying "reopening"
    in the last case parked the job at `restarting` for ever, because the waiter
    script blocks on a pid that never exits.
    """

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="rommarcade-handover-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.logs: list[str] = []

    def service(self, can_exit=True, **kwargs):
        return FakeDownloadUpdates(
            log=self.logs.append,
            current="0.2.6",
            state_path=os.path.join(self.tmp, "state.json"),
            download_dir=os.path.join(self.tmp, "updates"),
            can_exit=(lambda: can_exit),
            **kwargs,
        )

    def test_a_headless_service_says_restart_rather_than_reopening(self):
        service = self.service(can_exit=False)
        with mock.patch.object(updates_mod.sys, "frozen", True, create=True):
            message = service._hand_over("appimage", ["/tmp/RomMArcade.AppImage"])
        self.assertEqual(service.relaunched, [], "nothing can hand over, so nothing is started")
        self.assertEqual(
            message,
            "The update is installed. This process is still running the old build. "
            "Restart the RomMArcade service to run the new one.",
        )
        self.assertTrue(any("keeps serving" in line for line in self.logs), self.logs)

    def test_a_headless_job_ends_done_instead_of_restarting_for_ever(self):
        target = os.path.join(self.tmp, "RomMArcade.AppImage")
        service = self.service(can_exit=False)
        service._job = {"status": "installing", "version": "9.9.9", "progress": 1.0,
                        "message": "", "error": "", "started_at": 0.0, "finished_at": 0.0}
        with mock.patch.object(updates_mod.sys, "frozen", True, create=True):
            service._run({"version": "9.9.9", "asset": {}},
                         {"kind": "appimage", "target": target})
        job = service.snapshot()["job"]
        self.assertEqual(job["status"], "done", "a headless job must reach a terminal state")
        self.assertIn("still running the old build", job["message"])
        self.assertIn("Restart the RomMArcade service", job["message"])
        self.assertTrue(os.path.isfile(target), "the AppImage was still replaced")

    def test_a_window_still_reopens(self):
        service = self.service(can_exit=True)
        service._job = {"status": "installing", "version": "9.9.9", "progress": 1.0,
                        "message": "", "error": "", "started_at": 0.0, "finished_at": 0.0}
        with mock.patch.object(updates_mod.sys, "frozen", True, create=True), \
                mock.patch.object(updates_mod.threading, "Timer") as timer:
            message = service._hand_over("appimage", ["/tmp/RomMArcade.AppImage"])
        self.assertEqual(service.relaunched, [["/tmp/RomMArcade.AppImage"]])
        self.assertEqual(message, "RomMArcade is reopening.")
        self.assertEqual(service.snapshot()["job"]["status"], "restarting")
        timer.assert_called_once()

    def test_a_source_checkout_asks_for_a_relaunch_it_does_not_perform(self):
        service = self.service(can_exit=True)
        with mock.patch.object(updates_mod.sys, "frozen", False, create=True):
            message = service._hand_over("appimage", ["/tmp/RomMArcade.AppImage"])
        self.assertEqual(service.relaunched, [])
        self.assertIn("Relaunch RomMArcade", message)

    def test_a_source_checkout_is_flagged_for_a_restart_even_though_it_could_exit(self):
        # The third launch path: an unfrozen copy pointed at an installed
        # layout.  `can_exit()` answers true there, so a flag derived from it
        # offered a Reload that reloaded the old process - the same hole as
        # the headless service, one launch path over.
        service = self.service(can_exit=True)
        with mock.patch.object(updates_mod.sys, "frozen", False, create=True):
            self.assertEqual(service._handover("appimage"), service.RELAUNCH)
            self.assertNotEqual(service._handover("appimage"), service.REOPEN)

    def test_macos_finishes_in_an_installer_and_never_reopens(self):
        # `open` starts a .pkg; the swap happens there, not in this process.
        service = self.service(can_exit=True)
        with mock.patch.object(updates_mod.sys, "frozen", True, create=True):
            self.assertEqual(service._handover("macos"), service.RESTART)
            self.assertEqual(service._handover("appimage"), service.REOPEN)


class UpdateServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="rommarcade-update-test-")
        cls.github = ThreadingHTTPServer(("127.0.0.1", 0), FakeGitHub)
        cls.github_port = cls.github.server_address[1]
        threading.Thread(target=cls.github.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.github_port}"
        digest = hashlib.sha256(ASSET_BYTES).hexdigest()
        cls.release = {
            "tag_name": "v9.9.9",
            "name": "RomMArcade 9.9.9",
            "body": "## What is new\n\n- **Updates** in Settings\n\n- A second line\n",
            "html_url": "https://github.com/jkoehler11/RomMArcade/releases/tag/v9.9.9",
            "published_at": "2026-12-01T10:00:00Z",
            "assets": [
                {
                    "name": ASSET_NAME,
                    "size": len(ASSET_BYTES),
                    "digest": f"sha256:{digest}",
                    "browser_download_url": cls.base + "/download/" + ASSET_NAME,
                }
            ],
        }

    @classmethod
    def tearDownClass(cls):
        cls.github.shutdown()
        cls.github.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self.home = tempfile.mkdtemp(dir=self.tmp, prefix="home-")
        FakeGitHub.release = json.loads(json.dumps(self.release))
        FakeGitHub.asset_bytes = ASSET_BYTES
        FakeGitHub.no_length = False
        FakeGitHub.fail_with = 0
        FakeGitHub.hits = 0
        self.logs: list[str] = []

    def service(self, current="0.2.6", **kwargs):
        return RecordingUpdates(
            log=self.logs.append,
            api_url=self.base + "/repos/jkoehler11/RomMArcade/releases/latest",
            current=current,
            state_path=os.path.join(self.home, "update-state.json"),
            download_dir=os.path.join(self.home, "updates"),
            **kwargs,
        )

    def bundle_root(self) -> str:
        root = os.path.join(tempfile.mkdtemp(dir=self.tmp), "rommarcade-desktop")
        os.makedirs(os.path.join(root, "_internal"))
        open(os.path.join(root, "RomMArcade"), "w").close()
        return root

    def wait_for_job(self, service, timeout=20.0):
        deadline = time.time() + timeout
        job = None
        while time.time() < deadline:
            job = service.snapshot()["job"]
            if job and job.get("status") in ("done", "error"):
                return job
            time.sleep(0.02)
        self.fail(f"the update job never finished: {job}")

    def test_check_reports_the_newer_release_once(self):
        service = self.service()
        first = service.check()
        self.assertTrue(first["available"])
        self.assertEqual(first["latest"], "9.9.9")
        self.assertEqual(first["current"], "0.2.6")
        self.assertEqual(first["asset"]["name"], ASSET_NAME)
        self.assertIn("Updates in Settings", first["notes"])
        self.assertEqual(first["url"], self.release["html_url"])
        self.assertEqual(FakeGitHub.hits, 1)

        # Inside the TTL the cached answer is used; a forced check asks again.
        self.assertTrue(service.check()["available"])
        self.assertEqual(FakeGitHub.hits, 1)
        service.check(force=True)
        self.assertEqual(FakeGitHub.hits, 2)

    def test_a_previous_builds_answer_is_never_reused(self):
        # A launch right after an in-place update (or a replaced AppImage that
        # keeps its state dir) finds the old build's answer on disk.  Comparing
        # it against the new binary called a just-updated copy "Ahead of
        # GitHub"; the saved answer is now tied to the build that asked for it.
        release = {
            "version": "0.19.0",
            "tag": "v0.19.0",
            "name": "RomMArcade 0.19.0",
            "notes": "",
            "url": self.release["html_url"],
            "published_at": "2026-12-01T10:00:00Z",
            "asset": None,
        }
        answer = {
            "checked_at": time.time(),
            "release": release,
            "error": "",
            "dismissed": "",
        }
        cases = (
            # A version deployed over the one that asked.
            ("recorded by another version", dict(answer, checked_version="0.19.0"), "0.19.1", ""),
            # A rebuild of the same version, which is how 0.19.1 nearly shipped twice.
            ("recorded by another build", dict(answer, checked_version="0.19.1",
                                               checked_build="abc1234"), "0.19.1", "def5678"),
            # A state file from before the answer named its build.
            ("saved before the build was recorded", dict(answer, checked_version="0.19.1"), "0.19.1", "def5678"),
        )
        for label, state, current, build in cases:
            with self.subTest(label):
                home = tempfile.mkdtemp(dir=self.tmp, prefix="home-")
                path = os.path.join(home, "update-state.json")
                with open(path, "w", encoding="utf-8") as handle:
                    json.dump(state, handle)
                FakeGitHub.hits = 0
                service = RecordingUpdates(
                    log=self.logs.append,
                    api_url=self.base + "/repos/jkoehler11/RomMArcade/releases/latest",
                    current=current,
                    build=build,
                    state_path=path,
                    download_dir=os.path.join(home, "updates"),
                )

                before = service.snapshot()
                self.assertEqual(before["latest"], "", "the stale release must not be drawn")
                self.assertFalse(before["ahead"], "a previous answer must not call this copy ahead")
                self.assertEqual(before["checked_at"], "")

                after = service.check()
                self.assertEqual(FakeGitHub.hits, 1, "a stale answer must not satisfy the cache")
                self.assertEqual(after["latest"], "9.9.9")
                self.assertTrue(after["available"])
                with open(path, "r", encoding="utf-8") as handle:
                    saved = json.load(handle)
                self.assertEqual(saved["checked_version"], current)
                self.assertEqual(saved["checked_build"], build)

    def test_a_failed_check_never_adopts_a_previous_builds_answer(self):
        # Offline at boot on a freshly updated copy: the saved release is the
        # old build's, and a failed check must not stamp this build's name on
        # it — that would resurrect "Ahead of GitHub" through the failure path.
        home = tempfile.mkdtemp(dir=self.tmp, prefix="home-")
        path = os.path.join(home, "update-state.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({
                "checked_at": time.time(),
                "checked_version": "0.19.0",
                "checked_build": "abc1234",
                "release": {"version": "0.19.0", "name": "RomMArcade 0.19.0", "asset": None},
                "error": "",
                "dismissed": "",
            }, handle)
        service = RecordingUpdates(
            log=self.logs.append,
            api_url="http://127.0.0.1:9/releases/latest",
            current="0.19.1",
            build="def5678",
            state_path=path,
            download_dir=os.path.join(home, "updates"),
        )
        snapshot = service.check()
        self.assertIn("GitHub", snapshot["error"])
        self.assertEqual(snapshot["latest"], "", "a failed check learns nothing about this build")
        self.assertFalse(snapshot["ahead"])
        with open(path, "r", encoding="utf-8") as handle:
            saved = json.load(handle)
        self.assertIsNone(saved["release"])
        self.assertEqual(saved["checked_build"], "def5678")

    def test_a_failed_check_reads_as_a_sentence_with_the_wait_it_scheduled(self):
        """The card shows the plan, not the exception.

        Before this, a dead port put `<urlopen error [Errno 111] ...>` in the
        About card and the pill's accessible name; a screen reader read the
        errno aloud and the sentence the app was making never got written.
        """
        service = RecordingUpdates(
            log=self.logs.append,
            api_url="http://127.0.0.1:9/releases/latest",
            current="0.2.6",
            state_path=os.path.join(self.home, "update-state.json"),
            download_dir=os.path.join(self.home, "updates"),
        )
        snapshot = service.check()
        self.assertEqual(
            snapshot["error"],
            "GitHub couldn't be reached. It tries again in about 15 minutes.",
        )
        self.assertIn("Connection refused", snapshot["error_detail"])
        for machine in ("urlopen", "Errno", "URLError", "Traceback"):
            self.assertNotIn(machine, snapshot["error"])

        # A successful check clears both halves, so Details cannot outlive it.
        good = self.service(current="0.2.6").check(force=True)
        self.assertEqual(good["error"], "")
        self.assertEqual(good["error_detail"], "")

    def test_an_http_error_keeps_the_traceback_out_of_the_sentence(self):
        FakeGitHub.fail_with = 500
        snapshot = self.service().check()
        self.assertIn("HTTP 500", snapshot["error"])
        self.assertIn("It tries again", snapshot["error"])
        self.assertNotIn("HTTPError", snapshot["error"])
        self.assertIn("HTTPError", snapshot["error_detail"])

    def test_the_wait_in_the_sentence_is_the_wait_that_was_scheduled(self):
        for seconds, expected in (
            (30, "in less than two minutes"),
            (15 * 60, "in about 15 minutes"),
            (60 * 60, "in about 1 hour"),
            (6 * 60 * 60, "in about 6 hours"),
        ):
            with self.subTest(seconds=seconds):
                self.assertEqual(retry_text(seconds), expected)

    def test_a_newer_local_build_is_not_an_update(self):
        service = self.service(current="9.9.9")
        snapshot = service.check()
        self.assertFalse(snapshot["available"])
        self.assertFalse(snapshot["ahead"])

        service = self.service(current="10.0.0")
        snapshot = service.check()
        self.assertFalse(snapshot["available"])
        self.assertTrue(snapshot["ahead"])

    def test_network_failure_is_reported_not_raised(self):
        service = RecordingUpdates(
            log=self.logs.append,
            api_url="http://127.0.0.1:9/releases/latest",
            current="0.2.6",
            state_path=os.path.join(self.home, "update-state.json"),
            download_dir=os.path.join(self.home, "updates"),
        )
        snapshot = service.check()
        self.assertIn("GitHub", snapshot["error"])
        self.assertFalse(snapshot["available"])

    def test_a_failed_check_does_not_start_the_six_hour_clock(self):
        # One offline boot used to stamp `checked_at` and silence every later
        # poll: the 30-minute loop kept reading the failure as an answer.
        FakeGitHub.fail_with = 500
        service = self.service()
        path = os.path.join(self.home, "update-state.json")

        first = service.check()
        self.assertIn("500", first["error"])
        self.assertEqual(first["checked_at"], "", "a failure is not an answer")
        self.assertEqual(FakeGitHub.hits, 1)

        # Inside the failure's own short window the poll reuses the error.
        service.check()
        self.assertEqual(FakeGitHub.hits, 1)

        with mock.patch.dict(os.environ, {"ROMMARCADE_UPDATE_RETRY_DELAY": "0.2"}):
            time.sleep(0.25)
            service.check()
        self.assertEqual(FakeGitHub.hits, 2, "the retry must ask GitHub, not read a six-hour cache")
        with open(path, "r", encoding="utf-8") as handle:
            saved = json.load(handle)
        self.assertEqual(saved["checked_at"], 0.0, "a failure must not move the answer's clock")
        self.assertEqual(saved["failures"], 2)
        self.assertGreater(saved["failed_at"], 0)

        # A recovered network clears the failure bookkeeping and answers.
        FakeGitHub.fail_with = 0
        with mock.patch.dict(os.environ, {"ROMMARCADE_UPDATE_RETRY_DELAY": "0"}):
            recovered = service.check()
        self.assertEqual(recovered["error"], "")
        self.assertTrue(recovered["available"])
        with open(path, "r", encoding="utf-8") as handle:
            saved = json.load(handle)
        self.assertEqual(saved["failures"], 0)
        self.assertEqual(saved["failed_at"], 0.0)
        self.assertGreater(saved["checked_at"], 0)

    def test_repeated_failures_back_off_to_the_normal_cadence(self):
        service = self.service()
        self.assertEqual(service._retry_wait(), float(updates_mod.RETRY_TTL))
        self.assertLessEqual(updates_mod.RETRY_TTL, 1800,
                             "the background loop's tick must be able to retry")
        with mock.patch.dict(os.environ, {"ROMMARCADE_UPDATE_RETRY_DELAY": "60"}):
            waits = []
            for failures in (1, 2, 3, 4):
                service._state["failures"] = failures
                waits.append(service._retry_wait())
            service._state["failures"] = 40
            self.assertEqual(service._retry_wait(), float(updates_mod.CHECK_TTL))
        self.assertEqual(waits, [60.0, 120.0, 240.0, 480.0])
        self.assertGreater(waits[0], 0.0)

    def test_a_failed_recheck_keeps_the_last_good_answer(self):
        service = self.service()
        self.assertTrue(service.check()["available"])
        path = os.path.join(self.home, "update-state.json")
        with open(path, "r", encoding="utf-8") as handle:
            before = json.load(handle)

        FakeGitHub.fail_with = 500
        failed = service.check(force=True)
        self.assertIn("500", failed["error"])
        self.assertTrue(failed["available"], "the last answer still describes this build")
        with open(path, "r", encoding="utf-8") as handle:
            after = json.load(handle)
        self.assertEqual(after["checked_at"], before["checked_at"],
                         "an error must not move the answer's clock")
        self.assertEqual(after["failures"], 1)

    def test_install_refuses_a_source_checkout(self):
        service = self.service(kind="source")
        service.check()
        with self.assertRaises(UpdateError):
            service.install()
        self.assertEqual(service.snapshot()["job"], None)

    def test_a_headless_install_tells_the_card_it_needs_a_restart(self):
        root = self.bundle_root()
        with mock.patch.dict(os.environ, {"ROMMARCADE_UPDATE_TARGET": root}), \
                mock.patch.object(sys, "frozen", True, create=True):
            service = self.service(kind="bundle", can_exit=lambda: False)
            service.check()
            snapshot = service.install()
            self.assertTrue(snapshot["job"]["restart_required"],
                            "the card must not offer a Reload that reloads the old process")
            job = self.wait_for_job(service)
        self.assertEqual(job["status"], "done", "a headless job ends, it does not restart for ever")
        self.assertTrue(job["restart_required"])

    def test_an_unfrozen_checkout_install_is_flagged_for_a_restart(self):
        # The flag comes from the same decision `_hand_over` reads, not from
        # `can_exit()` alone: here that answers true and the install still
        # never relaunches anything.
        root = self.bundle_root()
        with mock.patch.dict(os.environ, {"ROMMARCADE_UPDATE_TARGET": root}), \
                mock.patch.object(sys, "frozen", False, create=True):
            service = self.service(kind="bundle")
            service.check()
            snapshot = service.install()
            self.assertTrue(snapshot["job"]["restart_required"])
            job = self.wait_for_job(service)
        self.assertEqual(job["status"], "done", job)
        self.assertTrue(job["restart_required"])

    def test_a_macos_install_is_flagged_for_a_restart(self):
        # The installer finishes outside this process, so a Reload would only
        # reload the old build.
        with mock.patch.object(sys, "frozen", True, create=True):
            service = self.service(kind="macos")
            service.check()
            snapshot = service.install()
            self.assertTrue(snapshot["job"]["restart_required"])
            job = self.wait_for_job(service)
        self.assertEqual(job["status"], "done", job)
        self.assertTrue(job["restart_required"])

    def test_a_download_that_cannot_exec_leaves_the_target_untouched(self):
        # qa's row: this is the only install path that overwrites the file the
        # user is running, and its first execution of the new binary used to
        # happen after the old one was gone.  A shebang pointing at a missing
        # interpreter fails in a few milliseconds: no GUI, no FUSE, no download.
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "RomMArcade.AppImage")
            with open(target, "wb") as handle:
                handle.write(b"the working copy, which must survive")
            before = open(target, "rb").read()

            broken = os.path.join(tmp, "downloaded.AppImage")
            with open(broken, "w", encoding="utf-8") as handle:
                handle.write("#!/nonexistent/interpreter\necho RomMArcade 0.0.0\n")
            os.chmod(broken, 0o755)

            service = self.service()
            with self.assertRaises(UpdateError) as caught:
                service._install_appimage(target, broken)
            self.assertIn("would not start on this machine", str(caught.exception))
            self.assertEqual(open(target, "rb").read(), before, "the target must be byte-identical")
            self.assertEqual(sorted(os.listdir(tmp)), ["RomMArcade.AppImage", "downloaded.AppImage"],
                             "no staged file and no backup left behind")

    def test_a_download_that_runs_but_names_the_wrong_thing_is_refused(self):
        # Exit 0 is not the assertion: a wrapper can succeed and print nothing.
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "RomMArcade.AppImage")
            with open(target, "wb") as handle:
                handle.write(b"old")
            impostor = os.path.join(tmp, "downloaded.AppImage")
            with open(impostor, "w", encoding="utf-8") as handle:
                handle.write("#!/bin/sh\necho 'not the app'\nexit 0\n")
            os.chmod(impostor, 0o755)
            with self.assertRaises(UpdateError) as caught:
                self.service()._install_appimage(target, impostor)
            self.assertIn("would not start on this machine", str(caught.exception))
            with open(target, "rb") as handle:
                self.assertEqual(handle.read(), b"old")

    def test_an_appimage_cut_for_another_cpu_is_refused_before_it_runs(self):
        # #145: a release cut for the wrong CPU must not replace the copy the
        # user is running.  The exec test would catch it, but only after the
        # whole 24 MB has been staged and unpacked, and its answer names no
        # architecture — so the header decides first, and this asserts both.
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(updates_mod.platform, "machine", lambda: "x86_64"):
            target = os.path.join(tmp, "RomMArcade.AppImage")
            with open(target, "wb") as handle:
                handle.write(b"the working copy, which must survive")
            with open(target, "rb") as handle:
                before = hashlib.sha256(handle.read()).hexdigest()

            download = os.path.join(tmp, "RomMArcade-9.9.9-linux-aarch64.AppImage")
            with open(download, "wb") as handle:
                handle.write(elf_header(ELF_AARCH64))
            os.chmod(download, 0o755)

            with self.assertRaises(UpdateError) as caught:
                self.service()._install_appimage(target, download)
            message = str(caught.exception)
            self.assertIn("aarch64", message, message)
            self.assertIn("x86_64", message, message)
            self.assertIn("0x00b7", message, message)
            self.assertIn("left unchanged", message)
            with open(target, "rb") as handle:
                self.assertEqual(hashlib.sha256(handle.read()).hexdigest(), before,
                             "the target must be byte-identical")
            self.assertEqual(sorted(os.listdir(tmp)),
                             ["RomMArcade-9.9.9-linux-aarch64.AppImage", "RomMArcade.AppImage"],
                             "no staged file and no backup left behind")

    def test_the_matching_header_is_what_lets_the_install_through(self):
        # The control for the test above: the same header read sees this CPU and
        # stops interfering.  The exec test is stubbed because a bare header is
        # not a program; it is exercised for real two tests up.
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(updates_mod.platform, "machine", lambda: "x86_64"):
            target = os.path.join(tmp, "RomMArcade.AppImage")
            with open(target, "wb") as handle:
                handle.write(b"old")
            download = os.path.join(tmp, "downloaded.AppImage")
            with open(download, "wb") as handle:
                handle.write(elf_header(ELF_X86_64))
            service = self.service()
            service._verify_appimage = lambda staged: None
            service._hand_over = lambda *_a, **_k: "handed over"
            self.assertEqual(service._install_appimage(target, download), "handed over")
            with open(target, "rb") as handle:
                self.assertTrue(handle.read().startswith(b"\x7fELF"))

    def test_a_header_that_stopped_early_is_refused_without_installing(self):
        # A truncated download that keeps the ELF magic and loses the machine
        # field must not fall through to the exec test as "unrecognised".
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(updates_mod.platform, "machine", lambda: "x86_64"):
            target = os.path.join(tmp, "RomMArcade.AppImage")
            with open(target, "wb") as handle:
                handle.write(b"old")
            download = os.path.join(tmp, "downloaded.AppImage")
            with open(download, "wb") as handle:
                handle.write(b"\x7fELF\x02\x01\x01\x00")
            with self.assertRaises(UpdateError) as caught:
                self.service()._install_appimage(target, download)
            message = str(caught.exception)
            self.assertIn("header", message)
            self.assertIn(b"\x7fELF\x02\x01\x01\x00".hex(), message,
                          "the bytes it read are quoted, so a false refusal is diagnosable")
            with open(target, "rb") as handle:
                self.assertEqual(handle.read(), b"old")

    def test_an_elf_machine_this_build_does_not_name_is_refused_by_value(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(updates_mod.platform, "machine", lambda: "x86_64"):
            target = os.path.join(tmp, "RomMArcade.AppImage")
            with open(target, "wb") as handle:
                handle.write(b"old")
            download = os.path.join(tmp, "downloaded.AppImage")
            with open(download, "wb") as handle:
                handle.write(elf_header(0x0102))
            with self.assertRaises(UpdateError) as caught:
                self.service()._install_appimage(target, download)
            self.assertIn("unknown:0x0102", str(caught.exception))
            with open(target, "rb") as handle:
                self.assertEqual(handle.read(), b"old")

    def test_a_machine_the_build_cannot_name_is_refused_rather_than_guessed(self):
        # `machine_arch()` is "" for a riscv or ppc box.  Installing the first
        # asset because nothing could be compared is the bug in #145 wearing a
        # different hat, so this refuses and says which machine is unnamed.
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(updates_mod.platform, "machine", lambda: "riscv64"):
            target = os.path.join(tmp, "RomMArcade.AppImage")
            with open(target, "wb") as handle:
                handle.write(b"old")
            download = os.path.join(tmp, "downloaded.AppImage")
            with open(download, "wb") as handle:
                handle.write(elf_header(0x00F3))
            with self.assertRaises(UpdateError) as caught:
                self.service()._install_appimage(target, download)
            message = str(caught.exception)
            self.assertIn("cannot name", message)
            self.assertIn("unknown:0x00f3", message)
            with open(target, "rb") as handle:
                self.assertEqual(handle.read(), b"old")

    def test_a_bundle_cut_for_another_cpu_does_not_replace_the_install(self):
        # The folder path overwrites an install the same way the AppImage path
        # overwrites a file, and it had no check of its own at all.
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(updates_mod.platform, "machine", lambda: "x86_64"):
            root = os.path.join(tmp, "rommarcade-desktop")
            os.makedirs(os.path.join(root, "_internal"))
            with open(os.path.join(root, "RomMArcade"), "w") as handle:
                handle.write("the working binary")
            with open(os.path.join(root, "marker"), "w") as handle:
                handle.write("old")

            tree = os.path.join(tmp, "tree")
            os.makedirs(os.path.join(tree, "_internal"))
            with open(os.path.join(tree, "RomMArcade"), "wb") as handle:
                handle.write(elf_header(ELF_AARCH64))

            service = self.service(kind="bundle")
            with mock.patch.object(service, "_extract_bundle", lambda download, temp: tree):
                with self.assertRaises(UpdateError) as caught:
                    service._install_bundle(root, os.path.join(tree, "RomMArcade"))
            self.assertIn("aarch64", str(caught.exception))
            with open(os.path.join(root, "RomMArcade")) as handle:
                self.assertEqual(handle.read(), "the working binary")
            self.assertTrue(os.path.exists(os.path.join(root, "marker")), "the install is intact")
            self.assertEqual([n for n in os.listdir(tmp) if ".old-" in n or ".new-" in n], [],
                             "a refused install leaves no staged folder and no backup")

    def test_a_working_download_replaces_the_target_and_keeps_one_rollback(self):
        # The exec test cannot see a binary that starts and then dies on full
        # startup, so the previous copy stays beside it — one copy, not one per
        # update, because each is a whole AppImage.
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "RomMArcade.AppImage")
            with open(target, "wb") as handle:
                handle.write(b"old")
            good = os.path.join(tmp, "downloaded.AppImage")
            with open(good, "w", encoding="utf-8") as handle:
                handle.write("#!/bin/sh\necho 'RomMArcade 9.9.9 (deadbee)'\n")
            os.chmod(good, 0o755)
            service = self.service()
            service._hand_over = lambda *_a, **_k: "handed over"
            self.assertEqual(service._install_appimage(target, good), "handed over")
            self.assertIn(b"RomMArcade 9.9.9", open(target, "rb").read())
            olds = [n for n in os.listdir(tmp) if ".old-" in n]
            self.assertEqual(len(olds), 1, f"expected one rollback copy, got {olds}")
            self.assertEqual(open(os.path.join(tmp, olds[0]), "rb").read(), b"old")

            # A second update drops the first rollback rather than accumulating.
            self.assertEqual(service._install_appimage(target, good), "handed over")
            olds = [n for n in os.listdir(tmp) if ".old-" in n]
            self.assertEqual(len(olds), 1, f"the previous rollback must be dropped, got {olds}")

    def test_install_refuses_a_release_with_no_asset_for_this_platform(self):
        # The 409 the card's "no build for this platform" sentence comes
        # from.  It was unreachable-adjacent before: the raise had a fallback
        # sentence that no path could produce.
        FakeGitHub.release["assets"] = []
        service = self.service(kind="bundle")
        info = service.check()
        self.assertTrue(info["available"], "9.9.9 is newer, so the release is offered")
        self.assertIsNone(info["asset"])
        self.assertTrue(info["state_note"], "the card has one sentence for this state")
        with self.assertRaises(UpdateError) as caught:
            service.install()
        self.assertEqual(str(caught.exception), info["state_note"],
                         "one fact, one sentence: the error is the card's sentence")
        # And the second wording is gone from the module, so a reader cannot
        # think it is covered: it was unreachable, because the only path here
        # has just set `state_note`.
        with open(updates_mod.__file__, encoding="utf-8") as handle:
            source = handle.read()
        self.assertNotIn("That release has no build for this platform.", source)

    def test_install_refuses_while_a_download_runs(self):
        root = self.bundle_root()
        with mock.patch.dict(os.environ, {"ROMMARCADE_UPDATE_TARGET": root}):
            service = self.service(kind="bundle", busy=lambda: True)
            service.check()
            with self.assertRaises(UpdateError) as caught:
                service.install()
        self.assertIn("download", str(caught.exception))

    def test_install_downloads_verifies_and_applies(self):
        root = self.bundle_root()
        with mock.patch.dict(os.environ, {"ROMMARCADE_UPDATE_TARGET": root}), \
                mock.patch.object(sys, "frozen", True, create=True):
            service = self.service(kind="bundle")
            service.check()
            snapshot = service.install()
            # `install()` starts a worker and returns; which moment of the race
            # the snapshot catches is the scheduler's business, not the
            # product's.  The same tolerance the API test uses eight below, and
            # `wait_for_job` carries the terminal claim (#161).
            self.assertIn(snapshot["job"]["status"], ("downloading", "installing", "done"),
                          snapshot["job"])
            self.assertFalse(snapshot["job"].get("restart_required", False),
                             "a window reopens itself, so the card keeps Reload")
            job = self.wait_for_job(service)
        self.assertEqual(job["status"], "done", job)
        self.assertEqual([kind for kind, _ in service.applied], ["bundle"])
        self.assertEqual(service.applied[0][1], ASSET_BYTES)
        # The staged download is copied into place, then removed.
        self.assertEqual(os.listdir(os.path.join(self.home, "updates")), [])
        self.assertIn("checksum", " ".join(self.logs).lower())

    def test_a_bad_checksum_installs_nothing(self):
        FakeGitHub.release["assets"][0]["digest"] = "sha256:" + "0" * 64
        root = self.bundle_root()
        with mock.patch.dict(os.environ, {"ROMMARCADE_UPDATE_TARGET": root}):
            service = self.service(kind="bundle")
            service.check()
            service.install()
            job = self.wait_for_job(service)
        self.assertEqual(job["status"], "error")
        self.assertIn("checksum", job["error"])
        self.assertEqual(service.applied, [])
        self.assertEqual(os.listdir(os.path.join(self.home, "updates")), [])

    def test_a_truncated_download_installs_nothing(self):
        # No Content-Length, so the API's advertised size is the only total.
        FakeGitHub.asset_bytes = ASSET_BYTES[:100]
        FakeGitHub.no_length = True
        root = self.bundle_root()
        with mock.patch.dict(os.environ, {"ROMMARCADE_UPDATE_TARGET": root}):
            service = self.service(kind="bundle")
            service.check()
            service.install()
            job = self.wait_for_job(service)
        self.assertEqual(job["status"], "error")
        self.assertIn("stopped after", job["error"])
        self.assertEqual(service.applied, [])

    def test_the_extractor_never_runs_the_appimage(self):
        service = self.service(kind="bundle")
        calls = []

        def fake_run(argv, cwd=None, env=None, **kwargs):
            calls.append((argv, env))
            tree = os.path.join(cwd, "squashfs-root", "usr", "lib", "rommarcade")
            os.makedirs(tree)
            open(os.path.join(tree, "RomMArcade"), "w").close()
            return subprocess.CompletedProcess(argv, 0, "", "")

        download = os.path.join(self.tmp, "RomMArcade-9.9.9-linux-x86_64.AppImage")
        with open(download, "wb") as handle:
            handle.write(ASSET_BYTES)
        with mock.patch.object(updates_mod.subprocess, "run", fake_run), \
             mock.patch.dict(os.environ, {"APPIMAGE_EXTRACT_AND_RUN": "1",
                                          "LD_LIBRARY_PATH": "/bundle/_internal",
                                          "DISPLAY": ":0"}):
            with tempfile.TemporaryDirectory() as temp:
                tree = service._extract_bundle(download, temp)
                self.assertTrue(os.path.isfile(os.path.join(tree, "RomMArcade")))
        self.assertEqual(calls[0][0][1], "--appimage-extract")
        env = calls[0][1]
        self.assertNotIn("APPIMAGE_EXTRACT_AND_RUN", env)
        self.assertNotIn("LD_LIBRARY_PATH", env)
        self.assertNotIn("DISPLAY", env, "a display must not reach a binfmt AppImage handler")
        self.assertIn("PATH", env)

    def test_dismissal_follows_the_version(self):
        service = self.service()
        service.check()
        self.assertTrue(service.dismiss("9.9.9")["dismissed"])
        self.assertFalse(service.dismiss("")["dismissed"])

    def test_bundle_swap_keeps_a_backup_and_prunes_old_ones(self):
        root = os.path.join(self.tmp, "swap", "rommarcade-desktop")
        os.makedirs(os.path.join(root, "_internal"))
        with open(os.path.join(root, "RomMArcade"), "w") as handle:
            handle.write("old")
        with open(os.path.join(root, "marker"), "w") as handle:
            handle.write("old")

        tree = os.path.join(self.tmp, "swap", "tree")
        os.makedirs(os.path.join(tree, "_internal"))
        with open(os.path.join(tree, "RomMArcade"), "w") as handle:
            handle.write("new")
        os.chmod(os.path.join(tree, "RomMArcade"), 0o644)

        stale = os.path.join(os.path.dirname(root), "rommarcade-desktop.old-20200101-000000")
        os.makedirs(stale)
        old_time = time.time() - 3 * 24 * 3600
        os.utime(stale, (old_time, old_time))

        service = self.service(kind="bundle")
        with mock.patch.object(service, "_extract_bundle", lambda download, temp: tree):
            message = service._install_bundle(root, os.path.join(tree, "RomMArcade"))
        # Not a frozen process here, so the hand-over offers a relaunch rather
        # than pretending the window is coming back.
        self.assertIn("Relaunch RomMArcade", message)
        self.assertTrue(os.path.isfile(os.path.join(root, "RomMArcade")))
        self.assertFalse(os.path.exists(os.path.join(root, "marker")))
        with open(os.path.join(root, "RomMArcade")) as handle:
            self.assertEqual(handle.read(), "new")
        self.assertTrue(os.access(os.path.join(root, "RomMArcade"), os.X_OK))

        backups = [name for name in os.listdir(os.path.dirname(root)) if ".old-" in name]
        self.assertTrue(backups, "the previous install should be kept as a backup")
        self.assertFalse(os.path.exists(stale), "backups older than a day are pruned")
        for name in backups:
            if name != os.path.basename(stale):
                with open(os.path.join(os.path.dirname(root), name, "marker")) as handle:
                    self.assertEqual(handle.read(), "old")


class WindowsInstallerTests(unittest.TestCase):
    """The silent setup must reopen the app itself: nothing else does."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="rommarcade-win-update-")
        self.service = UpdateService(
            state_path=os.path.join(self.tmp, "update-state.json"),
            download_dir=os.path.join(self.tmp, "updates"),
            result_path=os.path.join(self.tmp, "rommarcade-update.result"),
        )
        self.calls: list[list[str]] = []
        self.timers: list[tuple[float, object]] = []

        def popen(argv, **kwargs):  # noqa: ANN001, ANN003, ANN202 - test double
            self.calls.append(list(argv))
            return mock.Mock()

        def timer(interval, callback):  # noqa: ANN001, ANN202 - test double
            self.timers.append((interval, callback))
            return mock.Mock()

        self.patches = [
            mock.patch.object(updates_mod, "platform_key", lambda: "win32"),
            mock.patch.object(updates_mod.subprocess, "Popen", popen),
            mock.patch.object(updates_mod.threading, "Timer", timer),
            mock.patch.object(sys, "frozen", True, create=True),
            mock.patch.object(sys, "executable", r"C:\Users\james\AppData\Local\Programs\RomMArcade\RomMArcade.exe"),
        ]
        for entry in self.patches:
            entry.start()

    def tearDown(self):
        for entry in reversed(self.patches):
            entry.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_the_setup_runs_from_a_helper_that_starts_the_app_again(self):
        setup = os.path.join(self.tmp, "RomMArcade-9.9.9-windows-x64-setup.exe")
        open(setup, "wb").close()

        self.service._job = {"status": "installing", "version": "9.9.9"}
        message = self.service._install_windows(setup)

        self.assertIn("reopens", message)
        self.assertEqual(
            message,
            "Updating to 9.9.9. The window closes while Setup installs it, "
            "and RomMArcade reopens by itself when Setup finishes.",
        )
        self.assertEqual(self.service._job["message"], message)
        self.assertEqual(len(self.calls), 1)
        runner = self.calls[0]
        self.assertEqual(runner[:2], ["cmd", "/c"], "a .cmd helper needs cmd.exe")
        script_path = runner[2]
        self.assertTrue(script_path.endswith(".cmd"))
        self.assertTrue(os.path.isfile(script_path))
        with open(script_path, encoding="utf-8") as handle:
            script = handle.read()

        lines = [line for line in script.splitlines() if line.strip() and not line.startswith("@") and not line.startswith("rem")]
        self.assertEqual(lines[0].split(" /")[0], '"' + setup + '"', "the helper invokes Setup directly")
        self.assertTrue(lines[0].startswith('"' + setup + '"'), "the app waits for the setup")
        self.assertIn("/VERYSILENT", lines[0])
        self.assertIn("/SUPPRESSMSGBOXES", lines[0])
        self.assertIn("/NORESTART", lines[0])
        self.assertIn("/LOG=", lines[0])
        self.assertIn("rommarcade-update.log", lines[0])
        self.assertNotIn("/RESTARTAPPLICATIONS", script, "Setup never closed the app, so it cannot restart it")
        # The exit code is captured before the relaunch and written in between.
        self.assertIn('set "rc=%ERRORLEVEL%"', lines[1])
        self.assertIn("rommarcade-update.result", lines[2])
        self.assertIn('"exit":%rc%', lines[2])
        self.assertEqual(lines[3], 'start "" "' + sys.executable + '"', "the app is started without blocking the helper")
        self.assertTrue(any(line.strip().startswith("del ") for line in script.splitlines()), "the helper removes itself")

        self.assertEqual(len(self.timers), 1, "the running copy still quits so the exe unlocks")
        self.assertEqual(self.service._job["status"], "restarting")

    def test_a_source_checkout_just_runs_the_setup(self):
        setup = os.path.join(self.tmp, "setup.exe")
        open(setup, "wb").close()
        with mock.patch.object(sys, "frozen", False, create=True):
            self.service._install_windows(setup)

        self.assertEqual(self.calls[0][0], setup)
        self.assertIn("/VERYSILENT", self.calls[0])
        self.assertIn("/SUPPRESSMSGBOXES", self.calls[0])



class UpdateFailureResultTests(unittest.TestCase):
    """The next launch reads the helper's result once and says what happened (#398)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="rommarcade-update-result-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.result = os.path.join(self.tmp, "rommarcade-update.result")
        self.log = os.path.join(self.tmp, "rommarcade-update.log")

    def service(self, current="0.21.4", **kwargs):  # noqa: ANN001, ANN003, ANN202
        return updates_mod.UpdateService(
            current=current,
            state_path=os.path.join(self.tmp, "update-state.json"),
            download_dir=os.path.join(self.tmp, "updates"),
            result_path=self.result,
            **kwargs,
        )

    def write(self, raw: str) -> None:
        with open(self.result, "w", encoding="utf-8") as handle:
            handle.write(raw)

    def test_a_failed_update_result_yields_the_banner_state_and_is_unlinked(self) -> None:
        import json
        with open(self.log, "w", encoding="utf-8") as handle:
            handle.write("Install failed")
        self.write(json.dumps({"from": "0.21.4", "to": "0.21.5", "exit": 2}))
        service = self.service(current="0.21.4")
        failed = service.snapshot()["failed_update"]
        self.assertEqual(failed, {
            "from": "0.21.4", "to": "0.21.5", "exit": 2,
            "log": self.log, "log_exists": True,
        })
        self.assertFalse(os.path.exists(self.result), "the result file must be shown once")
        # A second boot has nothing to show.
        self.assertIsNone(self.service(current="0.21.4").snapshot()["failed_update"])

    def test_a_zero_exit_that_did_not_install_still_shows(self) -> None:
        # QA's condition: showing is decided by the running version, not by the
        # exit code — a zero exit on a silent no-op is still a failed update.
        self.write('{"from": "0.21.4", "to": "0.21.5", "exit": 0}')
        failed = self.service(current="0.21.4").snapshot()["failed_update"]
        self.assertEqual(failed["exit"], 0)
        self.assertEqual(failed["to"], "0.21.5")
        self.assertFalse(failed["log_exists"])
        self.assertFalse(os.path.exists(self.result))

    def test_a_nonzero_exit_on_an_upgrade_that_landed_shows_nothing(self) -> None:
        self.write('{"from": "0.21.4", "to": "0.21.5", "exit": 1}')
        service = self.service(current="0.21.5")
        self.assertIsNone(service.snapshot()["failed_update"])
        self.assertFalse(os.path.exists(self.result), "the result is unlinked even when not shown")

    def test_an_unparseable_result_is_unlinked_and_ignored(self) -> None:
        self.write("not json at all")
        service = self.service(current="0.21.4")
        self.assertIsNone(service.snapshot()["failed_update"])
        self.assertFalse(os.path.exists(self.result))

    def test_a_missing_result_file_is_not_an_error(self) -> None:
        service = self.service(current="0.21.4")
        self.assertIsNone(service.snapshot()["failed_update"])

    def test_a_result_without_a_readable_code_keeps_the_banner(self) -> None:
        self.write('{"from": "0.21.4", "to": "0.21.5", "exit": "garbage"}')
        failed = self.service(current="0.21.4").snapshot()["failed_update"]
        self.assertIsNotNone(failed)
        self.assertIsNone(failed["exit"])

    def test_the_helper_writes_from_to_and_exit_before_the_relaunch(self) -> None:
        script = updates_mod._windows_restart_script(
            r"C:\updates\RomMArcade-0.21.5-windows-x64-setup.exe",
            r"C:\Programs\RomMArcade\RomMArcade.exe",
            from_version="0.21.4", to_version="0.21.5",
            result_path=self.result, log_path=self.log,
        )
        try:
            with open(script, encoding="utf-8") as handle:
                text = handle.read()
        finally:
            os.unlink(script)
        lines = [line for line in text.splitlines() if line.strip() and not line.startswith("@") and not line.startswith("rem")]
        self.assertIn('"from": "0.21.4"', lines[2])
        self.assertIn('"to": "0.21.5"', lines[2])
        self.assertIn('"exit":%rc%', lines[2])
        self.assertLess(lines.index(next(l for l in lines if "rommarcade-update.result" in l)),
                        lines.index(next(l for l in lines if "RomMArcade.exe" in l and "echo" not in l and "result" not in l)))

    def test_old_windows_setups_are_pruned_and_the_current_one_kept(self) -> None:
        folder = os.path.join(self.tmp, "updates")
        os.makedirs(folder)
        old = os.path.join(folder, "RomMArcade-0.18.2-windows-x64-setup.exe")
        current = os.path.join(folder, "RomMArcade-0.21.5-windows-x64-setup.exe")
        for path, mtime in ((old, 1000.0), (current, 2000.0)):
            with open(path, "wb") as handle:
                handle.write(b"exe")
            os.utime(path, (mtime, mtime))
        stale_part = os.path.join(folder, "RomMArcade-0.21.6-windows-x64-setup.exe.part")
        with open(stale_part, "wb") as handle:
            handle.write(b"part")
        service = self.service(current="0.21.4")
        self.assertFalse(os.path.exists(old), "an older downloaded setup should be removed on boot")
        self.assertTrue(os.path.exists(current), "the newest setup is kept for the helper that may still need it")
        self.assertFalse(os.path.exists(stale_part))
        self.assertTrue(os.path.isdir(folder))

    def test_snapshot_includes_the_installer_url_in_the_asset(self) -> None:
        service = self.service(current="0.21.4")
        release = {
            "version": "0.21.5", "build": "abc1234", "name": "RomMArcade 0.21.5",
            "notes": "notes", "url": "https://example/release", "published_at": "",
            "asset": {"name": "RomMArcade-0.21.5-windows-x64-setup.exe", "size": 10,
                      "url": "https://example/download.exe", "digest": ""},
        }
        service._state.update({"checked_at": time.time(), "checked_version": "0.21.4",
                               "checked_build": "", "release": release})
        asset = service.snapshot()["asset"]
        self.assertEqual(asset["url"], "https://example/download.exe")

class UpdateApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="rommarcade-update-api-")
        cls.github = ThreadingHTTPServer(("127.0.0.1", 0), FakeGitHub)
        cls.github_port = cls.github.server_address[1]
        threading.Thread(target=cls.github.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{cls.github_port}"
        FakeGitHub.release = {
            "tag_name": "v9.9.9",
            "name": "RomMArcade 9.9.9",
            "body": "- One fix\n",
            "html_url": "https://github.com/jkoehler11/RomMArcade/releases/tag/v9.9.9",
            "assets": [
                {
                    "name": ASSET_NAME,
                    "size": len(ASSET_BYTES),
                    "digest": "sha256:" + hashlib.sha256(ASSET_BYTES).hexdigest(),
                    "browser_download_url": base + "/download/" + ASSET_NAME,
                }
            ],
        }
        os.environ["ROMARCADE_HOME"] = os.path.join(cls.tmp, "home")
        os.makedirs(os.environ["ROMARCADE_HOME"], exist_ok=True)
        cls.install_root = os.path.join(cls.tmp, "rommarcade-desktop")
        os.makedirs(os.path.join(cls.install_root, "_internal"))
        open(os.path.join(cls.install_root, "RomMArcade"), "w").close()
        os.environ["ROMMARCADE_UPDATE_TARGET"] = cls.install_root
        cls.app = App(ConfigStore())
        cls.app.updates = RecordingUpdates(
            log=cls.app.log,
            api_url=base + "/repos/jkoehler11/RomMArcade/releases/latest",
            current="0.2.6",
            kind="bundle",
            state_path=os.path.join(os.environ["ROMARCADE_HOME"], "update-state.json"),
            download_dir=os.path.join(os.environ["ROMARCADE_HOME"], "updates"),
        )
        cls.httpd = Server(("127.0.0.1", 0), Handler, cls.app)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.app.downloads.shutdown()
        cls.github.shutdown()
        cls.github.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)
        os.environ.pop("ROMARCADE_HOME", None)
        os.environ.pop("ROMMARCADE_UPDATE_TARGET", None)

    def call(self, path, method="GET", body=None):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(
            self.base + path, data=data, method=method, headers={"Content-Type": "application/json"}
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                return response.status, json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as exc:
            try:
                return exc.code, json.loads(exc.read() or b"{}")
            finally:
                exc.close()

    def test_01_status_carries_the_update_block(self):
        status, payload = self.call("/api/status")
        self.assertEqual(status, 200)
        self.assertIn("update", payload)
        self.assertEqual(payload["update"]["current"], "0.2.6")
        self.assertTrue(payload["update"]["can_install"] is False or payload["update"]["available"] is False)

    def test_02_check_and_dismiss_over_http(self):
        status, payload = self.call("/api/update/check", "POST", {})
        self.assertEqual(status, 200)
        self.assertTrue(payload["update"]["available"])
        self.assertEqual(payload["update"]["latest"], "9.9.9")

        status, payload = self.call("/api/update", "GET")
        self.assertEqual(status, 200)
        self.assertTrue(payload["update"]["available"])

        status, payload = self.call("/api/update/dismiss", "POST", {"version": "9.9.9"})
        self.assertEqual(status, 200)
        self.assertTrue(payload["update"]["dismissed"])

        status, payload = self.call("/api/update/dismiss", "POST", {})
        self.assertFalse(payload["update"]["dismissed"])

    def test_03_install_refuses_a_copy_that_cannot_update_itself(self):
        self.call("/api/update/check", "POST", {})
        service = self.app.updates
        previous = service._kind
        service._kind = "source"
        try:
            status, payload = self.call("/api/update/install", "POST", {})
        finally:
            service._kind = previous
        self.assertEqual(status, 409)
        self.assertIn("source", payload["error"])

    def test_04_install_runs_the_job(self):
        self.call("/api/update/check", "POST", {})
        status, payload = self.call("/api/update/install", "POST", {})
        self.assertEqual(status, 200, payload)
        self.assertIn(payload["update"]["job"]["status"], ("downloading", "installing", "done"))
        deadline = time.time() + 20
        job = None
        while time.time() < deadline:
            job = self.call("/api/update", "GET")[1]["update"]["job"]
            if job and job["status"] in ("done", "error"):
                break
            time.sleep(0.05)
        self.assertEqual(job["status"], "done", job)


if __name__ == "__main__":
    unittest.main()