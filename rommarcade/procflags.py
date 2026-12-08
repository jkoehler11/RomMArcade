"""Windows: no subprocess of this app may open a console window.

A GUI process has no console of its own, so every console child -- `winget
--version`, `sudo --version`, `winget upgrade`, `tar -tf`, PowerShell display
probes, the `cmd /c` relaunch after an update -- is given a brand-new console.
Windows 11 hands those to the default terminal application, so the child's
window appears on screen and steals focus; the tool detection runs on a timer,
which made it a steady stream of Terminal windows over the app.

Three ways a site can ask for a window are covered here:

* probes that just call ``subprocess.run``: the default below applies;
* launches that already pass ``creationflags`` (an emulator's
  ``DETACHED_PROCESS``): their flags win, so the window they ask for is kept;
* anything that needs a visible console (none of this app's children do).

``install_quiet_defaults`` is called from the package ``__init__`` so every
entry point (``rommarcade``, ``python -m rommarcade``, the frozen executable,
the test fixtures) gets the same behaviour.
"""
from __future__ import annotations

import subprocess
import sys
from typing import Any

# CreateProcess: "The process is a console application that is being run
# without a console window."
CREATE_NO_WINDOW = 0x08000000
# A caller asking for a detached child has already decided it wants no console.
DETACHED_PROCESS = 0x00000008


def quiet_spawn() -> dict[str, Any]:
    """Keyword arguments for ``subprocess`` that keep a child out of sight."""
    if sys.platform != "win32":
        return {}
    startupinfo = subprocess.STARTUPINFO()
    startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startupinfo.wShowWindow = subprocess.SW_HIDE
    return {"creationflags": CREATE_NO_WINDOW, "startupinfo": startupinfo}


def merge_flags(creationflags: int | None, startupinfo: Any = None) -> dict[str, Any]:
    """What a spawn site's own flags become once this default is applied.

    Kept separate from the patch below so the rule can be tested off Windows:
    a detached child keeps its flags, anything else is made windowless.
    """
    flags = int(creationflags or 0)
    if flags & DETACHED_PROCESS:
        return {"creationflags": flags, "startupinfo": startupinfo}
    hidden = quiet_spawn()
    if not hidden:
        return {"creationflags": flags, "startupinfo": startupinfo}
    return {
        "creationflags": flags | int(hidden["creationflags"]),
        "startupinfo": startupinfo if startupinfo is not None else hidden["startupinfo"],
    }


def install_quiet_defaults() -> None:
    """Default every subprocess to ``CREATE_NO_WINDOW`` on Windows."""
    if sys.platform != "win32":
        return
    original_init = subprocess.Popen.__init__
    if getattr(original_init, "_rommarcade_quiet", False):
        return

    def quiet_init(self: subprocess.Popen, *args: Any, **kwargs: Any) -> None:
        merged = merge_flags(kwargs.get("creationflags"), kwargs.get("startupinfo"))
        kwargs["creationflags"] = merged["creationflags"]
        kwargs.setdefault("startupinfo", merged["startupinfo"])
        original_init(self, *args, **kwargs)

    quiet_init._rommarcade_quiet = True  # type: ignore[attr-defined]
    subprocess.Popen.__init__ = quiet_init  # type: ignore[method-assign]
