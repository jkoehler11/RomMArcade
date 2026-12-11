"""Which native core a host picks up: the one built for its own CPU.

The core that ships flat in ``rommarcade/native`` is x86-64.  On a Pi the
loader found it, ``ctypes.CDLL`` failed, and every start logged a failure that
read like a broken install.  These tests build fake ELF headers by hand so the
search can be held to a machine that is not the one running the suite: no
cross-compiled library is needed to prove an aarch64 host skips an x86-64 file.
"""

from __future__ import annotations

import os
import re
import struct
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rommarcade import native_emulibrary
from rommarcade.emulibrary import EmuLibraryService

ELF_X86_64 = 0x3E
ELF_AARCH64 = 0xB7


def elf_header(machine: int, *, byte_order: str = "<", size: int = 20) -> bytes:
    """The start of a shared object as the loader reads it: ident, e_type, e_machine."""
    ident = bytearray(16)
    ident[:4] = b"\x7fELF"
    ident[4] = 2                                   # ELFCLASS64
    ident[5] = 1 if byte_order == "<" else 2       # EI_DATA
    ident[6] = 1                                   # EV_CURRENT
    body = bytes(ident) + struct.pack(byte_order + "HH", 3, machine)
    return body[:size]


@unittest.skipUnless(
    sys.platform.startswith("linux"),
    "the ELF search is pinned on the platform the artifacts ship on",
)
class ArchAwareSearchTests(unittest.TestCase):
    """find_library() over a hand-built tree, as a Raspberry Pi would see it.

    The module's own location decides the search roots, so each test plants a
    fake ``rommarcade`` package and points the loader at it, then pretends the
    host is a Pi.  That is the host the bug was filed from.
    """

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.package = self.root / "rommarcade"
        self.package.mkdir()
        self.module_file = self.package / "native_emulibrary.py"
        self.module_file.write_text("", encoding="utf-8")

        for patcher in (
            mock.patch.object(native_emulibrary, "__file__", str(self.module_file)),
            mock.patch("rommarcade.native_emulibrary.platform.machine", return_value="aarch64"),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        os.environ.pop("EMULIBRARY_NATIVE_LIB", None)

    def write(self, relative: str, payload: bytes) -> Path:
        path = self.package / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
        return path

    def write_second_root(self, payload: bytes) -> Path:
        """A flat core one step out — the next root the search reaches."""
        path = self.root / "native" / "libemulibrary.so"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
        return path

    def test_the_arch_directory_is_named_for_the_platform(self):
        self.assertEqual(native_emulibrary.arch_directory(), "linux-aarch64")
        candidates = native_emulibrary.library_candidates()
        per_arch = self.package / "native" / "linux-aarch64" / "libemulibrary.so"
        flat = self.package / "native" / "libemulibrary.so"
        self.assertIn(per_arch, candidates)
        self.assertIn(flat, candidates)
        self.assertLess(candidates.index(per_arch), candidates.index(flat))

    def test_a_foreign_arch_core_is_skipped_and_a_matching_one_loads(self):
        """The x86-64 file a Pi used to find is passed over, not returned."""
        foreign = self.write("native/libemulibrary.so", elf_header(ELF_X86_64))
        allowed = self.write_second_root(elf_header(ELF_AARCH64))

        chosen = native_emulibrary.find_library()
        assert chosen is not None, "the aarch64 core was not found"

        self.assertEqual(chosen.resolve(), allowed.resolve())
        self.assertNotEqual(chosen.resolve(), foreign.resolve())

    def test_a_tree_with_only_a_foreign_core_finds_nothing(self):
        """Skipping the wrong file must not fall back to loading it anyway."""
        self.write("native/libemulibrary.so", elf_header(ELF_X86_64))
        self.assertIsNone(native_emulibrary.find_library())

    def test_the_per_arch_directory_wins_over_the_flat_path(self):
        """Both files match here; the one a multi-arch build labelled wins."""
        flat = self.write("native/libemulibrary.so", elf_header(ELF_AARCH64))
        per_arch = self.write("native/linux-aarch64/libemulibrary.so", elf_header(ELF_AARCH64))

        chosen = native_emulibrary.find_library()
        assert chosen is not None, "the labelled core was not found"

        self.assertEqual(chosen.resolve(), per_arch.resolve())
        self.assertNotEqual(chosen.resolve(), flat.resolve())

    def test_unreadable_candidates_are_skipped_without_raising(self):
        allowed = self.write_second_root(elf_header(ELF_AARCH64))
        good = elf_header(ELF_AARCH64)
        junk = {
            "empty": b"",
            "truncated ident": good[:8],
            "not elf": b"#!/bin/sh\nexit 1\n",
            "unknown byte order": good[:5] + b"\x00" + good[6:],
        }
        for label, payload in junk.items():
            with self.subTest(label):
                self.write("native/libemulibrary.so", payload)
                chosen = native_emulibrary.find_library()
                assert chosen is not None, f"{label} stopped the search"
                self.assertEqual(chosen.resolve(), allowed.resolve())

    def test_byte_order_is_read_from_the_header(self):
        path = self.write("native/libemulibrary.so", elf_header(ELF_AARCH64, byte_order=">"))
        self.assertEqual(native_emulibrary.elf_machine(path), ELF_AARCH64)
        self.assertIsNotNone(native_emulibrary.find_library())

    def test_a_directory_and_a_missing_path_are_not_cores(self):
        directory = self.package / "native" / "libemulibrary.so"
        directory.mkdir(parents=True)
        self.assertIsNone(native_emulibrary.elf_machine(directory))
        self.assertIsNone(native_emulibrary.elf_machine(self.root / "does-not-exist"))


@unittest.skipUnless(
    sys.platform.startswith("linux"),
    "the ELF search is pinned on the platform the artifacts ship on",
)
class MissingCoreTests(unittest.TestCase):
    """What the service says when every core present is for another CPU."""

    def service(self) -> tuple[EmuLibraryService, list[str]]:
        """The adapter with the fields `_load_native` touches, and its log."""
        service = object.__new__(EmuLibraryService)
        service._lock = threading.RLock()
        service._native = None
        service._native_error = ""
        service._state_dir = Path(tempfile.gettempdir()) / "rommarcade-test-state"
        messages: list[str] = []
        service.log = messages.append
        return service, messages

    def test_one_line_names_the_arch_instead_of_the_ctypes_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "libemulibrary.so"
            path.write_bytes(elf_header(ELF_X86_64))
            service, messages = self.service()
            with mock.patch(
                "rommarcade.native_emulibrary.platform.machine", return_value="aarch64"
            ):
                with mock.patch("rommarcade.native_emulibrary.find_library", return_value=None):
                    with mock.patch(
                        "rommarcade.native_emulibrary.library_candidates", return_value=[path]
                    ):
                        service._load_native(Path(tmp))

        self.assertEqual(len(messages), 1)
        self.assertIn("no native core for aarch64", messages[0])
        self.assertEqual(service._native_error, "no native core for aarch64")

    def test_no_core_at_all_stays_silent(self):
        """A Python-only install never had a core and must not start warning."""
        with tempfile.TemporaryDirectory() as tmp:
            service, messages = self.service()
            with mock.patch(
                "rommarcade.native_emulibrary.find_library", return_value=None
            ):
                with mock.patch(
                    "rommarcade.native_emulibrary.library_candidates", return_value=[]
                ):
                    service._load_native(Path(tmp))

        self.assertEqual(messages, [])
        self.assertEqual(service._native_error, "")

    def test_a_matching_core_is_loaded_and_reported_ready(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "native" / "linux-aarch64" / "libemulibrary.so"
            path.parent.mkdir(parents=True)
            path.write_bytes(elf_header(ELF_AARCH64))
            loaded: dict[str, Path] = {}

            class FakeNative:
                version = "1.0.2"

                def __init__(self, path=None, config=None):
                    assert path is not None
                    loaded["path"] = Path(path)

                def close(self):
                    pass

            service, messages = self.service()
            with mock.patch("rommarcade.native_emulibrary.find_library", return_value=path):
                with mock.patch("rommarcade.native_emulibrary.NativeLibrary", FakeNative):
                    service._load_native(Path(tmp))

        self.assertEqual(loaded["path"], path)
        self.assertIsInstance(service._native, FakeNative)
        self.assertIn("ready", messages[0])
        self.assertEqual(service._native_error, "")


class VendoredCoreTests(unittest.TestCase):
    """The cores the desktop packages ship, checked as artifacts.

    A core for the wrong CPU is worse than no core: the file is found, the
    loader refuses it, and the log reads like a broken install.  The version
    check is deliberately in here too -- re-vendoring from a later emulibrary
    without moving the pin (or the reverse) is the regression that shipped a
    1.0.1 core inside a 1.5.5 package.
    """

    def core(self, relative: str) -> Path:
        path = Path(ROOT) / "rommarcade" / "native" / relative
        self.assertTrue(path.is_file(), f"missing vendored core: {relative}")
        return path

    def pinned_version(self) -> str:
        text = (Path(ROOT) / "pyproject.toml").read_text(encoding="utf-8")
        match = re.search(r"emulibrary[^\n]*@v(\d+\.\d+\.\d+)", text)
        if match is None:
            self.fail("pyproject.toml does not pin an emulibrary version")
        return match.group(1)

    def test_the_flat_core_is_still_the_x86_64_build(self):
        path = self.core("libemulibrary.so")
        self.assertEqual(native_emulibrary.elf_machine(path), ELF_X86_64)

    def test_an_aarch64_core_ships_beside_it(self):
        path = self.core("linux-aarch64/libemulibrary.so")
        self.assertEqual(native_emulibrary.elf_machine(path), ELF_AARCH64)

    def test_every_vendored_core_names_the_pinned_version(self):
        version = self.pinned_version()
        for relative in ("libemulibrary.so", "linux-aarch64/libemulibrary.so"):
            with self.subTest(relative):
                payload = self.core(relative).read_bytes()
                self.assertIn(
                    version.encode("ascii"),
                    payload,
                    f"{relative} does not name the pinned emulibrary {version}",
                )


if __name__ == "__main__":
    unittest.main()