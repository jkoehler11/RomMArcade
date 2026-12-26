# Configuration

RomMArcade keeps configuration per installation. There is no database and no cloud account.

## Server addresses

The setup wizard and **Settings → Server** accept:

```text
romm.local:7676                    → http://romm.local:7676
http://romm.lan:7676/              → http://romm.lan:7676
https://romm.example.com/romm/     → https://romm.example.com/romm
http://host:7676/api               → http://host:7676
```

A trailing `/api` is stripped, so the address from RomM's API docs works too. Local and private
hosts default to `http://`; public hostnames default to `https://`.

You can keep several servers and switch between them. Each server gets its own library and save
state.

When you switch with **Use**, the form below the list shows that server, and **Save server** changes
the one marked Active.

One server can also hold several RomM accounts, under **Settings → Server → Accounts**: see
[Saves](saves.md#several-accounts-on-one-machine). The same page lists what RomM lets this machine
do, and what pairing again would add.

A saved address that RomMArcade can't use, such as `http://romm..local`, is marked **Needs fixing**
with the reason. Remove it, or use it and correct the address in the form.

## First-run setup

A computer with no server opens on the setup:

1. **How will you play?** Arcade opens in Big Picture every time, Desktop in a window. You can change
   it later in Settings.
2. **The server.** A QR code for your phone comes first; press **Set up without a phone** to type the address here.
   RomMArcade asks the address for an answer before it saves it. If RomM is only off for now, choose
   **Save the address and go on**. Saved addresses that need fixing are listed here with **Remove**.
3. **Signing in.** Pair, paste a client token, or use an account. A token or an account is saved
   only after RomM accepts it.
4. **Game folders.** Keep the folders EmuLibrary found, or choose others.

You can close the window at any step. Once an address is saved, the next start opens on the first
step that isn't done.

The setup has a window of its own size. It fills the screen only when you start RomMArcade with
`rommarcade bigpicture` or `rommarcade kiosk`, and then goes on to that screen. See
[the command line](building-tauri.md#command-line).

**Settings → Run setup again** opens it on the game folders, or on the server when its address needs
fixing. **Back** leads to the sign-in and the address. What is saved stays until you save something
else. Servers you added stay in the list, and installed games are never touched.

## Pairing and credentials

RomM's device flow gives this machine its own revocable token. A pasted client token or HTTP Basic
credentials are also supported. Tokens are stored in the per-installation config directory.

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
`rommarcade://` handler for desktop installs that did not register one. Install it in RomM under
**Settings → Plugins**, or point the server at the raw manifest:

```text
https://raw.githubusercontent.com/jkoehler11/rommarcade-plugin/main/plugin.json
```

The plugin repository documents its settings (`&play=1` makes the button install and start a game
in one press; clearing it only opens the game) and the platforms an action can be limited to.
Nothing in it runs on the RomM server, and the app works without it.

## Files and data

Config and data are per installation:

- **Linux:** `~/.config/rommarcade` and `~/.local/share/rommarcade`
- **macOS:** `~/Library/Application Support/RomMArcade`
- **Windows:** `%APPDATA%\RomMArcade` and `%LOCALAPPDATA%\RomMArcade`

The data directory holds the install list, play history, cached covers and — when a
RetroAchievements account has been signed in — `cheevos.json`, a 0600 file with the
username and Connect API login token the app offers to emulators installed later. Deleting it
forgets the saved account; the credentials already written into an emulator's own
settings stay until that emulator is signed out.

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

- **Kiosk mode** (`kiosk`): platforms, their games and Play, with every write route
  refused until the four-digit PIN unlocks it. `rommarcade kiosk` starts it for
  one launch; `rommarcade bigpicture` opens the same screen without the lock. Full detail, including its limits, in [kiosk.md](kiosk.md).
- **Platform visibility** (`platforms.hidden`): platforms this device does not
  show anywhere — the shelf, search, Continue playing, the game page and Play.
  A Pi that cannot run a GameCube game should not advertise one.

```json
"kiosk": {
  "enabled": false,
  "unlock_minutes": 10,
  "idle_seconds": 120,
  "platforms": []
},
"platforms": { "hidden": ["gc", "wii", "ps2"] },
"hardware": { "tier": "auto" }
```

`kiosk.platforms` is an allowlist: empty means every platform this device shows.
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

## One app, one machine

Because this is a desktop app, each computer runs its own copy and uses its own provider, ROM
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
