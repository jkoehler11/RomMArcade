"""#62: "Up to date" must mean the build, not just the version.

Two builds of `0.19.1` both said `RomMArcade 0.19.1` before the stamp existed, and
the updater called the older one current.  These tests pin both halves: the
release note sentence the published build is read from, and the comparison that
turns "same version, different build" into an update instead of a green badge.
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from rommarcade.updates import (  # noqa: E402
    UpdateService,
    compare_release,
    release_build,
)

#: The sentence the v0.19.1 release body carries, copied verbatim.
NOTES_0191 = (
    "This release was built from commit `261342c`.\n\n"
    "sha256sum -c SHA256SUMS\n"
    "dab4fecb7512322102e2e74269270f91566f992d31f74e6c11587793fb48ccca  RomMArcade-0.19.0.AppImage\n"
)


class ReleaseBuild(unittest.TestCase):
    def test_reads_the_sentence_the_release_publishes(self) -> None:
        self.assertEqual(release_build(NOTES_0191), "261342c")

    def test_ignores_the_checksums_beside_it(self) -> None:
        self.assertNotEqual(release_build(NOTES_0191), "dab4fecb7512322102e2e74269270f91566f992d31f74e6c11587793fb48ccca")

    def test_a_release_without_the_sentence_names_no_build(self) -> None:
        self.assertEqual(release_build("Fixes and polish. sha256sum -c SHA256SUMS"), "")
        self.assertEqual(release_build(""), "")


class CompareRelease(unittest.TestCase):
    def test_same_version_and_same_build_is_up_to_date(self) -> None:
        state = compare_release("0.19.1", "abc1234", "0.19.1", "abc1234")
        self.assertFalse(state["available"])
        self.assertFalse(state["rebuild"])

    def test_same_version_with_a_different_build_is_a_reinstall(self) -> None:
        state = compare_release("0.19.1", "abc1234", "0.19.1", "def5678")
        self.assertTrue(state["available"], "a newer build of the same version must be offered")
        self.assertTrue(state["rebuild"])
        self.assertFalse(state["newer"])

    def test_a_newer_version_still_wins(self) -> None:
        state = compare_release("0.19.1", "abc1234", "0.19.2", "def5678")
        self.assertTrue(state["newer"])
        self.assertTrue(state["available"])
        self.assertFalse(state["rebuild"])

    def test_an_older_local_version_is_ahead_not_available(self) -> None:
        state = compare_release("0.19.2", "abc1234", "0.19.1", "abc1234")
        self.assertTrue(state["ahead"])
        self.assertFalse(state["available"])

    def test_no_build_on_either_side_falls_back_to_the_version(self) -> None:
        self.assertFalse(compare_release("0.19.0", "", "0.19.0", "")["available"])
        self.assertFalse(compare_release("0.19.0", "", "0.19.0", "abc1234")["available"],
                         "a checkout cannot claim a build it does not have")
        self.assertTrue(compare_release("0.19.0", "", "0.19.1", "")["available"])


class _Service(UpdateService):
    def __init__(self, **kwargs) -> None:
        self.tmp = tempfile.mkdtemp(prefix="update-builds-")
        super().__init__(state_path=os.path.join(self.tmp, "state.json"),
                         download_dir=os.path.join(self.tmp, "updates"), kind="source", **kwargs)

    def publish(self, version: str, build: str) -> dict:
        # What check() would have written: the release, plus the build that asked.
        self._state["checked_version"] = self._current
        self._state["checked_build"] = self._build
        self._state["release"] = {
            "version": version,
            "build": build,
            "name": f"RomMArcade {version}",
            "asset": {"name": "RomMArcade-linux.AppImage", "size": 1, "url": "https://example.invalid/app"},
        }
        return self.snapshot()


class Snapshot(unittest.TestCase):
    def test_reinstall_note_names_the_published_build(self) -> None:
        service = _Service(current="0.19.1", build="abc1234")
        info = service.publish("0.19.1", "def5678")
        self.assertTrue(info["available"])
        self.assertTrue(info["rebuild"])
        self.assertEqual(info["build"], "def5678")
        self.assertEqual(info["current_build"], "abc1234")
        self.assertIn("Same version, newer build", info["install_note"])
        self.assertIn("def5678", info["install_note"])

    def test_equal_builds_stay_up_to_date(self) -> None:
        service = _Service(current="0.19.1", build="abc1234")
        info = service.publish("0.19.1", "abc1234")
        self.assertFalse(info["available"])
        self.assertFalse(info["rebuild"])

    def test_a_pre_stamp_release_is_compared_by_version_only(self) -> None:
        service = _Service(current="0.19.0", build="")
        info = service.publish("0.19.0", "")
        self.assertFalse(info["available"])


if __name__ == "__main__":
    unittest.main()
