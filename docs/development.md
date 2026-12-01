# Development

RomMArcade is a Python service with a vanilla JavaScript UI. There is no frontend build step and
no database.

## Build from source

```bash
git clone https://github.com/jkoehler11/RomMArcade.git
cd RomMArcade
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e ".[build]"
# EmuLibrary is a required dependency: pip installs the tagged GitHub package.
python packaging/build_desktop.py
```

Linux also needs WebKitGTK and PyGObject from the distribution, for example on Arch:

```bash
sudo pacman -S webkit2gtk-4.1 python-gobject
```

Run the app:

```bash
# from the build
./dist/RomMArcade/RomMArcade

# or from a source checkout with the desktop extra
rommarcade app
```

## Tests

```bash
python3 -m unittest tests.test_launching tests.test_integration tests.test_kiosk tests.test_desktop_shell -v
```

| Suite | What it holds |
|---|---|
| `tests.test_integration` | A fake RomM server, a throwaway EmuDeck tree and a laptop-style game-folder setup: pairing, browsing, the games-only filter, cover caching, installs (single and multi-file), the mirrored folder layout, BIOS, launching, save sync and the deep-link queue end to end. No network. 110 tests. |
| `tests.test_kiosk` | Kiosk mode against the real HTTP API: the PIN is stored as a hash and never returns to the browser, every mutating route answers 403 without an unlock, the attempt counter backs off and survives a restart, launch and deep links stay open, and the platform visibility filter holds across platforms, roms, the game page and play. 24 tests. |
| `tests.test_desktop_shell` | `desktop.run()` against stand-ins for both pywebview shapes: first-run maximise, saved geometry, an operator-sized window left alone, kiosk fullscreen, geometry saved on resize, and a missing dependency answering with a message. 9 tests. |
| `tests.test_launching` | The fullscreen flag table and, above all, its placement: after `argv[0]` normally, after the app id for a `flatpak run …` command, and never in front of a ROM that `-dvd_path` owns. Plus the per-emulator switch, which defaults on. 15 tests. |
| `tests.test_updates` | The self-update service. 19 tests. |

209 in total: 113 integration, 29 kiosk, 21 launching, 11 desktop shell, 19 updates, 16 saves on the library provider.
The kiosk and launching suites need no network and no display.

The kiosk tests never touch a page: they call the API the way `curl` would, because
a lock that only exists in the DOM is not a lock.

For UI work, run a local service and point a browser at it:

```bash
ROMARCADE_HOME=/tmp/rommarcade-dev python3 -m rommarcade serve --port 8791
```

`dev/mock_stack.py` does that with a fake RomM and EmuDeck tree already in place, which is how
the cabinet view and the scroll-restore fix were checked:

```bash
python3 dev/mock_stack.py --port 8791
```

## Layout

```text
rommarcade/
├── config.py       # URLs, server profiles, secrets, atomic config
├── romm.py         # RomM HTTP API client (Bearer/Basic, streams)
├── emudeck.py      # discovery, platform map, launchers, cores, spawn
├── emulibrary.py   # default EmuLibrary provider: inventory, BIOS, saves, configs, install jobs
├── downloads.py    # threaded queue, atomic writes, safe zip extraction
├── state.py        # installs and play history
├── deeplink.py     # rommarcade:// parsing and the consume-once queue
├── server.py       # local JSON API + static UI
├── desktop.py      # native webview window and local service lifecycle
├── kiosk.py        # PIN hashing, the attempt ladder, the operator session
├── hardware.py     # device tiers: which platforms a Pi 4/5 should offer
└── web/            # index.html, app.css, app.js (no framework, no build)

packaging/
├── build_desktop.py  # PyInstaller build for the current OS
├── RomMArcade.spec   # bundle recipe (app, .app, .exe)
└── install_desktop.sh
```

## Design notes

- A server is a URL. RomM addresses are configurable and can include a sub-path or `/api`.
- EmuLibrary is the default emulation provider and a required dependency; it owns inventory,
  folders and launching. EmuDeck remains a first-class alternative with its own provider switch.
  The adapter still falls back explicitly if an older install cannot import EmuLibrary.
- Installs and downloads are atomic. A download that is not the expected file is rejected, not
  installed.
- API responses are `no-store`; a stale status panel would otherwise lie about the filesystem.
- Save sync resolves the emulator's real save folder, not the per-platform sibling that looks
  tempting.
