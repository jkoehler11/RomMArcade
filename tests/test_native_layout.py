"""One payload carries one CPU's core, and the check that says so on the artifact.

The aarch64 AppImage used to ship an x86-64 `native/libemulibrary.so` beside the
ARM one, so a whole-payload glibc scan read 2.38 for a payload a Pi runs at 2.35
(#168). Nothing failed at runtime because the loader filters by ELF machine; the
packaging still claimed both CPUs.

This holds what `packaging/ci/native_layout.py` reports on a payload.  The ELF
headers are fake, so it needs no cross-compiled library.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Imported by path, as CI runs it: the repository's `packaging/` directory is
# not a Python package, and the installed `packaging` library owns that name.
_spec = importlib.util.spec_from_file_location(
    "native_layout", os.path.join(ROOT, "packaging", "ci", "native_layout.py")
)
native_layout = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(native_layout)

ELF_X86_64 = 0x3E
ELF_AARCH64 = 0xB7


def elf_header(machine: int) -> bytes:
    ident = bytearray(16)
    ident[:4] = b"\x7fELF"
    ident[4] = 2
    ident[5] = 1
    ident[6] = 1
    return bytes(ident) + struct.pack("<HH", 3, machine)


def write_core(path: Path, machine: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(elf_header(machine))


class PayloadCheckTests(unittest.TestCase):
    """`native_layout.py` on a staged payload, including the control."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.payload = Path(tmp.name)
        self.native = self.payload / "usr" / "lib" / "rommarcade" / "_internal" / "rommarcade" / "native"

    def run_check(self, arch: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = native_layout.main([str(self.payload), "--arch", arch])
        return code, out.getvalue(), err.getvalue()

    def test_the_published_aarch64_shape_fails_on_the_flat_x86_64_core(self) -> None:
        """The control: this is the payload #168 was filed against."""
        write_core(self.native / "libemulibrary.so", ELF_X86_64)
        write_core(self.native / "linux-aarch64" / "libemulibrary.so", ELF_AARCH64)
        code, out, err = self.run_check("aarch64")
        self.assertEqual(code, 1)
        self.assertIn("libemulibrary.so is x86_64", err)
        self.assertIn("claims aarch64", err)

    def test_a_symmetric_aarch64_payload_passes(self) -> None:
        write_core(self.native / "libemulibrary.so", ELF_AARCH64)
        write_core(self.native / "linux-aarch64" / "libemulibrary.so", ELF_AARCH64)
        code, out, _err = self.run_check("aarch64")
        self.assertEqual(code, 0, out)
        self.assertIn("cores checked: 2", out)

    def test_an_x86_64_payload_carrying_its_arm_core_in_the_arm_directory_passes(self) -> None:
        write_core(self.native / "libemulibrary.so", ELF_X86_64)
        write_core(self.native / "linux-aarch64" / "libemulibrary.so", ELF_AARCH64)
        code, out, _err = self.run_check("x86_64")
        self.assertEqual(code, 0, out)

    def test_a_payload_with_no_core_is_not_a_pass(self) -> None:
        self.native.mkdir(parents=True)
        code, out, _err = self.run_check("x86_64")
        self.assertEqual(code, 2)
        self.assertIn("nothing was checked", out)

    def test_python_extensions_are_ignored(self) -> None:
        """Only `rommarcade/native` is the subject: 70 CPython .so files are noise."""
        write_core(self.native / "libemulibrary.so", ELF_AARCH64)
        write_core(self.payload / "usr/lib/rommarcade/_internal/python3.12/lib-dynload/_socket.so", ELF_AARCH64)
        code, out, _err = self.run_check("aarch64")
        self.assertEqual(code, 0)
        self.assertIn("cores checked: 1", out)

    def test_the_build_legs_run_this_check_on_the_payload(self) -> None:
        workflow = (Path(ROOT) / ".github" / "workflows" / "desktop.yml").read_text(encoding="utf-8")
        self.assertIn("packaging/ci/native_layout.py squashfs-root", workflow)
        self.assertIn('--arch "${{ matrix.elfarch }}"', workflow)
        self.assertNotIn("|| true", workflow.split("One payload carries one CPU")[1].split("- name:")[0])


if __name__ == "__main__":
    unittest.main()
