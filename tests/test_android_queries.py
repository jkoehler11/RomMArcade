"""The Android manifest names every emulator package EmuLibrary knows.

Android 11+ shows an app only the packages its manifest lists in <queries>, so
an emulator added to the catalogue without a line here would never be found.
"""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def catalogue_packages():
    found = set()

    def walk(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if key == "android_packages" and isinstance(value, list):
                    found.update(value)
                else:
                    walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(json.loads((ROOT / "rommarcade/native/catalog.json").read_text()))
    return found


class AndroidQueries(unittest.TestCase):
    def test_manifest_queries_match_the_catalogue(self):
        manifest = (ROOT / "src-tauri/gen/android/app/src/main/AndroidManifest.xml").read_text()
        queries = re.search(r"<queries>(.*?)</queries>", manifest, re.S)
        self.assertIsNotNone(queries, "the manifest has no <queries>")
        named = set(re.findall(r'<package android:name="([^"]+)"', queries.group(1)))
        self.assertEqual(named, catalogue_packages())

    def test_a_tv_can_install_and_show_the_app(self):
        """A TV has no touch screen or camera, and its home screen shows a banner."""
        manifest = (ROOT / "src-tauri/gen/android/app/src/main/AndroidManifest.xml").read_text()
        for feature in ("touchscreen", "camera", "camera.any", "camera.autofocus"):
            line = re.search(rf'<uses-feature android:name="android.hardware.{feature}"[^>]*>', manifest)
            self.assertIsNotNone(line, feature)
            self.assertIn('android:required="false"', line.group(0))
        self.assertIn("android.intent.category.LEANBACK_LAUNCHER", manifest)
        banner = re.search(r'android:banner="@drawable/(\w+)"', manifest)
        self.assertIsNotNone(banner)
        res = ROOT / "src-tauri/gen/android/app/src/main/res/drawable-xhdpi"
        self.assertTrue((res / f"{banner.group(1)}.png").is_file())

    def test_every_processor_the_apk_is_built_for_has_the_library(self):
        """Without its EmuLibrary, the app starts on that processor and finds no emulators."""
        workflow = (ROOT / ".github/workflows/android.yml").read_text()
        folders = {"aarch64": "arm64-v8a", "armv7": "armeabi-v7a", "x86_64": "x86_64"}
        targets = set(re.findall(r"--target (\w+)", re.search(r"tauri android build.*", workflow).group(0)))
        self.assertEqual(targets, set(folders))
        for target in targets:
            library = ROOT / "rommarcade/native/android" / folders[target] / "libemulibrary.so"
            self.assertTrue(library.is_file(), target)


if __name__ == "__main__":
    unittest.main()
