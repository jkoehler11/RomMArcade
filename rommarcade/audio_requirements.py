"""Whether the Linux desktop webview has the GStreamer plugins it needs.

The Linux desktop window draws the page in WebKitGTK, and WebKitGTK has no
audio stack of its own: it builds every playback pipeline out of the host's
GStreamer plugins.  The audio sink comes from the "good" plugin set
(``autoaudiosink``); when that package is missing WebKitGTK logs
``GStreamer element autoaudiosink not found`` and wedges the whole window when
a page calls ``audio.play()`` instead of failing the play.  So the service
checks the elements the Jukebox's formats rely on, maps missing ones to the
distribution package that supplies them, and the page keeps Play disabled
until the check is clean.

Only the Linux desktop shell asks for this check.  A browser on the same
machine has its own audio stack, and macOS and Windows webviews bundle their
codecs.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
import time
from typing import Any

# Elements every Jukebox format needs, with the package family that ships
# them.  Families are ordered the way a package list should read.
ELEMENT_REQUIREMENTS: tuple[tuple[str, str], ...] = (
    # Pipeline core: playbin, decodebin, appsrc and appsink.  All in base.
    ("playbin", "base"),
    ("decodebin", "base"),
    ("appsrc", "base"),
    ("appsink", "base"),
    # Audio output and the parsers for MP3, FLAC, WAV and M4A.  All in good;
    # autoaudiosink is the one whose absence locks WebKitGTK up.
    ("autoaudiosink", "good"),
    ("mpegaudioparse", "good"),
    ("id3demux", "good"),
    ("flacparse", "good"),
    ("wavparse", "good"),
    ("qtdemux", "good"),
    # Ogg Vorbis and Opus live in base.
    ("vorbisdec", "base"),
    ("opusdec", "base"),
)

# Decoders are alternatives: any one in the group is enough.  A missing group
# asks for the family that usually supplies a working decoder; the UI's copy
# only ever names the package to install.
DECODER_GROUPS: tuple[tuple[str, tuple[str, ...], str], ...] = (
    ("MP3 decoder", ("avdec_mp3", "mpg123audiodec", "mad"), "libav"),
    ("AAC decoder", ("avdec_aac", "faad", "fdkaacdec"), "libav"),
    ("FLAC decoder", ("avdec_flac", "flacdec"), "good"),
)

FAMILY_ORDER = ("base", "good", "libav")

# Distro package names per family, keyed by the package manager found on the
# host.  An unknown manager gets the descriptive name and no install command.
PACKAGE_NAMES: dict[str, dict[str, str]] = {
    "pacman": {"base": "gst-plugins-base", "good": "gst-plugins-good", "libav": "gst-libav"},
    "apt-get": {
        "base": "gstreamer1.0-plugins-base",
        "good": "gstreamer1.0-plugins-good",
        "libav": "gstreamer1.0-libav",
    },
    "dnf": {
        "base": "gstreamer1-plugins-base",
        "good": "gstreamer1-plugins-good",
        "libav": "gstreamer1-libav",
    },
    "zypper": {
        "base": "gstreamer-plugins-base",
        "good": "gstreamer-plugins-good",
        "libav": "gstreamer-libav",
    },
    "apk": {"base": "gst-plugins-base", "good": "gst-plugins-good", "libav": "gst-libav"},
}

GENERIC_NAMES = {
    "base": "GStreamer base plugins",
    "good": "GStreamer good plugins",
    "libav": "GStreamer libav plugins",
}

# Commands keyed by manager, with `{packages}` standing in for the list.
INSTALL_COMMANDS = {
    "pacman": "sudo pacman -S --needed {packages}",
    "apt-get": "sudo apt install {packages}",
    "dnf": "sudo dnf install {packages}",
    "zypper": "sudo zypper install {packages}",
    "apk": "sudo apk add {packages}",
}

MANAGER_ORDER = ("pacman", "apt-get", "dnf", "zypper", "apk")

# The host's default plugin directories; used only when no plugin search path
# variable is set, because a set `GST_PLUGIN_SYSTEM_PATH[_1_0]` replaces them.
DEFAULT_PLUGIN_ROOTS = (
    "/usr/lib/gstreamer-1.0",
    "/usr/lib64/gstreamer-1.0",
    "/usr/lib/x86_64-linux-gnu/gstreamer-1.0",
    "/usr/lib/aarch64-linux-gnu/gstreamer-1.0",
    "/usr/local/lib/gstreamer-1.0",
)
GST_PLUGIN_PATH_VARS = ("GST_PLUGIN_SYSTEM_PATH_1_0", "GST_PLUGIN_SYSTEM_PATH")
GST_CORE_LIBRARY = "libgstreamer-1.0.so.0"

TTL_SECONDS = 15.0

_lock = threading.Lock()
_cached: dict[str, Any] | None = None
_cached_at = 0.0


def _clean_env() -> dict[str, str]:
    """The host's environment without the bundle's Python/AppImage overrides.

    PyInstaller exports LD_LIBRARY_PATH pointing at its own `_internal` tree
    and an AppImage exports APPDIR; either can make the host's gst-inspect load
    the wrong libraries and report plugins that are not really usable.
    """
    return {
        key: value
        for key, value in os.environ.items()
        if key not in ("LD_LIBRARY_PATH", "PYTHONHOME", "PYTHONPATH")
    }


def _detect_manager() -> str:
    for name in MANAGER_ORDER:
        if shutil.which(name):
            return name
    return ""


def package_name(family: str, manager: str) -> str:
    table = PACKAGE_NAMES.get(manager)
    if table and family in table:
        return table[family]
    return GENERIC_NAMES.get(family, family)


def install_command(manager: str, packages: list[str]) -> str:
    template = INSTALL_COMMANDS.get(manager)
    if not template or not packages:
        return ""
    return template.format(packages=" ".join(packages))


def evaluate(present: dict[str, bool], manager: str) -> dict[str, Any]:
    """Shape the probe result from element availability and a package manager."""
    missing_elements: list[str] = []
    missing_families: list[str] = []
    for element, family in ELEMENT_REQUIREMENTS:
        if present.get(element):
            continue
        missing_elements.append(element)
        if family not in missing_families:
            missing_families.append(family)
    for label, options, family in DECODER_GROUPS:
        if any(present.get(option) for option in options):
            continue
        missing_elements.append(label)
        if family not in missing_families:
            missing_families.append(family)
    missing_families.sort(key=lambda item: FAMILY_ORDER.index(item) if item in FAMILY_ORDER else len(FAMILY_ORDER))
    packages = [package_name(family, manager) for family in missing_families]
    return {
        "ready": not missing_elements,
        "missing_elements": missing_elements,
        "missing_packages": packages,
        "install_command": install_command(manager, packages),
        "manager": manager,
    }


def _elements_from_listing(text: str) -> set[str]:
    """Element names in `gst-inspect-1.0`'s plugin: element: description lines."""
    return set(re.findall(r"(?m)^\s*[A-Za-z0-9_.-]+:\s+([A-Za-z0-9_-]+):", text or ""))


