<p align="center">
  <img src="docs/images/hero.svg" alt="RomMArcade: your RomM library, in an arcade shell" width="100%">
</p>

<h1 align="center">RomMArcade</h1>

<p align="center">
  <b>Your RomM library, in an arcade shell.</b><br>
  A <a href="https://github.com/rommapp/romm">RomM</a> client and game launcher for Windows, macOS, Linux and Android.<br>
  Browse the shelf. Install in one click. Play through EmuLibrary.<br>
  Saves, notes, achievements, soundtracks and collections come with it.
</p>

<p align="center">
  <a href="https://github.com/jkoehler11/RomMArcade/releases"><img alt="Latest release" src="https://img.shields.io/github/v/release/jkoehler11/RomMArcade?style=for-the-badge&color=55f2a4&labelColor=0b1220"></a>
  <img alt="Linux, Windows and macOS" src="https://img.shields.io/badge/desktop-Linux%20%7C%20Windows%20%7C%20macOS-39e6ff?style=for-the-badge&labelColor=0b1220">
  <img alt="Android preview" src="https://img.shields.io/badge/Android-preview-ffc857?style=for-the-badge&logo=android&logoColor=white&labelColor=0b1220">
  <img alt="RomM 5.x" src="https://img.shields.io/badge/RomM-5.x-ff4fd8?style=for-the-badge&labelColor=0b1220">
  <a href="LICENSE"><img alt="MIT License" src="https://img.shields.io/github/license/jkoehler11/RomMArcade?style=for-the-badge&labelColor=0b1220"></a>
</p>

<p align="center">
  <img alt="Rust" src="https://img.shields.io/badge/Rust-000000?style=flat-square&logo=rust&logoColor=white">
  <img alt="Tauri 2" src="https://img.shields.io/badge/Tauri%202-24C8D8?style=flat-square&logo=tauri&logoColor=white">
  <img alt="Vue 3" src="https://img.shields.io/badge/Vue%203-4FC08D?style=flat-square&logo=vuedotjs&logoColor=white">
  <img alt="TypeScript" src="https://img.shields.io/badge/TypeScript-3178C6?style=flat-square&logo=typescript&logoColor=white">
  <img alt="Vite" src="https://img.shields.io/badge/Vite-646CFF?style=flat-square&logo=vite&logoColor=white">
  <img alt="Tailwind CSS" src="https://img.shields.io/badge/Tailwind%20CSS-06B6D4?style=flat-square&logo=tailwindcss&logoColor=white">
  <img alt="Kotlin" src="https://img.shields.io/badge/Kotlin-7F52FF?style=flat-square&logo=kotlin&logoColor=white">
  <a href="https://chat.koehlerkilleen.org/signup_user_complete/?id=8y5fzfzz9tdaxkw8ypo93f1ezo"><img alt="Join the Mattermost team" src="https://img.shields.io/badge/Mattermost-Join%20the%20team-0058CC?logo=mattermost&logoColor=white&style=flat-square"></a>
</p>

<p align="center">
  <b>Download the latest release:</b><br>
  <a href="https://github.com/jkoehler11/RomMArcade/releases/latest">Windows</a> (<code>.exe</code>) ·
  <a href="https://github.com/jkoehler11/RomMArcade/releases/latest">macOS</a> (<code>.pkg</code>) ·
  <a href="https://github.com/jkoehler11/RomMArcade/releases/latest">Linux</a> (<code>.AppImage</code>) ·
  <a href="https://github.com/jkoehler11/RomMArcade/releases/latest">Android preview</a> (<code>.apk</code>)<br>
  <sub>You need your own RomM server. <a href="#1-install">Install steps for each platform</a>.</sub>
</p>

<p align="center">
  <a href="#a-look-around">Screens</a> ·
  <a href="#on-your-phone">Android</a> ·
  <a href="#what-it-does">Features</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#tech-stack">Tech stack</a> ·
  <a href="#documentation">Documentation</a>
</p>

<p align="center">
  <img src="docs/images/readme-home.webp" alt="RomMArcade's home page: the featured game's art across the banner, then the games you were playing" width="100%">
</p>

RomM is the library. **EmuLibrary** is the emulation provider. RomMArcade is the front door
between them: a native app that makes your RomM collection feel like a shelf instead of a server
directory. EmuLibrary owns emulator management, game folders, BIOS, update checks and launching,
so the setup you have is the setup that plays.

## A look around

