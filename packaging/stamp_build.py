"""Write the build stamp CI freezes into the packaged app.

Run before PyInstaller (`packaging/build_desktop.py`) on every packaging job.
The commit comes from the checkout CI just made, so on a `v*` tag it is the
tagged commit and on a dispatch it is whatever was dispatched.  A source
checkout never runs this and keeps the committed empty default, so a local
`--version` stays `RomMArcade 0.19.1` with no parentheses.
"""

from __future__ import annotations

import pathlib
import subprocess
import sys


def main() -> int:
    root = pathlib.Path(__file__).resolve().parent.parent
    if len(sys.argv) > 1:
        sha = sys.argv[1].strip()
    else:
        try:
            sha = subprocess.check_output(
                ["git", "rev-parse", "--short", "HEAD"], cwd=root, text=True, timeout=30
            ).strip()
        except (OSError, subprocess.SubprocessError) as exc:
            print(f"stamp_build: could not read the commit: {exc}", file=sys.stderr)
            return 1
    if not sha:
        print("stamp_build: no commit to stamp", file=sys.stderr)
        return 1
    target = root / "rommarcade" / "_build.py"
    target.write_text(
        '"""Build stamp, written by packaging/stamp_build.py in CI. Do not commit a value."""\n\n'
        f'COMMIT = "{sha}"\n',
        encoding="utf-8",
    )
    print(f"stamp_build: {target.relative_to(root)} -> {sha}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
