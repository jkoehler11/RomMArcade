# Android (preview)

RomMArcade runs on Android phones and tablets from the same code as the desktop app: the same Rust
core, the same page and the same EmuLibrary library, built for Android with Tauri's mobile target.
It is a preview. CI builds a debug APK on every change, and no release carries one yet.

<p align="center">
  <img src="images/readme-android.webp" alt="RomMArcade on a phone: the home banner, a game page and the search sheet" width="100%">
</p>

## Install

1. Open the latest run of the **android** workflow on GitHub Actions and download the
   `rommarcade-android-debug` artifact. It holds `RomMArcade-<version>-android-debug.apk`.
2. Copy the APK to the phone and open it, or install it from a computer with
   `adb install -r RomMArcade-*-android-debug.apk`.

Every CI build is signed with the same debug key, so a newer APK installs over the old one and
keeps your settings and pinned games.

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

## What is not there yet

- **Saves after play.** Saves are pulled before a game starts. Android does not say when the
  emulator closes, so the new save is not uploaded afterwards yet.
- **Arcade setup by QR code** (#623, #624, #626) and **companion mode** (#627), where the phone
  approves an arcade machine and then manages it. The phone app will list **This phone** first and
  each linked arcade by the name it was given.
- Kiosk mode, the tray, window controls and the Windows/Linux updater are desktop features and
  are left out.

## Building it

See [Building the app](building-tauri.md#android).
