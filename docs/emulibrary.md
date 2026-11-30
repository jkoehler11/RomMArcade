# EmuLibrary integration

RomMArcade can use **EmuLibrary** as its emulator-management provider. It is the default when the
package is available. **EmuDeck** remains a first-class option in the provider picker and still
owns game-folder layout and launching.

## Why there are two

EmuLibrary is API-first: it knows which emulators exist for a platform, which are installed, what
BIOS files an emulator needs, where each emulator keeps saves, and which named configs apply to a
particular OS or device. EmuDeck is a complete appliance: it writes launchers, installs emulators,
and is the launcher RomMArcade already knows how to start.

The integration lets the library own the data while EmuDeck remains available for the parts it
already does well. That is deliberate for the first hook: it lets us validate the API against a real
client without breaking a working EmuDeck machine.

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

- `provider: "emulibrary"` (default) uses EmuLibrary for the Emulators page: inventory, BIOS,
  saves, named configs, and emulator install jobs.
- `provider: "emudeck"` makes the Emulators page read-only and keeps the EmuDeck page as the
  active manager.
- `enabled: false` turns emulator management off without turning RomMArcade into a browser-only
  app; the library and EmuDeck launcher remain separate.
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

## What still belongs to EmuDeck

- Game-folder layout and the game install target.
- The launcher script and the process environment used to start an emulator.
- Save sync slots and the existing RomM save workflow.

EmuLibrary's current API has no launch-command contract. A machine with no EmuDeck can therefore
browse, install emulators, inspect BIOS and read local saves, but **Play still needs EmuDeck** until
a launch plan is added. That is the next integration gap, not something the UI hides.
