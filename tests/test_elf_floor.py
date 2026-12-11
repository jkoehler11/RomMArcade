"""Row 11's scanner: the two ways it was wrong the first time a gate used it.

`packaging/ci/elf_floor.py` measures the glibc floor a payload requires.  Both
defects below shipped in the first version and were caught by reading a run, not
by a test:

- `--max-above 2.35` raised `IndexError`, because the version parser assumed the
  `GLIBC_` prefix.  The gate passes the bare number, so the flag it exists for
  crashed it.
- `e_machine` 0x03 was labelled `x86_64`.  0x03 is EM_386; a 32-bit ELF would
  have passed an x86_64 filter and could have set the reported floor.

The last case is the one that matters most: a payload with no ELF of the
requested architecture must fail rather than report a clean scan of nothing.
"""

from __future__ import annotations

import importlib.util
import os
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "packaging", "ci", "elf_floor.py")


def load_scanner():
    spec = importlib.util.spec_from_file_location("elf_floor", SCRIPT)
    assert spec is not None and spec.loader is not None, SCRIPT
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def elf_header(machine: int, padding: int = 2) -> bytes:
    """A 20-byte ELF header with the given e_machine; enough for the scanner."""
    return b"\x7fELF" + bytes([1, 1, 1, 0]) + bytes(8) + struct.pack("<H", machine) + bytes(padding)


class VersionParsing(unittest.TestCase):
    def test_bare_number_is_accepted(self):
        scanner = load_scanner()
        self.assertEqual(scanner.key("2.35"), scanner.key("GLIBC_2.35"))

    def test_ordering(self):
        scanner = load_scanner()
        self.assertLess(scanner.key("GLIBC_2.2.5"), scanner.key("GLIBC_2.3"))
        self.assertLess(scanner.key("2.35"), scanner.key("2.38"))

    def test_malformed_threshold_raises_instead_of_gating_nothing(self):
        scanner = load_scanner()
        for bad in ("", "GLIBC_.35", "2", "2.x"):
            with self.assertRaises(ValueError, msg=bad):
                scanner.key(bad)


class MachineFilter(unittest.TestCase):
    def test_em_386_is_not_x86_64(self):
        scanner = load_scanner()
        self.assertEqual(scanner.EM[0x03], "i386")
        self.assertEqual(scanner.EM[0x3E], "x86_64")

    def test_payload_with_only_foreign_arch_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "foreign"), "wb") as fh:
                fh.write(elf_header(0x03))
            done = subprocess.run(
                [sys.executable, SCRIPT, tmp, "--arch", "x86_64"],
                capture_output=True, text=True,
            )
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("none matching arch", done.stdout)

    def test_arch_flag_is_required(self):
        with tempfile.TemporaryDirectory() as tmp:
            done = subprocess.run(
                [sys.executable, SCRIPT, tmp], capture_output=True, text=True,
            )
        self.assertEqual(done.returncode, 2)
        self.assertIn("--arch", done.stderr)

    def test_self_test_passes(self):
        done = subprocess.run([sys.executable, SCRIPT, "--self-test"],
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("SELF-TEST OK", done.stdout)


if __name__ == "__main__":
    unittest.main()