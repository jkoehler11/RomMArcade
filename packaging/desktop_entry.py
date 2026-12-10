"""PyInstaller entry point for the RomMArcade desktop app."""

from __future__ import annotations

import sys

from rommarcade.__main__ import main

#: Flags the top-level parser answers itself, before any subcommand exists.
GLOBAL_FLAGS = ("-h", "--help", "--version")


def entry_argv(raw: list[str]) -> list[str]:
    """What the window should be told, given the arguments the binary got.

    A bare launch means `app`, including flags (`--port 9000`, `--debug`) that
    belong to it.  A command name (`version`, `status`, `serve`) or a global
    flag must reach the parser untouched: prefixing "app" to `--version` made
    the packaged binary answer "unrecognized arguments" to the one question
    every bug report needs (#44).  `main()` already parses correctly; this is
    only the decision the frozen entry has to make before calling it.
    """
    if not raw:
        return ["app"]
    first = raw[0]
    if first in GLOBAL_FLAGS or not first.startswith("-"):
        return list(raw)
    return ["app", *raw]


if __name__ == "__main__":
    raise SystemExit(main(entry_argv(sys.argv[1:])))
