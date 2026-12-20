# EmuLibrary integration

RomMArcade uses **EmuLibrary** as its emulation provider. It is a hard dependency of the app:
EmuLibrary owns emulator inventory, BIOS checks, saves, named configs, game-folder layout,
update checks and launching.

## What it is

EmuLibrary is a native cross-platform library: it knows which emulators exist for a platform, which
are installed, what BIOS files an emulator needs, where each emulator keeps saves, which named
configs apply to a particular OS or device, how to build a launch argv, and which installed
Flatpaks are behind their remote. The C++ core ships with a stable C ABI; RomMArcade embeds it
through a small ctypes adapter, and the Python core is the compatibility path when the native
library is absent.

If the package is missing, the app still starts: `GET /api/status` reports
`emulation.provider: "unavailable"` with the import error, and every route that needs a provider
refuses with that sentence instead of turning the page into an error.

## The switch

The setting is in the **Emulators** page and in the config file:

```json
{
  "emulation": { "enabled": true }
}
```

- `enabled: false` turns installs, launches and save sync off without turning RomMArcade into a
  browser-only app; the library remains browsable.
- A config written by an older version may still name a provider or an `emudeck` section. Both are
  dropped on load; there is no picker and nothing reads them.

`GET /api/status` includes an `emulation` object with the effective provider, the reason when it is
off or unavailable, and EmuLibrary's host/catalogue/layout summary. `GET /api/emulation` returns
the same object on its own.

## API used by RomMArcade

