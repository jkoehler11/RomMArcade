# Saves

RomMArcade keeps a game's battery save in step with RomM around every launch. It uses RomM's own
save slots — an `autosave` slot plus `autosave-<ext>` sidecars such as a `.rtc` clock file — so it
pairs with other RomM clients instead of inventing its own storage.

## Around a launch

- **Before a launch** the app negotiates with the server: saves the server has and this machine
  does not are pulled into the emulator's save folder first, local progress is uploaded, and only
  then does the emulator start.
- **After the emulator exits** the save it wrote is pushed to RomM.
- If a save cannot be restored, or changed on both sides, the launch stops with an explanation —
  the emulator never opens on a save older than the server's.
- A green **Synced** badge appears in the game header and Saves panel when the current server save
  and the local file have the same content — whether the version came from RomM or was uploaded
  from this machine.

### Signed in with another RomM account

RomMArcade remembers which RomM account last synced or played each save on this machine
(`save-sync.json` in the data folder), so signing in as somebody else doesn't send their progress to
your account:

- If your account has its own save on RomM and the other account's is safely on RomM too, yours
  replaces it here before the game starts. The replaced file is backed up, as in every restore.
- Otherwise the game doesn't start and RomMArcade asks. **Use This Save** uploads it to your account
  and plays on from there; the other account's copy on RomM stays as it is.
- In Big Picture's kiosk there is no question: the game doesn't start, and the message says whose
  save it is.
- With `play_gate` off the game starts, but the save stays the other account's and isn't uploaded.

The same server saved under two addresses counts as one account when the username matches. Records
from before this was kept belong to the first account that is signed in afterwards. A token that
can't read its own RomM profile has no name, so nothing is remembered for it.

## The Saves panel

The game page's **Saves** tab lists every version on RomM and every file on this machine.

- **Use & play** restores a chosen version here, promotes it to this game's sync slot and starts
  the game.
- **Use** does the same without launching.
- A row can be favorited, labelled, renamed, made public, downloaded as a file, or deleted.
- Local files can be uploaded to RomM.
- **Sync slot** picks the slot this game pairs on; **New slot** creates a named slot for the game
  (optionally seeded with the save on this machine) so checkpoints can live side by side.

## Save channels and snapshots

RomM 5.5 files saves as **channels** instead of slots: one channel is one playthrough of one ROM
file, and each sync adds a **snapshot** to it. The tab lists the channels above the version list.

- **Restore** makes an older snapshot the channel's current save. No bytes travel — the server
  nests the chosen snapshot as the new one's parent — and the snapshot that was current stays in
  the history.
- **Fork** starts a new channel from a snapshot, so a branch can be kept without disturbing the
  playthrough it came from. The channel label is yours to choose.
- **Pin** keeps a snapshot past the channel's retention limit. RomM keeps each channel's newest 10
  snapshots plus any pinned one, and an unpinned branch lasts 30 days; the server's own
  `SNAPSHOT_RETENTION` and `SNAPSHOT_BRANCH_LIFETIME_DAYS` are shown in the section header.
- **Use** writes that snapshot's save on this machine and syncs from it, without moving the
  channel's head. **Download** saves it as a file.
- Two devices pushing to the same channel leave the earlier push as a branch — RomM answers 409 and
  RomMArcade says so instead of overwriting it; refresh and the branch shows in the history.

Saves uploaded through the older slot API are accepted and sync normally; RomM shows them as the
channel's current save, and RomMArcade converts them into a snapshot (`copy_of`, no second upload)
the first time the channel has no current. A server older than 5.5 answers 404 for the channel
routes, and the tab simply omits this section.

A **Download** asks RomM to convert the save for the emulator mapped on this machine when the
server supports it (a melonDS DS save arrives as a DeSmuME one). If RomM cannot convert it, the
stored file is downloaded instead, and the download never fails over the conversion.

## Several accounts on one machine

**Settings, Server, Accounts** signs more RomM accounts in on the active server, by username and
password or by pairing. Once there are two, the sidebar shows who is playing and switches between
them. RomMArcade starts as whoever played last. It refuses to switch while a game runs or its save
is syncing.

The first account keeps everything where it was. Every account added after it has a folder in the
data directory, `servers/<server id>/users/<RomM user id>/`:

| File | What it is |
| --- | --- |
| `state.json` | Play history and play time |
| `saves/retroarch/`, `states/retroarch/` | RetroArch's saves and states |
| `retroarch.cfg` | Points RetroArch at those folders for one launch, with `--appendconfig` |

RetroArch's own `retroarch.cfg` is not changed. While an added account plays, settings changed in
RetroArch's menu are not kept, because saving them would write these folders into it.

