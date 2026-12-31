# Configuration

RomMArcade keeps its settings on each machine. There is no database and no RomMArcade account: the only account you
need is the one on your RomM server.

Almost everything here has a switch in **Settings**. [Every setting](#every-setting) lists what `config.json` holds, for
the few that don't.

## Server addresses

The setup wizard and **Settings → Server** accept:

```text
romm.local:7676                    → http://romm.local:7676
http://romm.lan:7676/              → http://romm.lan:7676
https://romm.example.com/romm/     → https://romm.example.com/romm
http://host:7676/api               → http://host:7676
```

A trailing `/api` is stripped, so the address from RomM's API docs works too.

Without `http://` or `https://` in front, RomMArcade picks one:

| Address | It tries |
| --- | --- |
| `localhost`, an IPv4 address such as `192.168.1.20:7676`, or a name ending in `.local` | `http://` |
| Every other name, such as `romm.example.com`, `romm.lan` or `nas:7676` | `https://` |

A server on your own network with a name like `romm.lan` often has no certificate. Type `http://` in front of it.

You can keep several servers and switch between them. Each server gets its own library, save
state, installed games, play history and play time.

Installs from before RomMArcade kept servers apart go to the server in use when it is first
updated. On another server, press **Install** on such a game: when the file is here already, with the same name and
size, it is not downloaded again.

When you switch with **Use**, the form below the list shows that server, and **Save server** changes
the one marked Active.

One server can also hold several RomM accounts, under **Settings → Server → Accounts**: see
[Saves](saves.md#several-accounts-on-one-machine). The same page lists what RomM lets this machine
do, and what pairing again would add ([Permissions](#permissions)).

A saved address that RomMArcade can't use, such as `http://romm..local`, is marked **Needs fixing**
with the reason. Remove it, or use it and correct the address in the form.

## First-run setup

A computer with no server opens on the setup. A welcome screen says what you need, and then:

1. **How will you play?** Arcade opens in Big Picture every time, Desktop in a window. You can change
   it later in Settings.
2. **The server.** A QR code for your phone comes first; press **Set up without a phone** to type the address here.
   RomMArcade asks the address for an answer before it saves it. If RomM is only off for now, choose
   **Save the address and go on**. Saved addresses that need fixing are listed here with **Remove**.
3. **Signing in.** Pair, paste a client token, or use an account. A token or an account is saved
   only after RomM accepts it.
4. **Your library.** RomMArcade reads the list of games from RomM and shows how far it is. If that fails
   you can try again or go on; if it takes long you can go on while it keeps reading. An empty RomM
   is fine: add games there later. A TV leaves this step out and goes on by itself.
5. **Game folders.** Keep the folders EmuLibrary found, or choose others.
6. **The look.** Pick a [theme](themes.md), also from the theme store, and how much the app moves and blurs.
   **Automatic** decides by this machine's processor. On an arcade the theme is Big Picture's too. A TV
   leaves this step out.

You can close the window at any step; its close button asks first. Once an address is saved, the next start opens on the first
step that isn't done.

The setup has a window of its own size. It fills the screen only when you start RomMArcade with
`rommarcade bigpicture` or `rommarcade kiosk`, and then goes on to that screen. See
[the command line](building-tauri.md#command-line).

**Settings → Run setup again** opens it on the game folders, or on the server when its address needs
fixing. **Back** leads to the library, the sign-in and the address. What is saved stays until you save something
else. Servers you added stay in the list, and installed games are never touched.

## Pairing and credentials

There are three ways to sign in:

| Way | What happens |
| --- | --- |
| **Pair** | RomM gives this machine a token of its own. You approve it in RomM, or by [scanning a QR code with the Android app](android.md#linking-an-arcade-or-a-desktop). |
| **Client token** | You make a token in RomM and paste it here. |
| **Username and password** | RomMArcade signs in with them each time. |

Pairing is the one to use. You can revoke its token in RomM without changing your password, and
[installs sent from RomM](#installs-sent-from-romm) only reach a paired machine.

The token or password is kept in `config.json`, in the config folder below. On Linux and macOS only your own user can
read that file.

### Permissions

Pairing asks RomM for these scopes:

| Scope | What it is for |
| --- | --- |
| `me.read` | Your name, and which account a save belongs to |
| `platforms.read`, `platforms.write` | Showing platforms, and **Add platform** |
| `roms.read`, `roms.write` | Showing and installing games, and uploading games, soundtracks and patched files |
| `roms.user.read`, `roms.user.write` | Notes |
| `assets.read`, `assets.write` | Saves, save states and screenshots |
| `firmware.read`, `firmware.write` | BIOS files |
| `devices.read`, `devices.write` | Save sync, and installs sent from RomM |
| `collections.read`, `collections.write` | Collections, Favorites and Play Next |
| `tasks.run` | Asking RomM to scan after an upload |

**Settings → Server → Permissions** shows what you have. **Missing until you pair again** means the token is older than
the feature. **Not allowed for your RomM account** means your account's role in RomM doesn't include it, and pairing
again doesn't change that.

## Installs sent from RomM

RomM 5.4 and newer can send a game to a device: open the game's menu in RomM, choose **Install on
device** and pick the machine. RomMArcade downloads it like any other game, and RomM tells you when it
is installed, or why it couldn't be.

1. Pair this machine with RomM. RomM only sends games to a paired device, so a machine that signs in
   with a password or a pasted token has to be paired once. **Settings → Server → Installs from RomM**
   has the button when it is needed.
2. Leave **Accept games sent from RomM** on. It is on by default, and the line under it says whether
   RomM can reach this machine.

- RomMArcade has to be running. Its window can be closed to the tray. It asks RomM every 30 seconds.
- RomM keeps a request for 2 days unless the server sets another time, so a machine that is off gets
  the game when it starts again.
- Games go to the account that is signed in now. A request sent to another account waits until that
  account is signed in here.
- Cancel the request in RomM and the download stops here within about 10 seconds. Cancel it here and
  RomM is told.
- RomM doesn't offer this for Windows games unless the server allows them.

The setting is `downloads.from_romm` in `config.json`.

## Deep links

```text
rommarcade://open?rom=180
rommarcade://open?rom=180&platform=nes&name=1942
rommarcade://open?rom=180&play=1
rommarcade://play?rom=180
rommarcade://open?platform=gba&name=Game%20Boy%20Advance
```

`play=1` (or the `play` action) installs the game first when it is missing, then launches it. A
target with no `rom` names a platform and lands on that platform's page, which is the link RomM's
play marker on a platform opens. A target is consumed once; reloading the page does not navigate
again.

The app registers the `rommarcade://` scheme when it starts. A link opens in the window that is
already running, or starts the app.

## The RomM plugin

The plugin that adds **Play in RomMArcade** to RomM's Play menu lives in
[jkoehler11/rommarcade-plugin](https://github.com/jkoehler11/rommarcade-plugin), together with the
`rommarcade://` handler for desktop installs that did not register one.

It needs a RomM server that takes plugins. Today that is [ROMulus](https://github.com/jkoehler11/ROMulus), a version of
RomM with a plugin page. RomM itself has no such page and answers 404. On a server that has it, install the plugin under
**Settings → Plugins**, or point the server at the raw manifest:

```text
https://raw.githubusercontent.com/jkoehler11/rommarcade-plugin/main/plugin.json
```

The plugin repository documents its settings (`&play=1` makes the button install and start a game
in one press; clearing it only opens the game) and the platforms an action can be limited to.
Nothing in it runs on the RomM server, and the app works without it.

## Files and data

`rommarcade where` prints both folders:

- **Linux:** `~/.config/rommarcade` and `~/.local/share/rommarcade`
- **macOS:** `~/Library/Application Support/RomMArcade`
- **Windows:** `%APPDATA%\RomMArcade` and `%LOCALAPPDATA%\RomMArcade`

On Linux, `XDG_CONFIG_HOME` and `XDG_DATA_HOME` move them. `ROMARCADE_HOME` puts both in one folder, on every system.

The config folder has `config.json`. The data folder has the rest:

| File or folder | What it is |
| --- | --- |
| `state.json` | The list of installed games, play history and play time, for the first RomM server |
| `page-settings.json` | Pinned games, how each list is sorted, and the Jukebox's queue |
| `cache/` | Covers and other pictures. You can delete it; they are fetched again |
| `rommarcade.log` | What RomMArcade did. **Settings → About → Service log** shows it |
| `launcher.log` | What the emulators printed |
| `transfers.json` | Downloads that weren't finished, so they can go on after a restart |
| `save-sync.json` | Which account and version each save here came from |
| `input-profiles.json` | The controller settings RomMArcade wrote into emulators |
| `phones.json`, `arcades.json` | [Linked phones and machines](android.md#linking-an-arcade-or-a-desktop) |
| `cheevos.json` | Your RetroAchievements username and login token, once you signed in |
| `servers/` | The same lists for each other server, and the saves and history of [accounts you added](saves.md#several-accounts-on-one-machine) |
| `themes/` | [Themes](themes.md) |
| `hi2txt/` | Where you can put [hi2txt](game-page.md#highscores) |
| `updates/` | An update while it downloads. Empty otherwise |

Only your own user can read `cheevos.json` on Linux and macOS. Deleting it forgets the account. Emulators that are
signed in stay signed in until you sign them out.

Games, BIOS files and emulators are not here. They are in [EmuLibrary's folders](emulibrary.md#directory-structures).

**To back up a machine**, quit RomMArcade and copy both folders. Keep the copy private: it holds your RomM token.

**To start over**, quit RomMArcade and move both folders away. Installed games stay on the disk, but RomMArcade no
longer knows that they are there.

## Emulator provider

RomMArcade has one emulator-management provider: **EmuLibrary**. It supplies emulator inventory,
BIOS/system-file checks, local save discovery, named configs, explicit install plans, directory
layout, update checks and launch argv. It ships inside the app.

The per-installation config carries one switch and the emulators remembered per platform and per game:

```json
{
  "emulation": {
    "enabled": true,
    "platform_emulators": { "psx": "retroarch", "gc": "dolphin" },
    "game_emulators": { "srv1:42": "duckstation" }
  }
}
```

`emulation.enabled` turns installs, launches and save sync off while leaving the library
browsable. A config written by an older version may still hold an `emudeck` section or a
`provider` key; they are dropped on load, and a write cannot put them back.

`emulation.platform_emulators` is written by the game page's **Play with** picker (shown when a
platform offers more than one emulator).
An empty or missing entry means EmuLibrary's own choice: the platform's default when installed,
otherwise the first installed build. Keys are EmuLibrary platform ids, so RomM's `ngc` is stored as
`gc`. Clearing the last entry removes the key; the switch's payload cannot erase the table.

`emulation.game_emulators` holds the games that have an emulator of their own, chosen in Big Picture's game
menu. Keys are the server's id and RomM's game id. It wins over the platform's for launches, save sync and
save states. While a game has one, **Play with** on its page changes that one.

**Settings → About** and `rommarcade status` say whether EmuLibrary is running, and why not.

## Launching

```json
"launch": {
  "display": "",
  "fullscreen": { "retroarch": true, "dolphin": false }
}
```

`launch.display` is an output name (`DP-3`, `HDMI-A-2`, `\\.\DISPLAY2`) and is resolved again at
launch, so a reordered monitor keeps the same screen. On KDE Plasma 6 a small KWin script is loaded
while the game runs and sends the windows of the game's own processes to that output, whichever
emulator it is and on Wayland or X11. No KWin setting is changed, and the script is unloaded when
the game ends. Other desktops only get the hints below, and on Wayland they can ignore them.

RetroArch gets `video_monitor_index` (counted from 1, in X11's order) through an appended config,
which it reads on X11 and Windows but not on Wayland; SDL-based emulators get `SDL_VIDEO_FULLSCREEN_DISPLAY` (and
`SDL_VIDEO_WINDOW_POS` when the output's origin is known). Ryujinx has no monitor flag: its
`window_startup` coordinates in `Config.json` are written before launch so its fullscreen lands on
that screen, and a dry run never writes the emulator's settings.

`launch.fullscreen` is per emulator, keyed by the launcher id the platform map uses
(`retroarch`, `duckstation`, `dolphin`, `cemu`, `azahar`, `xemu`, `flycast`, …), and
**absent means on**: a cabinet asked for a game, not for a desktop with a game window
floating on it. The flag is each emulator's own (`--fullscreen`, `-fullscreen`,
`-f`, `-full-screen`, Dolphin's `-C Dolphin.Display.Fullscreen=True`, Flycast's
`-config window:fullscreen=yes`) and it is placed after `<app-id>` for a
`flatpak run …` command, never before it. An emulator whose flag is not known is
left alone and the settings page says so instead of pretending.

Settings, Emulators lists every emulator the platform map uses with its switch.

**A launch that dies immediately says why.** RomMArcade watches the process for its
first seconds and answers with the emulator's own words (`MAME stopped right after
starting (exit 2). 633e08.10g NOT FOUND …`) instead of a window that never
appeared. The full child output is in `<data>/launcher.log`.

## Kiosk mode and what this device shows

Two settings decide what the app offers on *this* machine:

- **Kiosk mode** (`lock`): platforms, their games and Play, with every write route
  refused until the four-digit PIN unlocks it. `rommarcade kiosk` starts it for
  one launch; `rommarcade bigpicture` opens the same screen without the lock. Full detail, including its limits, in [kiosk.md](kiosk.md).
- **Platform visibility** (`platforms.hidden`): platforms this device does not
  show anywhere: the shelf, search, Continue playing, the game page and Play.
  A Pi that cannot run a GameCube game should not advertise one.

```json
"lock": {
  "enabled": false,
  "unlock_minutes": 10,
  "idle_seconds": 120,
  "platforms": []
},
"platforms": { "hidden": ["gc", "wii", "ps2"] },
"hardware": { "tier": "auto" }
```

`lock.platforms` is an allowlist: empty means every platform this device shows. Versions up to 0.20 called this section
`kiosk`, and RomMArcade still writes a copy under that name for them. [Locked out](kiosk.md#locked-out) says why that
matters.
`ui.app_theme` names the app's [theme](themes.md); empty is the built-in look.
`ui.big_picture_theme` names the [Big Picture theme](themes.md); empty is the built-in one.
`ui.big_picture_videos` (on by default) plays the highlighted game's video there, and
`ui.big_picture_video_sound` (off by default) plays its sound.
`ui.big_picture_screensaver` is what [Big Picture's screensaver](kiosk.md#screensaver) shows: `art` (the default),
`videos` or `off`. `ui.big_picture_screensaver_minutes` (5 by default, 1 to 240) is how long it waits.
`hardware.tier` (`auto`, `pi4`, `pi5`, `desktop`) only drives the suggestion
button in Settings, Platforms; it never hides anything by itself. The PIN is
stored as a scrypt hash, and saving other settings cannot set it or clear it.

RomM's own permissions are a different axis: they decide what the *account* may
see (collections, age limits, hidden platforms per user) and they apply on every
machine that account signs in from.

## Every setting

`config.json` is plain JSON. Quit RomMArcade before you edit it, or it writes over your change. A key you leave out has
its default, and a value that isn't allowed is ignored or refused.

| Key | Default | What it does |
| --- | --- | --- |
| `servers`, `active_server` | none | Your RomM servers and which one is in use. Change these in **Settings → Server** |
| `web.port` | `8790` | The port the app's own page uses on this computer |
| `web.pad.bridge`, `web.pad.device` | `true`, `""` | [Reading controllers on Linux](kiosk.md#driving-it-without-a-keyboard) |
| `emulation.enabled` | `true` | Installs, launches and save sync |
| `emulation.platform_emulators`, `emulation.game_emulators` | none | The emulator you chose for a platform or a game |
| `library.mode`, `library.root`, `library.bios_root` | `""` | The game folders chosen in the setup |
| `ui.view`, `ui.sort` | `grid`, `name` | How lists of games open |
| `ui.perf` | `""` | Effects: `high`, `low`, or empty to decide by this machine's processor |
| `ui.app_theme`, `ui.big_picture_theme` | `""` | [Themes](themes.md). Empty is the built-in look |
| `ui.start_big_picture` | `false` | Open in Big Picture every time |
| `ui.big_picture_videos`, `ui.big_picture_video_sound` | `true`, `false` | Game videos in Big Picture, and their sound |
| `ui.big_picture_screensaver` | `art` | `art`, `videos` or `off` |
| `ui.big_picture_screensaver_minutes` | `5` | How long it waits, 1 to 240 |
| `launch.display`, `launch.fullscreen` | `""`, none | [Launching](#launching) |
| `downloads.concurrency` | `2` | How many downloads run at once |
| `downloads.from_romm` | `true` | [Installs sent from RomM](#installs-sent-from-romm) |
| `save_sync.enabled` | `true` | [Save sync](saves.md) |
| `save_sync.play_gate` | `true` | Hold a game back when its save didn't sync |
| `save_sync.conflicts` | `block` | `block`, `local`, `server` or `newest` |
| `save_sync.states_enabled` | `true` | The **States** tab |
| `save_sync.by_server` | none | Which saves belong to which game, for each RomM server. Older versions kept this in `save_sync.bindings` and `save_sync.refused`, which stay as they were |
| `highscores.enabled` | `true` | The **Highscores** tab |
| `highscores.decoder`, `highscores.definitions`, `highscores.java`, `highscores.hiscore_dat` | `""` | [Paths for hi2txt](game-page.md#highscores) |
| `lock.enabled` | `false` | [Kiosk mode](kiosk.md). It also needs a PIN |
| `lock.unlock_minutes` | `10` | How long the PIN unlocks the app, 1 to 240 |
| `lock.idle_seconds` | `120` | When an untouched cabinet goes back to its platforms, 0 to 3600. 0 is never |
| `lock.platforms` | `[]` | The platforms a cabinet shows. Empty is all of them |
| `platforms.hidden` | `[]` | Platforms this machine doesn't show |
| `hardware.tier` | `auto` | `auto`, `pi4`, `pi5` or `desktop` |
| `controller.profile` | `auto` | `auto`, `xbox`, `playstation`, `nintendo`, `arcade`, `keyboard` or `generic` |
| `controller.start_exits_game` | `true`, or `false` on a Steam Deck | Start ends a game that was started from Big Picture |
| `setup.machine` | `""` | `arcade` or `desktop`, from the first question of the setup |

The game folders themselves are in EmuLibrary's own file, `~/.config/emulibrary/config.json` on Linux.

### Environment variables

For testing, packaging and unusual setups:

| Variable | What it does |
| --- | --- |
| `ROMARCADE_HOME` | One folder for config and data |
| `ROMARCADE_HI2TXT` | The path to hi2txt, over the setting |
| `EMULIB_CONFIG_FILE` | EmuLibrary's config file |
| `EMULIBRARY_NATIVE_LIB`, `EMULIBRARY_DATA_DIR` | [Another build of EmuLibrary](emulibrary.md#installing-the-native-core-during-development) |
| `EMULIBRARY_LIBRETRO_DIR` | Where to look for RetroArch's cores |
| `ROMMARCADE_THEME_STORE` | Another address for the [theme store](themes.md#the-theme-store) |

The names that start with `ROMARCADE_` have one M. That is how the app reads them.

## What RomMArcade connects to

RomMArcade has no server of its own, and the app has no code that reports what you do with it. It connects to:

| Where | When |
| --- | --- |
| Your RomM server | All the time: the library, downloads, saves, notes, music |
| `api.github.com` and GitHub's downloads | Looking for a new version of RomMArcade, every 6 hours while it runs, and getting it. Also for emulators that are released there |
| `raw.githubusercontent.com` | When you open the theme store |
| Flathub, winget, Homebrew, the Play Store and the emulators' own sites | When you install or update an emulator, and to look for updates |
| `buildbot.libretro.com` | When you download a RetroArch core |
| `retroachievements.org` | When you sign in to RetroAchievements here |
| A linked phone or machine on your network | Only once you [link one](android.md#how-it-is-protected) |

Your RomM server connects to other services by itself, for example to look up games. An emulator can do the same. Neither
is under RomMArcade's control.

## One app, one machine

Each computer runs its own copy and uses its own provider, ROM
folders and emulators. There is no shared browser profile and no remote service to point at. Two
desktops can browse the same RomM library while installing and playing against their own local
emulators.

## Browser and headless use

`rommarcade serve`, which let a browser use RomMArcade without its window, ended with 0.21.27. The
app now runs in its own window only. To keep the browser version, stay on
[0.21.27](https://github.com/jkoehler11/RomMArcade/releases/tag/v0.21.27); it gets no further
updates.

RomMArcade still uses a port on this computer for its own page (`web.port`, `8790` by default). It
answers only the app's window.
