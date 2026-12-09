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


def _latest_tag() -> str | None:
    try:
        out = subprocess.run(
            ["git", "describe", "--tags", "--abbrev=0"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    tag = out.stdout.strip()
    return tag or None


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

    def test_user_agent_carries_it(self) -> None:
        self.assertEqual(rommarcade.USER_AGENT, f"RomMArcade/{rommarcade.__version__}")

    @unittest.skipUnless(
        os.environ.get("ROMMARCADE_RELEASE"),
        "not cutting a release (set ROMMARCADE_RELEASE=1 on a tag ref)",
    )
    def test_version_is_greater_than_the_previous_tag(self) -> None:
        tag = _latest_tag()
        if tag is None:
            self.skipTest("no git tag visible (shallow clone?) - tag the release first")
        previous = tuple(int(part) for part in re.sub(r"^v", "", tag).split("."))
        current = tuple(int(part) for part in rommarcade.__version__.split("."))
        self.assertGreater(
            current,
            previous,
            f"version {rommarcade.__version__} is not greater than the last tag {tag}: "
            "the updater will never offer this build",
        )


if __name__ == "__main__":
    unittest.main()
