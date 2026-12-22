# Android (preview)

RomMArcade runs on Android phones and tablets from the same code as the desktop app: the same Rust
core, the same page and the same EmuLibrary library, built for Android with Tauri's mobile target.
It is a preview: every release carries an APK, and CI builds one on every change.

<p align="center">
  <img src="images/readme-android.webp" alt="RomMArcade on a phone: the home banner, a game page and the search sheet" width="100%">
</p>

## Install

1. Download `RomMArcade-<version>-android.apk` from the
   [Releases](https://github.com/jkoehler11/RomMArcade/releases) page. For the newest code, the
   latest run of the **android** workflow on GitHub Actions has the same file as the
   `rommarcade-android` artifact.
2. Open it on the phone (Android asks to allow installs from your browser or file manager), or
   install it from a computer with `adb install -r RomMArcade-*-android.apk`.

## Updates

RomMArcade looks for a new release by itself, as on the desktop, and offers it when it starts and
under **Updates**. Press **Install update** and it downloads the release, checks it against its
published checksum and hands it to Android. The first time, Android asks you to turn on **Allow from
this source** for RomMArcade. RomMArcade closes while it is replaced; open it again afterwards. Your
settings and pinned games stay.

Android asks you to confirm an update, except that Android 12 and later can skip the question once
RomMArcade has installed itself before.

**From 0.26.0 or older:** those versions cannot update themselves. Install the new APK over the old
one by hand once. They were debug builds with a debug key; on Android 9 and later the new APK
replaces them and keeps your settings.

## First run

Enter the RomM address and pair, as on the desktop. Or link a computer that is set up already
([below](#linking-an-arcade-or-a-desktop)): the phone takes the RomM address from its code. When RomM
is on your own network, Android 17 asks whether RomMArcade may reach nearby devices; allow it. Games install into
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

## Linking an arcade or a desktop

Scan a machine's QR code with the phone and two things happen: the machine signs in to RomM without
anyone typing a password on it, and the phone can manage its games. It is the same for **Arcade** and
**Desktop**.

**A new machine.** The first-run setup shows the code after you pick **Arcade** or **Desktop**.
**Set up without a phone** goes to the server step instead.

**A machine that is set up already.** Open **Settings → Phone** on it and press **Link a phone**. It
keeps the sign-in it has. A machine linked with 0.26.0 or older needs this once before the phone can
manage it.

1. On the phone, open the menu, tap **Scan a machine**, then **Scan the code**. The system camera
   works too: the `rommarcade://link` link opens the app on the same screen. The phone and the machine
   need to be on the same network. Android 17 asks whether RomMArcade may reach nearby devices.
2. A phone that is not signed in to RomM signs in first, with the machine's RomM address filled in
   when it has one, and then returns to the code.
3. Name the machine if you like. For a new one, check what it will be able to do and press **Set up**;
   for one that is set up, press **Link**. A phone that signed in by device pairing cannot approve a
   new device in RomM, so the app asks for the RomM username and password for that; they are used for
   the approval only and never saved.
4. The machine picker at the top of the app now lists **This phone** and the machine.

On Windows, allow RomMArcade on private networks when the firewall asks. A code works for ten minutes,
and a declined or expired one gets **New code**.

### Managing its games

Pick the machine in the picker to see its installed games and downloads, uninstall a game or cancel a
download. To add one, open the game on the phone and press **Install** beside the machine's name.

The machine has to be online: RomMArcade running on it (its window may be closed to the tray), on the
same network as the phone. When it is not, its page says **Offline** and nothing can be changed. Both
need to use the same RomM server.

**Forget this machine** unlinks it on the phone, and on the machine when that is online. The machine
lists its phones under **Settings → Phone**, where each can be removed.

### How it is protected

The QR code holds a secret that is never sent over the network. The phone signs every request with it,
each request works once, and the machine signs its answers. A machine listens (TCP and UDP port 27846,
or another TCP port when that is taken) only while a phone is linked, and answers nobody else. The
kiosk PIN is needed to show a code and not asked again on the phone. Requests are signed, not
encrypted, so someone on your network could see which games are listed.

## What is not there yet

- Starting a game on a linked machine, or changing its settings, from the phone (#627).
- Managing a machine from another network.
- Kiosk mode, the tray, window controls and the Windows/Linux updater are desktop features and
  are left out.

## Building it

See [Building the app](building-tauri.md#android).
