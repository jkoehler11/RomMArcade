"""Version identity: three sources, one number, and it only ever goes up.

A release that ships with the wrong version number installs fine, reports
fine, and then never offers the *next* update — the failure is invisible until
the release after it. These tests are cheap enough to run on every commit and
loud enough to stop a tag.

The "strictly greater than the previous release" check is the one that has to
run *at* the tag, because on main between releases the version legitimately
equals the last release. Set ROMMARCADE_RELEASE=1 to arm it; the checks
workflow sets it for tag refs only, so it cannot be skipped at the moment it
matters and cannot go red on a Tuesday.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import rommarcade  # noqa: E402


def _parse(text: str) -> tuple[int, ...]:
    match = re.search(r'"(\d+\.\d+\.\d+)"', text)
    if not match:
        raise AssertionError("no x.y.z version found in pyproject.toml")
    return tuple(int(part) for part in match.group(1).split("."))


def _version_tuple(text: str) -> tuple[int, int, int]:
    """x.y.z out of a tag, ignoring any prerelease suffix.

    ``v0.19.0-rc1`` is the 0.19.0 release line; a plain ``int()`` per dotted
    part dies on ``0-rc1``, which is what broke the first rc1 tag run.
    """
    match = re.match(r"^v?(\d+)\.(\d+)\.(\d+)", text.strip())
    if not match:
        raise AssertionError(f"not a version tag: {text!r}")
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


def _previous_release_tag(current: tuple[int, int, int]) -> str | None:
    """Highest ``v*`` tag strictly below ``current``.

    Deliberately not ``git describe``: on a tag ref that returns the tag being
    built, so the comparison would be 0.19.0 against itself. Prereleases of the
    current version resolve to the same x.y.z and are therefore excluded.
    """
    try:
        out = subprocess.run(
            ["git", "tag", "--list", "v*"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    lower: list[tuple[tuple[int, int, int], str]] = []
    for tag in out.stdout.split():
        try:
            parsed = _version_tuple(tag)
        except AssertionError:
            continue
        if parsed < current:
            lower.append((parsed, tag))
    return max(lower)[1] if lower else None


class VersionIdentity(unittest.TestCase):
    def test_pyproject_matches_the_package(self) -> None:
        with open(os.path.join(ROOT, "pyproject.toml"), encoding="utf-8") as handle:
            packaged = _parse(handle.read())
        module = tuple(int(part) for part in rommarcade.__version__.split("."))
        self.assertEqual(
            packaged,
            module,
            f"pyproject.toml says {packaged}, rommarcade.__version__ says {module}",
        )

    def test_api_reports_the_same_number(self) -> None:
        # /api/status builds its payload from the module attribute the server
        # imported at load time; comparing those two catches a handler that
        # grew its own literal.
        from rommarcade import server

        self.assertEqual(server.__version__, rommarcade.__version__)

    def test_the_frontend_manifest_carries_it(self) -> None:
        # `frontend/package.json` is `"private": true` and read by nothing at
        # runtime, so nothing failed when it sat at 0.18.10 for nine releases
        # while npm printed that version on every command (#126 moved it by
        # hand).  The lock's two root entries are the part a manual bump
        # forgets, and a disagreement there fails `npm ci` on a clean machine.
        with open(os.path.join(ROOT, "frontend", "package.json"), encoding="utf-8") as handle:
            manifest = json.load(handle)
        with open(os.path.join(ROOT, "frontend", "package-lock.json"), encoding="utf-8") as handle:
            lock = json.load(handle)
        self.assertEqual(manifest["version"], rommarcade.__version__,
                         "frontend/package.json disagrees with rommarcade.__version__")
        self.assertEqual(lock["version"], rommarcade.__version__,
                         "package-lock.json's top-level version disagrees")
        self.assertEqual(lock["packages"][""]["version"], rommarcade.__version__,
                         'package-lock.json packages[""] disagrees: npm ci fails on a clean install')

    def test_the_tauri_manifests_carry_it(self) -> None:
        # The Tauri shell stamps the same release number twice: Cargo's
        # package version and the config Tauri reads.  A bump that misses
        # either makes the `-tauri` artifact claim a different version than
        # the app it mirrors.
        with open(os.path.join(ROOT, "src-tauri", "Cargo.toml"), encoding="utf-8") as handle:
            cargo = handle.read()
        cargo_match = re.search(r'(?ms)^\[package\].*?^version\s*=\s*"([^"]+)"', cargo)
        self.assertIsNotNone(cargo_match, "no [package] version in src-tauri/Cargo.toml")
        assert cargo_match is not None
        self.assertEqual(cargo_match.group(1), rommarcade.__version__,
                         "src-tauri/Cargo.toml disagrees with rommarcade.__version__")
        with open(os.path.join(ROOT, "src-tauri", "tauri.conf.json"), encoding="utf-8") as handle:
            conf = json.load(handle)
        self.assertEqual(conf["version"], rommarcade.__version__,
                         "src-tauri/tauri.conf.json disagrees with rommarcade.__version__")
        with open(os.path.join(ROOT, "package.json"), encoding="utf-8") as handle:
            root_manifest = json.load(handle)
        self.assertEqual(root_manifest["version"], rommarcade.__version__,
                         "the root package.json disagrees with rommarcade.__version__")

    def test_user_agent_carries_it(self) -> None:
        self.assertEqual(rommarcade.USER_AGENT, f"RomMArcade/{rommarcade.__version__}")

    @unittest.skipUnless(
        os.environ.get("ROMMARCADE_RELEASE"),
        "not cutting a release (set ROMMARCADE_RELEASE=1 on a tag ref)",
    )
    def test_version_is_greater_than_the_previous_tag(self) -> None:
        current = _version_tuple(rommarcade.__version__)
        tag = _previous_release_tag(current)
        if tag is None:
            self.skipTest("no earlier release tag visible (shallow clone?)")
        previous = _version_tuple(tag)
        self.assertGreater(
            current,
            previous,
            f"version {rommarcade.__version__} is not greater than the previous release {tag}: "
            "the updater will never offer this build",
        )



class TagParsing(unittest.TestCase):
    """The tag parser itself: the first rc1 run died here, not on the version."""

    def test_prerelease_suffix_is_the_release_line(self) -> None:
        self.assertEqual(_version_tuple("v0.19.0-rc1"), (0, 19, 0))
        self.assertEqual(_version_tuple("v1.2.3"), (1, 2, 3))

    def test_rejects_a_non_version_tag(self) -> None:
        with self.assertRaises(AssertionError):
            _version_tuple("nightly")

    def test_previous_tag_is_below_the_current_line(self) -> None:
        # A prerelease of the version being built must not be its own ceiling.
        self.assertLess(_version_tuple("v0.18.10"), _version_tuple("v0.19.0-rc1"))


if __name__ == "__main__":
    unittest.main()