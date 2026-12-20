#!/usr/bin/env python3
"""Check that every ELF core inside a payload is in the directory that names it.

The payloads used to carry both CPUs' libraries: an x86-64 core at
``native/libemulibrary.so`` inside the aarch64 AppImage, which a whole-payload
glibc scan read as the ARM payload's floor (#168).  Staging fixed it; this is
the assertion that it stays fixed, on the artifact rather than on the tree.

Rules, both from the layout the loader searches
(``rommarcade/native_emulibrary.py:library_candidates``):

* an ELF core under ``native/linux-<machine>/`` has to match ``<machine>``;
* an ELF core at ``native/`` (the flat copy) has to match the payload's ``--arch``.

A PE or Mach-O core (``.dll``, ``.dylib``) is skipped rather than guessed at: it carries no
``e_machine`` to check, and a payload built for one platform ships exactly one of them.  So a
Linux payload's ``cores checked`` counts ELF cores only: two files, in a payload whose
``native/`` also stages ``emulibrary.dll`` and ``libemulibrary.dylib``.

Usage: native_layout.py <payload-root> --arch x86_64|aarch64

Exit codes: 0 every ELF core is in its place; 1 a core disagrees with its directory
(named, with both machines); 2 no core was found, which is not a pass.
"""

from __future__ import annotations

import argparse
import os
import struct
import sys

CORE_SUFFIXES = (".so", ".dylib", ".dll")
ELF_MACHINES = {
    0x03: "i386",
    0x28: "arm",
    0x3E: "x86_64",
    0xB7: "aarch64",
    0xF3: "riscv64",
}
ARCH_ALIAS = {"x86_64": "x86_64", "amd64": "x86_64", "aarch64": "aarch64", "arm64": "aarch64"}


def elf_machine(path):
    try:
        with open(path, "rb") as handle:
            header = handle.read(20)
    except OSError:
        return None
    if len(header) < 20 or header[:4] != b"\x7fELF":
        return None
    if header[5] == 1:
        return struct.unpack_from("<H", header, 18)[0]
    if header[5] == 2:
        return struct.unpack_from(">H", header, 18)[0]
    return None


def expected_arch(relative: str, payload_arch: str) -> str:
    """The machine the file's own path claims for it.

    ``native/linux-aarch64/libemulibrary.so`` claims aarch64.  A file directly
    under ``native/`` is the flat copy, which has to be the payload's own.
    """
    parts = relative.replace(os.sep, "/").split("/")
    for part in parts[:-1]:
        if part.startswith("linux-"):
            return ARCH_ALIAS.get(part[len("linux-"):], part[len("linux-"):])
    return payload_arch


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("root")
    parser.add_argument("--arch", required=True, help="the payload's own machine: x86_64 or aarch64")
    args = parser.parse_args(argv)
    payload_arch = ARCH_ALIAS.get(args.arch.lower(), args.arch.lower())

    found: list[tuple[str, str, str]] = []
    mismatched: list[tuple[str, str, str]] = []
    for dirpath, _dirnames, filenames in os.walk(args.root):
        for name in sorted(filenames):
            if not name.endswith(CORE_SUFFIXES):
                continue
            path = os.path.join(dirpath, name)
            relative = os.path.relpath(path, args.root).replace(os.sep, "/")
            # Only the bundle's own `native` tree, under `rommarcade` in the
            # Python build and `RomMArcade` in the Tauri one: the rest of a
            # PyInstaller payload is one machine by construction, and listing
            # seventy CPython extensions buries the two files this is about.
            if "rommarcade/native/" not in relative.lower():
                continue
            machine = elf_machine(path)
            if machine is None:
                continue
            actual = ELF_MACHINES.get(machine, "unknown:%#06x" % machine)
            wanted = expected_arch(relative, payload_arch)
            found.append((relative, actual, wanted))
            if actual != wanted:
                mismatched.append((relative, actual, wanted))

    if not found:
        print(f"FAIL: no native core under {args.root} -- nothing was checked")
        return 2

    print(f"payload: {args.root}")
    print(f"arch filter: {payload_arch}")
    for relative, actual, wanted in found:
        mark = "ok  " if actual == wanted else "BAD "
        print(f"  {mark}{actual:9} (want {wanted:8}) {relative}")
    if mismatched:
        for relative, actual, wanted in mismatched:
            print(
                f"FAIL: {relative} is {actual}, and the directory it sits in claims {wanted}",
                file=sys.stderr,
            )
        return 1
    print(f"cores checked: {len(found)} ELF, all in their own directory (PE/Mach-O not counted)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
