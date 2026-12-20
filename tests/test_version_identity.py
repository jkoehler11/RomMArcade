"""One version number in every file that carries it, and it only ever goes up.

A release with the wrong number installs fine, reports fine, and then never
offers the next update.  The comparison with the last release only holds at a
tag, so the checks workflow sets ROMMARCADE_RELEASE=1 there.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _read(*parts: str) -> str:
    return ROOT.joinpath(*parts).read_text(encoding="utf-8")


def _version() -> str:
    found = re.search(r'(?ms)^\[package\].*?^version\s*=\s*"([^"]+)"', _read("src-tauri", "Cargo.toml"))
    assert found, "no [package] version in src-tauri/Cargo.toml"
    return found.group(1)


def _line(text: str) -> tuple[int, ...]:
    """x.y.z out of a tag; ``v0.19.0-rc1`` is the 0.19.0 release line."""
    found = re.match(r"^v?(\d+)\.(\d+)\.(\d+)", text.strip())
    if not found:
        raise ValueError(f"not a version tag: {text!r}")
    return tuple(int(part) for part in found.groups())


class VersionIdentity(unittest.TestCase):
    def test_every_manifest_carries_the_same_number(self) -> None:
        version = _version()
        lock = re.search(r'name = "rommarcade-tauri"\nversion = "([^"]+)"', _read("src-tauri", "Cargo.lock"))
        self.assertEqual(lock and lock.group(1), version, "Cargo.lock")
        for path in ("src-tauri/tauri.conf.json", "package.json", "package-lock.json",
                     "frontend/package.json", "frontend/package-lock.json"):
            manifest = json.loads(_read(path))
            self.assertEqual(manifest["version"], version, path)
            if "packages" in manifest:
                # `npm ci` fails on a clean machine when this one is forgotten.
                self.assertEqual(manifest["packages"][""]["version"], version, path)

    @unittest.skipUnless(os.environ.get("ROMMARCADE_RELEASE"), "not cutting a release")
    def test_version_is_greater_than_the_previous_tag(self) -> None:
        # The tag being built is the version itself, so compare with every
        # other line: none may be higher.
        out = subprocess.run(["git", "tag", "--list", "v*"], cwd=ROOT, capture_output=True, text=True, check=True)
        others = []
        for tag in out.stdout.split():
            try:
                others.append(_line(tag))
            except ValueError:
                continue
        current = _line(_version())
        others = [line for line in others if line != current]
        self.assertTrue(others, "no earlier release tag visible (shallow clone?)")
        self.assertGreater(current, max(others), "the updater will never offer this build")

    def test_a_prerelease_is_its_release_line(self) -> None:
        self.assertEqual(_line("v0.19.0-rc1"), (0, 19, 0))
        with self.assertRaises(ValueError):
            _line("nightly")


if __name__ == "__main__":
    unittest.main()
