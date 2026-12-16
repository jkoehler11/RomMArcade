#!/usr/bin/env python3
"""Build the headless sidecar payload for the Tauri installers.

Output: ``dist/sidecar/RomMArcadeSidecar/RomMArcadeSidecar[.exe]`` (PyInstaller
onedir).  Tauri copies that directory into the bundle as ``resources/sidecar/``.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys

#: Where the Tauri bundle reads its `sidecar/` resource.  The directory is
#: tracked with a .gitkeep so cargo build/clippy/test validate the resource
#: path even when no payload has been built; the build product itself is
#: gitignored.
STAGE = os.path.join("src-tauri", "resources", "sidecar")


def stage_payload(root: str, built: str) -> None:
    """Replace the staged payload with ``built``'s entries, keeping .gitkeep."""
    target = os.path.join(root, STAGE)
    os.makedirs(target, exist_ok=True)
    for name in os.listdir(target):
        if name == ".gitkeep":
            continue
        path = os.path.join(target, name)
        if os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path)
        else:
            os.unlink(path)
    for name in os.listdir(built):
        src = os.path.join(built, name)
        dst = os.path.join(target, name)
        if os.path.isdir(src) and not os.path.islink(src):
            shutil.copytree(src, dst, symlinks=True)
        else:
            shutil.copy2(src, dst)


def main() -> int:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if importlib.util.find_spec("PyInstaller") is None:
        print("PyInstaller is missing. Install the build extra:", file=sys.stderr)
        print('  python3 -m pip install -e ".[build]"', file=sys.stderr)
        return 2
    spec = os.path.join(root, "packaging", "Sidecar.spec")
    command = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--distpath",
        os.path.join(root, "dist", "sidecar"),
        "--workpath",
        os.path.join(root, "build", "sidecar"),
        spec,
    ]
    print(" ".join(command))
    result = subprocess.run(command, cwd=root)
    if result.returncode:
        return result.returncode
    name = "RomMArcadeSidecar.exe" if sys.platform == "win32" else "RomMArcadeSidecar"
    built = os.path.join(root, "dist", "sidecar", "RomMArcadeSidecar")
    if not os.path.isfile(os.path.join(built, name)):
        print(f"PyInstaller did not produce {built}/{name}", file=sys.stderr)
        return 1
    stage_payload(root, built)
    print(f"Built dist/sidecar/RomMArcadeSidecar/{name}")
    print(f"Staged {STAGE}/ for the Tauri bundle")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