<p align="center">
  <img src="docs/images/readme-game.webp" alt="A game page: the game's art fills the top of the window, with the cover, title and Play button over it" width="100%">
  <br>
  <sub>Every game gets its own page, with its art across the top and everything RomM knows below.</sub>
</p>

| The whole catalog | Every platform, by maker |
| --- | --- |
| <img src="docs/images/readme-library.webp" alt="The library: one cover grid with platform and genre filters" width="100%"> | <img src="docs/images/readme-platforms.webp" alt="The Platforms page, grouped by company" width="100%"> |
| One grid, with platform pills, a genre picker and sort. | Platform rails grouped by company, with local counts. |

| Achievements, filtered like RomM | The soundtrack, one tap away |
| --- | --- |
| <img src="docs/images/readme-achievements.webp" alt="The Achievements tab: progress, points and the earned filter" width="100%"> | <img src="docs/images/readme-soundtrack.webp" alt="The Soundtrack tab with Play all and Shuffle" width="100%"> |
| Signed in, progress, points and the earned and locked filters. | Play all, shuffle or star a track; the player follows you around. |

| Collections from RomM | Big Picture for the couch |
| --- | --- |
| <img src="docs/images/readme-collections.webp" alt="Collections: your lists and RomM's generated ones" width="100%"> | <img src="docs/images/readme-bigpicture.webp" alt="Big Picture: one platform at a time, in the order they came out" width="100%"> |
| Your lists, RomM's smart ones, and collages for both. | Your installed platforms one at a time, oldest first, then their games. [Themes](docs/themes.md) change the look. |

<p align="center">
  <img src="docs/images/readme-jukebox.webp" alt="The Jukebox with a soundtrack open" width="100%">
  <br>
  <sub>The Jukebox: every soundtrack on the server, with OS media keys.</sub>
</p>

## On your phone

<p align="center">
  <img src="docs/images/readme-android.webp" alt="RomMArcade on Android: swipeable featured games, a game page and the search sheet" width="100%">
</p>

