"""Which platforms a device is likely to run, and how to notice a Pi.

These are *emulator* limits, not RomMArcade limits: they move with RetroArch
cores, overclocks and the game in question.  That is exactly why the settings
page only ever offers them as a checklist to confirm, never applies them.
"""

from __future__ import annotations

import os
import sys
from typing import Any

TIER_RANK = {"pi4": 1, "pi5": 2, "desktop": 3}
TIER_LABEL = {
    "pi4": "Raspberry Pi 4",
    "pi5": "Raspberry Pi 5",
    "desktop": "desktop",
}

# 2D consoles and handhelds: fine on a Pi 4 with RetroArch.
_EVERYWHERE = (
    "nes", "fds", "snes", "sfc", "gb", "gbc", "gba", "genesis", "megadrive", "megacd",
    "sega32", "sega32x", "mastersystem", "gamegear", "sg1000", "atari2600", "atari5200",
    "atari7800", "atari800", "lynx", "pcengine", "turbografx16", "pcenginecd",
    "turbografxcd", "neogeopocket", "neogeopocketcolor", "wonderswan", "wonderswancolor",
    "virtualboy", "c64", "amiga", "amstradcpc", "zxspectrum", "msx", "vectrex",
    "intellivision", "colecovision", "ngp", "psx", "ps1", "playstation", "arcade",
    "fbneo", "mame", "neogeo", "cps1", "cps2", "cps3", "naomi",
)

# Playable on a Pi 5, marginal on a Pi 4.
_PI5 = ("n64", "nintendo64", "dreamcast", "psp", "nds", "nintendods", "saturn", "saturnjp")

# Needs a desktop GPU (or a lot of patience).
_DESKTOP = (
    "gc", "gamecube", "wii", "wiiu", "ps2", "ps3", "ps4", "xbox", "xbox360", "3ds",
    "n3ds", "switch", "psvita", "vita", "cdi", "pcfx", "jaguar", "3do",
)

PLATFORM_TIER: dict[str, str] = {}
for _slug in _EVERYWHERE:
    PLATFORM_TIER[_slug] = "pi4"
for _slug in _PI5:
    PLATFORM_TIER[_slug] = "pi5"
for _slug in _DESKTOP:
    PLATFORM_TIER[_slug] = "desktop"


def normalise_tier(value: Any) -> str:
    tier = str(value or "").strip().lower()
    return tier if tier in TIER_RANK else "auto"


def detect_tier() -> str:
    """The tier this machine actually is, not the one it was told it is."""
    model = ""
    try:
        with open("/proc/device-tree/model", "r", encoding="utf-8", errors="replace") as handle:
            model = handle.read()
    except OSError:
        model = ""
    if "Raspberry Pi" in model:
        # Any supported Pi is a Pi 4 or newer; a Pi 3 or Zero 2 gets the Pi 4
        # tier and will be slow rather than mislabelled.
        if "Pi 5" in model:
            return "pi5"
        return "pi4"
    if sys.platform.startswith("linux") and os.path.exists("/proc/device-tree"):
        return "pi4"
    return "desktop"


def effective_tier(configured: Any) -> str:
    tier = normalise_tier(configured)
    return detect_tier() if tier == "auto" else tier


def platform_tier(*keys: Any) -> str:
    """The tier a platform needs, or "" when this table does not know it."""
    for key in keys:
        slug = str(key or "").strip().lower()
        if slug and slug in PLATFORM_TIER:
            return PLATFORM_TIER[slug]
    return ""


def too_heavy(platform_tier_value: str, device_tier: str) -> bool:
    """True when the table says this device should not offer that platform."""
    if not platform_tier_value:
        return False  # an unknown platform is not a suggestion to hide it
    need = TIER_RANK.get(platform_tier_value)
    have = TIER_RANK.get(device_tier)
    if need is None or have is None:
        return False
    return need > have
