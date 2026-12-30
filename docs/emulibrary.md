# EmuLibrary integration

RomMArcade uses **EmuLibrary** as its emulation provider. It is a hard dependency of the app:
EmuLibrary owns emulator inventory, BIOS checks, saves, named configs, game-folder layout,
update checks and launching.

## What it is

EmuLibrary is a native cross-platform library: it knows which emulators exist for a platform, which
are installed, what BIOS files an emulator needs, where each emulator keeps saves, which named
configs apply to a particular OS or device, how to build a launch argv, and which installed
Flatpaks are behind their remote. The C++ core ships with a stable C ABI, and the app loads it.

If the library is missing, the app still starts, and every action that needs it says why it cannot
run.

[Finding and playing games](library.md) covers installing and playing from the app's side, and [BIOS files](bios.md) the
files some emulators need. This page is about the emulators themselves.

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

RomM remains the server-side save store;
EmuLibrary reads the local artefacts that the emulator itself writes.

### Which emulators

EmuLibrary 1.14.0 comes with the app. It knows 168 platforms and 36 emulators, and RetroArch's cores
cover 138 of the platforms. [Every emulator](#every-emulator) has the whole list. These platforms have an emulator of
their own:

| Platform | Emulator | Not on |
| --- | --- | --- |
| Sega Model 3 | Supermodel | Intel Macs, Android |
| Nintendo Switch, Switch 2 | Eden | Intel Macs |
| PlayStation 4 | shadPS4; BachataS4 on Android | Linux on ARM |
| PS Vita | Vita3K | |
| Xbox 360 | Xenia; aX360e on Android | macOS, Linux on ARM |
| Flash (RomM's Web Browser platform) | Ruffle | |
| N-Gage, Symbian | EKA2L1 | Intel Macs, Linux on ARM |
| OpenBOR | OpenBOR | macOS, Linux on ARM |
| Solarus | Solarus | Android, Linux on ARM |
| Visual Pinball | Visual Pinball | |

Most of these are new in 0.29.0 and have not been tried with commercial games yet. On Android, EKA2L1
and OpenBOR only open: pick the game inside them.

### Every emulator

| Emulator | Plays | Linux | Windows | macOS | Android |
| --- | --- | --- | --- | --- | --- |
| RetroArch | 138 systems | yes | yes | yes | APK |
| aPS3e | Sony PlayStation 3 | no | no | no | APK |
| ares | SNES, N64, Game Boy, Game Boy Color, Game Boy Advance, Genesis / Mega Drive, Saturn | yes | yes | yes | no |
| ARMSX2 | Sony PlayStation 2 | no | no | no | APK |
| aX360e | Xbox 360 | no | no | no | web page |
| Azahar | Nintendo 3DS, New Nintendo 3DS | yes | yes | yes | APK |
| BachataS4 | Sony PlayStation 4 | no | no | no | APK |
| Cemu | Nintendo Wii U | yes, x86-64 only | yes | yes | APK |
| DeSmuME | Nintendo DS | yes | yes | yes | no |
| Dolphin | Nintendo GameCube, Nintendo Wii, Namco-Sega-Nintendo Triforce | yes | yes | yes | web page |
| DuckStation | Sony PlayStation | yes | yes | yes | web page |
| Eden | Nintendo Switch, Nintendo Switch 2 | yes | yes | yes, Apple silicon only | web page |
| EKA2L1 | Nokia N-Gage, Symbian | yes, x86-64 only | yes | yes, Apple silicon only | APK |
| Flycast | Sega Dreamcast, Arcade, Sammy Atomiswave, Sega NAOMI, Sega NAOMI 2, Sega NAOMI GD-ROM | yes | yes | yes | APK |
| Lime3DS | Nintendo 3DS, New Nintendo 3DS | you install it | you install it | you install it | no |
| MAME | 20 systems | yes | yes | yes | no |
| MAME4droid | 27 systems | no | no | no | APK |
| melonDS | Nintendo DS, Nintendo DSi | yes | yes | yes | APK |
| mGBA | Game Boy, Game Boy Color, Game Boy Advance | yes | yes | yes | no |
| NetherSX2 | Sony PlayStation 2 | no | no | no | APK |
| OpenBOR | OpenBOR | yes, x86-64 only | yes | no | APK |
| PCSX2 | Sony PlayStation 2 | yes, x86-64 only | yes | yes | no |
| PPSSPP | Sony PSP | yes | yes | yes | APK |
| RPCS3 | Sony PlayStation 3 | yes | yes | yes | no |
| Ruffle | Web Browser (Flash) | yes | yes | yes | APK |
| Ryujinx | Nintendo Switch | you install it | you install it | you install it | no |
| shadPS4 | Sony PlayStation 4 | yes, x86-64 only | yes | yes | no |
| shadPS5 | Sony PlayStation 4, Sony PlayStation 5 | you install it | you install it | you install it | no |
| Snes9x | Super Nintendo Entertainment System | yes | you install it | yes | no |
| Solarus | Solarus | yes, x86-64 only | yes | yes | no |
| Supermodel | Sega Model 3 | yes | yes | yes, Apple silicon only | no |
| Visual Pinball | Visual Pinball | yes | yes | yes | web page |
| Vita3K | PlayStation Vita | yes | yes | yes | APK |
| X1 BOX | Microsoft Xbox | no | no | no | web page |
| xemu | Microsoft Xbox | yes | yes | yes | no |
| Xenia | Xbox 360 | yes, x86-64 only | yes | no | no |

- **yes**: RomMArcade installs it, from the emulator's own project, Flathub, winget, Homebrew or your distribution.
- **you install it**: RomMArcade has no download for it. Once it is there, RomMArcade finds and starts it.
- **APK**: RomMArcade opens it in the Play Store, or downloads it on a TV. **web page**: it opens the page you get it
  from.
- **no**: there is no version for that system that RomMArcade can start.

An emulator on this list doesn't play every game of its platform. Its own site has a compatibility list.

### Choosing the emulator

A platform often has more than one emulator. The game page shows a **Play with** dropdown in the
launch line whenever EmuLibrary lists two or more for that platform; the choice is remembered per
platform in `emulation.platform_emulators` (`psx` → `retroarch`). It is the one answer the rest of
the page follows: the launcher name, the RetroArch core, the BIOS summary, the save-state folder,
save sync and the argv the launch uses all come from the chosen emulator. The Achievements tab
names the same emulator and shows that emulator's account state, so switching from Flycast to
RetroArch changes the account the tab reports — and switching RetroArch's core changes whether
that account can earn anything.

One game can have an emulator of its own, chosen in Big Picture's game menu and kept in
`emulation.game_emulators`. Everything above then follows that one for this game, and the dropdown on its
page changes it for the game alone.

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

On Android, MAME's sets use RetroArch, and the NAOMI and Atomiswave boards use RetroArch's Flycast
core before the Flycast app, whose BIOS folder no other app can write.

A family installs under the folder RomM names it with (`roms/mame`, `roms/fbneo`), not the shared
`arcade` folder, so the sets stay where RomM indexed them. A remembered `Play with` choice still
wins over the family default. `lindbergh` and `teknoparrot` are left unmapped on purpose: no Linux
emulator in the library opens those sets, and naming one that cannot would be worse than saying so.

### Emulator installs and RetroArch cores

The Emulators page offers **Install** for a missing Flatpak, AppImage, Mac app or winget package and
**Uninstall** for a user-scoped Flatpak, an AppImage, an app in the user's own `~/Applications` or a
winget package that RomMArcade can safely remove. Native binaries, distro
packages and native installs stay under their own owner; the page refuses to remove them.

A Linux without Flatpak, such as a new Ubuntu, gets it with the first install. RomMArcade says so first, then the
desktop asks for an administrator's password and the distribution's own `flatpak` package is installed. Everything
after that is installed for your user alone. RPCS3, Eden and EKA2L1 are AppImages that need a system library Ubuntu
leaves out (`libopengl0`), so the first of them asks once more. OpenBOR needs another (`libfuse2t64`). Without a desktop that can ask (a session over SSH,
or no `pkexec`), the row says **Needs Flatpak**: install the `flatpak` package yourself, then refresh.

PlayStation 5 has no **Install** button on any system: get shadPS5 from its own site, and RomMArcade finds it.

On Windows, these 15 are installed, updated and removed with winget, which comes with Windows 11: RetroArch, PCSX2,
DuckStation, PPSSPP, mGBA, melonDS, Azahar, Cemu, MAME, xemu, ares, DeSmuME, Xenia, shadPS4 and Ruffle. Windows may ask
for permission. There are three exceptions:

- **RetroArch** has no **Uninstall** button, because its own uninstaller deletes your cores, saves and states with it.
  Copy those out of `C:\RetroArch-Win64` before you remove it in Windows Settings.
- **MAME** is only unpacked by winget, so nothing updates or removes it. Delete
  `%LOCALAPPDATA%\emulibrary\winget\mame` yourself, after copying out anything of yours.
- **Cemu** and **ares**, when you set them up as portable, keep saves in the folder winget would delete. RomMArcade then
  refuses to update or remove them.

Some emulators are a plain folder: the others on Windows, Visual Pinball on Linux, and Supermodel
and shadPS4 on a Mac. RomMArcade installs and starts these but can't remove or update them yet. To do
either, delete the emulator's folder in `%LOCALAPPDATA%\emulibrary\portable` (Windows) or
`~/.local/share/emulibrary/portable` (Linux, macOS), then press **Install** for the newest one. A
folder can hold that emulator's own saves and settings, so copy those out first.

The same management is one click away where the game is: the **Platform** page has an
**Emulator** button that opens this platform's emulators, updates, controller, cores, BIOS,
configs and saves in one sheet. It is scoped to that platform — no host-wide list to filter
through — and it has its own reload, so an install or update repaints that block rather than the
page. The game page carries no copy of it: a game is not the place to configure a system, and the
banner that says a core or a BIOS file is missing links to the platform page instead.

A platform that maps to a folder always offers **BIOS files**, because its BIOS folder can hold
optional sets (Dreamcast's `dc_boot.bin` pair, Saturn's regional dumps) and stray files whether or
not the catalogue lists a required one. [BIOS files](bios.md) goes through that window. Only RomM's virtual rows (cloud, emulators, remote play)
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

RomMArcade reads the pads SDL itself reports, with SDL's own layout of each pad, and binds the first
one before a game starts. On Windows and macOS it does this for Azahar and RPCS3 only:

| Emulator | What is written |
| --- | --- |
| Azahar | A complete **RomMArcade Pad** profile with the pad's GUID, selected |
| Cemu | `controllerProfiles/controller0.xml`, a Wii U GamePad |
| Dolphin | The first GameCube pad and the first Wii Remote |
| DuckStation, PCSX2 | Player one's pad |
| melonDS, mGBA, Snes9x | Player one's buttons |
| RPCS3 | Player one's pad, by the name RPCS3 gives it |
| Ryujinx | Player one, and no question about the profile when there is only one |

It writes only where nobody has chosen: over an emulator's fresh or keyboard bindings, or over
bindings it wrote itself for a pad that changed. A Steam Deck is one such case, since its pad has
another identity in Game Mode than on the desktop. Bindings a person set stay, and
`input-profiles.json` in the app's data folder records what the app wrote. The first change to a
file leaves the original beside it as `.rommarcade.bak`. Ryujinx writes its own first settings file,
so its pad is bound from the second start on. A launch never fails because of this step.

For Azahar the **Controller** card in the Emulator tab/button also shows the pads, the active
profile and the settings file, and **Set up controller** rebinds on demand.

### First starts

Some emulators ask questions before their first game, which a couch or a Steam Deck cannot answer.
On Linux the app answers them at launch:

| Emulator | What is done |
| --- | --- |
| Cemu | Writes its first settings. Settings that name a Windows sound system are changed to Cubeb: Cemu saves DirectSound on Linux too, and then [hangs on the splash](https://github.com/cemu-project/Cemu/issues/2033) |
| RPCS3 | Installs `PS3UPDAT.PUP` from the BIOS folder |
| xemu | Fills in its system files and fetches the xemu project's empty [hard drive image](https://github.com/xemu-project/xemu-hdd-image). Paths that are set stay |

## Installing the native core during development

The adapter looks for a bundled core for the running CPU first, at
`rommarcade/native/<sys>-<machine>/libemulibrary.so` (`linux-aarch64/` on a Raspberry
Pi), then the flat `rommarcade/native/libemulibrary.so` (or the platform equivalent) and
the build directories. On Linux a file for another processor is skipped rather than loaded.
`EMULIBRARY_NATIVE_LIB` wins over the search. Build the C++ library from the EmuLibrary repo:

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --parallel
```

and point the app at it while developing:

```bash
export EMULIBRARY_NATIVE_LIB="$HOME/emulibrary/build/libemulibrary.so"
export EMULIBRARY_DATA_DIR="$HOME/emulibrary/data"
npm run tauri dev
```

Without the library the app still opens, and says that emulators, installs and Play are unavailable.
The packages carry `rommarcade/native/` (the library for their own CPU and `*.json`), so nothing else
has to be installed.

## Directory structures

EmuLibrary's layout is independent of the emulator binaries:

| Preset | Shape |
| --- | --- |
| `auto` | The EmuDeck folders when the machine has them, otherwise `~/EmuLibrary`. |
| `emudeck` | `<root>/{roms,bios,saves,tools}` with EmuDeck's folder names. |
| `romm` | `<root>/roms/<server fs_slug>`, `bios`, `saves`, `states`. |
| `portable` | A self-contained `<root>/{roms,bios,saves,states,tools}`. |
| `custom` | Independent `roms_root`, `bios_root`, `saves_root`, `states_root` and `tools_root`. |

The chosen layout is written to `~/.config/emulibrary/config.json` (or `EMULIB_CONFIG_FILE`) and is
used for game installs, the BIOS root and the launch plan's ROM paths. Emulator binaries still live
where Flatpak, the distro or an AppImage puts them.

When EmuLibrary is the active provider, its layout is authoritative for game folders. The first-run
game-folder chooser also mirrors the chosen RomM/custom root into the EmuLibrary layout, so an
existing plain-library setup keeps the same paths instead of silently moving to `~/EmuLibrary`.

## Launching

For a platform, an emulator and a ROM path, EmuLibrary returns a launch plan: the base command, argv, environment and working directory. The library resolves Flatpak/native/AppImage
variants, RetroArch cores, and special cases such as GCM/NSP selection and xemu's XISO requirement.
RomMArcade executes the returned plan; the library never spawns the emulator itself.

### On a Raspberry Pi

Pi 4 and up is the supported cabinet floor, and the library knows what a cabinet has rather than
what a desktop has:

- The device is matched by the model in `/proc/device-tree/model` (`Raspberry Pi 4 Model B`, `Pi 400`,
  `Compute Module 4`, `Raspberry Pi 5`, `Pi 500`, `Compute Module 5`), so the profile is not guessed
  from a hostname or from "some Linux desktop". A Pi has no DMI.
- RetroArch is the emulator, from Raspberry Pi OS: `sudo apt install retroarch libretro-nestopia
  libretro-gambatte libretro-mgba libretro-bsnes-mercury-balanced`. The plan is the plain
  `retroarch -L <core folder>/<core>_libretro.so <rom>`.
- Other cores download from the app into `~/.config/retroarch/cores`, which needs `unzip`. Most of the
  buildbot's ARM cores need glibc 2.38. Raspberry Pi OS 13 has 2.41. Raspberry Pi OS 12 has 2.36, so
  there the app refuses such a core and keeps the one that works. The RetroArch Flatpak runs them on
  either system.
- PCSX2 and Cemu are not offered: neither has an ARM build on Flathub.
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

The Tauri shell calls the shared library through its C ABI: `emulibrary_create`,
`emulibrary_call`, `emulibrary_free_string`, `emulibrary_last_error`, `emulibrary_version`, `emulibrary_abi_version` and
`emulibrary_destroy`.  `src-tauri/src/native/emulibrary.rs` loads the library
with `libloading` and keeps the handle alive for the life of the wrapper.  Calls
are not locked on this side: the core is thread-safe, and a page reads a job's
progress while another command waits for a core download.  A
`{ok, data}` reply unwraps to `data`; `{ok: false, error}` becomes an
`EmuLibraryError` with the native message, and a missing symbol, NUL byte or
non-JSON reply is an error rather than a panic.

`cargo test` opens the bundled library at
`rommarcade/native/libemulibrary.so` (`.dll` on Windows, `.dylib` on macOS) and
asserts `emulibrary_version` (1.14.0), `emulibrary_abi_version` (1), the
`status`, `platform_mapping` and `layout` replies, and that an unknown method
answers with a typed error.  It runs in CI on Linux, macOS and Windows.
