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


if __name__ == "__main__":
    unittest.main()
