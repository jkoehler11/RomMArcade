# Android (preview)

RomMArcade runs on Android phones and tablets, and on [Google TV](#google-tv-and-android-tv), from the same code as the desktop app: the same Rust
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

### With F-Droid

RomMArcade has its own F-Droid repository. It isn't in F-Droid's main catalogue, so add the address once:

1. In the F-Droid app, open **Settings → Repositories** and press **+**.
2. Scan the QR code on [the repository's page](https://jkoehler11.github.io/RomMArcade/fdroid/repo/), or enter this
   address:

   ```text
   https://jkoehler11.github.io/RomMArcade/fdroid/repo?fingerprint=9863d29485e98fb9a873403651f4d3323e659ad66cd281fe6328e192c98675ae
   ```

3. Search for RomMArcade and install it.

The repository has the version marked **Latest** on the Releases page. On Android 9 and later it installs over a copy
from there, and the other way round. On Android 7 and 8 the two don't mix: uninstall one before you
install the other, and update it from where you got it.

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

Every platform in the catalogue has an Android emulator except PlayStation 5, Taito Type X and
Solarus.
Most use RetroArch. The others are Dolphin, PPSSPP, DuckStation, ARMSX2, NetherSX2, Flycast,
melonDS, Azahar, Lime3DS, Eden, Cemu, Vita3K, aPS3e, aX360e, X1 BOX, BachataS4, MAME4droid, Ruffle,
EKA2L1, OpenBOR and Visual Pinball. Android hides other apps unless an app names them, so this list
lives in the app's manifest and a test keeps it in step with EmuLibrary.

EKA2L1 and OpenBOR take no game from another app. Play opens the emulator, and you pick the game there.

On a phone or tablet an emulator row whose install method is the Play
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

## Google TV and Android TV

The same APK runs on a TV with Google TV or Android TV and on TV boxes, 32-bit ones included. A TV is
played like a cabinet: RomMArcade opens in Big Picture, and the first start shows a QR code to scan
with your phone.

### Install it on a TV

A TV has no web browser, so a computer on the same network installs the APK once:

1. On the TV, open **Settings → System → About** and press OK on **Android TV OS build** seven times.
2. Open **Settings → System → Developer options** and turn on **USB debugging**.
3. On the computer, run `adb connect <the TV's address>:5555`, then
   `adb install -r --user 0 RomMArcade-<version>-android.apk`. The TV asks once whether to allow the
   computer. `--user 0` installs it for the main profile only: without it a TV with several profiles
   lists RomMArcade twice under **Install unknown apps**, and only one of the two is yours.

A TV that has **Wireless debugging** instead shows a port of its own there; pair with `adb pair`
first. Later versions install from RomMArcade itself, under **Updates**.

### First start

1. The TV shows a QR code. On your phone, open RomMArcade, tap **Scan a machine** and scan it. The
   TV puts up a new code by itself when one runs out. **Set up without a phone** lets you type the
   address with the remote.
2. Approve the TV on the phone. That signs it in to RomM.
3. Allow file access, so emulators can read the games. Android 13 and later open a page for it.
   Android 11 and 12 have no such page on a TV: run the command RomMArcade shows on the computer, and
   the setup goes on by itself.

   ```bash
   adb shell appops set --uid com.rommarcade.app MANAGE_EXTERNAL_STORAGE allow
   ```

Big Picture opens after that, and every time RomMArcade starts. **Settings → Kiosk** has the switch.

### With the remote or a controller

The arrows move, OK presses, and Back goes back; Back in Big Picture shows the TV's home screen.
**Library** at the top of Big Picture opens the rest of the app: the library, the emulators and the
settings. Most emulators need a controller for the games themselves.

### Emulators on a TV

**Emulators** lists only what runs on the TV. **Play Store** opens the emulator in the TV's store.
**Install** downloads the emulator's own build for the TV's processor, checks it and hands it to
Android, which asks you to confirm. The first time, turn on RomMArcade on the page for unknown apps.
Android 11 closes RomMArcade when you do: open it again and press **Install** once more.

For RetroArch, use **Play Store**. Google Play Protect stops its own download ("Unsafe app blocked"),
because that build targets an old Android; **More details → Install anyway** gets past it.

Many TV boxes run a 32-bit Android even on a 64-bit chip. RetroArch, PPSSPP, Flycast, melonDS, Ruffle
and OpenBOR have 32-bit builds. Dolphin, the PlayStation 2, 3 and 4 emulators, Azahar, Vita3K, Eden,
Cemu, EKA2L1 and Visual Pinball do not, and the list says so.

Games go to the TV's own storage, which is small on many boxes.

## Linking an arcade or a desktop

Scan a machine's QR code with the phone and two things happen: the machine signs in to RomM without
anyone typing a password on it, and the phone can manage its games. It is the same for **Arcade**,
**Desktop** and a TV.

**A new machine.** The first-run setup shows the code after you pick **Arcade** or **Desktop**; a TV
shows it at once.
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
download. To add one, open the game anywhere in the app and press **Install**.

**While a machine is picked, the app acts on it.** Install, Play and Uninstall, the downloads, saves and
states, emulators and BIOS files are all that machine's, and games show whether they are installed
there. Pick **This phone** to go back. Settings, sign-ins, favorites and notes stay the phone's. Playing
and everything else past installing need 0.27.0 or newer on the machine; an
older one says it has to be updated. Two things have to be done at the machine: signing in to
RetroAchievements with a password, and patching with a file that is not in RomM.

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
encrypted, so someone on your network could see which games are listed, and what is asked of the machine.

## What is not there yet

- Games sent from RomM with **Install on device** arrive only while the app is open. RomM keeps them
  for 2 days, so they start when you open it. [How it works](configuration.md#installs-sent-from-romm).
- Changing a linked machine's settings from the phone (#627).
- Managing a machine from another network.
- On a TV: Dolphin's save folder, which is connected with a file picker TVs do not have.
- The tray, window controls and `rommarcade` commands are desktop features and are left out.
- Kiosk mode locks RomMArcade, not the device: Android's Home button still leaves the app.
- Switching between [several accounts](saves.md#several-accounts-on-one-machine).

## Building it

See [Building the app](building-tauri.md#android).
