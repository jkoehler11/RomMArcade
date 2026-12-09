"""RomMArcade: an EmuLibrary arcade front-end for RomM libraries."""

__version__ = "0.18.10"

from .procflags import install_quiet_defaults

# A GUI process has no console of its own, so every console child would open a
# window for itself (and Windows 11 hands those to the terminal app).  The tool
# probes run on a timer, so they must never ask for one.
install_quiet_defaults()

PRODUCT = "RomMArcade"
PRODUCT_TAGLINE = "Your RomM library, in an arcade shell."
USER_AGENT = f"RomMArcade/{__version__}"
CLIENT_ID = "rommarcade"
# Scopes RomMArcade asks for when it pairs with a server through the device flow.
REQUESTED_SCOPES = [
    "me.read",
    "platforms.read",
    "platforms.write",
    "roms.read",
    "roms.write",
    "roms.user.read",
    "roms.user.write",
    "assets.read",
    "assets.write",
    "firmware.read",
    "firmware.write",
    "devices.read",
    "devices.write",
    # The jukebox uploads soundtrack files and asks RomM to rescan a game after.
    "tasks.run",
    # Collections: browse them, and add or remove a game from one.
    "collections.read",
    "collections.write",
]
