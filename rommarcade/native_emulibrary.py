"""ctypes binding for the native EmuLibrary shared library.

The C++ core is the cross-platform implementation.  This module is deliberately
small: it loads the shared library, passes JSON strings through the stable C
ABI, and returns ordinary Python dictionaries to RomMArcade's adapter.
"""

from __future__ import annotations

import ctypes
import json
import os
import platform
import struct
import sys
from pathlib import Path
from typing import Any


class NativeLibraryError(RuntimeError):
    pass


#: The ``e_machine`` value a host needs, keyed by what ``platform.machine()``
#: reports on it.  A core is built for one CPU, so a file that does not carry
#: the value for the machine we are running on cannot be loaded here: on a Pi
#: the x86-64 core is a wrong install, not a fault to report as a crash.
_ELF_MACHINES: dict[str, int] = {
    "x86_64": 0x3E,   # EM_X86_64
    "amd64": 0x3E,
    "x64": 0x3E,
    "aarch64": 0xB7,  # EM_AARCH64
    "aarch64_be": 0xB7,
    "arm64": 0xB7,
    "arm": 0x28,      # EM_ARM
    "armv6l": 0x28,
    "armv7l": 0x28,
    "armv8l": 0x28,
    "i386": 0x03,     # EM_386
    "i486": 0x03,
    "i586": 0x03,
    "i686": 0x03,
    "x86": 0x03,
    "ppc64": 0x15,    # EM_PPC64
    "ppc64le": 0x15,
    "s390x": 0x16,    # EM_S390
    "riscv64": 0xF3,  # EM_RISCV
    "loongarch64": 0x102,  # EM_LOONGARCH
}

#: sys.platform prefixes whose shared objects are ELF.  Mach-O and PE are not,
#: and there the arch check has nothing to read, so those hosts keep the plain
#: "first file with the right name wins" behaviour.
_ELF_PLATFORM_PREFIXES = ("linux", "freebsd", "openbsd", "netbsd", "dragonfly", "sunos")

#: ``e_machine`` sits at byte 18 of the 20-byte ELF ident plus e_type.
_ELF_HEADER_SIZE = 20
_ELF_MACHINE_OFFSET = 18


def _library_names() -> list[str]:
    if sys.platform.startswith("win"):
        return ["emulibrary.dll"]
    if sys.platform == "darwin":
        return ["libemulibrary.dylib"]
    return ["libemulibrary.so"]


def current_machine() -> str:
    """The running CPU as ``platform.machine()`` reports it, lowercased."""
    return platform.machine().strip().lower()


def is_elf_platform() -> bool:
    return sys.platform.startswith(_ELF_PLATFORM_PREFIXES)


def expected_elf_machine() -> int | None:
    """The ``e_machine`` this host loads, or None when the CPU is not known."""
    return _ELF_MACHINES.get(current_machine())


def arch_directory() -> str:
    """The per-architecture core directory, e.g. ``linux-aarch64``.

    A release that ships more than one CPU puts each build under its own
    directory so the arm64 artifact never picks up the x86-64 file beside it.
    """
    return f"{sys.platform}-{current_machine() or 'unknown'}"


def elf_machine(path: str | Path) -> int | None:
    """Return the ``e_machine`` in ``path``'s ELF header, or None.

    None covers every case a scan has to survive: a file that is not ELF, a
    header cut short, a mode that cannot be read.  This never raises, because
    one bad candidate must not stop the search.
    """
    try:
        with open(path, "rb") as handle:
            header = handle.read(_ELF_HEADER_SIZE)
    except OSError:
        return None
    if len(header) < _ELF_HEADER_SIZE or header[:4] != b"\x7fELF":
        return None
    # EI_DATA at byte 5 says which byte order e_machine is written in.
    if header[5] == 1:      # ELFDATA2LSB
        byte_order = "<"
    elif header[5] == 2:    # ELFDATA2MSB
        byte_order = ">"
    else:
        return None
    return struct.unpack_from(byte_order + "H", header, _ELF_MACHINE_OFFSET)[0]


def is_loadable_here(path: str | Path) -> bool:
    """False when an ELF candidate was built for another CPU.

    Anything that is not a readable ELF file is a candidate we cannot load
    either, so it is refused for the same reason.  Hosts without ELF, and
    hosts whose CPU is not in the table, get the pre-existing answer: yes.
    """
    if not is_elf_platform():
        return True
    expected = expected_elf_machine()
    if expected is None:
        return True
    return elf_machine(path) == expected


