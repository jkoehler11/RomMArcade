"""The certifi trust store reaches every HTTPS fetch in the frozen service (#505).

The bundled OpenSSL has no CA bundle at its compiled-in path, so each fetch
site must pass the certifi-backed context explicitly, and both PyInstaller
recipes must stage certifi's cacert.pem.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import ssl
import tempfile
import unittest
import urllib.error
from unittest import mock

from rommarcade import emulator_updates, romm, tls, updates


class FakeResponse:
    def __init__(self, payload: bytes = b"{}", headers: dict[str, str] | None = None):
        self._stream = io.BytesIO(payload)
        self.headers = headers or {}

    def read(self, size: int = -1) -> bytes:
        return self._stream.read(size)

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *_exc: object) -> bool:
        return False


def assert_verified(test: unittest.TestCase, context: object) -> None:
    test.assertIsInstance(context, ssl.SSLContext)
    assert isinstance(context, ssl.SSLContext)
    test.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
    test.assertTrue(context.check_hostname)
    test.assertGreater(len(context.get_ca_certs()), 100, "the certifi bundle is loaded")


class ContextTests(unittest.TestCase):
    def test_the_helper_builds_a_verified_context_with_a_ca_bundle(self) -> None:
        assert_verified(self, tls.verified_context())

    def test_certifi_is_a_declared_dependency_and_in_both_recipes(self) -> None:
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "pyproject.toml"), encoding="utf-8") as handle:
            self.assertIn("certifi", handle.read())
        for name in ("Sidecar.spec", "RomMArcade.spec"):
            with open(os.path.join(root, "packaging", name), encoding="utf-8") as handle:
                self.assertIn('collect_data_files("certifi")', handle.read(), name)


class FetchSiteTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        emulator_updates._FEED_CACHE.clear()
        self.addCleanup(emulator_updates._FEED_CACHE.clear)

    def service(self) -> updates.UpdateService:
        return updates.UpdateService(
            api_url="https://api.github.com/repos/jkoehler11/RomMArcade/releases/latest",
            current="0.21.17",
            build="abc1234",
            state_path=os.path.join(self.tmp.name, "state.json"),
            download_dir=os.path.join(self.tmp.name, "updates"),
        )

    def test_the_release_check_verifies_with_certifi(self) -> None:
        payload = json.dumps({"tag_name": "v9.9.9", "assets": [], "body": ""}).encode()
        with mock.patch("rommarcade.updates.urllib.request.urlopen",
                        return_value=FakeResponse(payload)) as fetch:
            self.service().check(force=True)
        assert_verified(self, fetch.call_args.kwargs.get("context"))

    def test_the_build_asset_read_verifies_with_certifi(self) -> None:
        with mock.patch("rommarcade.updates.urllib.request.urlopen",
                        return_value=FakeResponse(b"abc1234")) as fetch:
            build = self.service()._published_build([
                {"name": "BUILD", "browser_download_url": "https://example.invalid/BUILD"},
            ])
        self.assertEqual(build, "abc1234")
        assert_verified(self, fetch.call_args.kwargs.get("context"))

    def test_the_update_download_verifies_with_certifi(self) -> None:
        body = b"appimage bytes"
        digest = hashlib.sha256(body).hexdigest()
        with mock.patch("rommarcade.updates.urllib.request.urlopen",
                        return_value=FakeResponse(body, {"Content-Length": str(len(body))})) as fetch:
            path = self.service()._download({
                "url": "https://example.invalid/RomMArcade-x.AppImage",
                "name": "RomMArcade-x.AppImage",
                "size": len(body),
                "digest": f"sha256:{digest}",
            })
        self.assertTrue(os.path.isfile(path))
        assert_verified(self, fetch.call_args.kwargs.get("context"))

    def test_the_emulator_release_feed_verifies_with_certifi(self) -> None:
        payload = json.dumps({"tag_name": "2127.1", "assets": []}).encode()
        with mock.patch("rommarcade.emulator_updates.urllib.request.urlopen",
                        return_value=FakeResponse(payload)) as fetch:
            release, code, detail = emulator_updates.latest_release("azahar-emu/azahar")
        self.assertIsNotNone(release)
        assert release is not None
        self.assertEqual(release["tag_name"], "2127.1")
        self.assertEqual((code, detail), ("", ""))
        assert_verified(self, fetch.call_args.kwargs.get("context"))

    def test_the_romm_client_builds_its_verified_context_from_certifi(self) -> None:
        client = romm.RomMClient("https://romm.example")
        assert_verified(self, client._context)


if __name__ == "__main__":
    unittest.main()
