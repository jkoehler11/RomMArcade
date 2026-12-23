"""What `.github/workflows/desktop.yml` has to keep doing for a release."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = (ROOT / ".github" / "workflows" / "desktop.yml").read_text(encoding="utf-8")


class PublishJobIdentity(unittest.TestCase):
    """The publish job and the binary name the same commit the same way."""

    def test_the_job_writes_both_identities_from_one_value(self) -> None:
        self.assertIn('short="${GITHUB_SHA:0:7}"', WORKFLOW)
        self.assertIn("> BUILD", WORKFLOW)
        self.assertIn('files="$files SHA256SUMS BUILD"', WORKFLOW)
        self.assertIn("built from commit `%s`", WORKFLOW)

    def test_the_guard_matches_the_shape_the_app_reads(self) -> None:
        """The notes are built from PR titles, so prose that only mentions the
        phrase must not count as an identity, for the job or for the app."""
        source = (ROOT / "src-tauri" / "src" / "domain" / "updates.rs").read_text(encoding="utf-8")
        parser = re.search(r'Regex::new\(r"\(\?i\)(built from commit[^"]+)"\)', source)
        guard = re.search(r"identity='([^']+)'", WORKFLOW)
        assert parser and guard
        sentence = "This release was built from commit `047cc79`.\n\nnotes"
        prose = 'fix(docs): explain "built from commit" in the update notes'
        for text, named in ((sentence, True), (prose, False), ("built from commit", False)):
            for pattern in (guard.group(1), parser.group(1)):
                self.assertEqual(bool(re.search(pattern, text, re.I)), named, (pattern, text))


class AppImageLibraries(unittest.TestCase):
    def test_the_host_keeps_its_own_system_libraries(self) -> None:
        build = WORKFLOW.split("- name: Build Tauri bundle", 1)[1].split("- name:", 1)[0]
        check = WORKFLOW.split("- name: The AppImage has no Python, and runs", 1)[1].split("- name:", 1)[0]
        for name in ("libglib-2.0", "libgobject-2.0", "libgio-2.0", "libgmodule-2.0", "libpcre2-8",
                     "libmount", "libblkid", "libselinux", "libsystemd", "libudev", "libgnutls",
                     "libnettle", "libhogweed", "libp11-kit", "libtasn1"):
            self.assertIn(f"{name}.so*", build)
            self.assertIn(f"'{name}.so*'", check)
        for name in ("libgstreamer-1.0.so*", "libgst*-1.0.so*"):
            self.assertIn(name, build)
        self.assertIn('PATH="$PWD/packaging/ci/bin:$PATH"', build)

    def test_the_gtk_plugin_cannot_copy_glib_in(self) -> None:
        wrapper = ROOT / "packaging" / "ci" / "bin" / "pkgconf"
        self.assertTrue(os.access(wrapper, os.X_OK), "the pkgconf wrapper must be executable")
        text = wrapper.read_text(encoding="utf-8")
        self.assertIn('"--variable=libdir gobject-2.0" | "--variable=libdir gio-2.0"', text)
        self.assertIn('exec pkg-config "$@"', text)


class MacPackage(unittest.TestCase):
    def test_the_release_carries_the_package_the_updater_looks_for(self) -> None:
        script = (ROOT / "packaging" / "macos" / "build_pkg.sh").read_text(encoding="utf-8")
        self.assertIn("RomMArcade-$version-macos-universal.pkg", script)
        updates = (ROOT / "src-tauri" / "src" / "domain" / "updates.rs").read_text(encoding="utf-8")
        self.assertIn('("darwin", ".pkg")', updates)
        release = WORKFLOW.split("name: Publish executables", 1)[1]
        self.assertEqual(release.count("-name '*.pkg'"), 2, "attached and listed in SHA256SUMS")

    def test_the_scripts_can_run(self) -> None:
        for name in ("macos/build_pkg.sh", "ci/macos_check.sh"):
            self.assertTrue(os.access(ROOT / "packaging" / name, os.X_OK), name)


# `gh release`, as far as the publish step uses it. Like the real one, an edit
# that does not name the pre-release mark clears it.
FAKE_GH = """#!{python}
import json, pathlib, sys
store = pathlib.Path("page.json")
page = json.loads(store.read_text()) if store.exists() else None
args = sys.argv[2:]
command, rest = args[0], args[2:]
if command == "view":
    if page is None:
        sys.exit(1)
    if "--json" in rest:
        field = rest[rest.index("--json") + 1]
        value = page[field]
        print(value if field == "body" else json.dumps(value) if field != "assets" else "\\n".join(value))
    sys.exit(0)