def library_candidates() -> list[Path]:
    """Every path the loader will try, in order.

    The per-architecture directory comes before the flat paths, and both are
    searched under every base a development checkout or an install may use.
    """
    explicit = os.environ.get("EMULIBRARY_NATIVE_LIB", "").strip()
    here = Path(__file__).resolve()
    bases = [
        here.parent / "native",
        here.parent.parent / "native",
        here.parent.parent / "build",
        here.parent.parent / "build" / "Release",
        here.parent.parent.parent / "build",
    ]
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit).expanduser())
    arch = arch_directory()
    for name in _library_names():
        candidates.extend(base / arch / name for base in bases)
        candidates.append(Path.home() / ".local" / "lib" / arch / name)
        candidates.append(Path("/usr/local/lib") / arch / name)
        candidates.extend(base / name for base in bases)
        candidates.append(Path.home() / ".local" / "lib" / name)
        candidates.append(Path("/usr/local/lib") / name)
    ordered: list[Path] = []
    seen: set[str] = set()
    for candidate in candidates:
        key = str(candidate)
        if key not in seen:
            seen.add(key)
            ordered.append(candidate)
    return ordered


def find_library() -> Path | None:
    """The first core this host can actually load, or None.

    A core for another architecture is skipped rather than returned: the
    caller would only fail to dlopen it.
    """
    for candidate in library_candidates():
        if candidate.is_file() and is_loadable_here(candidate):
            return candidate
    return None


def find_data_dir() -> Path | None:
    explicit = os.environ.get("EMULIBRARY_DATA_DIR", "").strip()
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit).expanduser())
    here = Path(__file__).resolve()
    candidates.extend([
        here.parent / "native" / "data",
        here.parent.parent / "native" / "data",
        here.parent.parent / "data",
        here.parent.parent / "emulibrary" / "data",
        Path.home() / ".local" / "share" / "emulibrary" / "data",
    ])
    for candidate in candidates:
        if (candidate / "catalog.json").is_file():
            return candidate
    return None


class NativeLibrary:
    def __init__(self, path: str | Path | None = None, config: dict[str, Any] | None = None):
        self.path = Path(path).expanduser().resolve() if path else find_library()
        if self.path is None:
            raise NativeLibraryError("native EmuLibrary library was not found")
        self._lib = ctypes.CDLL(str(self.path))
        self._configure()
        payload = dict(config or {})
        data_dir = payload.pop("data_dir", None) or find_data_dir()
        if data_dir is not None:
            payload.setdefault("data_dir", str(data_dir))
        self._handle = self._lib.emulibrary_create(json.dumps(payload).encode("utf-8"))
        if not self._handle:
            message = self._lib.emulibrary_last_error()
            raise NativeLibraryError(message.decode("utf-8", "replace") if message else "native create failed")

    def _configure(self) -> None:
        self._lib.emulibrary_abi_version.restype = ctypes.c_int
        self._lib.emulibrary_version.restype = ctypes.c_char_p
        self._lib.emulibrary_create.argtypes = [ctypes.c_char_p]
        self._lib.emulibrary_create.restype = ctypes.c_void_p
        self._lib.emulibrary_destroy.argtypes = [ctypes.c_void_p]
        self._lib.emulibrary_destroy.restype = None
        self._lib.emulibrary_call.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p]
        self._lib.emulibrary_call.restype = ctypes.c_void_p
        self._lib.emulibrary_free_string.argtypes = [ctypes.c_void_p]
        self._lib.emulibrary_last_error.restype = ctypes.c_char_p

    @property
    def version(self) -> str:
        value = self._lib.emulibrary_version()
        return value.decode("utf-8", "replace") if value else ""

    def call(self, method: str, payload: dict[str, Any] | None = None) -> Any:
        if not self._handle:
            raise NativeLibraryError("native EmuLibrary handle is closed")
        raw = self._lib.emulibrary_call(
            self._handle,
            method.encode("utf-8"),
            json.dumps(payload or {}).encode("utf-8"),
        )
        if not raw:
            raise NativeLibraryError("native EmuLibrary returned no payload")
        try:
            text = ctypes.cast(raw, ctypes.c_char_p).value or b"{}"
        finally:
            self._lib.emulibrary_free_string(raw)
        result = json.loads(text.decode("utf-8"))
        if not result.get("ok"):
            error = result.get("error") or {}
            raise NativeLibraryError(error.get("message") or f"{method} failed")
        return result.get("data")

    def close(self) -> None:
        handle, self._handle = getattr(self, "_handle", None), None
        if handle:
            self._lib.emulibrary_destroy(handle)

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()
