"""Stage ``rommarcade/native`` for the CPU this build is for.

One payload carries one CPU's core.  The recursive walk this replaces carried
every core it found, so each artifact shipped the other machine's library as
well: an x86-64 ``native/libemulibrary.so`` inside the aarch64 AppImage was the
file a whole-payload glibc scan read, reporting 2.38 for a payload a Pi runs at
2.35 (#168).  The loader filters by ELF machine so nothing failed at runtime,
which is exactly why the extra file sat there unnoticed.

The layout this produces is the one ``native_emulibrary.library_candidates()``
already searches, on both CPUs: the core under ``native/linux-<machine>/`` and
a flat copy of the same file under ``native/``.  Both are the payload's own
architecture; the foreign one is not shipped at all.

Run from the repository root (the PyInstaller spec imports this):

    python -m packaging.native_stage --list     # what this host would stage
"""

from __future__ import annotations

import os
import platform
import struct
import sys
from pathlib import Path

CORE_SUFFIXES = (".so", ".dylib", ".dll")

#: ``e_machine`` per ``platform.machine()``, from ``/usr/include/elf.h``.  Kept
#: beside the staging rule rather than imported from ``rommarcade`` so the spec
#: can read it before the package is on the path.
ELF_MACHINES: dict[str, int] = {
    "x86_64": 0x3E,
    "amd64": 0x3E,
    "aarch64": 0xB7,
    "arm64": 0xB7,
    "arm": 0x28,
    "armv7l": 0x28,
    "i386": 0x03,
    "i686": 0x03,
    "riscv64": 0xF3,
}

ELF_PLATFORM_PREFIXES = ("linux", "freebsd", "openbsd", "netbsd", "dragonfly")


def elf_machine(path: str | os.PathLike[str]) -> int | None:
    """The ``e_machine`` in this file's ELF header, or None when it is not ELF."""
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


def target_machine(machine: str | None = None) -> str:
    """The machine this build is for, normalised the way ``platform.machine()`` spells it."""
    value = (machine or platform.machine() or "").strip().lower()
    if value in {"amd64", "x64"}:
        return "x86_64"
    if value in {"arm64", "aarch64_be"}:
        return "aarch64"
    return value


def arch_directory(machine: str | None = None, *, plat: str | None = None) -> str:
    """The per-architecture core directory, e.g. ``linux-aarch64``."""
    plat = plat or sys.platform
    return f"{plat}-{target_machine(machine) or 'unknown'}"


def stage_entries(
    native_dir: str | os.PathLike[str],
    *,
    machine: str | None = None,
    plat: str | None = None,
) -> list[tuple[str, str]]:
    """``(source, destination)`` pairs for the bundle's ``rommarcade/native``.

    Non-library files (the EmuLibrary catalogue) keep their tree shape.  The
    core for this machine is staged twice, under ``native/`` and under
    ``native/linux-<machine>/``; a core for any other machine is not staged.
    """
    root = Path(native_dir)
    if not root.is_dir():
        return []
    plat = plat or sys.platform
    wanted = ELF_MACHINES.get(target_machine(machine))
    arch_dir = arch_directory(machine, plat=plat)
    is_elf_platform = plat.startswith(ELF_PLATFORM_PREFIXES)

    entries: list[tuple[str, str]] = []
    for dirpath, _dirnames, filenames in os.walk(root):
        relative = os.path.relpath(dirpath, root)
        for name in sorted(filenames):
            source = os.path.join(dirpath, name)
            destination = "rommarcade/native"
            if relative != os.curdir:
                destination = f"{destination}/{relative.replace(os.sep, '/')}"
            if not name.endswith(CORE_SUFFIXES):
                entries.append((source, destination))
                continue
            found = elf_machine(source)
            if found is None or not is_elf_platform or wanted is None:
                # A PE or Mach-O core, or a host we cannot classify: the one
                # library in the tree for this platform, staged as it lies.
                entries.append((source, destination))
                continue
            if found != wanted:
                # The other CPU's core: the loader would refuse it here, so it
                # is not this payload's file to carry.
                continue
            entries.append((source, "rommarcade/native"))
            entries.append((source, f"rommarcade/native/{arch_dir}"))
    return entries


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    root = Path(__file__).resolve().parent.parent / "rommarcade" / "native"
    entries = stage_entries(root)
    if "--list" not in argv:
        print(f"{len(entries)} entries from {root}; pass --list to see them")
        return 0
    for source, destination in entries:
        print(f"{os.path.relpath(source, root):40} -> {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
