"""RomMArcade: an EmuLibrary/EmuDeck arcade front-end for RomM libraries."""

__version__ = "0.7.3"

PRODUCT = "RomMArcade"
PRODUCT_TAGLINE = "Your RomM library, in an arcade shell."
USER_AGENT = f"RomMArcade/{__version__}"
CLIENT_ID = "rommarcade"
# Scopes RomMArcade asks for when it pairs with a server through the device flow.
REQUESTED_SCOPES = [
    "me.read",
    "platforms.read",
    "roms.read",
    "roms.write",
    "assets.read",
    "assets.write",
    "firmware.read",
    "firmware.write",
    "devices.read",
    "devices.write",
]