The same app runs on Android, built from the same Rust core and page. Featured games swipe across
the top of the home page, game pages fill the screen with their art, and search opens as a full
sheet. Games install to shared storage and start in RetroArch, Dolphin, PPSSPP and the other
Android emulators EmuLibrary knows. It is a **preview**: each release carries an APK.
[Read what works and what doesn't yet](docs/android.md).

Link an arcade or a desktop to the phone with a QR code: the machine signs in to RomM without a
keyboard. Pick it at the top of the phone app, and Install, Play and Uninstall happen on that
machine, with its saves, emulators and BIOS files, while it is online.
[The steps are in docs/android.md](docs/android.md#linking-an-arcade-or-a-desktop).

The same APK runs on **Google TV and Android TV**, 32-bit boxes included. It opens in Big Picture and
starts with the QR code on screen: [set it up](docs/android.md#google-tv-and-android-tv).

## What it does

Open a section to read the details.

<details>
<summary><b>Browsing the library</b></summary>

- **A library built for the couch.** Platform rails, cover art, search, install state and a game
  page that tells you exactly what will open the game. Long lists switch between cover art and a
  compact row layout from the grid/list control on any full listing.
- **A catalog with the whole library in one grid.** **Home** is the shelf view — the featured game,
  continued plays, platform and genre rails. **Library** opens the whole catalog as one cover grid
  with a filter strip above it: platform pills, a genre picker with counts, and sort, remembered
  on this machine.
- **Shelves that follow what you play.** Below the platform rails, the library groups itself by
  genre — fighting, role-playing, platformer — ordered by the genres this machine actually
  launches, and topped up from the library when there is little history. Every list of games
  (a platform, search, a collection, installed) carries an **Add genre** filter whose picks show
  as pills. See [docs/genres.md](docs/genres.md).
- **One action menu on every card.** Right-clicking a game card (or pressing its `…` button) lists
  Play/Install, Game page, Favorites, Pin to sidebar, Play Next, Saves, Achievements, Open in RomM,
  Troubleshoot, Reset Play Time when this machine has time for the game, and Uninstall, plus Update
  when a launch found an emulator update pending. **More actions** on a game page holds only the
  ones the page has no button for.
- **Pinned games in the sidebar.** **Pin to sidebar** (from the action menu or the game page's
  rail) keeps a game under a **Pinned** section in the left nav, with its cover and a one-click
  unpin. The row for the game you are looking at is highlighted. Pins stay on this
  machine, through updates too.
- **Collections, from RomM.** Your lists, its smart collections, cover collages, and a picker on
  every game to add or remove it. See [docs/collections.md](docs/collections.md).

</details>
<details>
<summary><b>The game page</b></summary>

- **Everything RomM knows, on the game page.** Notes you can write, RetroAchievements with the
  earned/locked filters RomM has, the soundtrack with its player, the collections it belongs to,
  the manual, the walkthrough, the screenshots, every version and every file. Genres, developers,
  publishers, companies, franchises, collections, age ratings, players and How Long To Beat sit on
  the Overview, with the video, the screenshots and **Similar games** from RomM's own index or IGDB below them.
  See [docs/game-page.md](docs/game-page.md).
- **Your play time, and a way to diagnose a game that won't start.** A game page's **Your Play
  Time** card charts the last two weeks and lists played, this week, this month, sessions and the
  longest session from the emulator launches this computer recorded, and the action menu's
  **Reset Play Time** clears them. **Troubleshoot** in the same menu runs the game's own checks,
  the emulator and core, BIOS and storage files, folder write access and the last launch output,
  with a link to the page that holds each fix and a **Check again** button.
  See [docs/game-page.md](docs/game-page.md#play-time-and-troubleshoot).
- **A patcher in the shelf.** Apply IPS/BPS/UPS/xdelta patches on the RomM server from the game's
  **Patcher** tab, save the result to the platform folder (or Downloads), and optionally upload
  the patched game back into RomM. The library file itself is never modified.
  See [docs/game-page.md](docs/game-page.md).
- **Highscores read from the machine, not a web page.** An arcade game's own score table lives in
  the memory MAME saves; the **Highscores** tab decodes it with
  [hi2txt](https://greatstoneex.github.io/hi2txt-doc/) and shows every table it finds, with the
  file it came from. The tab appears only for machines hi2txt has a description for, and the tool
  is the user's own copy (GPL definitions are never bundled).
  See [docs/game-page.md](docs/game-page.md#highscores).
- **The emulator you meant.** When a platform offers more than one, the game page's **Play with**
  dropdown picks the one that runs it; the choice is remembered per platform and carries through
  the launcher name, core, BIOS, save states and RetroAchievements messaging.

</details>
<details>
<summary><b>Installing and playing</b></summary>

- **One-click installs.** Games land in the active provider's folder. Multi-file games become one
  folder. The Activities tray shows live progress, and a game can start playing when it finishes.
  Closing the app mid-install is safe: the queue is on disk, so the next launch continues it —
  including the part of the file that already arrived — and an upload that was interrupted waits in
  the tray as a reminder.
- **Emulators, handled.** EmuLibrary provides inventory, BIOS, saves, named configs, explicit
  install plans, directory layout and launching. Nothing is installed behind your back — every
  install is a visible job with typed status.
- **168 platforms, 36 emulators.** From the NES to the PlayStation 4, with arcade boards, Flash,
  N-Gage, OpenBOR, Solarus and Visual Pinball. Not every one runs on every system:
  [Which emulators](docs/emulibrary.md#which-emulators) has the list.
- **Ready for a controller.** On Linux, the Steam Deck included, the first controller is set up in
  most emulators, and the questions some ask before their first game are answered.
- **Saves before and after play.** Pull the latest save before the emulator starts, push the new
  one when it closes, and stop rather than choose a winner when both sides changed. EmuLibrary
  exposes local saves on the Emulators page.
- **Several people, one computer.** Sign more RomM accounts in and switch between them from the
  sidebar. Each added account has its own play history and RetroArch saves, and RomMArcade asks
  before it uploads a save that belongs to somebody else.
  See [docs/saves.md](docs/saves.md#several-accounts-on-one-machine).
- **Games open on the screen you pick.** One setting for the game display. On KDE Plasma 6 it works
  for every emulator; elsewhere RetroArch, SDL-based emulators and Ryujinx are asked to use it.
- **A library either way.** Mirror your server's folder layout or choose your own; EmuLibrary
  needs no pre-existing emulator setup to start.
- **Links that work.** Open, install and play from a browser, a desktop shortcut, or RomM's own
  Play menu with the companion plugin.
- **One update button for the app and its emulators.** It checks on launch and when you click it,
  lists which emulators EmuLibrary installed are behind their upstream release, installs the app in
  place where that is possible, and offers an emulator update before a game starts.
  See [docs/updating.md](docs/updating.md).

</details>
<details>
<summary><b>Achievements and music</b></summary>

- **A trophy case.** The **Achievements** page reads RetroAchievements across the whole library
  through RomM: achievements and points earned, hardcore count, games started and completed, and
  one progress row per game filtered by All / In progress / Completed / Not started. Each row opens
  that game's Achievements tab.
- **RetroAchievements signed in where it counts.** One account and password, exchanged once for a
  login token and written into each emulator's own settings — RetroArch, Dolphin, PCSX2, PPSSPP,
  Flycast and DuckStation — from the Emulators page. The
  Achievements tab says whether this machine is reporting progress: an amber banner with a one-click
  **Turn it on** when the emulator has the account but the enable flag is off, a core-aware banner
  when RetroArch's selected core cannot report, and a green **Signed in as …** line when it is in
  play. See [docs/notes-and-achievements.md](docs/notes-and-achievements.md).
- **A Jukebox for the whole server.** Every soundtrack as one collection, browsable by game,
  album, artist, platform, playlist or star, with a player bar, a queue and real OS media keys —
  MPRIS on Linux, Media Session on Windows and macOS. Rips can be tagged and renumbered before
  RomM ever reads them, including multi-disc sets. See [docs/jukebox.md](docs/jukebox.md).

</details>
<details>
<summary><b>Cabinets and big screens</b></summary>

- **A cabinet mode.** Kiosk mode turns the window into platforms, their games and Play, with every
  change behind a four-digit PIN, and it can hide the platforms this machine cannot run.
  **Big Picture** in the lower-left sidebar opens the same cabinet view freely, with no PIN;
  **Kiosk** under Settings is the PIN lock. `rommarcade bigpicture` and `rommarcade kiosk` start
  straight into either one, full screen. A machine that isn't set up yet gets the setup full screen
  first. The sidebar also folds to an icon rail and remembers it.
  Controller prompts follow the attached hardware, games launch as a session that yields the
  screen and returns when the emulator exits, Start ends a running game (except on a Steam Deck,
  where the game gets it), and Settings, Controllers shows the detected hardware and its key bindings.
  See [docs/kiosk.md](docs/kiosk.md).

</details>
<details>
<summary><b>Keeping the library in shape</b></summary>

- **Downloads, in full.** The **Downloads** page shows the live install queue — active downloads
  with progress, byte counts and speed, then recent completed, failed and cancelled jobs — with a
  Cancel button and a link to each game. The **Downloads** sidebar entry carries a count of active
  downloads and uploads, so the number disappears when nothing is moving. **Clear All**, on the page
  and the Activities tray, removes completed and cancelled rows only; active work and failures stay.
  Unfinished work still resumes after a restart.
- **Installs sent from RomM.** Choose **Install on device** in a game's menu in RomM, from any
  browser, and it downloads on this machine. It needs RomM 5.4 or newer and a machine that was
  paired with it. [How to set it up](docs/configuration.md#installs-sent-from-romm).
- **Updates, in the sidebar.** The **Updates** page holds RomMArcade and emulator updates,
  including live install progress. Its sidebar entry carries a count badge of everything waiting
  (the app release plus emulator updates) and clears when there is nothing to install. On launch,
  an available RomMArcade release opens an update modal with its notes, install action and
  progress; **Dismiss** closes it and the update stays available under Updates.
- **Games in, without a browser.** Every platform page can **Upload game**: the file streams
  straight into RomM, RomM scans it, and the page waits for the game to appear. Nothing is
  buffered whole, so a full disc is fine, and closing the sheet leaves the upload running in the
  Activities tray. A platform RomM knows but has no games for is a
  **Without games** filter away on the Platforms page, so its first file goes in from here too.
  A system RomM does not have yet is one **Add platform** away: pick a supported platform from
  RomM's own catalogue or name a custom folder, and the new platform opens ready for its first
  upload. See [docs/uploads.md](docs/uploads.md).

</details>

## How it fits

<p align="center">
  <img src="docs/images/flow.svg" alt="RomMArcade sits between the RomM server and EmuLibrary" width="100%">
</p>

RomMArcade reads your library, saves, notes, achievements, soundtracks and collections from RomM,
then writes the game into the active provider's folders and starts the matching emulator. Nothing
is installed twice and nothing is configured twice.

## Quick start

### 1. Install

Prebuilt builds are on the [Releases](https://github.com/jkoehler11/RomMArcade/releases) page.
Linux ships **x86-64** and **aarch64**, Windows is **x86-64**, and macOS is one package for Apple
silicon and Intel. Android ships as a [preview](docs/android.md) APK.

<details>
<summary>Linux notes: glibc, FUSE and Raspberry Pi</summary>

Both Linux AppImages are built on Ubuntu 22.04 and need **glibc 2.35 or newer** (Ubuntu 22.04,
Debian 12). Every build measures its own files and stops above that number. On an older distribution
a "cannot execute" error is usually glibc rather than a broken download. They also use the
distribution's own GLib, GStreamer and systemd libraries.

An AppImage is a filesystem image, so it mounts itself at startup and needs a `fusermount` on
`PATH`. Without one, `chmod +x` and running it stops with `No suitable fusermount binary found on
the $PATH` and no window appears — a missing prerequisite that reads like a corrupt download.
`/dev/fuse` being present is not enough: a minimal Debian or Ubuntu image with no `fuse3` package,
DietPi among them, has the device and no helper. `sudo apt install fuse3` supplies it. Where
mounting is impossible, `APPIMAGE_EXTRACT_AND_RUN=1 ./RomMArcade-….AppImage` runs the same bytes
without a mount.

**Raspberry Pi.** A Pi 4 or newer with a 64-bit system. Raspberry Pi OS with a desktop should have most of
what the AppImage needs. A minimal system (Raspberry Pi OS Lite, DietPi) does not, and stops with
`error while loading shared libraries` or `Couldn't open libGLESv2.so.2`. This installs all of it:

```bash
sudo apt install fuse3 unzip gstreamer1.0-plugins-good gstreamer1.0-libav libgstreamer-gl1.0-0 \
  libfribidi0 libharfbuzz0b libgbm1 libegl1 libgles2 libgl1-mesa-dri libgpg-error0
```

0.25.1 was run on a Pi 4 with Debian 12 and 13, the systems under Raspberry Pi OS 12 and 13: the
window, the kiosk and a RetroArch launch, on a virtual screen. A Pi with a real display has not been
tested. Emulators and cores are covered in [On a Raspberry Pi](docs/emulibrary.md#on-a-raspberry-pi).

</details>

| Platform | Install |
| --- | --- |
| **Linux, x86-64** | Run the `-x86_64.AppImage` after `chmod +x`. Needs glibc **2.35 or newer** (Ubuntu 22.04, Debian 12), GStreamer's good plugins (`gst-plugins-good` on Arch, `gstreamer1.0-plugins-good` on Debian) for Jukebox audio, and FUSE (`fuse3`) to mount. |
| **Linux, aarch64** | The `-aarch64.AppImage`, same steps. Needs glibc **2.35 or newer** (Ubuntu 22.04, Debian 12), GStreamer's good plugins for Jukebox audio, and FUSE (`fuse3`) to mount. |
| **Windows, x86-64** | Run the `-setup.exe`. SmartScreen may warn because the build is unsigned. |
| **Android (preview)** | Install the `-android.apk`. See [Android](docs/android.md). |
| **macOS 11 or newer** | Open the `-macos-universal.pkg`. The build is unsigned, so macOS blocks it the first time: open **System Settings → Privacy & Security** and choose **Open Anyway**. See [macOS](docs/macos.md). |

On Windows the installer also adds its folder to your user `PATH`, so a terminal opened after the
install can run `rommarcade --version`, `rommarcade status` and the rest; uninstalling takes the entry
back off again.

On Arch Linux, the Linux runtime dependencies are:

```bash
sudo pacman -S gst-plugins-good fuse3
```

The Jukebox on Linux plays through WebKitGTK's GStreamer backend. Without the good plugin set the desktop window can lock up when a track starts, so RomMArcade checks the audio elements before offering Play, keeps Play disabled while they are missing, and names the package to install in a message box.

Building from source is a separate, short guide: [Development](docs/development.md).

### 2. Point it at RomM

The first start asks how you'll play: **Arcade** opens in Big Picture every time, **Desktop** in a
window. Then enter your RomM address, or scan the QR code with the Android app, and pair this
machine. You can close the setup and pick it up where you left off. RomM gives RomMArcade its
own revocable token; a pasted token or HTTP Basic credentials work too. The scopes it asks for are the ones its features
need — library and saves for reading, plus `roms.user.write` for notes, `roms.write` and
`tasks.run` for soundtracks, and `collections.read` / `collections.write` for collections. Anything
missing is reported on the page that needs it, not hidden.

### 3. Choose where games live

RomMArcade shows the tree EmuLibrary found, or proposes `~/EmuLibrary`. Keep it, mirror your
server's layout, or choose a folder. **Emulators** is the page for inventory, BIOS checks, install
plans, update checks and the directory layout.

## Saves

Saves are pulled before the emulator starts and pushed back when it exits. A conflict stops the
launch and explains what changed; it never silently picks a side.

The **Saves** panel is a proper save manager: use any version, upload a local file, choose a sync
slot, favorite, rename, make public, download or delete. Tick several versions and **Delete
selected** to clean up RomM in one request; local files stay put. A green **Synced** badge tells you
the copy on this machine and the current save on RomM are the same.

On RomM 5.5 the panel also lists **save channels**: one channel per playthrough, each with its
snapshot history. Restore an older snapshot as the channel's current save, fork it into a new
channel, pin it past the retention limit, or use it on this machine — the server keeps the newest
10 snapshots plus any pinned, and an unpinned branch for 30 days. A download can ask RomM to
convert the save for this machine's emulator.

Save sync covers the save shapes EmuLibrary names for each emulator: flat files for the RetroArch
family and standalone melonDS, and structured folders where the library knows the layout (Cemu's
title-id `user/` folder, flycast VMUs, PSP `SAVEDATA`). An emulator whose folder the library cannot
name shows **Sync off** instead of touching the wrong one. The **States** tab is separate: it lists save states on RomM and on
this machine, and lets you play from a state or upload one from the emulator's state folder. States stay
manual because they are tied to a particular emulator/core version. [Read the details](docs/saves.md).

## Tech stack

| Layer | Built with |
| --- | --- |
| **Shell** | [Tauri 2](https://v2.tauri.app/): a frameless native window (WebKitGTK on Linux, WebView2 on Windows, WKWebView on macOS, the system WebView on Android) |
| **Core** | Rust: RomM over `reqwest` + rustls, downloads, save sync, the kiosk lock, a loopback server for covers, audio and uploads |
| **Page** | Vue 3, TypeScript, Vite, Vue Router, TanStack Query, PrimeVue 4, Tailwind CSS 4 |
| **Emulation** | [EmuLibrary](docs/emulibrary.md), a C++ library loaded at run time for inventory, BIOS, saves, updates and launch plans |
| **Android** | Tauri's mobile target and a small Kotlin plugin for intents, shared storage and RetroArch's cores |
| **Quality** | `cargo test` and clippy, Vitest, `vue-tsc`, a copy linter for every user-facing string, Python release checks, all on GitHub Actions |

[Development](docs/development.md#tech-stack) has the details.

## Documentation

| Guide | What's inside |
| --- | --- |
| [Configuration](docs/configuration.md) | Server addresses, pairing, deep links, config paths |
| [EmuLibrary](docs/emulibrary.md) | Which emulators there are, installs, update checks, layout and launching |
| [Adding games](docs/uploads.md) | Uploading from a platform page, what RomM does with the file, scan and limits |
| [Saves](docs/saves.md) | How sync works, slots, conflicts, several accounts, emulator coverage |
| [Jukebox](docs/jukebox.md) | Soundtracks, uploading and retagging rips, multi-disc sets, OS media keys |
| [Collections](docs/collections.md) | RomM's lists and smart collections, membership, covers, permissions |
| [Genres](docs/genres.md) | Home rails from what you play, the pill filter on every game list |
| [Notes and achievements](docs/notes-and-achievements.md) | Per-game notes, RetroAchievements sign-in and the filter row |
| [The game page](docs/game-page.md) | Overview metadata, play time, troubleshooting, highscores and patches |
| [Updating](docs/updating.md) | The update button's states, install paths per platform, failures |
| [Themes](docs/themes.md) | Colors and fonts for the app and Big Picture, the theme store, and how to make your own |
| [Kiosk mode](docs/kiosk.md) | Cabinet page, PIN, attract mode, hides, boot service |
| [macOS](docs/macos.md) | Installing the unsigned package, emulators on a Mac, BIOS folders |
| [Android](docs/android.md) | Phones, tablets and Google TV: installing the APK, linking a machine, RetroArch cores, what is missing |
| [Building the app](docs/building-tauri.md) | Packages, CI, Android builds and releasing |
| [Development](docs/development.md) | Source builds, tests, project layout, design notes |

## Development

The app is Rust (Tauri 2) with a Vue 3 + TypeScript page:

```bash
git clone https://github.com/jkoehler11/RomMArcade.git
cd RomMArcade
npm ci && npm --prefix frontend ci
npm run tauri dev
```

[Development](docs/development.md) has the tests and the layout, and
[Building the app](docs/building-tauri.md) has the packages.

## License

MIT. RomMArcade is an independent client; RomM, ROMulus and EmuLibrary remain their authors' work.
