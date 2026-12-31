<p align="center">
  <img src="docs/images/hero.svg" alt="RomMArcade: your RomM library, in an arcade shell" width="100%">
</p>

<h1 align="center">RomMArcade</h1>

<p align="center">
  <b>Your RomM library, in an arcade shell.</b><br>
  A <a href="https://github.com/rommapp/romm">RomM</a> client and game launcher for Windows, macOS, Linux and Android.<br>
  Browse your games, install one with a click and play it. Your save is in RomM before you play and after.<br>
  Notes, achievements, soundtracks and collections come with it.
</p>

<p align="center">
  <a href="https://github.com/jkoehler11/RomMArcade/releases"><img alt="Newest release" src="https://img.shields.io/github/v/release/jkoehler11/RomMArcade?include_prereleases&style=for-the-badge&color=55f2a4&labelColor=0b1220"></a>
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
  <b>Download the newest release:</b><br>
  <a href="https://github.com/jkoehler11/RomMArcade/releases">Windows</a> (<code>.exe</code>) ·
  <a href="https://github.com/jkoehler11/RomMArcade/releases">macOS</a> (<code>.pkg</code>) ·
  <a href="https://github.com/jkoehler11/RomMArcade/releases">Linux</a> (<code>.AppImage</code>) ·
  <a href="https://github.com/jkoehler11/RomMArcade/releases">Android preview</a> (<code>.apk</code>)<br>
  <sub>You need your own RomM server. <a href="#1-install">Install steps for each platform</a>.</sub>
</p>

<p align="center">
  <a href="#a-look-around">Screens</a> ·
  <a href="#on-your-phone-and-your-tv">Android and TV</a> ·
  <a href="#what-it-does">Features</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#questions">Questions</a> ·
  <a href="#documentation">Documentation</a> ·
  <a href="#development">Development</a>
</p>

<p align="center">
  <img src="docs/images/readme-home.webp" alt="RomMArcade's home page: the featured game's art across the banner, then the games you were playing" width="100%">
</p>