Installed games, emulators, BIOS files and the RetroAchievements sign-in are shared. So are the
saves of every other emulator; the check above keeps one account's from being uploaded to another.
Removing an account keeps its folder, and signing in again picks it up.

In Big Picture, the switch is **Who's playing** in the [System menu](kiosk.md#the-system-menu). Accounts cannot be
switched on Android yet.

## Save states

Save states are emulator snapshots, not the battery save a game writes for itself. The game page's
**States** tab lists:

- state files in the emulator's own state folder that belong to this game. The folder is the one
  EmuLibrary names for the emulator, and RetroArch's `savestate_directory` outranks it: the Flatpak
  config (`~/.var/app/org.libretro.RetroArch/config/retroarch/retroarch.cfg`) is read first, then
  `~/.config/retroarch`, then the legacy `~/.retroarch`. A value of `default` means the library's
  answer stands, and a platform the library knows no folder for says so instead of guessing;
- states RomM holds for the game, with the emulator and core that wrote them.

Both the **Saves** list and the **States** list support batch cleanup: tick one or more RomM rows,
or use **Select all**, then choose **Delete selected**. The confirmation dialog lists the exact
versions being removed. Only the RomM copies are deleted; files on this machine and RomMArcade's
backups are left alone.

**Play** copies one RomM state into the emulator's state folder under the game's plain state name,
stages it as a RetroArch entry state, and launches the game with that state loaded. The previous
files are backed up first. RetroArch states are tied to the core that wrote them: if the state says
`fceumm` and this game is mapped to `mesen`, RomMArcade stops and asks for the matching core instead
of launching a state that cannot load. **Don't use a state** moves the game's local state files into
the hidden `.rommarcade/backups` folder, so the emulator starts without one; the files are not
deleted. **Upload** sends a local state to RomM.

For RetroArch the folder follows `savestate_directory`, so a machine that moved it in RetroArch's
own settings is listed where the emulator actually writes; melonDS uses `saves/melonds/states` and
other launchers fall back to `saves/<platform>/states`. The States tab shows the exact path it used,
which EmuLibrary answers from its catalogue, with `retroarch.cfg` on top. Playing directly from a RomM state is currently supported for RetroArch;
other emulators still list and copy states but their launch syntax has not been wired up.

## Emulator coverage

Save sync currently supports these save shapes:

- **RetroArch** platforms: arcade, Atari 2600/5200, Game Gear, GBA, Genesis, N64, NDS, NES, Saturn,
  SNES, and other RetroArch-backed systems.
- **Standalone melonDS** when it is mapped as the launcher.
- **Cemu** (Wii U): the game's `user/` save folder under
  `mlc01/usr/save/<title-high>/<title-low>/`, synced as one zip named after the 16-hex title id.
  `meta/` stays local. The title is found from the save folder's own metadata (or Cemu's log), so a
  game Cemu has never saved yet says "play it once" instead of guessing a folder.
- **Ryujinx** (Switch): each save-data directory under `bis/user/save/<save-id>/0` is one save.
  Ryujinx names those directories by save id, so RomMArcade reads the title mapping from
  `bis/system/save/8000000000000000/0/imkvdb.arc`. A dump whose file name carries its 16-hex title
  id (for example `[0100A3900C3E2000]`) is paired automatically; other titles can be paired with
  **This one** in the Saves tab. Switch save states are not a Ryujinx feature, so the States tab has
  no local folder to read.

Some emulators name a save after the disc or title instead of the game file: Flycast's VMUs, PPSSPP's
`SAVEDATA` folders, and Azahar's and RPCS3's. RomMArcade doesn't guess which game such a save belongs to.
When EmuLibrary finds one, the Saves tab lists it under **Unclaimed saves for this platform**; press
**This one** once and it syncs with that game from then on. For an emulator whose saves EmuLibrary doesn't
report, the tab says that save sync is not available. Save states are handled separately
in the **States** tab as manual copies/uploads; they are not auto-synced.

Each RomM server has its own matches, because two servers can give the same number to different games.
A save matched to a game on one server is still listed on the other, but only **This one** adds it there.
The same RomM saved under two addresses shares its matches once a game has synced the same save through both.

Matches from before they were kept by server go to the server the game was synced with. With several
servers, RomMArcade can't always tell whose a match was. It then stays with neither game: the save file
isn't touched, and the Saves tab lists it again so you can press **This one** on the right server.

## Settings

Save behaviour lives under `save_sync` in `config.json`:

- `enabled` — turn save sync on or off.
- `play_gate` — set it to `false` to launch even when saving fails.
- `conflicts` — `block` by default; `local`, `server` or `newest` choose a side automatically.
- `states_enabled` — set it to `false` to hide the **States** tab; state files are left untouched.

A server that has no save-sync API is detected and the app plays normally.
