#!/usr/bin/env python3
"""Prove the built Windows desktop window is frameless when configured (#529).

Runs on a windows-2022 runner against dist/RomMArcade/RomMArcade.exe.  Launches
the app twice in throwaway homes and reads GWL_STYLE of the process's visible
top-level window through user32:

* `web.window.frameless = true` must have no WS_CAPTION;
* `web.window.frameless = false` is the positive control and must have it.

A probe that finds no window fails; a style read that ignores the flag fails on
the control run, so the green cell cannot be a missing-window accident.
"""

from __future__ import annotations

import ctypes
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes

GWL_STYLE = -16
WS_CAPTION = 0x00C00000


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


def _load_user32() -> "ctypes.WinDLL":
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [user32.EnumWindowsProc, wintypes.LPARAM]
    user32.EnumWindows.restype = wintypes.BOOL
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowLongW.restype = ctypes.c_long
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
    user32.GetWindowRect.restype = wintypes.BOOL
    return user32


def visible_windows(user32, pid: int) -> list[int]:
    found: list[int] = []

    def callback(hwnd, _lparam):
        owner = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(hwnd):
            found.append(int(hwnd))
        return True

    callback_ref = user32.EnumWindowsProc(callback)
    user32.EnumWindows(callback_ref, 0)
    return found


def area(user32, hwnd: int) -> int:
    rect = RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return 0
    return max(0, rect.right - rect.left) * max(0, rect.bottom - rect.top)


def run_case(exe: str, window: dict, expect_caption: bool, label: str, user32) -> None:
    home = tempfile.mkdtemp(prefix=f"rommarcade-window-{label}-")
    try:
        os.makedirs(home, exist_ok=True)
        with open(os.path.join(home, "config.json"), "w", encoding="utf-8") as handle:
            json.dump({"version": 2, "web": {"window": window}}, handle)
        env = os.environ.copy()
        env["ROMARCADE_HOME"] = home
        env.pop("ROMARCADE_WINDOW_EXPERIMENT", None)
        proc = subprocess.Popen(
            [exe, "app", "--no-reuse", "--port", "0"],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        try:
            deadline = time.monotonic() + 45.0
            hwnd = 0
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    output = (proc.stdout.read() if proc.stdout else "")[:2000]
                    raise AssertionError(
                        f"{label}: app exited with {proc.returncode} before a window appeared:\n{output}"
                    )
                windows = visible_windows(user32, proc.pid)
                if windows:
                    hwnd = max(windows, key=lambda handle: area(user32, handle))
                    break
                time.sleep(0.25)
            if not hwnd:
                raise AssertionError(
                    f"{label}: no visible top-level window for pid {proc.pid} within 45 s"
                )
            style = int(user32.GetWindowLongW(hwnd, GWL_STYLE)) & 0xFFFFFFFF
            has_caption = bool(style & WS_CAPTION)
            print(
                f"{label}: hwnd=0x{hwnd:x} style=0x{style:08x} "
                f"WS_CAPTION={'present' if has_caption else 'absent'}",
                flush=True,
            )
            if has_caption != expect_caption:
                raise AssertionError(
                    f"{label}: expected WS_CAPTION {'present' if expect_caption else 'absent'}, "
                    f"got style 0x{style:08x}"
                )
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=10)
    finally:
        shutil.rmtree(home, ignore_errors=True)


def main(argv: list[str]) -> int:
    if os.name != "nt":
        print("window_style.py is a Windows check", file=sys.stderr)
        return 2
    exe = os.path.abspath(argv[1] if len(argv) > 1 else r"dist\RomMArcade\RomMArcade.exe")
    if not os.path.exists(exe):
        print(f"missing built app: {exe}", file=sys.stderr)
        return 2
    user32 = _load_user32()
    # Subject: a fresh config with no frameless key, which is what a Windows
    # home upgrading from the old release has.  Control: explicit false.
    run_case(exe, {}, False, "default-frameless", user32)
    run_case(exe, {"frameless": False}, True, "framed-control", user32)
    print("Windows window style matches the frameless config")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
