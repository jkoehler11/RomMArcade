# Android (preview)

RomMArcade runs on Android phones and tablets from the same code as the desktop app: the same Rust
core, the same page and the same EmuLibrary library, built for Android with Tauri's mobile target.
It is a preview: every release carries an APK, and CI builds one on every change.

<p align="center">
  <img src="images/readme-android.webp" alt="RomMArcade on a phone: the home banner, a game page and the search sheet" width="100%">
</p>

## Install

1. Download `RomMArcade-<version>-android-debug.apk` from the
   [Releases](https://github.com/jkoehler11/RomMArcade/releases) page. For the newest code, the
   latest run of the **android** workflow on GitHub Actions has the same file as the
   `rommarcade-android-debug` artifact.
2. Open it on the phone (Android asks to allow installs from your browser or file manager), or
   install it from a computer with `adb install -r RomMArcade-*-android-debug.apk`.

Every APK, released or from CI, is signed with the same debug key, so a newer one installs over
the old one and keeps your settings and pinned games. Android does not update it by itself:
install the next release the same way.

## First run

Enter the RomM address and pair, as on the desktop. Games install into
`/storage/emulated/0/RomMArcade`, a shared folder emulators can read. The first install or Play
asks for Android's **All files access**; turn it on for RomMArcade and press the button again.

## Playing

RomMArcade asks EmuLibrary for the launch, then starts the emulator the Android way, with an
intent, not a command line. The game is handed over as a path in the shared folder (RetroArch) or
as a link RomMArcade shares with that emulator for the launch (Dolphin, PPSSPP and the others).

The app looks for the Android emulators EmuLibrary knows: RetroArch, Dolphin, PPSSPP (and Gold),
DuckStation, Flycast, melonDS, Azahar, Lime3DS and Eden. Android hides other apps unless an app
names them, so this list lives in the app's manifest and a test keeps it in step with EmuLibrary.

Android does not let one app install another. An emulator row whose install method is the Play
Store or a downloads page says **Play Store** or **Open page**; the button opens that page, and
the list refreshes when you come back to RomMArcade.

### Dolphin

- **First run.** Dolphin stops on the NKit warning for `.nkit.rvz` disc images and asks about
  usage statistics on a fresh install. RomMArcade answers both in Dolphin's own `Dolphin.ini`
  before a game starts, through the save folder connected in the Saves tab. Connect Dolphin's
  folder once (**Saves → Connect Dolphin saves**) and the prompts do not appear.
- **Saves.** The connected Dolphin folder is mirrored into
  `Android/media/com.rommarcade.app/dolphin-emu`, where EmuLibrary can scan saves and states.
  Saves restored by RomMArcade go back into Dolphin before a game starts, and a save written
  during play is uploaded when you return to RomMArcade.

### RetroArch

- **Cores.** RetroArch from the Play Store installs each core as an add-on. RomMArcade checks
  for the game's core before it starts RetroArch, and when the core is missing it says which one
  to download, with an **Open RetroArch** button. Download it under **Online Updater → Core
  Downloader**. No app can install a core for RetroArch.
- **File access.** RetroArch reads the game from the shared folder, so it needs **All files access**
  too: Settings → Apps → Special app access → All files access → RetroArch. Without it RetroArch
  opens on a black screen. Android does not let RomMArcade check this for another app.
- Some cores have a different name in the Play Store build (the N64 core is
  `mupen64plus_next_gles3`). RomMArcade matches the variant that is installed.

### Flycast

- **Saves.** Flycast keeps its VMU cards in `Android/data/com.flycast.emulator/files/data`, its
  own private folder. Android 11 and later hide another app's `Android/data` from every other
  app — All files access does not change that — so RomMArcade cannot read or sync those saves.
  The Saves tab names Flycast's folder and says so instead of listing another emulator's.
- **To sync Dreamcast saves.** Pick **RetroArch** in the game's **Play with** menu and install
  RetroArch's Flycast core (**Online Updater → Core Downloader → Flycast**). RetroArch keeps
  saves in the shared folder RomMArcade reads, so they sync and show up in the Saves tab.
- **To move saves by hand.** Flycast's **Settings → Home Folder → Export** copies its home
  folder (VMUs included) to a folder you pick, such as `RomMArcade/flycast-home`; **Import**
  copies one back. Export before switching emulator or before uninstalling Flycast.

## What is not there yet

- **Arcade setup by QR code** (#623, #624, #626) and **companion mode** (#627), where the phone
  approves an arcade machine and then manages it. The phone app will list **This phone** first and
  each linked arcade by the name it was given.
- Kiosk mode, the tray, window controls and the Windows/Linux updater are desktop features and
  are left out.

## Building it

See [Building the app](building-tauri.md#android).
