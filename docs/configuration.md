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

The wizard can be run again at any time from **Settings → Run setup again**. It opens prefilled
with the active server and its sign-in method; a stored token or password is kept unless a new one
is typed. Servers you added stay in the list, and installed games are never touched.

## Pairing and credentials

RomM's device flow gives this machine its own revocable token. A pasted client token or HTTP Basic
credentials are also supported. Tokens are stored in the per-installation config directory.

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

`packaging/install.sh` registers `x-scheme-handler/rommarcade`; `rommarcade-open` hands the URL to
the running service and starts it if necessary.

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
layout, update checks and launch argv. Set `EMULIBRARY_PATH` to a checkout during development, or
install the package.

The per-installation config carries one switch and the emulator remembered per platform:

```json
{
  "emulation": {
    "enabled": true,
    "platform_emulators": { "psx": "retroarch", "gc": "dolphin" }
  }
}
```

`emulation.enabled` turns installs, launches and save sync off while leaving the library
browsable. A config written by an older version may still hold an `emudeck` section or a
`provider` key; they are dropped on load, and a write cannot put them back.

`emulation.platform_emulators` is written by the game page's **Play with** picker (rendered when a
platform offers more than one emulator) and by `POST /api/emulation/platform/{platform}/emulator`.
An empty or missing entry means EmuLibrary's own choice: the platform's default when installed,
otherwise the first installed build. Keys are EmuLibrary platform ids, so RomM's `ngc` is stored as
`gc`. Clearing the last entry removes the key; the switch's payload cannot erase the table.

`GET /api/status` reports `emulation.provider` as `emulibrary`, `off` (the switch is off) or
`unavailable` (the package is missing), with the reason next to it.

## Launching

```json
"launch": {
  "display": "",
  "fullscreen": { "retroarch": true, "dolphin": false }
}
```

`launch.display` is an output name (`DP-3`, `HDMI-A-2`, `\\.\DISPLAY2`) and is resolved again at
launch, so a reordered monitor keeps the same screen. RetroArch gets `video_monitor_index` through
an appended config; SDL-based emulators get `SDL_VIDEO_FULLSCREEN_DISPLAY` (and
`SDL_VIDEO_WINDOW_POS` when the output's origin is known). Ryujinx has no monitor flag: its
`window_startup` coordinates in `Config.json` are written before launch so its fullscreen lands on
that screen, and a dry run never writes the emulator's settings.

`launch.fullscreen` is per emulator, keyed by the launcher id the platform map uses
(`retroarch`, `duckstation`, `dolphin`, `cemu`, `azahar`, `xemu`, `flycast`, …), and
**absent means on**: a cabinet asked for a game, not for a desktop with a game window
floating on it. The flag is each emulator's own (`--fullscreen`, `-fullscreen`,
`-f`, `-full-screen`, Dolphin's `-C Dolphin.Display.Fullscreen=True`, Flycast's
`-config video:fullscreen=yes`) and it is placed after `<app-id>` for a
`flatpak run …` command, never before it. An emulator whose flag is not known is
left alone and the settings page says so instead of pretending.

Settings, Emulators lists every emulator the platform map uses with its switch.

**A launch that dies immediately says why.** RomMArcade watches the process for its
first seconds and answers with the emulator's own words (`MAME stopped right after
starting (exit 2). 633e08.10g NOT FOUND …`) instead of a window that never
appeared. The full child output is in `<data>/launcher.log`.

## Kiosk mode and what this device shows

Two settings decide what the app offers on *this* machine:

- **Kiosk mode** (`kiosk`): a wall of platforms and Play, with every write route
  refused until the four-digit PIN unlocks it. `rommarcade kiosk` starts it for
  one launch. Full detail, including its limits, in [kiosk.md](kiosk.md).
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
`hardware.tier` (`auto`, `pi4`, `pi5`, `desktop`) only drives the suggestion
button in Settings, Platforms; it never hides anything by itself. The PIN is
stored as a scrypt hash and is written by the kiosk endpoints only — a plain
`PUT /api/config` cannot set it or clear it.

RomM's own permissions are a different axis: they decide what the *account* may
see (collections, age limits, hidden platforms per user) and they apply on every
machine that account signs in from.

## The local API

Everything the window does goes through a small JSON API on the loopback port
(`8790` by default), so a script or a Stream Deck can do it too. The paths worth
knowing:

| Area | Routes |
| --- | --- |
| Status and config | `GET /api/status`, `GET /api/config`, `PUT /api/config` |
| Library | `GET /api/roms`, `GET /api/roms/{id}`, `GET /api/platforms`, `GET /api/cover/{id}` |
| Installs and play | `POST /api/install`, `POST /api/play`, `GET /api/downloads`, `GET /api/installs` |
| Saves and states | `GET /api/roms/{id}/saves`, `POST /api/roms/{id}/saves/upload`, `/restore`, `/bind`, `GET /api/roms/{id}/states` |
| Notes and achievements | `GET/POST /api/roms/{id}/notes`, `PUT/DELETE /api/roms/{id}/notes/{note}`, `GET /api/roms/{id}/achievements`, `GET /api/achievements` |
| Jukebox | `GET /api/music`, `/api/music/tracks`, `/api/music/stream/{id}`, `GET/POST /api/roms/{id}/soundtracks` |
| Collections | `GET /api/collections`, `GET /api/collections/{id}/roms`, `POST/PUT/DELETE /api/collections…` |
| Player | `POST /api/player/state`, `GET /api/player/command` (how the OS media widget talks back) |
| Updates | `GET /api/update`, `POST /api/update/check`, `POST /api/update/install` |

Mutating routes on a kiosk cabinet need the operator's unlock: see
[kiosk.md](kiosk.md).

## One app, one machine

Because this is a desktop app, each computer runs its own copy and uses its own provider, ROM
folders and emulators. There is no shared browser profile and no remote service to point at. Two
desktops can browse the same RomM library while installing and playing against their own local
emulators.

## Headless mode

The older headless mode is still available for a Steam Deck, NAS or remote browser setup:

```bash
rommarcade serve --port 8790                  # this computer only (the default)
rommarcade serve --host 0.0.0.0 --port 8790   # other devices on the network too
```

That mode is a local web service; it does not execute anything on the computer viewing the page.

The service has no login, so `--host 0.0.0.0` lets every device that can reach the port browse,
install, launch and change settings. Use it only on a network you trust.

The service answers only requests addressed to this machine: by IP address, `localhost`, or this
computer's own name (`mydeck` or `mydeck.local`). This blocks DNS rebinding, where another web
page points its own domain name at your computer. To reach the service through some other name, such as a
reverse proxy or a NAS alias, list it in `config.json`:

```json
{ "web": { "allowed_hosts": ["arcade.home.arpa"] } }
```

Requests that a different web page sends (a cross-site `fetch` or form post) are refused with
`403` and a `code` of `forbidden_origin`, `forbidden_host` or `forbidden_content_type`.