def _presence_from_inspector(inspector: str, elements: list[str]) -> dict[str, bool]:
    try:
        result = subprocess.run(
            [inspector], capture_output=True, text=True, timeout=8,
            env=_clean_env(), check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return {element: False for element in elements}
    found = _elements_from_listing(result.stdout or "")
    if result.returncode != 0 or not found:
        # The binary exists but the registry did not list: ask one by one so
        # an odd listing format does not turn a working host into a blocked one.
        found = set()
        for element in elements:
            try:
                one = subprocess.run(
                    [inspector, element], capture_output=True, text=True, timeout=4,
                    env=_clean_env(), check=False,
                )
            except (OSError, subprocess.SubprocessError):
                continue
            if one.returncode == 0:
                found.add(element)
    return {element: element in found for element in elements}


def _plugin_roots() -> tuple[str, ...]:
    """The plugin directories the webview's GStreamer will search.

    A set `GST_PLUGIN_SYSTEM_PATH_1_0` (then the older unsuffixed name)
    replaces the compiled-in system path; AppImageKit's AppRun sets it to the
    AppDir's own `usr/lib/gstreamer-1.0`, so the host roots are not what that
    webview sees (#506).
    """
    for name in GST_PLUGIN_PATH_VARS:
        value = os.environ.get(name, "")
        entries = tuple(part for part in value.split(os.pathsep) if part)
        if entries:
            return entries
    return DEFAULT_PLUGIN_ROOTS


def _webview_bundled_gstreamer() -> bool:
    """Whether the webview will link a libgstreamer shipped beside the app.

    AppRun puts the AppDir's `usr/lib` on `LD_LIBRARY_PATH`, and the sidecar
    inherits that environment (and `APPDIR`) from the same shell, so this is
    the copy WebKitGTK will resolve.  A bundled core without plugin files in
    `_plugin_roots()` cannot play even when the host's `gst-inspect` is clean,
    which is exactly the 0.21.17 AppImage that crashed on Play (#506).
    """
    directories: list[str] = []
    for entry in (os.environ.get("LD_LIBRARY_PATH") or "").split(os.pathsep):
        if entry.strip():
            directories.append(entry.strip())
    appdir = (os.environ.get("APPDIR") or "").strip()
    if appdir:
        directories.append(os.path.join(appdir, "usr", "lib"))
    return any(
        os.path.exists(os.path.join(directory, GST_CORE_LIBRARY))
        for directory in directories
    )


def _plugin_libraries() -> set[str]:
    """File names under the plugin directory the webview will read."""
    names: set[str] = set()
    for root in _plugin_roots():
        try:
            for entry in os.listdir(root):
                names.add(entry)
        except OSError:
            continue
    return names


def _presence_from_plugin_files(elements: list[str]) -> dict[str, bool]:
    """Fallback when gst-inspect is absent (Debian ships it in tools)."""
    libs = _plugin_libraries()
    if not libs:
        return {element: False for element in elements}
    good = any(name.startswith("libgstautodetect") for name in libs)
    base = any(name.startswith("libgstplayback") for name in libs) and any(
        name.startswith("libgstapp") for name in libs
    )
    libav = any(name.startswith("libgstlibav") for name in libs)
    present: dict[str, bool] = {}
    for element, family in ELEMENT_REQUIREMENTS:
        if family == "base":
            present[element] = base
        elif family == "good":
            present[element] = good
    for _label, options, family in DECODER_GROUPS:
        if family == "libav":
            ok = libav
        elif family == "good":
            ok = good or libav
        else:
            ok = base
        for option in options:
            present[option] = ok
    return present


def check(fresh: bool = False) -> dict[str, Any]:
    """Report whether this Linux host can play the Jukebox, and what to install."""
    global _cached, _cached_at
    with _lock:
        now = time.monotonic()
        if not fresh and _cached is not None and now - _cached_at < TTL_SECONDS:
            return dict(_cached)
        manager = _detect_manager()
        elements = [name for name, _family in ELEMENT_REQUIREMENTS]
        elements += [option for _label, options, _family in DECODER_GROUPS for option in options]
        if _webview_bundled_gstreamer():
            # The webview links the bundled libgstreamer, whose plugin world
            # is only what sits in `_plugin_roots()`; the host's gst-inspect
            # probes a different GStreamer and would claim it can play (#506).
            present = _presence_from_plugin_files(elements)
        else:
            inspector = shutil.which("gst-inspect-1.0")
            if inspector:
                present = _presence_from_inspector(inspector, elements)
            else:
                present = _presence_from_plugin_files(elements)
        result = evaluate(present, manager)
        _cached = result
        _cached_at = now
        return dict(result)
