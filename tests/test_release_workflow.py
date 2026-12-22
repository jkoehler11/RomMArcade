"""What `.github/workflows/desktop.yml` has to keep doing for a release."""

from __future__ import annotations

import os
import re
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


if __name__ == "__main__":
    unittest.main()
