# Finding and playing games

How to get around the app, find a game, install it and play it. The game page has [a guide of its own](game-page.md),
and so does [Big Picture](kiosk.md).

## The sidebar

| Page | What's on it |
| --- | --- |
| **Home** | A featured game, what you were playing, what is ready to play, what is new, your platforms, and rows of genres |
| **Library** | Every game in RomM, in one grid |
| **Platforms** | Every system, together or by company |
| **Installed** | The games on this machine, and what you played last |
| **Activities** | Downloads and uploads, running and finished |
| **Updates** | New versions of the app and of the emulators it installed. [Updating](updating.md) |
| **Collections** | RomM's collections. [Collections](collections.md) |
| **Jukebox** | Every soundtrack on the server. [Jukebox](jukebox.md) |
| **Emulators** | Installing emulators, RetroArch's cores, game folders, RetroAchievements. [EmuLibrary](emulibrary.md) |
| **Achievements** | Your RetroAchievements progress across the library. [Achievements](notes-and-achievements.md) |

**Big Picture** and **Settings** are at the bottom, with **Collapse**, which shrinks the sidebar to its icons. The line
under them says whether RomM is answering.

Games you pin are in the sidebar too, under **Pinned**.

## Home

From the top down:

- **The banner** goes through a few featured games, with **Play** or **Install & play** on each.
- **Continue playing** has the games you played last on this machine.
- **Ready to play** has the ones that are installed.
- **Recently added** has the newest in RomM.
- **Platforms** has the systems with games.
- **Genre rows** come last, with the genres you play most first. [Genres](genres.md) says how they are picked.

A row with nothing in it isn't shown, so a new machine has a shorter page. **See all** opens a row as a page.

## Library

**Library** is the whole catalog in one grid. The strip above it narrows it down:

- **Platforms** and **Genres** each take several picks. A game shows when it has any of the genres you picked, on any of
  the platforms you picked. Each pick becomes a pill you can remove, and **Clear filters** drops them all.
- The **sort** list has Name A–Z, Newest added, Newest released, Highest rated, Longest first, Largest first and
  Platform A–Z. Length is how long the game takes to beat.
- The buttons at the top right switch between covers and a **list**. The list has columns for platform, size, dates,
  rating, length, languages and regions. Press a column's heading to sort by it.

A platform's page has the same tools for that platform's games, with **Upload game**, **Emulator** and **BIOS files**
beside them.

## Search

Press **/** to go to the search box and type, or press **Ctrl+K** (**Cmd+K** on a Mac) or click the box to open the
search window. It looks for more than games:

| Group | What it finds |
| --- | --- |
| **Games** | Games in RomM |
| **Soundtracks** | Tracks in the Jukebox |
| **Saves** and **States** | What RomM keeps for your games |
| **BIOS** | BIOS files in RomM |
| **Installed games** | Games on this machine |

Type at least two characters. The up and down arrows go through the results and Enter opens one. If your RomM server
doesn't offer one of the groups, the window says so under that group and shows the rest.

## Platforms

**Platforms** starts with the systems that have games. **Without games** shows the ones RomM knows that are still empty,
and **All systems** and **By company** change how they are grouped. Each card says how many games there are and how many
are on this machine.

**Add platform** makes a new one in RomM. [Adding games](uploads.md) covers that, and uploading.

A platform this machine can't run well can be hidden here without touching RomM, in **Settings → Platforms**.
[Suggested hides](kiosk.md#suggested-hides-for-weak-hardware) has more.

## What you can do from a cover

Right-click a game, or press its `…` button. The menu can play or install it, open
its page, add it to Favorites or Play Next, pin it to the sidebar, open its saves or achievements, open it in RomM and
uninstall it. **Troubleshoot** is there once the game is installed.

- **Favorites** and **Play Next** are collections in RomM, so they follow your account to other machines.
- **Pins** stay on this machine.

## Installing a game

Press **Install**, or **Install & play** to start it as soon as it is there.

1. RomMArcade checks that there is room. It leaves at least 64 MB free.
2. It downloads the game from RomM into the platform's folder. Two downloads run at a time and the rest wait.
3. A disc image inside an archive is unpacked, because emulators can't open a disc from inside one. Arcade sets stay
   archives, because that is how their emulators want them. So do most cartridge games, which RetroArch opens as they are.

You can close the window while it runs. RomMArcade goes on in the tray. If you quit it halfway, or the machine loses
power, the download continues from where it was the next time RomMArcade starts.

`.zip` and `.7z` need nothing extra. Unpacking a `.rar` needs 7-Zip or `bsdtar` on Linux and macOS. Windows has what
it takes.

To change how many downloads run at once, set `downloads.concurrency` in
[`config.json`](configuration.md#every-setting).

**Where it goes.** The [game folders](emulibrary.md#directory-structures) EmuLibrary uses, one per platform. The game's
page shows the full path once it is installed.

**From somewhere else.** RomM 5.4 and newer can [send a game to this machine](configuration.md#installs-sent-from-romm)
from any browser, and so can [the Android app](android.md#managing-its-games).

## Playing

**Play** does all of this:

- Checks that the emulator, its core and its BIOS files are here. If something is missing, the page says what, and links
  to where you get it.
- Asks about an emulator update, if there is one. You can play without it.
- Sets up your controller, for the emulators [on this list](emulibrary.md#controller-input), if you haven't.
- Pulls the newest save from RomM. If the save changed on both sides, the game doesn't start and you choose which one to
  keep. [Saves](saves.md#around-a-launch) has the rules.
- Starts the emulator, full screen unless you turned that off in **Settings → Emulators**.
- Pushes your save to RomM when the emulator closes, and adds the time to **Your Play Time**.

If the emulator stops within its first seconds, RomMArcade shows what it said.
[Troubleshooting](troubleshooting.md#a-game-doesnt-start) goes on from there.

## Uninstalling a game

**Uninstall** deletes the game's files from this machine. Your saves stay, here and in RomM, and the game stays in RomM.

RomMArcade only deletes what is inside its own game folders.

**Installed → Check files** looks for games whose files are gone, for example because you deleted them in a file manager,
and takes them off the list. It deletes nothing.
