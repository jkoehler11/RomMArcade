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


def native_entries(root):
    """Every file under ``rommarcade/native``, as (source, destination) pairs.

    The core is committed once per CPU under ``native/<platform>-<machine>/``,
    so the walk has to recurse: a flat ``listdir`` dropped the whole
    per-architecture directory from the bundle, and the arm64 AppImage shipped
    without a core. The destination keeps the directory's shape, and this spec
    does not filter by architecture -- it carries every core it is given and
    the loader picks the one whose ELF machine matches the host, which is what
    lets one spec recipe build both artifacts.
    """
    entries = []
    for dirpath, _dirnames, filenames in os.walk(root):
        relative = os.path.relpath(dirpath, root)
        destination = "rommarcade/native"
        if relative != os.curdir:
            destination = destination + "/" + relative.replace(os.sep, "/")
        for entry in sorted(filenames):
            entries.append((os.path.join(dirpath, entry), destination))
    return entries


native_files = native_entries(native_dir) if os.path.isdir(native_dir) else []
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
# The JSON catalogue and friends, at whatever depth the tree puts them. The
# shared libraries are binaries and are handed to Analysis below instead.
datas += [
    (path, destination)
    for path, destination in native_files
    if not path.endswith((".so", ".dylib", ".dll"))
]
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

native_binaries = [
    (path, destination)
    for path, destination in native_files
    if path.endswith((".so", ".dylib", ".dll"))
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
