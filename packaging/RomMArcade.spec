# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller recipe for the RomMArcade desktop shell.

Run from the repository root with:
    python packaging/build_desktop.py
"""

import os
import sys

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
ENTRY = os.path.join(ROOT, "packaging", "desktop_entry.py")
ICON_ICO = os.path.join(ROOT, "packaging", "rommarcade.ico")
ICON_ICNS = os.path.join(ROOT, "packaging", "rommarcade.icns")

native_dir = os.path.join(ROOT, "rommarcade", "native")
datas = collect_data_files(
    "rommarcade",
    includes=[
        "web/*",
        "web/assets/*",
        # The list of machines hi2txt describes: names only, so a game page can
        # offer the Highscores tab before the tool is installed.
        "data/*",
    ],
)
hiddenimports = collect_submodules("webview")
# EmuLibrary is the default provider and a required dependency.  A build that
# silently omitted it would ship an app that cannot launch anything, so fail the build instead.
import emulibrary  # noqa: F401

datas += collect_data_files("emulibrary", includes=["data/*.json"])
hiddenimports += collect_submodules("emulibrary.core")
if os.path.isdir(native_dir):
    for entry in sorted(os.listdir(native_dir)):
        path = os.path.join(native_dir, entry)
        if os.path.isfile(path) and not entry.endswith((".so", ".dylib", ".dll")):
            datas.append((path, "rommarcade/native"))
excludes = ["tkinter", "unittest", "tests"]
if sys.platform.startswith("linux"):
    hiddenimports += [
        "gi",
        "gi.repository.Gtk",
        "gi.repository.Gdk",
        "gi.repository.GLib",
        "gi.repository.Gio",
        "gi.repository.WebKit2",
    ]
    # The tested Linux backend is GTK WebKit.  Do not drag a second GUI
    # toolkit (and hundreds of megabytes) into the bundle because it happens
    # to be installed on the build machine.
    excludes += ["PyQt5", "PyQt6", "PySide2", "PySide6", "qtpy"]

native_binaries = []
if os.path.isdir(native_dir):
    for entry in sorted(os.listdir(native_dir)):
        path = os.path.join(native_dir, entry)
        if os.path.isfile(path) and entry.endswith((".so", ".dylib", ".dll")):
            native_binaries.append((path, "rommarcade/native"))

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

if sys.platform.startswith("linux"):
    # GTK's full Adwaita icon set and every locale are megabytes of data the
    # app never shows (its icons are inline SVG).  Keep the bundle lean.
    a.datas = [
        entry
        for entry in a.datas
        if not entry[0].startswith(("share/icons/", "share/locale/"))
    ]

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="RomMArcade",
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
    name="RomMArcade",
)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="RomMArcade.app",
        icon=ICON_ICNS,
        bundle_identifier="org.koehlerkilleen.rommarcade",
        info_plist={
            "NSHighResolutionCapable": True,
            "NSRequiresAquaSystemAppearance": False,
        },
    )
