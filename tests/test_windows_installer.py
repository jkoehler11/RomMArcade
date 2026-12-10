"""The Windows installer has to put the app on PATH, and take it off again.

These read the installer script and the dispatch job as text, which pins what
they *say*, not what Windows does with them.  The behaviour is measured by
.github/workflows/windows-asset-check.yml: it installs a published build on a
real runner, runs the bare name, and uninstalls.  What is here is the part a
Linux CI can hold: the script keeps declaring the entry, and the job keeps
calling the name instead of a path.

The entry itself was exercised end to end under Wine while it was written:
install appends and preserves the rest, a reinstall does not duplicate it, an
uninstall removes just that entry, and a PATH that held only our folder loses
the value rather than being left blank.
"""

import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
ISS = (ROOT / "packaging" / "windows" / "RomMArcade.iss").read_text(encoding="utf-8")
JOB = (ROOT / ".github" / "workflows" / "windows-asset-check.yml").read_text(encoding="utf-8")


class InstallerScript(unittest.TestCase):
    def test_the_installer_tells_the_shell_the_environment_changed(self):
        self.assertIn(
            "ChangesEnvironment=yes",
            ISS,
            "without it the entry is written and no shell reloads, so a terminal "
            "opened after the install still cannot find the app",
        )

    def test_the_installer_adds_its_folder_to_the_user_path(self):
        self.assertIn("procedure AddToUserPath", ISS)
        self.assertIn("if CurStep = ssPostInstall then", ISS)
        self.assertIn(
            "WriteUserPath(Remaining + ';' + Entry)",
            ISS,
            "an existing PATH is kept, and the entry goes last",
        )

    def test_a_reinstall_does_not_add_a_second_copy(self):
        self.assertIn(
            "Remaining := RemoveEntry(UserPath, Entry);",
            ISS,
            "the entry is removed before it is appended, so a second install "
            "cannot leave two of them",
        )

    def test_the_uninstaller_takes_the_entry_back_off(self):
        self.assertIn("if CurUninstallStep = usUninstall then", ISS)
        self.assertIn("WriteUserPath(RemoveEntry(UserPath, ExpandConstant('{app}')))", ISS)

    def test_an_emptied_path_value_is_deleted_rather_than_left_blank(self):
        self.assertIn(
            "RegDeleteValue(HKCU, EnvironmentKey, 'Path')",
            ISS,
            "the uninstall must not leave an empty Path value behind",
        )

    def test_the_run_dialog_resolves_it_as_well(self):
        self.assertIn(r"App Paths\{#MyAppExeName}", ISS)
        self.assertIn(
            "uninsdeletekey",
            ISS,
            "the App Paths key goes with the uninstall, like the PATH entry",
        )


class DispatchJob(unittest.TestCase):
    def test_the_job_runs_the_bare_command_the_docs_give(self):
        self.assertIn(
            "$line = (& RomMArcade --version",
            JOB,
            "docs/updating.md tells people to run `rommarcade --version`; the job "
            "has to run the same thing or it tests a path nobody uses",
        )
        self.assertIn("-FilePath 'RomMArcade'", JOB)
        self.assertNotIn("-FilePath $app", JOB)

    def test_the_job_fails_when_the_name_does_not_resolve(self):
        self.assertIn("RomMArcade does not resolve by name in a fresh environment", JOB)

    def test_the_job_checks_the_entry_on_the_way_in_and_out(self):
        self.assertIn("the installer did not add $installDir to the user PATH", JOB)
        self.assertIn("the uninstaller left $installDir on the user PATH", JOB)
        self.assertIn("the uninstaller left an empty PATH entry behind", JOB)


if __name__ == "__main__":
    unittest.main()
