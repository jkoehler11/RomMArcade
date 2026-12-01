# RomMArcade

<p align="center">
  <img src="docs/images/hero.svg" alt="RomMArcade — your RomM library, in an arcade shell" width="100%">
</p>

<p align="center">
  <b>Your RomM library, in an arcade shell.</b><br>
  Browse the shelf. Install in one click. Play through EmuLibrary or the EmuDeck machine you already set up.
</p>

<p align="center">
  <a href="https://github.com/jkoehler11/RomMArcade/releases"><img alt="Latest release" src="https://img.shields.io/github/v/release/jkoehler11/RomMArcade?style=flat-square&color=55f2a4"></a>
  <img alt="Linux, macOS and Windows" src="https://img.shields.io/badge/desktop-Linux%20%7C%20macOS%20%7C%20Windows-39e6ff?style=flat-square">
  <img alt="RomM 5.x" src="https://img.shields.io/badge/RomM-5.x-ff4fd8?style=flat-square">
  <img alt="EmuDeck ready" src="https://img.shields.io/badge/EmuDeck-ready-ffc857?style=flat-square">
  <a href="LICENSE"><img alt="MIT License" src="https://img.shields.io/github/license/jkoehler11/RomMArcade?style=flat-square"></a>
  <a href="https://chat.koehlerkilleen.org/signup_user_complete/?id=8y5fzfzz9tdaxkw8ypo93f1ezo"><img alt="Join the Mattermost team" src="https://img.shields.io/badge/Mattermost-Join%20the%20team-0058CC?logo=mattermost&logoColor=white&style=flat-square"></a>
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#what-it-does">What it does</a> ·
  <a href="#saves">Saves</a> ·
  <a href="#documentation">Documentation</a>
</p>

RomM is the library. **EmuLibrary** is the default emulation provider; **EmuDeck** remains a
first-class alternative for machines that already use it. RomMArcade is the front door between
them: a native desktop app that makes your RomM collection feel like a shelf instead of a server
directory.

Exactly one provider is active at a time. It owns emulator management, game folders, BIOS and
launching, so the setup you have is the setup that plays.

## What it does

- **A library built for the couch.** Platform rails, cover art, search, install state and a game
  page that tells you exactly what will open the game. Long lists switch between cover art and a
  compact row layout from the grid/list control on any full listing.
- **A cabinet mode.** Kiosk mode turns the window into a wall of platforms and Play, with every
  change behind a four-digit PIN, and it can hide the platforms this machine cannot run.
  See [docs/kiosk.md](docs/kiosk.md).
- **Games open on the screen you pick.** One setting for the game display; RetroArch and SDL-based
  emulators are asked to use it.
- **One-click installs.** Games land in the active provider's folder. Multi-file games become one
  folder. Downloads show live progress and can start playing when they finish.
- **The manual, walkthrough and screenshots on the game page.** RomM's media comes with the game:
  page through a scanned manual in the app, read a GameFAQs guide, and browse or upload
  screenshots without opening RomM in a browser.
- **Pick one emulator provider.** EmuLibrary is on by default and handles inventory, BIOS,
  saves, named configs, explicit install plans, directory layout and launching; EmuDeck remains a
  one-click alternative with its own provider switch.
  Nothing is installed behind your back — every install is a visible job with typed status.
- **Saves before and after play.** With the EmuDeck provider, pull the latest save before the
  emulator starts, push the new one when it closes, and stop rather than choose a winner when both
  sides changed. EmuLibrary exposes local saves on the Emulators page.
- **A real game page.** Every version on RomM, every save on this machine, the launcher, the core,
  the file and the install path — all visible before you press Play.
- **Links that work.** Open, install and play from a browser, a desktop shortcut, or RomM's own
  Play menu with the companion plugin.
- **No EmuDeck? Still a library.** Mirror your server's folder layout or choose your own. Manage
  emulators, install games and launch through EmuLibrary; add EmuDeck later if you want its tree.

## A look around

