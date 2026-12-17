# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller recipe for the headless sidecar payload (Tauri build).

This is the service the Tauri shell spawns, not a desktop app: it has no
pywebview, no PyGObject and no GTK/WebKit hidden imports.  The shell brings the
webview; this payload only needs Python, the RomM service and EmuLibrary.

The payload is a onedir tree under ``dist/sidecar/RomMArcadeSidecar/`` and
ships inside both Tauri installers as the ``sidecar/`` resource directory.
"""

import os
import sys

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
ENTRY = os.path.join(ROOT, "packaging", "sidecar_entry.py")
ICON_ICO = os.path.join(ROOT, "packaging", "rommarcade.ico")

native_dir = os.path.join(ROOT, "rommarcade", "native")

# Same staged native cores as the desktop payload: one CPU's core under
# `native/` so the target machine never loads the other architecture's file.
sys.path.insert(0, ROOT)
from rommarcade.native_staging import stage_entries  # noqa: E402

native_files = stage_entries(native_dir) if os.path.isdir(native_dir) else []
datas = collect_data_files(
    "rommarcade",
    includes=[
        "web/*",
        "web/assets/*",
        "data/*",
    ],
)

# EmuLibrary is a required dependency; a build that silently omitted it would
# ship a sidecar that cannot launch anything.
import emulibrary  # noqa: F401

datas += collect_data_files("emulibrary", includes=["data/*.json"])
# TLS trust store: the frozen OpenSSL ships no CA bundle, so `tls.py` builds
# every context from certifi's cacert.pem (#505).
datas += collect_data_files("certifi")
hiddenimports = collect_submodules("emulibrary.core")
datas += [
    (path, destination)
    for path, destination in native_files
    if not path.endswith((".so", ".dylib", ".dll"))
]
native_binaries = [
    (path, destination)
    for path, destination in native_files
    if path.endswith((".so", ".dylib", ".dll"))
]

# No GUI stack in the sidecar: the Tauri shell owns the webview on both
# platforms.  `webview` is only imported lazily by the desktop command, but
# exclude it explicitly so a stray import cannot pull GTK/WebKit back in.
excludes = [
    "tkinter",
    "unittest",
    "tests",
    "webview",
    "gi",
    "gi.repository",
    "PyQt5",
    "PyQt6",
    "PySide2",
    "PySide6",
    "qtpy",
]

a = Analysis(
    [ENTRY],
    pathex=[ROOT],
    binaries=native_binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="RomMArcadeSidecar",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=ICON_ICO if sys.platform == "win32" else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="RomMArcadeSidecar",
)
