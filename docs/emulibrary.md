# EmuLibrary integration

RomMArcade can use **EmuLibrary** as its complete emulation provider. It is the default when the
package is available. **EmuDeck** remains a first-class option, but the two providers are mutually
exclusive: only one is active at a time, and the active provider owns emulator inventory, BIOS,
saves, named configs, game-folder layout and launching.

## Why there are two

EmuLibrary is a native cross-platform library: it knows which emulators exist for a platform, which are installed, what
BIOS files an emulator needs, where each emulator keeps saves, which named configs apply to a
particular OS or device, and how to build a launch argv. The C++ core ships with a stable C ABI;
RomMArcade embeds it through a small ctypes adapter. EmuDeck is a complete appliance: it writes
launcher scripts, installs emulators, and owns its own tree.

The integration lets the library own the whole emulation path while EmuDeck remains an alternative
provider. Switching providers changes the install target and the launch mechanism; existing files
are left alone.

## Provider selection

The setting is in the **Emulators** page and in the config file:

```json
{
  "emulation": {
    "enabled": true,
    "provider": "emulibrary",
    "fallback_to_emudeck": true
  }
}
```

- `provider: "emulibrary"` (default) uses EmuLibrary for inventory, BIOS, saves, named configs,
  emulator install jobs, game-folder layout and launching.
- `provider: "emudeck"` uses the existing EmuDeck integration. The EmuLibrary page remains readable
  for comparison but mutating actions are refused while EmuDeck is active.
- `enabled: false` turns emulation off without turning RomMArcade into a browser-only app; the
  library remains browsable, while installs and launches are refused.
- `fallback_to_emudeck` applies only when EmuLibrary is requested but unavailable. The API reports
  `provider: "emudeck"` and `fallback: true`; it never claims EmuLibrary is active.

`GET /api/status` includes an `emulation` object with the requested provider, effective provider,
fallback reason, EmuLibrary status, and EmuDeck enablement. `GET /api/emulation` returns the same
object on its own.

## API used by RomMArcade

| Endpoint | Purpose |
| --- | --- |
| `GET /api/emulation` | provider status and EmuLibrary host/catalogue summary |
| `GET /api/emulation/emulators?platform=ps2` | installed/available emulators and install methods |
| `GET /api/emulation/platform/{platform}` | chosen emulator, BIOS summary, per-platform detail |
| `GET /api/emulation/bios?platform=psx` | grouped BIOS/system-file status and search paths |
| `GET /api/emulation/saves?platform=psx` | local save and memory-card artefacts |
| `GET /api/emulation/configs?emulator=dolphin` | named built-in/approved configs for the host OS |
| `GET /api/emulation/configs/{slug}` | rendered config file preview |
| `GET /api/emulation/layout` | resolved directory structure and available presets |
| `PUT /api/emulation/layout` | choose and optionally create a directory structure |
| `GET /api/emulation/launch-plan` | argv/env/cwd for an installed emulator and ROM |
| `POST /api/emulation/install` | create a visible install job; `dry_run` defaults to true |
| `POST /api/emulation/uninstall` | remove a user Flatpak or AppImage install; system/EmuDeck installs are refused |
| `GET /api/emulation/cores?platform=snes` | RetroArch core directory, installed/preferred/missing cores |
| `POST /api/emulation/cores/install` | download a preferred libretro core after `allow_download` confirmation |
| `POST /api/emulation/cores/uninstall` | remove a core from RetroArch's core directory |
| `GET /api/emulation/jobs/{id}` | job phase, progress, messages, error and remediation |

The API is intentionally separate from RomM's save API. RomM remains the server-side save store;
EmuLibrary reads the local artefacts that the emulator itself writes.

### Emulator installs and RetroArch cores

The Emulators page offers **Install** for a missing Flatpak or AppImage and **Uninstall** for a
user-scoped Flatpak or AppImage that RomMArcade can safely remove. Native binaries, distro
packages and EmuDeck-managed emulators stay under their own owner; the page refuses to remove them.

RetroArch is a frontend, not a per-platform emulator. Its useful unit is the **libretro core**, so
the page lists the preferred cores for the selected platform. Missing cores can be downloaded from
the Libretro buildbot after an explicit confirmation; installed cores can be removed individually.
Uninstalling the RetroArch Flatpak itself keeps its user data and core files.

## Installing the native core during development

