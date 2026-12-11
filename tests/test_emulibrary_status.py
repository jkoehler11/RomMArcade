"""The first `/api/status` after a start answers the loaded shape.

`status()` used to test `self._native` before anything had called `self._load()`,
and every other read entry point loads first — so the first request a page makes
reported the Python fallback (no `native_version`, no `emudeck`) and the second
one differed.  Found on a Pi 4 where the core had loaded correctly, so it was
never arch-specific.

The rows below assert the load happens, not that a core exists: no native library
is built for the machine running the suite.
"""

from __future__ import annotations

import os
import sys
import threading
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rommarcade.emulibrary import EmuLibraryService  # noqa: E402


class FakeNative:
    """Stands in for the ctypes wrapper: one `call` per method."""

    def __init__(self, status_payload: dict) -> None:
        self.status_payload = status_payload
        self.calls: list[str] = []

    def call(self, method: str, _payload=None):  # noqa: ANN001, ANN201 - test double
        self.calls.append(method)
        if method == "status":
            return dict(self.status_payload)
        raise AssertionError(f"unexpected native call {method!r}")


class StatusLoadsBeforeAnswering(unittest.TestCase):
    def service(self) -> EmuLibraryService:
        """The fields `status()` and `_load_native` touch, and nothing else."""
        service = object.__new__(EmuLibraryService)
        service._lock = threading.RLock()
        service._native = None
        service._native_error = ""
        service._error = ""
        service._loaded = False
        service._available = False
        service._version = "1.5.5"
        service.messages: list[str] = []
        service.log = service.messages.append
        return service

    def test_the_first_status_call_has_the_native_fields(self):
        service = self.service()
        native = FakeNative({"version": "1.5.0", "available": True, "emudeck": {}})

        def load() -> bool:
            # What a successful `_load()` leaves behind: the core, and the fact
            # that it was asked for.  The assertion below is that `status()`
            # called this at all.
            service._native = native
            service._loaded = True
            service._available = True
            return True

        service._load = load
        first = service.status()
        self.assertEqual(native.calls, ["status"], "status() must load and then ask the core")
        self.assertEqual(first["native_version"], "1.5.0")
        self.assertEqual(first["version"], "1.5.5", "the package version answers for the app")
        self.assertEqual(first["emudeck"], {})

        second = service.status()
        self.assertEqual(second["native_version"], "1.5.0", "the second request must agree")

    def test_a_machine_with_no_core_still_answers_without_one(self):
        service = self.service()

        def load() -> bool:
            service._loaded = True
            service._available = False
            service._native_error = "no native core for arch"
            return False

        service._load = load
        payload = service.status()
        self.assertFalse(payload["available"])
        self.assertNotIn("native_version", payload)
        self.assertTrue(payload.get("error"), "the reason is in the payload, not only the log")


if __name__ == "__main__":
    unittest.main()
