#!/usr/bin/env python3
"""Check that the sidecar payload carries no GTK/WebKit/gi/webview.

The Tauri shell brings the webview; the sidecar is Python + the service +
EmuLibrary only.  This reads the built payload's file names (not the spec) so a
stray hidden import shows up as a failed gate rather than a bigger installer.

Usage: python packaging/ci/sidecar_slim.py <payload-dir>

Exit 0 = slim, exit 1 = forbidden entries found (listed), exit 2 = payload dir
or sidecar binary missing.
"""

from __future__ import annotations

import os
import sys

FORBIDDEN_PREFIXES = (
    "libgtk-",
    "libgdk-",
    "libwebkit2gtk",
    "libjavascriptcoregtk",
    "libgirepository",
    "libsoup-",
)
FORBIDDEN_NAMES = {"gi", "gi_typelibs", "webview", "pywebview", "pygobject", "PyGObject"}


def forbidden_entries(root: str) -> list[str]:
    bad: list[str] = []
    for current, dirs, files in os.walk(root):
        for name in list(dirs) + files:
            lowered = name.lower()
            if lowered in FORBIDDEN_NAMES or name in FORBIDDEN_NAMES or lowered.startswith(FORBIDDEN_PREFIXES):
                bad.append(os.path.relpath(os.path.join(current, name), root))
        # Do not descend into a directory already reported as forbidden.
        dirs[:] = [d for d in dirs if d.lower() not in FORBIDDEN_NAMES]
    return sorted(bad)


def has_binary(root: str) -> bool:
    return any(
        os.path.isfile(os.path.join(root, name)) and (name == "RomMArcadeSidecar" or name == "RomMArcadeSidecar.exe")
        for name in os.listdir(root)
    )


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    root = argv[1]
    if not os.path.isdir(root) or not has_binary(root):
        print(f"sidecar payload missing: {root} has no RomMArcadeSidecar binary", file=sys.stderr)
        return 2
    bad = forbidden_entries(root)
    if bad:
        print("sidecar payload carries GUI/webview entries:", file=sys.stderr)
        for entry in bad:
            print(f"  {entry}", file=sys.stderr)
        return 1
    count = sum(len(files) for _, _, files in os.walk(root))
    print(f"sidecar payload is slim ({count} files, no GTK/WebKit/gi/webview)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
