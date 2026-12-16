"""PyInstaller entry point for the headless sidecar payload.

The sidecar is the same Python service as the desktop app minus the window:
`rommarcade sidecar` must be the command this binary runs, whatever arguments
the Tauri shell passes after it.
"""

from __future__ import annotations

import sys

from rommarcade.__main__ import main


if __name__ == "__main__":
    raise SystemExit(main(["sidecar", *sys.argv[1:]]))