The adapter first looks for a bundled `rommarcade/native/libemulibrary.so` (or the platform
equivalent), then `EMULIBRARY_NATIVE_LIB`. Build the C++ library from the EmuLibrary repo:

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --parallel
```

and point the app at it while developing:

```bash
export EMULIBRARY_NATIVE_LIB=/home/james/Projects/emulibrary/build/libemulibrary.so
export EMULIBRARY_DATA_DIR=/home/james/Projects/emulibrary/data
export EMULIBRARY_PATH=/home/james/Projects/emulibrary
rommarcade serve
```

If no native library is available, the Python compatibility core remains a fallback. Production
packaging copies the shared library and `data/*.json` into `rommarcade/native/` so the desktop app
does not depend on a separate install.

## Directory structures

EmuLibrary's layout is independent of the emulator binaries:

| Preset | Shape |
| --- | --- |
| `auto` | A detected EmuDeck tree if present, otherwise `~/EmuLibrary`. |
| `emudeck` | `<root>/{roms,bios,saves,tools}` with EmuDeck folder names. |
| `romm` | `<root>/roms/<server fs_slug>`, `bios`, `saves`, `states`. |
| `portable` | A self-contained `~/EmuLibrary` with the same shape. |
| `custom` | Independent `roms_root`, `bios_root`, `saves_root`, `states_root` and `tools_root`. |

The chosen layout is written to `~/.config/emulibrary/config.json` (or `EMULIB_CONFIG_FILE`) and is
used for game installs, the BIOS root and the launch plan's ROM paths. Emulator binaries still live
where Flatpak, the distro or an AppImage puts them.

When EmuLibrary is the active provider, its layout is authoritative for game folders. The first-run
game-folder chooser also mirrors the chosen RomM/custom root into the EmuLibrary layout, so an
existing plain-library setup keeps the same paths instead of silently moving to `~/EmuLibrary`.

## Launching

`GET /api/emulation/launch-plan?platform=gc&emulator=dolphin&rom_path=/path/game.rvz` returns the
base command, argv, environment and working directory. The library resolves Flatpak/native/AppImage
variants, RetroArch cores, and special cases such as GCM/NSP selection and xemu's XISO requirement.
RomMArcade executes the returned plan; the library never spawns the emulator itself.

### On a Raspberry Pi

Pi 4 and up is the supported cabinet floor, and the library knows what a cabinet has rather than
what a desktop has:

- The device is matched by DMI (`Raspberry Pi 4 Model B`, `Pi 400`, `Compute Module 4`, `Raspberry
  Pi 5`), so the profile is not guessed from a hostname or from "some Linux desktop".
- RetroArch is the emulator, from Raspberry Pi OS (`apt install retroarch libretro-mesen`), not from
  a Flatpak. The plan is the plain `retroarch -L /usr/lib/libretro/<core>_libretro.so <rom>`.
- Cores are found in `/usr/lib/libretro` (and Debian's multiarch path) as well as in a RetroArch
  config directory. `EMULIBRARY_LIBRETRO_DIR` points the search somewhere else if a cabinet keeps
  them elsewhere.
- Pi 3 and Zero are **not** supported: the webview, not the emulator, is the limit there. RomMArcade
  still browses and installs on such a board, and the hardware tier warns, but a launch is not
  promised.

## What changes when switching

- The active provider owns the Emulators page's mutating actions and the game Play path.
- `emudeck.enabled` remains the EmuDeck provider's own switch; `emulation.enabled` is the EmuLibrary
  master switch.
- Save sync works under either provider, but it finds a game's save differently. EmuDeck keeps one
  folder per platform and names each file after the ROM, so a save is matched by name. EmuLibrary
  reports saves the way each emulator writes them, so the match is:

  | Save | How it is matched |
  | --- | --- |
  | RetroArch family (`.srm`, `.sav`, `.eep`, `.sra`, `.fla`, `.dsv`) | name stem — automatic |
  | flycast VMU, PSP `SAVEDATA`, PS3/PSP dirs, 3DS and Switch title ids | an explicit binding, one click per game |

  A VMU is named after a product code (`T40301N_00_vmu_save_A1.bin`) and a PSP save after a disc
  id, so there is no name to match and RomMArcade will not pair one by guesswork: the game page
  lists this computer's unclaimed saves for that platform and takes *This one*, remembered per
  game as `save_sync.bindings`.

  ```json
  "save_sync": { "bindings": { "518": ["sv1_Zmx5Y2FzdA..."] } }
  ```

  The id is the one EmuLibrary reports for that artifact (`sv1_`, then the emulator, platform,
  location and file, base64-url encoded), so a binding survives the file being touched.
