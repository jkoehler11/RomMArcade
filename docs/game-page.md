# The game page

Everything RomM knows about a title lives on one page. Three surfaces are worth knowing in
detail: the Overview's metadata grid, Similar games, and the Patcher.

## Header

The header carries the cover, title, and a row of facts about the file: size, whether the game is
multi-file, how many versions there are, whether it is installed here, the year, and — with RomM
5.5 — the file's **release type** (`Hack`, `Translation`, `Prototype`, `Demo`, `Mod`, `Update`,
`DLC`, `Patch`) and the parsed **version** from the file name. A plain game file gets no release
chip; only the unusual ones are labelled.

**Open in RomM** opens the game in RomM's web UI. A Steam-matched game also gets **Open in Steam**,
which hands `steam://rungameid/<id>` to the Steam client — RomM fills that id during a scan.

## Overview

Below the summary, the page shows what RomM scraped:

- **Players** and **Age rating** as labelled rows. Ratings are labelled with their provider
  (`PEGI: 12`, `ACB: MA 15+`, `ESRB: T`) when RomM's provider metadata carries the category;
  an unrecognised value stays as its raw text.
- **Genres, Developers, Publishers, Companies, Franchises, Collections** as chip groups.
  Developers and publishers are shown when RomM has them; otherwise the merged **Companies**
  list takes their place, exactly as RomM's own page does.
- **How long to beat** (main story, main + extra, completionist, all styles) when RomM has
  HLTB data for the title.

Every group hides itself when it is empty, so a title with no scraped metadata shows no empty
boxes. **Your collections** is the separate block for the RomM collections you put this game
in — it is not the same as the scrape's **Collections** group, which comes from IGDB.

## Similar games

The section has two sources behind one toggle:

- **RomM** (default) asks the server's similarity index for games *in your library* that
  resemble this one. Each card shows the cover, name, platform and the first reason (for
  example `Shenmue`, `Sega AM2`, or `1990s`). Clicking a card opens that game's page.
- **IGDB** uses the similar-games list on the game's IGDB record. These are not necessarily
  in your library. Clicking one asks RomM whether the IGDB id belongs to a local game; if it
  does, you land on that game's page, otherwise the IGDB page opens in a new tab.

The toggle remembers the last source in this browser (`localStorage`, key
`rommarcade.similar.source`). The section disappears when neither source has a result, and
an older RomM without the similarity route simply leaves the RomM source empty — it is not an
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
