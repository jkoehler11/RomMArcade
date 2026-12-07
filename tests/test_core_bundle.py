"""The stable core bundle: core ABI has to match the installed RetroArch."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from rommarcade.emulibrary import extract_core_from_bundle, retroarch_binary_version


class BinaryVersionTests(unittest.TestCase):
    def _fake_binary(self, directory: str, body: str) -> str:
        path = os.path.join(directory, "retroarch-fake")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\n" + body + "\n")
        os.chmod(path, 0o755)
        return path

    def test_reads_the_version_from_stdout(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = self._fake_binary(tmp, 'echo "RetroArch 1.22.2 (Git 69a4f0e)"')
            self.assertEqual(retroarch_binary_version(binary), "1.22.2")

    def test_an_unreadable_binary_is_unknown_not_an_error(self):
        self.assertEqual(retroarch_binary_version(""), "")
        self.assertEqual(retroarch_binary_version("/does/not/exist"), "")

    def test_a_binary_without_a_version_is_unknown(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = self._fake_binary(tmp, "echo hello")
            self.assertEqual(retroarch_binary_version(binary), "")


class BundleExtractionTests(unittest.TestCase):
    def test_a_missing_core_answers_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "bundle.7z"
            bundle.write_bytes(b"not really an archive")
            target = Path(tmp) / "cores"
            target.mkdir()
            with mock.patch("rommarcade.emulibrary.shutil.which", return_value="/usr/bin/tar"):
                with mock.patch("rommarcade.emulibrary.subprocess.run") as run:
                    run.return_value = mock.Mock(returncode=1, stdout="", stderr="missing")
                    self.assertEqual(extract_core_from_bundle(bundle, "snes9x_libretro.dll", target), "")

    def test_a_core_inside_a_subfolder_is_moved_to_the_core_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "cores"
            target.mkdir()
            (target / "cores").mkdir()
            bundle = Path(tmp) / "bundle.7z"
            bundle.write_bytes(b"x")
            (target / "cores" / "snes9x_libretro.dll").write_bytes(b"MZ")

            def fake_run(argv, **kwargs):
                if "-tf" in argv:
                    return mock.Mock(returncode=0, stdout="cores/\ncores/snes9x_libretro.dll\n", stderr="")
                return mock.Mock(returncode=0 if "cores/snes9x_libretro.dll" in argv[-1] else 1)

            with mock.patch("rommarcade.emulibrary.shutil.which", return_value="/usr/bin/tar"):
                with mock.patch("rommarcade.emulibrary.subprocess.run", side_effect=fake_run):
                    installed = extract_core_from_bundle(bundle, "snes9x_libretro.dll", target)
            self.assertTrue(installed.endswith("snes9x_libretro.dll"))
            self.assertTrue((target / "snes9x_libretro.dll").is_file())


    def test_the_member_is_found_under_the_bundle_wrapper_folder(self):
        # The real bundle ships `RetroArch-Win64/cores/<core>_libretro.dll`; the
        # member has to come from the listing, not a guessed path.
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "cores"
            target.mkdir()
            nested = target / "RetroArch-Win64" / "cores"
            nested.mkdir(parents=True)
            (nested / "snes9x_libretro.dll").write_bytes(b"MZ")
            bundle = Path(tmp) / "bundle.7z"
            bundle.write_bytes(b"x")

            def fake_run(argv, **kwargs):
                if "-tf" in argv:
                    return mock.Mock(returncode=0, stdout="RetroArch-Win64/\nRetroArch-Win64/cores/\nRetroArch-Win64/cores/snes9x_libretro.dll\n", stderr="")
                return mock.Mock(returncode=0, stdout="", stderr="")

            with mock.patch("rommarcade.emulibrary.shutil.which", return_value="/usr/bin/tar"):
                with mock.patch("rommarcade.emulibrary.subprocess.run", side_effect=fake_run):
                    installed = extract_core_from_bundle(bundle, "snes9x_libretro.dll", target)
            self.assertTrue(installed.endswith("snes9x_libretro.dll"))
            self.assertTrue((target / "snes9x_libretro.dll").is_file())
            self.assertFalse((target / "RetroArch-Win64").exists())


if __name__ == "__main__":
    unittest.main()
