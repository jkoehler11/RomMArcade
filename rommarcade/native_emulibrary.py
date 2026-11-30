"""ctypes binding for the native EmuLibrary shared library.

The C++ core is the cross-platform implementation.  This module is deliberately
small: it loads the shared library, passes JSON strings through the stable C
ABI, and returns ordinary Python dictionaries to RomMArcade's adapter.
"""

from __future__ import annotations

import ctypes
import json
import os
import sys
from pathlib import Path
from typing import Any


class NativeLibraryError(RuntimeError):
    pass


def _library_names() -> list[str]:
    if sys.platform.startswith("win"):
        return ["emulibrary.dll"]
    if sys.platform == "darwin":
        return ["libemulibrary.dylib"]
    return ["libemulibrary.so"]


def find_library() -> Path | None:
    explicit = os.environ.get("EMULIBRARY_NATIVE_LIB", "").strip()
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit).expanduser())
    here = Path(__file__).resolve()
    for name in _library_names():
        candidates.extend([
            here.parent / "native" / name,
            here.parent.parent / "native" / name,
            here.parent.parent / "build" / name,
            here.parent.parent / "build" / "Release" / name,
            here.parent.parent.parent / "build" / name,
            Path.home() / ".local" / "lib" / name,
            Path("/usr/local/lib") / name,
        ])
    for candidate in candidates:
        if candidate.is_file():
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
