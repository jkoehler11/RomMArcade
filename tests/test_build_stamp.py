"""The build stamp names a build without moving the version.

`__version__` is what the updater compares and what RomM sees in `USER_AGENT`,
so the commit is a separate field: a line for `--version`, a key for
`/api/status`.  A source checkout has no stamp and prints the bare number —
which is also what keeps `test_version_identity` meaningful.
"""

from __future__ import annotations

import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import rommarcade  # noqa: E402
from rommarcade import USER_AGENT, __version__, _build, server  # noqa: E402
from rommarcade import __main__ as cli  # noqa: E402


class BuildStamp(unittest.TestCase):
    def test_checkout_stamp_is_empty(self) -> None:
        with open(os.path.join(ROOT, "rommarcade", "_build.py"), encoding="utf-8") as handle:
            source = handle.read()
        self.assertIn('COMMIT = ""', source, "a committed sha would make every build claim that commit")
        self.assertEqual(_build.COMMIT, "")

    def test_checkout_prints_the_bare_version(self) -> None:
        line = cli.version_line()
        self.assertEqual(line, f"RomMArcade {__version__}")
        self.assertNotIn("(", line, "an empty stamp must not print empty parentheses")

    def test_two_commits_print_two_different_lines(self) -> None:
        with mock.patch.object(cli, "COMMIT", "abc1234"):
            first = cli.version_line()
        with mock.patch.object(cli, "COMMIT", "abc1234"):
            again = cli.version_line()
        with mock.patch.object(cli, "COMMIT", "def5678"):
            second = cli.version_line()
        self.assertEqual(first, again, "the same commit must print the same line")
        self.assertNotEqual(first, second)
        self.assertEqual(first, f"RomMArcade {__version__} (abc1234)")
        self.assertTrue(
            first.startswith(f"RomMArcade {__version__} "),
            "the version stays first, so anything matching the prefix keeps working",
        )

    def test_api_status_keeps_version_and_adds_build(self) -> None:
        with mock.patch.object(server, "COMMIT", "abc1234"):
            fields = server.version_fields()
        self.assertEqual(fields["product"], "RomMArcade")
        self.assertEqual(fields["version"], __version__, "the stamp must not move `version`")
        self.assertEqual(fields["build"], "abc1234")

    def test_status_without_a_stamp_answers_an_empty_build(self) -> None:
        self.assertEqual(server.version_fields()["build"], "")
        self.assertEqual(server.version_fields()["version"], __version__)

    def test_version_and_user_agent_are_untouched_by_the_stamp(self) -> None:
        self.assertNotIn("(", __version__)
        self.assertEqual(USER_AGENT, f"RomMArcade/{__version__}")

    def test_version_flag_and_subcommand_print_the_same_line(self) -> None:
        import subprocess

        env = dict(os.environ, PYTHONPATH=ROOT)
        flag = subprocess.run(
            [sys.executable, "-m", "rommarcade", "--version"],
            capture_output=True, text=True, timeout=120, env=env, cwd=ROOT,
        )
        command = subprocess.run(
            [sys.executable, "-m", "rommarcade", "version"],
            capture_output=True, text=True, timeout=120, env=env, cwd=ROOT,
        )
        self.assertEqual(flag.returncode, 0, flag.stderr)
        self.assertEqual(command.returncode, 0, command.stderr)
        self.assertEqual(flag.stdout.strip(), command.stdout.strip())
        self.assertEqual(flag.stdout.strip(), f"RomMArcade {__version__}")


if __name__ == "__main__":
    unittest.main()
