"""#44: the packaged entry must answer argv before it opens a window.

`main()` is already correct — `rommarcade --version` answers — so a unit test on
it is green while the artifact is wrong.  The defect lived in the entry the
frozen binary actually runs (`packaging/desktop_entry.py`), which prefixed
"app" to everything and handed `--version` to the app subparser.  These tests
therefore run that script as a process, exactly as PyInstaller does.
"""

from __future__ import annotations

import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import rommarcade  # noqa: E402

ENTRY = os.path.join(ROOT, "packaging", "desktop_entry.py")


def _entry(*args: str) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = ROOT + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    # No display: nothing below may reach the window, and if it does the test
    # should fail here rather than hang on a real desktop.
    env.pop("DISPLAY", None)
    env.pop("WAYLAND_DISPLAY", None)
    return subprocess.run(
        [sys.executable, ENTRY, *args],
        capture_output=True,
        text=True,
        timeout=120,
        env=env,
        cwd=ROOT,
    )


class DesktopEntryArgv(unittest.TestCase):
    def test_version_flag_answers_before_any_window(self) -> None:
        result = _entry("--version")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), f"RomMArcade {rommarcade.__version__}")
        self.assertNotIn("unrecognized arguments", result.stderr)

    def test_version_subcommand_answers(self) -> None:
        result = _entry("version")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), f"RomMArcade {rommarcade.__version__}")

    def test_bare_flags_still_belong_to_the_app_command(self) -> None:
        # `--port` is an `app` option.  Handing it a non-integer proves it was
        # routed to the app parser — and exits before any window is created.
        result = _entry("--port", "not-a-number")
        self.assertEqual(result.returncode, 2, "argparse usage errors exit 2")
        self.assertIn("--port", result.stderr)
        self.assertNotIn("unrecognized arguments", result.stderr)

    def test_no_arguments_means_the_app_command(self) -> None:
        # Importing the entry's argv helper is the only way to see this without
        # opening a window; the frozen binary gets `[]` from a bare launch.
        import importlib.util

        spec = importlib.util.spec_from_file_location("desktop_entry_under_test", ENTRY)
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)  # __name__ is not "__main__", so nothing runs
        self.assertEqual(module.entry_argv([]), ["app"])
        self.assertEqual(module.entry_argv(["--port", "9000"]), ["app", "--port", "9000"])
        self.assertEqual(module.entry_argv(["version"]), ["version"])
        self.assertEqual(module.entry_argv(["--version"]), ["--version"])


if __name__ == "__main__":
    unittest.main()
