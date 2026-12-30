# The game page

Everything RomM knows about a title lives on one page: a hero across the top, then a reading column
with the tabs and a rail on the right that never scrolls away. Three surfaces are worth knowing in
detail: the rail, the Overview's metadata grid, and the Patcher.

| Tab | What's on it |
| --- | --- |
| **Overview** | Play time, the summary, what RomM scraped, the video, screenshots and similar games |
| **Saves**, **States** | [Every version of your save](saves.md), and save states |
| **Notes** | [Your notes](notes-and-achievements.md#notes) |
| **Achievements** | [The game's RetroAchievements](notes-and-achievements.md#achievements), when it has any |
| **Highscores** | [An arcade game's score table](#highscores), when hi2txt can read it |
| **Soundtrack** | [The game's music](jukebox.md#managing-a-games-soundtrack) |
| **Files** | [Every file RomM holds for it](#files) |
| **Media** | [Manuals, walkthroughs and your screenshots](#media) |
| **Patcher** | [Applying a patch](#patcher) |

The page uses two columns wherever the window can hold them (`--side-w` rail plus a reading column,
so from about 1100px wide). Below that the rail stacks under the hero, because a 320px column beside
a 400px one is two columns of nothing.

## Header

The header carries the cover, title, and the facts that change what the rest of the page is about:
how many versions there are, whether the game is multi-file, and — with RomM 5.5 — the file's
**release type** (`Hack`, `Translation`, `Prototype`, `Demo`, `Mod`, `Update`, `DLC`, `Patch`). A
plain game file gets no release chip; only the unusual ones are labelled. Size, year, version and
where the file lives are facts about the file and sit in the rail instead, so the header stays a
heading rather than a row of chips.

Under the title sit up to three facts, each shown only once it is known: RomM's average review
**score** out of 100, the **achievements** earned with a progress bar (when RomM has a
RetroAchievements account), and when this computer **last played** the game. The summary and the
genres are on the Overview only.

The hero's right side carries the page's one primary action — **Play**, **Install & play**,
**Install game**, **Turn on emulation** or **Manage emulator**, whichever the state calls for —
and, once the game is installed, the `…` button beside it. That menu holds only what the page has no
button, link or tab for: **Troubleshoot**, **Reset Play Time** when this machine has time for the
game, and **Update <emulator>** when a launch stopped on a pending emulator update. A blocked launch
says why in the button's title.
While an install is in flight the primary button shows its progress and a **Cancel** button sits
beside it, so the transfer can be stopped without leaving the page.

The hero's background is the game's wide banner art when RomM has any: a `hero` artwork slot once
the server provides one, otherwise ScreenScraper's `fanart`, otherwise the first screenshot. The
app caches the picked image. A game with no wide art, or whose banner fails to load, gets one drawn
from its console's controller, in the colours of its cover.

## The rail

The right-hand rail is the page's action and metadata panel, drawn as two stacked cards like a
launcher's action rail beside a specs panel: the actions card first, then the save, launch and
file details. It is sticky: switching tabs never moves the thing you press, and a scroll through
the Overview never takes Play off screen.

- **The secondary actions**: **Install only** while the hero offers **Install & play**, **Favorite**,
  **Pin to sidebar**, **Play next**, **Uninstall** when installed, **Manage emulator**, and
  full-width rows for **Open in RomM** and **Open in Steam** when RomM has a Steam match. Favorites
  and Play Next are RomM collections, so a press only flips the button once RomM has answered.
  Pins stay on this machine: the pinned game appears under **Pinned** in the left sidebar
  with a small cover (and can be unpinned from that row). A card's right-click (or its `…` button)
  opens the full action menu, because a card shows none of these: Play/Install, Game page,
  Add/Remove from Favorites, Pin to/Unpin from sidebar, Queue in/Remove from Play Next, Saves,
  Achievements, Open in RomM and Uninstall, plus the three the hero's `…` button has. Both menus
  read one registry, so they agree on names and order.
- **Launch line** — the emulator and core, and the **Play with** picker when EmuLibrary offers more
  than one emulator for the platform. The choice is saved per platform and rebuilds the page in
  place. See [emulibrary.md](emulibrary.md#choosing-the-emulator).
- **Save line** — how fresh the save you are about to use is, and whether this machine and RomM hold
  the same one.
- **This file** — year, size, version, whether it is installed here, how many files, the
  file name, the game folder and the install path. Label at the left edge, value at the right; the
  path gets the full width because a path is read left to right.

## Overview

Below the summary, the page shows what RomM scraped:

- **Players** and **Age rating** as labelled cards. A rating is a small plaque in the colour its
  board gives it, with the board's name at the foot (PEGI 12, ACB MA 15+, ESRB T) when RomM's
  provider metadata carries the category; a value too long for a plaque stays as text beside a
  shield. The app draws the plaques itself: IGDB's own pictures cannot be loaded from outside its site.
- **Genres, Developers, Publishers, Companies, Franchises, Collections** as chip groups in the
  same card grid.
  Developers and publishers are shown when RomM has them; otherwise the merged **Companies**
  list takes their place, exactly as RomM's own page does. A genre opens its own page; the other
  names open the group RomM generates for them. RomM makes a group only from three games up, so a
  name without one is plain text.
- **How long to beat** (main story, main + extra, completionist, all styles) when RomM has
  HLTB data for the title.
- **Video**: the gameplay video, when RomM keeps one. It streams from RomM once you press play, and the
  Jukebox pauses for it. RomM doesn't collect videos by default; [kiosk.md](kiosk.md) says how to get them.
- **Screenshots**, right above **Similar games**: RomM's scraped ones and your own, up to eight,
  opening in a gallery with next and previous. **Show all** leads to the **Media** tab, where they
  are uploaded and deleted.

Every group hides itself when it is empty, so a title with no scraped metadata shows no empty
boxes. **Your collections** is the separate block for the RomM collections you put this game
in — it is not the same as the scrape's **Collections** group, which comes from IGDB.

## Similar games

The section has two sources behind one toggle:

- **RomM** (default) asks the server's similarity index for games *in your library* that
  resemble this one. Each card shows the cover, name, platform and the first reason (for
  example `Shenmue`, `Sega AM2`, or `1990s`). Clicking a card opens that game's page.
  RomM's index can name an entry the shelf refuses — a save or a stray file it scanned as a
  game — so the card opens the playable file for that game instead; a row whose game has no
  playable file is left out.
- **IGDB** uses the similar-games list on the game's IGDB record. These are not necessarily
  in your library. Clicking one asks RomM whether the IGDB id belongs to a local game; if it
  does, you land on that game's page, otherwise the IGDB page opens in a new tab.

The toggle remembers the last source on this machine. The section disappears when neither
source has a result, and an older RomM without the similarity route simply leaves the RomM source empty — it is not an
error.

## Patcher

The **Patcher** tab applies a patch on the RomM server and saves the result on this machine.
RomM does the work (its RomPatcher.js engine); RomMArcade only streams the request and the
response.

1. Pick the **game file** to patch. Multi-file archives expose a second picker for the member
   inside the archive.
2. Pick a **patch file** that RomM already lists for this game, or **upload** one. The upload
   is never stored in the library.
3. Optionally type an output name. The extension stays the base file's extension.
4. **Apply patch.**

Where the result goes:

- the platform's game folder when EmuLibrary reports an absolute folder for it;
- otherwise your **Downloads** folder.

The file is written as a hidden `.part` file and renamed into place, so an interrupted patch
cannot leave a half-written ROM under the real name. RomMArcade will not overwrite an existing
file; choose another name instead.

The formats offered come from RomM's own heartbeat (`ROM_PATCHER.SUPPORTED_EXTENSIONS`), not a
hardcoded list. RomM caps a patch input at its configured `ROM_PATCHER_MAX_FILE_SIZE_BYTES`
(4 GiB by default) and can take a while on a large disc — the page stays open until the service
answers.

**Add the patched game to RomM too** uploads the saved file through RomM's chunked upload and
queues a platform scan. It needs `roms.write` (and `tasks.run` for the scan); without them RomM's
refusal is shown and the local file stays. Off by default.

Patching is an operator action: in kiosk mode the apply request is refused like every other
write, while the rest of the page stays readable.

## Media

- **Manual** shows the game's manual inside the app. **Redownload** has RomM fetch it again, and you can upload one of
  your own.
- **Walkthrough** takes a file you upload or the address of a guide on GameFAQs, which RomM fetches.
- **Screenshots** has your own. Upload them here, open one to see it large, or delete it.

PDF, Markdown, text and picture files open in the app. Anything else has a link that opens it in your browser. All of it
is kept in RomM, so it is there on your other machines.

## Files

The **Files** tab lists every file RomM holds for the game — the ROMs, plus a patch, a
manual or a soundtrack track that lives in the same folder.

- **Each ROM carries RomM's database check.** RomM looks a game's hashes up once, in
  Hasheous (No-Intro, Redump, MAME, TOSEC, FBNeo, WHDLoad, PureDOS) and in the
  RetroAchievements list, and records which databases matched. A file row shows
  `Verified · <database>` when its own hashes are the ones that matched, or when
  nothing can be attributed (one archive holding the whole game, a folder whose hashes
  are its files' put together) and the game as a whole matched. A row that no database
  recognised says `Not verified`; a manual, a patch or a track is never checked and
  carries no badge. Hovering the badge names the matched database and the digest.
- **A ROM can be removed from here.** The trash button beside a ROM deletes that file
  from the server's disk, one file at a time, and repaints the tab.
- **The last ROM removes the game.** When the file is the game's only ROM, the
  confirmation says so and RomMArcade removes the whole game instead: RomM's file route
  would leave a game with no files behind, so the row, its folder and the game's
  resources go together. A copy installed on this machine is left alone, and the page
  moves to the platform after the toast.
- **Removing needs `roms.delete`.** RomM gates this on the `roms.write` scope *and*
  permission on the account to delete ROMs; a read-only pairing is told exactly that
  instead of failing silently. Kiosk mode refuses the write like every other one.

## Choosing the emulator

When EmuLibrary offers more than one emulator for the platform, the launch line under the game's
actions holds a **Play with** dropdown. It lists every candidate — `(not installed)` when the
machine does not have one — plus **Automatic**, which lets EmuLibrary pick (an installed build
first, then the platform's default). The choice is saved per platform for this installation and
is what the rest of the page follows: launcher name, RetroArch core, BIOS summary, save-state
folder, save sync, Play, and the Achievements tab's RetroAchievements message. Choosing another
emulator rebuilds the page in place, so the tab stays where it was while the name and state
change with it. See [emulibrary.md](emulibrary.md#choosing-the-emulator).

## When a core is missing

RetroArch is one application that runs a platform through a libretro core, so "RetroArch is
installed" is not the same as "this game can start". When the chosen launcher is RetroArch and
none of the platform's preferred cores is installed, the page says so in a banner and Play stays
disabled. The banner's action opens the platform page, whose **Emulator** button carries the
**Cores** tab where the missing core can be downloaded.

A missing core blocks Play only when nothing else could run the game. If another emulator for the
platform is installed, the launch stays enabled and the **Play with** picker above is the way to
switch to it.

The page is about the game: BIOS and emulator management are the platform's own surface and live
on `/platform/<slug>`, behind its **BIOS files** and **Emulator** buttons. The BIOS banner above
points there too rather than opening the manager inside the game page.

## Play time and Troubleshoot

**Your Play Time** sits at the top of the Overview once this computer has a session to show. The
backend starts a watcher when Play launches the emulator and records the session when the process
closes; the last 500 sessions are kept in the local state file (sessions shorter than 10 seconds
still add their seconds but are not listed as sessions). The card draws the last 14 local days as
bars beside **Played**, **This Week**, **This Month**, **Sessions** and **Longest**. The game page
asks the service again every 30 seconds and when the window comes back from the game, so returning
from play shows the finished session without a reload. **Reset Play Time** in the action menu, shown
once the game has local play time, clears this computer's totals, sessions and last-played mark after
confirmation. Kiosk mode refuses the reset; play itself stays allowed.

**Troubleshoot** in the action menu (installed games only) opens a modal whose checks come from the
service, so they read the same state Play does:

- the installed game file is there and readable, its folder can be written to, and the drive has
  room;
- the platform has an emulator and (for RetroArch) a core, and the emulator's BIOS and storage
  files are present;
- what the emulator printed on this game's last launch, from `launcher.log`, with a missing-file or
  missing-library line raised as a problem and the last 12 lines shown as a monospace block.

Each check has a level (green check, amber warning, red cross, or information); problems are listed
first and the captured output last. Where the fix lives on another page, the check carries a button
that closes the modal and opens the platform or emulators page. **Check again** re-runs the checks
in place; **Close** dismisses it. There is no reporting or upload from this dialog.

## Highscores

Arcade games keep their high-score table in the memory they save: MAME writes
`nvram/<machine>/nvram` (or `eeprom`, `saveram`, … — the memory device's tag), and the hiscore
plugin writes `hi/<machine>.hi`. Each machine stores its table differently, so reading one is a
decoding job. **hi2txt** is the tool for it, and the tab is that tool's output rather than a second
implementation of it: RomMArcade runs the copy on this machine and shows the tables it prints.

- **Only machines hi2txt describes get the tab.** The list of supported machines ships with
  RomMArcade (names only), so a game the tool cannot read has no Highscores tab at all instead of
  an empty one. Once hi2txt is installed, its own `db` is what decides.
- **The tool itself is not bundled.** hi2txt's XML descriptions are GPL and stay the user's:
  Settings → **Highscores** takes the path to `hi2txt.jar` (which needs a Java runtime) or to an
  `openhi2txt` binary, plus an optional `hiscore.dat`. With nothing set, RomMArcade looks in
  `<data>/hi2txt`, then on `PATH` (`hi2txt`, `openhi2txt`); `ROMARCADE_HI2TXT` overrides both.
- **Where the file came from is on the page.** The head of the tab names the file (`hi/1941.hi`,
  `nvram/altbeast/nvram`) and when it was last written, because a table read from a file the game
  has not touched since last year is a different thing from one written today. **Read again**
  re-reads it after a play.
- **Every other state is a sentence, not an empty box.** A machine that was never played says MAME
  has not saved a score yet; a missing tool says so and links to the setting; a file the
  description cannot match reports what hi2txt answered.

The tab reads the same folders EmuLibrary reports as the platform's saves, so a MAME installed as
a native build, a Flatpak or through EmuDeck is found without a second path setting. Scores are
read only: RomMArcade never writes to an NVRAM file, and a file named `<machine>.nv` is decoded
from a temporary copy rather than renamed in place.