if command == "create":
    page = dict(body="## What's Changed", isPrerelease="--prerelease" in rest, assets=[])
elif command == "edit":
    page["body"] = rest[rest.index("--notes") + 1]
    page["isPrerelease"] = "--prerelease=true" in rest
elif command == "upload":
    names = [pathlib.Path(name).name for name in rest if not name.startswith("--")]
    page["assets"] = sorted(set(page["assets"]) | set(names))
else:
    sys.exit("unexpected: " + " ".join(sys.argv))
store.write_text(json.dumps(page))
"""


class PublishWithoutMac(unittest.TestCase):
    """GitHub can run out of Macs. That holds back the Mac download, nothing else."""

    OTHERS = ("RomMArcade-1.2.3-linux-x86_64.AppImage", "RomMArcade-1.2.3-linux-aarch64.AppImage",
              "RomMArcade-1.2.3-windows-x64-setup.exe", "RomMArcade-1.2.3-android.apk")
    MAC = "RomMArcade-1.2.3-macos-universal.pkg"
    NOTE = "There is no macOS download for this version yet."

    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        gh = self.root / "bin" / "gh"
        gh.parent.mkdir()
        gh.write_text(FAKE_GH.format(python=sys.executable), encoding="utf-8")
        gh.chmod(0o755)
        step = WORKFLOW.split("- name: Attach executables to the release", 1)[1].split("run: |\n", 1)[1]
        self.script = textwrap.dedent(step)

    def publish(self, *names: str) -> subprocess.CompletedProcess[str]:
        for name in names:
            folder = self.root / "release" / name.rsplit(".", 1)[0]
            folder.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(name, encoding="utf-8")
        env = {**os.environ, "PATH": f"{self.root / 'bin'}{os.pathsep}{os.environ['PATH']}",
               "TAG": "v1.2.3", "GITHUB_SHA": "047cc79" + "0" * 33}
        return subprocess.run(["bash", "-c", self.script], cwd=self.root, env=env, capture_output=True, text=True)

    def page(self) -> dict:
        return json.loads((self.root / "page.json").read_text(encoding="utf-8"))

    def test_the_job_does_not_wait_for_every_leg_to_pass(self) -> None:
        job = WORKFLOW.split("name: Publish executables", 1)[1].split("steps:", 1)[0]
        self.assertIn("!cancelled()", job)
        self.assertIn("startsWith(github.ref, 'refs/tags/v')", job)
        for need in ("checks", "android"):
            self.assertIn(f"needs.{need}.result == 'success'", job)

    def test_a_missing_mac_package_is_said_once_and_the_rest_is_published(self) -> None:
        for _ in range(2):
            done = self.publish(*self.OTHERS)
            self.assertEqual(done.returncode, 0, done.stderr)
        page = self.page()
        self.assertEqual(page["assets"], sorted((*self.OTHERS, "SHA256SUMS", "BUILD")))
        self.assertTrue(page["body"].startswith("This release was built from commit `047cc79`."))
        self.assertEqual(page["body"].count(self.NOTE), 1)
        self.assertIs(page["isPrerelease"], True)

    def test_a_later_mac_package_joins_the_release(self) -> None:
        for latest in (False, True):
            with self.subTest(latest=latest):
                self.publish(*self.OTHERS)
                if latest:
                    (self.root / "page.json").write_text(json.dumps({**self.page(), "isPrerelease": False}))
                done = self.publish(self.MAC)
                self.assertEqual(done.returncode, 0, done.stderr)
                page = self.page()
                self.assertIn(self.MAC, page["assets"])
                self.assertIn(self.MAC, (self.root / "SHA256SUMS").read_text(encoding="utf-8"))
                self.assertNotIn(self.NOTE, page["body"])
                self.assertIn("What's Changed", page["body"])
                self.assertIs(page["isPrerelease"], not latest)
                (self.root / "release" / self.MAC.rsplit(".", 1)[0] / self.MAC).unlink()

    def test_a_complete_release_says_nothing_about_the_mac(self) -> None:
        done = self.publish(*self.OTHERS, self.MAC)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn(self.NOTE, self.page()["body"])

    def test_any_other_missing_installer_publishes_nothing(self) -> None:
        for missing in self.OTHERS:
            with self.subTest(missing=missing):
                self.setUp()
                done = self.publish(*(name for name in self.OTHERS if name != missing), self.MAC)
                self.assertNotEqual(done.returncode, 0)
                self.assertFalse((self.root / "page.json").exists())


if __name__ == "__main__":
    unittest.main()
