"""The Tauri installers carry a slim sidecar payload (item 2b, #458).

Reads the actual files that make that true — the sidecar spec, the Tauri
resource map and the workflow wiring — and runs the slim-payload gate on tiny
fake directories so its exit codes are proven rather than assumed.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts: str) -> str:
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as handle:
        return handle.read()


def _load_slim():
    path = os.path.join(ROOT, "packaging", "ci", "sidecar_slim.py")
    spec = importlib.util.spec_from_file_location("sidecar_slim", path)
    if spec is None or spec.loader is None:
        raise AssertionError("cannot load sidecar_slim.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class SidecarPayloadWiring(unittest.TestCase):
    def test_spec_does_not_import_the_gui_stack(self) -> None:
        spec = _read("packaging", "Sidecar.spec")
        self.assertNotIn('collect_submodules("webview")', spec)
        self.assertNotIn("gi.repository", spec.split("excludes", 1)[0])
        self.assertIn('"webview"', spec)
        self.assertIn('"gi"', spec)

    def test_tauri_bundle_carries_the_sidecar_resource(self) -> None:
        config = json.loads(_read("src-tauri", "tauri.conf.json"))
        resources = config["bundle"]["resources"]
        self.assertEqual(resources.get("resources/sidecar/"), "sidecar/")
        self.assertTrue(os.path.isfile(os.path.join(ROOT, "src-tauri", "resources", "sidecar", ".gitkeep")),
                        "the resource directory must exist in a clean checkout for cargo/clippy")

    def test_tauri_job_builds_and_checks_the_payload_before_bundling(self) -> None:
        workflow = _read(".github", "workflows", "desktop.yml")
        tauri = workflow.split("  tauri:", 1)[1].split("\n  build:", 1)[0]
        build_at = tauri.find("python packaging/build_sidecar.py")
        slim_at = tauri.find("packaging/ci/sidecar_slim.py dist/sidecar/RomMArcadeSidecar")
        tauri_at = tauri.find("npx tauri build --bundles")
        self.assertGreater(build_at, -1, "tauri job never builds the sidecar payload")
        self.assertGreater(slim_at, -1, "tauri job never checks the payload is slim")
        self.assertGreater(tauri_at, -1)
        self.assertLess(build_at, slim_at)
        self.assertLess(slim_at, tauri_at, "the payload must exist before tauri build bundles it")


class SlimGateExitCodes(unittest.TestCase):
    def _payload(self, names: list[str]) -> str:
        root = tempfile.mkdtemp(prefix="sidecar-slim-")
        self.addCleanup(lambda: __import__("shutil").rmtree(root, True))
        for name in names:
            full = os.path.join(root, name)
            os.makedirs(os.path.dirname(full) or root, exist_ok=True)
            with open(full, "w", encoding="utf-8") as handle:
                handle.write("x")
        return root

    def _run(self, root: str) -> subprocess.CompletedProcess:
        script = os.path.join(ROOT, "packaging", "ci", "sidecar_slim.py")
        return subprocess.run([sys.executable, script, root], capture_output=True, text=True)

    def test_a_slim_payload_passes(self) -> None:
        root = self._payload(["RomMArcadeSidecar", "_internal/libpython3.12.so.1.0", "_internal/native/libemulibrary.so"])
        result = self._run(root)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_bundled_gtk_library_fails(self) -> None:
        root = self._payload(["RomMArcadeSidecar", "_internal/libgtk-3.so.0", "_internal/libwebkit2gtk-4.1.so.0"])
        result = self._run(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("libgtk-3.so.0", result.stderr)
        self.assertIn("libwebkit2gtk-4.1.so.0", result.stderr)

    def test_a_bundled_gi_package_fails(self) -> None:
        root = self._payload(["RomMArcadeSidecar", "_internal/gi/__init__.py", "_internal/webview/__init__.py"])
        result = self._run(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("gi", result.stderr)

    def test_a_missing_binary_is_not_a_pass(self) -> None:
        root = self._payload(["_internal/libpython3.12.so.1.0"])
        result = self._run(root)
        self.assertEqual(result.returncode, 2)


class ForbiddenMatching(unittest.TestCase):
    def test_prefixes_cover_gtk_gdk_webkit_soup(self) -> None:
        slim = _load_slim()
        for name in ("libgtk-4.so.1", "libgdk-3.so.0", "libwebkit2gtk-4.1.so.0",
                     "libjavascriptcoregtk-4.1.so.0", "libgirepository-1.0.so.1", "libsoup-3.0.so.0"):
            self.assertTrue(any(name.startswith(prefix) for prefix in slim.FORBIDDEN_PREFIXES), name)


if __name__ == "__main__":
    unittest.main()