| Endpoint | Purpose |
| --- | --- |
| `GET /api/emulation` | provider status and EmuLibrary host/catalogue summary |
| `GET /api/emulation/emulators?platform=ps2` | installed/available emulators and install methods |
| `GET /api/emulation/platform/{platform}` | chosen emulator, every candidate, BIOS summary, per-platform detail |
| `POST /api/emulation/platform/{platform}/emulator` | remember the emulator for a platform (`{"emulator": ""}` returns to EmuLibrary's pick) |
| `GET /api/emulation/bios?platform=psx` | grouped BIOS/system-file status and search paths |
| `GET /api/emulation/saves?platform=psx` | local save and memory-card artefacts |
| `GET /api/emulation/configs?emulator=dolphin` | named built-in/approved configs for the host OS |
| `GET /api/emulation/configs/{slug}` | rendered config file preview |
| `GET /api/emulation/layout` | resolved directory structure and available presets |
| `PUT /api/emulation/layout` | choose and optionally create a directory structure |
| `GET /api/emulation/launch-plan` | argv/env/cwd for an installed emulator and ROM |
| `GET /api/emulation/updates` | installed emulators behind their upstream release (`?force=1` bypasses the cache) |
| `POST /api/emulation/updates/check` | run the update check now |
| `POST /api/emulation/update` | start an update job for one emulator (`emulator`, plus `app_id` for a Flatpak or `app_id`/path for an AppImage) |
| `GET /api/emulation/input?platform=n3ds` | the platform's emulator and whether the connected pad is bound to it |
| `POST /api/emulation/input` | write and select the pad profile for the platform's emulator |
| `GET /api/emulation/cheevos` | installed emulators that keep a RetroAchievements account, the account each holds, and the platforms/cores each can report |
| `POST /api/emulation/cheevos/login` | write an account into one emulator, or every installed one when `emulator` is omitted |
| `POST /api/emulation/cheevos/logout` | clear one emulator's account; `forget` also drops the app's saved copy |
| `POST /api/emulation/install` | create a visible install job; `dry_run` defaults to true |
| `POST /api/emulation/uninstall` | remove a user Flatpak or AppImage install; system installs are refused |
| `GET /api/emulation/cores?platform=snes` | RetroArch core directory, installed/preferred/missing cores |
| `POST /api/emulation/cores/install` | download a preferred libretro core after `allow_download` confirmation |
| `POST /api/emulation/cores/uninstall` | remove a core from RetroArch's core directory |
| `GET /api/emulation/jobs/{id}` | job phase, progress, messages, error and remediation |

The API is intentionally separate from RomM's save API. RomM remains the server-side save store;
EmuLibrary reads the local artefacts that the emulator itself writes.

### Choosing the emulator

A platform often has more than one emulator. The game page shows a **Play with** dropdown in the
launch line whenever EmuLibrary lists two or more for that platform; the choice is remembered per
platform in `emulation.platform_emulators` (`psx` → `retroarch`). It is the one answer the rest of
the page follows: the launcher name, the RetroArch core, the BIOS summary, the save-state folder,
save sync and the argv the launch uses all come from the chosen emulator. The Achievements tab
names the same emulator and shows that emulator's account state, so switching from Flycast to
RetroArch changes the account the tab reports — and switching RetroArch's core changes whether
that account can earn anything.

The dropdown lists every candidate, with `(not installed)` beside a build this machine does not
have. Picking one before installing it is allowed and honest: the page then says it is missing and
links to the Emulators page instead of silently launching a different one. **Automatic** clears the
entry so EmuLibrary picks again — an installed build first, then the platform's default.

The same list is in each platform row's `local` block (`emulators`, `emulator_choice`), so the game
page renders the picker without another request. A pick that EmuLibrary no longer offers falls back
to the default for that render; the saved key stays until it is cleared.

### Arcade platforms by emulator family

RomM 5.5 stopped filing every arcade set under one `arcade` platform. A folder named `mame`,
`mame-advmame`, `fbneo` or `fba` is its own platform, and so is a board slug such as `naomi`,
`atomiswave`, `triforce`, `lindbergh`, `daphne` or `teknoparrot`.

EmuLibrary keeps a single Arcade catalogue entry, so RomMArcade maps each family to the platform
that owns its emulator and to the emulator that reads those sets:

| RomM slug | library platform | emulator | installs into |
| --- | --- | --- | --- |
| `mame`, `mame-advmame` | arcade | MAME | `roms/mame` |
| `fbneo`, `fba` | arcade | RetroArch (`fbneo` core) | `roms/fbneo` |
| `naomi`, `naomi2`, `naomigd` | naomi family | Flycast | that platform's folder |
| `atomiswave` | atomiswave | Flycast | that platform's folder |
| `triforce` | triforce | Dolphin | that platform's folder |
| `daphne` | daphne | RetroArch | that platform's folder |

A family installs under the folder RomM names it with (`roms/mame`, `roms/fbneo`), not the shared
`arcade` folder, so the sets stay where RomM indexed them. A remembered `Play with` choice still
wins over the family default. `lindbergh` and `teknoparrot` are left unmapped on purpose: no Linux
emulator in the library opens those sets, and naming one that cannot would be worse than saying so.

### Emulator installs and RetroArch cores

The Emulators page offers **Install** for a missing Flatpak or AppImage and **Uninstall** for a
user-scoped Flatpak or AppImage that RomMArcade can safely remove. Native binaries, distro
packages and native installs stay under their own owner; the page refuses to remove them.

The same management is one click away where the game is: the **Platform** page has an
**Emulator** button that opens this platform's emulators, updates, controller, cores, BIOS,
configs and saves in one sheet. It is scoped to that platform — no host-wide list to filter
through — and it has its own reload, so an install or update repaints that block rather than the
page. The game page carries no copy of it: a game is not the place to configure a system, and the
banner that says a core or a BIOS file is missing links to the platform page instead.

A platform that maps to a folder always offers **BIOS files**, because its BIOS folder can hold
optional sets (Dreamcast's `dc_boot.bin` pair, Saturn's regional dumps) and stray files whether or
not the catalogue lists a required one. Only RomM's virtual rows — cloud, emulators, remote play —
have no folder, so they have no BIOS button.

RetroArch is a frontend, not a per-platform emulator. Its useful unit is the **libretro core**, so
the page lists the preferred cores for the selected platform. Missing cores can be downloaded from
the Libretro buildbot after an explicit confirmation; installed cores can be removed individually.
Uninstalling the RetroArch Flatpak itself keeps its user data and core files. The core card only
appears where RetroArch is actually a candidate for the platform (a 3DS is Azahar/Lime3DS, so there
is no core list for it).

### Controller input

A pad is bound by its SDL identity: Azahar's bindings carry the controller's SDL GUID, so a profile
written for a different pad matches no joystick at all and the game opens with a dead controller.
That is what a stock EmuDeck profile does after a pad is replaced.

RomMArcade reads the pads SDL itself reports (Azahar's own library, so the answer is the one the
emulator will use) and, on the first launch of a 3DS game, writes a complete **RomMArcade Pad**
profile with that pad's GUID and selects it. A config that already binds the connected pad is left
alone, and if the person picks another profile in Azahar afterwards the app does not undo the
choice; a new pad is rebound on the next launch. The **Controller** card in the Emulator tab/button
shows the pads, the active profile and the settings file, and **Set up controller** rebinds on
demand. Only Azahar is touched this way; every other emulator's own input settings are left alone,
and a launch never fails because of this step.

## Installing the native core during development

The adapter looks for a bundled core for the running CPU first, at
`rommarcade/native/<sys>-<machine>/libemulibrary.so` (`linux-aarch64/` on a Raspberry
Pi), then the flat `rommarcade/native/libemulibrary.so` (or the platform equivalent) and
the build directories. On ELF platforms a file whose `e_machine` does not match
`platform.machine()` is skipped rather than loaded, so an x86-64 core on an arm64 host
costs one log line (`no native core for aarch64`) instead of a dlopen failure at every
start. `EMULIBRARY_NATIVE_LIB` wins over the search. Build the C++ library from the
EmuLibrary repo:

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
| `auto` | `~/EmuLibrary` unless EmuLibrary detects another tree on the machine. |
| `portable` | A self-contained `<root>/{roms,bios,saves,states,tools}`. |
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

## RetroAchievements

The **Emulators** page carries one RetroAchievements card. Enter the username and
**password** and press **Sign in to all**; the password is sent once to
`dorequest.php?r=login2`, and the login token that comes back is written into the
settings file of every installed emulator that keeps one. Each row can be signed
in or out on its own. The password itself is never written to an emulator or to
the app's own files — only the token is kept, so pressing Sign in later can reuse
it without asking again. A token that RetroAchievements has revoked produces a
401 asking for the password; the Web API key is a different credential and does
not work here.

The game page's **Achievements** tab reads the same state: it names the emulator this
platform launches, and shows a green "signed in as" line, an amber banner with a
one-click **Turn it on**, or a banner that the account is missing altogether.

EmuLibrary owns the knowledge: the catalogue names each emulator's settings file
and the exact keys inside it, so RomMArcade never guesses a key name. Today that
covers RetroArch (`cheevos_*` in `retroarch.cfg`), Dolphin (`Username`/`ApiToken`
under `[Achievements]` in `RetroAchievements.ini`), PCSX2 (`Username`/`Token` in
`PCSX2.ini`, with the token in `secrets.ini` on current builds), PPSSPP
(`AchievementsUserName` in `ppsspp.ini`, with the token in
`ppsspp_retroachievements.dat`), Flycast (`UserName`/`Token` under `[achievements]`
in `emu.cfg`) and DuckStation (`Username`/`Token` under `[Cheevos]` in
`settings.ini`; DuckStation encrypts the token with this machine's identifier, so
EmuLibrary derives the same key before writing it).

**RetroArch is one account, many cores.** Achievements only work in a libretro
core that exposes the game's memory, so the catalogue also names the cores
RetroAchievements lists as supported for each platform — Flycast for Dreamcast,
Snes9x and Mesen-S for SNES, Beetle Saturn for Saturn, FBNeo and Flycast for
arcade, and so on. Nestopia, SameBoy, bsnes, PCSX-ReARMed, Kronos and every MAME
core are not on that list. The Achievements tab checks the game page's actual
core, so a signed-in account in a core that cannot see the game's memory says so
instead of promising progress.

An installed emulator with no verified block is listed with the reason: MAME,
Snes9x's standalone build, melonDS's desktop build, mGBA's standalone build, ares
and the 3DS/Switch/PS3/Wii U emulators do not report RetroAchievements at all.

The credentials are verified by the same `login2` exchange before anything is
written; a wrong password is a 401, not four broken configs. Every write is backed
up first and merges only those keys — the rest of the file, including comments and
other settings, is untouched. RomMArcade also remembers the account in
`<data>/cheevos.json` (mode 0600) so an emulator installed later can inherit it
with one click; the API returns only `username` and `token_set`, never the token
itself. Forgetting the saved account does not sign out an emulator: the
credentials already copied into it stay there until you sign that emulator out.

## Saves and updates

- EmuLibrary reports saves the way each emulator writes them, so save sync matches:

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

## The native core from Rust

The Tauri shell calls the same shared library through the same C ABI as the
Python adapter: `emulibrary_create`, `emulibrary_call`, `emulibrary_free_string`,
`emulibrary_last_error`, `emulibrary_version`, `emulibrary_abi_version` and
`emulibrary_destroy`.  `src-tauri/src/native/emulibrary.rs` loads the library
with `libloading` and keeps the handle alive for the life of the wrapper.  Calls
are not locked on this side: the core is thread-safe, and a page reads a job's
progress while another command waits for a core download.  A
`{ok, data}` reply unwraps to `data`; `{ok: false, error}` becomes an
`EmuLibraryError` with the native message, and a missing symbol, NUL byte or
non-JSON reply is an error rather than a panic.

`cargo test` opens the bundled library at
`rommarcade/native/libemulibrary.so` (`.dll` on Windows, `.dylib` on macOS) and
asserts `emulibrary_version` (1.8.1), `emulibrary_abi_version` (1), the
`status`, `platform_mapping` and `layout` replies, and that an unknown method
answers with a typed error.  It runs in CI on Linux x86_64 and Windows x64.