<p align="center">
  <img src="docs/images/readme-library.png" alt="RomMArcade library with featured game, platform rails and recently added games" width="100%">
  <br>
  <sub>The library: one shelf for every platform on your RomM server.</sub>
</p>

| A game, with everything visible | Saves, without the guesswork |
| --- | --- |
| <img src="docs/images/readme-game.png" alt="Game detail page" width="100%"> | <img src="docs/images/readme-saves.png" alt="Saves panel" width="100%"> |
| Launcher, core, file and save state in one place. | Pick any version; **Use & play** makes it the one this machine plays and syncs. |

## How it fits

<p align="center">
  <img src="docs/images/flow.svg" alt="RomMArcade sits between the RomM server and EmuDeck" width="100%">
</p>

RomMArcade reads your library and saves from RomM, then writes the game into the active provider's
folders and starts the matching emulator. Nothing is installed twice and nothing is configured twice.

## Quick start

### 1. Install

Prebuilt builds are on the [Releases](https://github.com/jkoehler11/RomMArcade/releases) page.

| Platform | Install |
| --- | --- |
| **Linux** | Run the `.AppImage` after `chmod +x`. Needs WebKitGTK 4.1 and PyGObject. |
| **macOS** | Open the `.pkg`. The build is unsigned, so right-click → **Open** the first time. |
| **Windows** | Run the `-setup.exe`. SmartScreen may warn because the build is unsigned. |

On Arch Linux, the Linux runtime dependencies are:

```bash
sudo pacman -S webkit2gtk-4.1 python-gobject
```

Building from source is a separate, short guide: [Development](docs/development.md).

### 2. Point it at RomM

Enter your RomM address and pair this machine. RomM gives RomMArcade its own revocable token; a
pasted token or HTTP Basic credentials work too.

### 3. Choose where games live

RomMArcade looks for EmuDeck and shows you the tree it found. Keep it, or choose a folder if this
machine doesn't have EmuDeck yet. **Emulators** is the default page for EmuLibrary inventory,
BIOS checks, install plans, directory layout and provider choice; **EmuDeck** stays available in the
same navigation.

## Saves

Saves are pulled before the emulator starts and pushed back when it exits. A conflict stops the
launch and explains what changed; it never silently picks a side.

The **Saves** panel is a proper save manager: use any version, upload a local file, choose a sync
slot, favorite, rename, make public, download or delete. Tick several versions and **Delete
selected** to clean up RomM in one request; local files stay put. A green **Synced** badge tells you
the copy on this machine and the current save on RomM are the same.

Save sync supports flat-file emulators (RetroArch systems and standalone melonDS) and **Cemu**, whose
Wii U saves are synced as the game's title-id `user/` folder. Structured emulators such as Dolphin,
Ryujinx and Azahar still use title-ID trees RomMArcade does not write to and show **Sync off** instead
of touching the wrong folder. The **States** tab is separate: it lists save states on RomM and on
this machine, and lets you play from a state or upload one from the emulator's state folder. States stay
manual because they are tied to a particular emulator/core version. [Read the details](docs/saves.md).

## Documentation

| Guide | What's inside |
| --- | --- |
| [Configuration](docs/configuration.md) | Server addresses, pairing, deep links, config paths, headless mode |
| [EmuLibrary](docs/emulibrary.md) | Default emulation provider, provider switch, install jobs, layout and launching |
| [EmuDeck](docs/emudeck.md) | Folder layout, platform mappings, launchers, machines without EmuDeck |
| [Saves](docs/saves.md) | How sync works, slots, conflicts, emulator coverage |
| [Development](docs/development.md) | Source builds, tests, project layout, design notes |

## Development

```bash
git clone https://github.com/jkoehler11/RomMArcade.git
cd RomMArcade
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e ".[build]"
python packaging/build_desktop.py
```

```bash
python3 -m unittest tests.test_integration -v   # 126 tests, no network
```

## License

MIT. RomMArcade is an independent client; RomM, ROMulus and EmuDeck remain their authors' work.
