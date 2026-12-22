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

Every platform in the catalogue has an Android emulator except PlayStation 5 and Taito Type X.
Most use RetroArch. The others are Dolphin, PPSSPP, DuckStation, ARMSX2, NetherSX2, Flycast,
melonDS, Azahar, Lime3DS, Eden, Cemu, Vita3K, aPS3e, aX360e, X1 BOX, BachataS4 and MAME4droid. Android hides other apps unless an app
names them, so this list lives in the app's manifest and a test keeps it in step with EmuLibrary.

Android does not let one app install another. An emulator row whose install method is the Play
Store or a downloads page says **Play Store** or **Open page**; the button opens that page, and
the list refreshes when you come back to RomMArcade.

Some emulators need something done inside them once: choosing a folder, or importing a BIOS or
firmware they keep where no other app can write. The game page lists those steps until you press
**Done**, and the platform's emulator list keeps showing them.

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
- **Two versions.** The Play Store version has 50 cores. Platforms whose core is not among them
  (Vectrex, PC-98, ZX81 and others) need the version from
  [retroarch.com](https://www.retroarch.com/?page=platforms), which can download every core and
  installs beside the first. RomMArcade offers the right one for each platform.
- **File access.** RomMArcade copies the game into RetroArch's own folder
  (`Android/media/<package>/RomMArcade`) before it starts, because the Play Store version cannot
  read any other. BIOS files go to `RetroArch/system` beside it.
- Some cores have a different name in the Play Store build (the N64 core is
  `mupen64plus_next_gles3`). RomMArcade matches the variant that is installed.

### RetroAchievements

Sign in inside each emulator. On a computer RomMArcade writes the account into the emulators'
settings; Android hides those files from every other app, so the **Emulators** page and a game's
**Achievements** tab say where to sign in instead.

| Emulator | Where |
| --- | --- |
| RetroArch | **Settings → Achievements** |
| PPSSPP | **Settings → Tools → RetroAchievements** |
| DuckStation | menu, then **App Settings → Achievements** |
| Dolphin | Dolphin's settings, in 2512 or newer |
| Flycast | Flycast's settings |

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

## Setting up an arcade from the phone

A phone that is signed in to RomM can approve a new arcade machine, so the arcade gets its own
RomM token without anyone typing a password on it.

1. On the arcade, open setup. The first-run wizard's **Arcade** choice goes straight to the phone
   screen; later it is the **Set up with your phone** button on the server step (Settings →
   **Run setup again**). Press **Show the code**.
2. The arcade shows a QR code, its name and its address, then a pairing code. On Windows, allow
   RomMArcade on private networks when the firewall asks. The code works for ten minutes and the
   arcade stops listening when the screen closes.
3. On the phone, open RomMArcade (signed in to the same RomM server) and press **Scan an arcade**
   in the sidebar, then **Scan the code**. Scanning the code with the system camera works too: the
   `rommarcade://link` link opens the app on the same screen. The phone and the arcade need to be
   on the same Wi-Fi.
4. Confirm **Set up this arcade?**, name it if you like, and press **Set up**. A phone that signed
   in by device pairing cannot approve a new device in RomM, so the app asks for the RomM username
   and password for this step; they are used for the approval only and never saved. Scopes your
   RomM account cannot grant are listed, and **Set it up with the rest** has to be ticked before
   **Set up** turns on.
5. The arcade shows `Linked to <server> as <user>` and goes on to game folders. The
   phone's machine picker (top of the app) now lists **This phone** and the linked arcade by the
   name it was given. Picking the arcade opens its page: name, server, linked date, last seen
   address, and **Forget this arcade**, which drops it from the phone and leaves RomM alone.
6. A declined or expired code gets **New code** on the arcade. **Set up without a phone** returns
   to the server step.

A linked arcade currently has only that info page on the phone. Managing it from the phone
(companion mode, #627) is not built yet.

## What is not there yet

- **Companion mode** (#627), where the phone manages a linked arcade and browses its library.
- Kiosk mode, the tray, window controls and the Windows/Linux updater are desktop features and
  are left out.

## Building it

See [Building the app](building-tauri.md#android).
