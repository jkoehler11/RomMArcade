# Notes and achievements

Two game tabs read straight from RomM: **Notes**, which are RomM's own per-game notes,
and **Achievements**, which are the RetroAchievements that RomM has matched to the game.

<p align="center">
  <img src="images/readme-achievements.webp" alt="The achievements tab with filters and earned state" width="100%">
</p>

## Notes

Notes are RomM's notes for that game and that account — the same notes you see in
RomM's web UI. Write one in the app and it appears there; write one there and it is
here next time the tab opens. Each note can be edited in place or deleted.

A note is **Private** unless you tick **Share with everyone on RomM**. Then it says **Shared**, and everyone with an
account on the server can read it.

Create, edit and delete need RomM's `roms.user.write` scope. Without it the tab is
read-only and says so.

## Achievements

The header summarises the set: achievements earned out of the total, points earned
out of the total, hardcore count, and how many are marked progression — plus how many
are missable, in amber, when the game has any. The thin bar under the achievements
count is the share of achievements earned.

### Signing the emulator in

RomM shows the list; the emulator is what reports progress, and an emulator that is
not signed in to RetroAchievements plays the game and earns nothing. The tab says
which case it is before the session starts. It follows the game page's **Play with**
picker: choosing another emulator for the platform rebuilds the tab around that
emulator's own account, BIOS and core, so the name and the state always match what
will actually launch.

| What the tab shows | What it means | What to do |
| --- | --- | --- |
| green **Signed in as …** | this machine's emulator has the account and achievements are on | nothing — progress counts |
| amber **Achievements are off in …** with **Turn it on** | the account is saved (in the emulator and in RomMArcade), but the emulator's enable flag is off | press **Turn it on**; the account is re-applied without retyping the password |
| amber **Achievements are off in …** with **Open Emulators** | the emulator holds an account RomMArcade did not save, so turning it on needs the password again | sign in on the Emulators page |
| amber **RetroAchievements is not signed in on this machine** | no account in that emulator at all | **Sign in** on the Emulators page |
| amber **… cannot track achievements for …** | RetroArch's selected core does not report the game's memory to RetroAchievements | install and choose a core the banner names in the platform's **Emulator** sheet, or play with another emulator |
| amber **… cannot report RetroAchievements** | the emulator has no RetroAchievements support at all, and the banner says why | play in one that does; the list below still works |

The account itself lives on the **Emulators** page: one username and password. The
password is traded once for a login token at retroachievements.org, and only that
token is written into every installed emulator whose settings EmuLibrary can name.
See [emulibrary.md](emulibrary.md#retroachievements).

**Turn hardcore mode on** in the same card asks the emulators for RetroAchievements' hardcore mode, which counts
separately and doesn't allow save states or cheats. It is off unless you tick it.

### RetroArch: the core decides

RetroArch holds one account, but a libretro core has to expose the game's memory
for RetroAchievements to see it. The catalogue carries RetroAchievements'
supported-core list for every platform RetroArch plays, and the tab checks the
core the game will actually launch with — not just the frontend. A Dreamcast game
runs in Flycast, a PS1 game in SwanStation or Beetle PSX, a Saturn game in Beetle
Saturn; a SNES game in bsnes, a PSX game in PCSX-ReARMed or an arcade game in MAME
gets a banner saying that core earns nothing, with the cores that do work named
on it. Switching the core is the platform's **Emulator** sheet, not a reinstall.

Every achievement shows its badge, title, description, its type when RomM knows one,
how many players have earned it, its points, and either a green **Earned** pill with
the date or a grey **Locked** pill. Locked achievements use the greyscale artwork
RetroAchievements publishes for unearned badges, so the list reads the same as RomM's.

### Filters

The filter row matches RomM's:

| Filter | Effect |
| --- | --- |
| **All** | every achievement |
| **Progression** | only what RetroAchievements marks as progression |
| **Missable** | only the ones that can be missed for good |
| **Win Condition** | only the ones that finish the game |
| **Earned** | only what you have earned |
| **Locked** | only what you have not |

A category is single-select; the earned/locked chips toggle, and clicking the active
one clears it. A filter that matches nothing says so rather than looking broken.

### When achievements are empty

Achievements come from RomM, which fills them during a scan when it matches the game
to RetroAchievements. An empty tab means RomM has no match for this file yet — the
usual fix is RomM's own *Identify* on the game, or a rescan. If RomM has the game but
RetroAchievements is not linked to your RomM account, the tab shows a banner saying
so, because nothing can be marked earned until it is.

## The library-wide Achievements page

The sidebar's **Achievements** page is the trophy case across the whole library, read from
`GET /api/achievements`. The server matches RomM's library rows (`ra_id` plus the RA metadata
RomM already attaches to each game) against the signed-in account's `ra_progression`, so the
totals are achievements earned, points earned, hardcore, games started and games completed, and
every row is one game with its own progress bar. A row opens that game's **Achievements** tab.

Filters narrow the list to **All**, **In progress**, **Completed** or **Not started**. When RomM
has no RetroAchievements account linked, the page shows a banner and still lists each set's size;
when no game has a set at all it says so instead of drawing an empty table. A failed read is a
failed read with Retry, not an empty trophy case.
