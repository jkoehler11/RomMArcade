# EmuLibrary integration

RomMArcade can use **EmuLibrary** as its complete emulation provider. It is the default when the
package is available. **EmuDeck** remains a first-class option, but the two providers are mutually
exclusive: only one is active at a time, and the active provider owns emulator inventory, BIOS,
saves, named configs, game-folder layout and launching.

## Why there are two

EmuLibrary is API-first: it knows which emulators exist for a platform, which are installed, what
BIOS files an emulator needs, where each emulator keeps saves, which named configs apply to a
particular OS or device, and how to build a launch argv. EmuDeck is a complete appliance: it writes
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
| `GET /api/emulation/jobs/{id}` | job phase, progress, messages, error and remediation |

The API is intentionally separate from RomM's save API. RomM remains the server-side save store;
EmuLibrary reads the local artefacts that the emulator itself writes.

## Installing the backend during development

The integration imports the `emulibrary` package. If it is not installed, point the app at a
checkout:

```bash
export EMULIBRARY_PATH=/home/james/Projects/emulibrary
rommarcade serve
```

The adapter also looks for a sibling `../emulibrary` checkout and `~/Projects/emulibrary`. Production
packaging still needs to ship or install the package; the fallback exists so a missing package never
turns the shelf into an error page.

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

## What changes when switching

- The active provider owns the Emulators page's mutating actions and the game Play path.
- `emudeck.enabled` remains the EmuDeck provider's own switch; `emulation.enabled` is the EmuLibrary
  master switch.
- RomM save sync is currently an EmuDeck-provider feature. With EmuLibrary active the game page
  still browses and launches, but save sync returns a typed refusal rather than touching EmuDeck's
  save folders. Local save inspection remains available on
  the Emulators page.