[RomM](https://github.com/rommapp/romm) keeps your games on a server of your own, with covers and everything known about
them. RomMArcade is an app for the machines you play on. It shows that library, installs the games you pick, sets up the
emulator each one needs, starts it, and keeps your saves in RomM.

**What you need**

- A RomM server you can sign in to, on RomM 5.x. RomMArcade comes with no games.
- A computer with Windows, macOS or Linux, or an Android phone, tablet or TV.
- BIOS files, for the consoles whose emulators ask for them. RomMArcade [tells you which](docs/bios.md).

You don't have to set up emulators first. RomMArcade installs them, and uses the ones you have.

## A look around

<p align="center">
  <img src="docs/images/readme-game.webp" alt="A game page: the game's art fills the top of the window, with the cover, title and Play button over it" width="100%">
  <br>
  <sub>Every game gets its own page, with its art across the top and everything RomM knows below.</sub>
</p>

| The whole catalog | Every platform, by maker |
| --- | --- |
| <img src="docs/images/readme-library.webp" alt="The library: one cover grid with platform and genre filters" width="100%"> | <img src="docs/images/readme-platforms.webp" alt="The Platforms page, grouped by company" width="100%"> |
| One grid, with filters for platforms and genres, and a sort. | Grouped by company, with how many games are on this machine. |

| Achievements, filtered like RomM | The soundtrack, one tap away |
| --- | --- |
| <img src="docs/images/readme-achievements.webp" alt="The Achievements tab: progress, points and the earned filter" width="100%"> | <img src="docs/images/readme-soundtrack.webp" alt="The Soundtrack tab with Play all and Shuffle" width="100%"> |
| Progress, points, and earned and locked filters. | Play all, shuffle or star a track. The player follows you around. |

| Collections from RomM | Big Picture for the couch |
| --- | --- |
| <img src="docs/images/readme-collections.webp" alt="Collections: your lists and RomM's generated ones" width="100%"> | <img src="docs/images/readme-bigpicture.webp" alt="Big Picture: one platform at a time, in the order they came out" width="100%"> |
| Your lists, RomM's smart ones, and collages for both. | One platform at a time, oldest first, then its games. |

<p align="center">
  <img src="docs/images/readme-jukebox.webp" alt="The Jukebox with a soundtrack open" width="100%">
  <br>
  <sub>The Jukebox: every soundtrack on the server, with your keyboard's media keys.</sub>
</p>

### Themes

| Afterglow | Living Room | Paper | Phosphor | Pocket |
| --- | --- | --- | --- | --- |
| <img src="themes/afterglow/preview.webp" alt="Afterglow: a purple sunset over a neon grid" width="100%"> | <img src="themes/living-room/preview.webp" alt="Living Room: warm and dark" width="100%"> | <img src="themes/paper/preview.webp" alt="Paper: light, with a serif title" width="100%"> | <img src="themes/phosphor/preview.webp" alt="Phosphor: amber on black" width="100%"> | <img src="themes/pocket/preview.webp" alt="Pocket: green, like an old handheld's screen" width="100%"> |

These are in the theme store, for Big Picture and for the rest of the app. You can also
[make your own](docs/themes.md#make-one).

## On your phone and your TV

<p align="center">
  <img src="docs/images/readme-android.webp" alt="RomMArcade on Android: swipeable featured games, a game page and the search sheet" width="100%">
</p>

The same app runs on Android, as a **preview**. Games install to shared storage and start in RetroArch,
Dolphin, PPSSPP and the other Android emulators EmuLibrary knows.
[What works and what doesn't yet](docs/android.md).

- **Run your other machines from the phone.** Link an arcade or a desktop with a QR code, and it signs in to
  RomM without a keyboard. Pick it at the top of the phone app, and Install, Play and Uninstall happen on
  that machine while it is online. [Link one](docs/android.md#linking-an-arcade-or-a-desktop).
- **Google TV and Android TV.** The same APK opens in Big Picture and works with the remote.
  [Set it up](docs/android.md#google-tv-and-android-tv).

## What it does

### Browse

- **Home** has the games you were playing, what is ready to play, what is new, your platforms, and rows for the genres
  you play most. **Library** is everything in one grid or list, filtered by platform and genre and sorted seven ways.
- **Search** with `/` or `Ctrl+K` (`Cmd+K` on a Mac). It finds games, soundtracks, saves, states and BIOS files.
- Right-click a game, or press its `…` button, to play, install, favorite, pin or troubleshoot it.
- **Pin to sidebar** keeps a game one click away. Pins stay on this machine, through updates too.
- [Collections](docs/collections.md) are RomM's own: add a game to one from its page. **Play Next** is a queue that
  follows your account to every machine.

[Finding and playing games](docs/library.md) goes through all of it.

### The game page

- Notes, achievements, soundtrack, manual, screenshots, versions and files, with
  [everything else RomM knows](docs/game-page.md). If RomM has a video of the game, it plays here.
- **Highscores** reads an arcade game's own score table from what MAME or FinalBurn Neo saved. It needs your
  own copy of [hi2txt](https://greatstoneex.github.io/hi2txt-doc/). [How](docs/game-page.md#highscores).
- **Patcher** applies IPS, BPS, UPS and xdelta patches, and never changes the original file.
- **Troubleshoot** checks the emulator, core, BIOS and folders of a game that won't start, and links to each
  fix.

### Install and play

- **One click to install.** Close the app halfway and the download goes on from there next time.
  **Activities** shows everything on its way.
- **168 platforms, 36 emulators.** From the Atari 2600 to the PlayStation 4, with arcade boards, Flash and
  Visual Pinball. Not every emulator runs on every system: [the list](docs/emulibrary.md#which-emulators).
- **Your choice of emulator**, for a platform or for one game.
- **BIOS files** are checked by name and checksum. A platform's page says which are missing and downloads the ones RomM
  has. [BIOS files](docs/bios.md).
- **Ready for a controller.** On Linux and the Steam Deck, the first controller is set up in most emulators.
- **Send a game from RomM.** Choose **Install on device** in RomM's own page, from any browser. It needs RomM
  5.4 or newer. [Set it up](docs/configuration.md#installs-sent-from-romm).
- **Upload a game** from its platform's page. RomM scans it, and it shows up when it is ready.
  [Adding games](docs/uploads.md).
- **Updates** covers the app and the emulators it installed. [Updating](docs/updating.md).

### Big Picture

- Made for a TV, a cabinet or a Steam Deck: large, full screen, and all of it works from a controller. The
  buttons it names are the ones on yours.
- Hold **A** on a platform or a game for its menu: high scores, emulator, controller layout, themes and more.
- Stay on a game and its video plays. Leave it alone and a **screensaver** goes through your games' art or
  videos.
- **Kiosk mode** locks it behind a four-digit PIN, for a cabinet other people use.
  [Big Picture and Kiosk mode](docs/kiosk.md).

Open it from the sidebar, or start straight into it with `rommarcade bigpicture`.

### Saves

- The newest save is pulled before a game starts and pushed when you quit. If both sides changed, the game
  doesn't start and RomMArcade says what happened. It never picks a side for you.
- The **Saves** tab has every version: use one, upload, rename, download or delete. On RomM 5.5 it also has
  [channels and snapshots](docs/saves.md#save-channels-and-snapshots), so you can go back.
- It works with RetroArch, melonDS, Cemu and Ryujinx. Some others, such as Flycast and PPSSPP, need one click
  to match a save to its game. [Which emulators](docs/saves.md#emulator-coverage).
- Save states stay manual, in the **States** tab, because they only work in the emulator that made them.
- **Several people, one computer.** Each RomM account keeps its own play history and RetroArch saves.
  [Accounts](docs/saves.md#several-accounts-on-one-machine).

### Achievements and music

- Sign in to RetroAchievements once, and RomMArcade signs in RetroArch, Dolphin, PCSX2, PPSSPP, Flycast and
  DuckStation. A game's tab says whether this machine is reporting. [More](docs/notes-and-achievements.md).
- **Achievements** shows your progress across the whole library.
- The [Jukebox](docs/jukebox.md) plays every soundtrack on the server, by game, album, artist or playlist.

## How it fits

<p align="center">
  <img src="docs/images/flow.svg" alt="RomMArcade sits between the RomM server and EmuLibrary" width="100%">
</p>

RomMArcade reads your library, saves, notes, achievements, soundtracks and collections from RomM, puts
the game in EmuLibrary's folders and starts the right emulator.

## Quick start

### 1. Install

Everything is on the [Releases](https://github.com/jkoehler11/RomMArcade/releases) page. Take the version marked
**Latest**. A newer one marked **Pre-release** hasn't been tried on as many machines yet. Installed copies are offered
each version once it becomes Latest, and `SHA256SUMS` has the checksum of every file.

| System | File | Then |
| --- | --- | --- |
| **Linux**, x86-64 or ARM | `-x86_64.AppImage` or `-aarch64.AppImage` | `chmod +x` it and run it. It needs FUSE and GStreamer's good plugins (below). |
| **Windows**, x86-64 | `-setup.exe` | Run it. It isn't signed, so SmartScreen may warn. |
| **macOS** 11 or newer | `-macos-universal.pkg` | Open it. It isn't signed, so macOS blocks it the first time: open **System Settings, Privacy & Security** and choose **Open Anyway**. [macOS](docs/macos.md). |
| **Android** (preview), phones and TVs | `-android.apk` | Open it on the device, or [add the F-Droid repository](docs/android.md#with-f-droid). [Android](docs/android.md). |

On Linux, install what the AppImage needs:

```bash
sudo pacman -S gst-plugins-good fuse3                 # Arch
sudo apt install gstreamer1.0-plugins-good fuse3      # Debian, Ubuntu
```

Without the GStreamer plugins, the Jukebox stays off and says which package is missing. Game videos also need an
H.264 decoder (`gst-libav` on Arch, `gstreamer1.0-libav` on Debian).

On Windows, the installer adds `rommarcade` to your `PATH`. It isn't a console program, so in PowerShell pass its answer
on to see it: `rommarcade status | Out-String`. [Every command](docs/building-tauri.md#command-line).

<details>
<summary>Linux: when it doesn't start, and Raspberry Pi</summary>

**"cannot execute".** The AppImages need **glibc 2.35 or newer**: Ubuntu 22.04, Debian 12, or later.

**"No suitable fusermount binary found on the $PATH".** `fuse3` is missing. Minimal Debian and Ubuntu systems, DietPi
among them, come without it. Where mounting isn't possible at all,
`APPIMAGE_EXTRACT_AND_RUN=1 ./RomMArcade-….AppImage` runs it without a mount.

**Raspberry Pi.** Use a Pi 4 or newer with a 64-bit system. Raspberry Pi OS with a desktop should have most of what
the AppImage needs. A minimal system (Raspberry Pi OS Lite, DietPi) doesn't, and stops with
`error while loading shared libraries` or `Couldn't open libGLESv2.so.2`. This installs all of it:

```bash
sudo apt install fuse3 unzip gstreamer1.0-plugins-good gstreamer1.0-libav libgstreamer-gl1.0-0 \
  libfribidi0 libharfbuzz0b libgbm1 libegl1 libgles2 libgl1-mesa-dri libgpg-error0
```

Version 0.25.1 was run on a Pi 4 with Debian 12 and 13, on a virtual screen: the window, the kiosk and a RetroArch
launch. A Pi with a real display hasn't been tested. [On a Raspberry Pi](docs/emulibrary.md#on-a-raspberry-pi) covers
emulators and cores.

</details>

### 2. Connect it to RomM

The first start asks how you'll play: **Arcade** opens in Big Picture every time, **Desktop** opens in a window. Then
enter your RomM address and pair this machine, or scan the QR code with the Android app. You can stop halfway and go
on later.

If your server has no certificate, type `http://` in front of its address, as in `http://romm.lan:7676`. Without it,
RomMArcade tries `https://` for every name that doesn't end in `.local`.

Pairing gives RomMArcade its own token, which you can revoke in RomM. A pasted token or a username and password work
too. If the token isn't allowed to do something, the page that needs it says so.
[Configuration](docs/configuration.md#pairing-and-credentials).

### 3. Choose where games go

RomMArcade shows the folders EmuLibrary found, or suggests `~/EmuLibrary`. Keep them, copy your server's layout, or
choose a folder. **Emulators** is where you install emulators and RetroArch's cores.

On Linux most emulators come from Flathub. If your system has no Flatpak yet, as with a new Ubuntu, the first install
adds it and your system asks for your password once. That first install is also the longest: it brings about a
gigabyte of files that the others share.

### 4. Play something

Open a game and press **Install & play**. If its emulator, core or BIOS file is missing, the page says so and links to
where you get it. When you quit the game, its save goes to RomM.

If it doesn't start, open the `…` menu on the game's page and choose **Troubleshoot**.
[Troubleshooting](docs/troubleshooting.md) has the rest.

## What works where

| | Windows | macOS | Linux | Android |
| --- | --- | --- | --- | --- |
| Browse, install and play | yes | yes | yes | yes |
| Installs emulators for you | yes | yes | yes | opens the store or download page; on a TV, installs some |
| Save sync | yes | yes | yes | yes, [except where Android hides an emulator's saves](docs/android.md#flycast) |
| Big Picture | yes | yes | yes | yes, made for a TV |
| Kiosk mode | yes | yes | yes | not made for it |
| Controller set up for you | Azahar and RPCS3 | Azahar and RPCS3 | [ten emulators](docs/emulibrary.md#controller-input) | no |
| Signs emulators in to RetroAchievements | yes | yes | yes | [you do it in each one](docs/android.md#retroachievements) |
| Several accounts on one machine | yes | yes | yes | no |
| Updates itself | yes | downloads the package, you finish it | yes | yes, Android may ask |

**Known limits**

- The Windows and macOS packages aren't signed, so both systems warn you the first time.
- RomMArcade needs RomM to answer. It doesn't browse or start games while the server is off.
- Many of the newest platforms were added in 0.29.0 and haven't been tried with commercial games yet.
  [Which ones](docs/emulibrary.md#which-emulators).
- A Raspberry Pi with a real display hasn't been tested.
- Android is a preview. [What is not there yet](docs/android.md#what-is-not-there-yet).

## Questions

**Does it come with games or BIOS files?** No. It shows what is on your own RomM server.

**Is this part of RomM?** No. It is an independent app that uses RomM's API.

**Does it replace RomM's web page?** No. RomM still scans, matches and organizes your library. RomMArcade is for playing
it on a machine of yours, and links to RomM for the rest.

**Will it touch the emulators I have?** It finds and uses them. It binds your controller only where nobody has, and keeps
the original file.

**Can it lose my save?** It never picks a side by itself: when a save changed here and in RomM, the game waits until you
choose. A save it replaces is backed up first. [How sync works](docs/saves.md).

**What does it send, and where?** It talks to your RomM server, and to GitHub and the emulators' own sites for updates
and installs. It has no server of its own and no code that reports what you do.
[The whole list](docs/configuration.md#what-rommarcade-connects-to).

[More questions](docs/troubleshooting.md#questions)

## Getting help

- [Troubleshooting](docs/troubleshooting.md) covers what usually goes wrong.
- [Open an issue](https://github.com/jkoehler11/RomMArcade/issues) for a bug or an idea.
  [What to put in it](docs/troubleshooting.md#reporting-a-problem).
- [The Mattermost team](https://chat.koehlerkilleen.org/signup_user_complete/?id=8y5fzfzz9tdaxkw8ypo93f1ezo) is for
  questions and talk.

## Tech stack

| Layer | Built with |
| --- | --- |
| **Shell** | [Tauri 2](https://v2.tauri.app/): a frameless native window (WebKitGTK on Linux, WebView2 on Windows, WKWebView on macOS, the system WebView on Android) |
| **Core** | Rust: RomM over `reqwest` + rustls, downloads, save sync, the kiosk lock, a loopback server for covers, audio and uploads |
| **Page** | Vue 3, TypeScript, Vite, Vue Router, TanStack Query, PrimeVue 4, Tailwind CSS 4 |
| **Emulation** | [EmuLibrary](docs/emulibrary.md), a C++ library loaded at run time, for emulators, BIOS files, saves, updates and launching |
| **Android** | Tauri's mobile target and a small Kotlin plugin for intents, shared storage and RetroArch's cores |
| **Quality** | `cargo test` and clippy, Vitest, `vue-tsc`, a copy linter for every user-facing string, Python release checks, all on GitHub Actions |

[Development](docs/development.md#tech-stack) has the details.

## Documentation

| Guide | What's inside |
| --- | --- |
| [Finding and playing games](docs/library.md) | Home, the library, search, installing, what happens when you press Play |
| [Troubleshooting](docs/troubleshooting.md) | What to do when something doesn't work, questions, reporting a problem |
| [Configuration](docs/configuration.md) | Server addresses, pairing and permissions, installs sent from RomM, where files are, every setting, what the app connects to |
| [EmuLibrary](docs/emulibrary.md) | Every emulator and where it runs, installs, controllers, folders and launching |
| [BIOS files](docs/bios.md) | Which are missing, getting them from RomM, fixing misplaced ones |
| [Adding games](docs/uploads.md) | Uploading from a platform page, what RomM does with the file, scan and limits |
| [Saves](docs/saves.md) | How sync works, slots, conflicts, several accounts, emulator coverage |
| [Jukebox](docs/jukebox.md) | Soundtracks, uploading and retagging rips, multi-disc sets, OS media keys |
| [Collections](docs/collections.md) | RomM's lists and smart collections, membership, covers, permissions |
| [Genres](docs/genres.md) | Home rails from what you play, the pill filter on every game list |
| [Notes and achievements](docs/notes-and-achievements.md) | Per-game notes, RetroAchievements sign-in and the filter row |
| [The game page](docs/game-page.md) | What it shows, play time, troubleshooting, high scores and patches |
| [Updating](docs/updating.md) | The update button's states, install paths per platform, failures |
| [Themes](docs/themes.md) | The theme store, and how to make your own for the app and Big Picture |
| [Big Picture and Kiosk mode](docs/kiosk.md) | Controls, menus, videos, the screensaver, the PIN, starting it at boot |
| [macOS](docs/macos.md) | Installing the unsigned package, emulators on a Mac, BIOS folders |
| [Android](docs/android.md) | Phones, tablets and Google TV: installing the APK, linking a machine, RetroArch cores, what is missing |
| [Building the app](docs/building-tauri.md) | Packages, CI, Android builds and releasing |
| [Development](docs/development.md) | Source builds, tests, project layout, design notes |
| [Voice](docs/voice.md) | How the app's text is written |

## Development

The app is Rust (Tauri 2) with a Vue 3 + TypeScript page:

```bash
git clone https://github.com/jkoehler11/RomMArcade.git
cd RomMArcade
npm ci && npm --prefix frontend ci
npm run tauri dev
```

`python3 dev/mock_romm.py` starts a fake RomM server with invented games, so you don't need a real one to try a change.
[Development](docs/development.md) has the tests and the layout, and
[Building the app](docs/building-tauri.md) has the packages.

## License

MIT. RomMArcade is an independent client; RomM, [ROMulus](https://github.com/jkoehler11/ROMulus) and EmuLibrary remain
their authors' work.
