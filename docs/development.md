# Development

RomMArcade is a Python service with a Vue 3 + TypeScript UI. The UI lives in `frontend/`, is built
with Vite into `rommarcade/web/`, and is served by the same process that serves the API. There is
no database and the service itself stays Python-stdlib only.

## Build from source

The built web assets are committed, so a source checkout runs without Node. After changing
`frontend/`, rebuild them:

```bash
cd frontend
npm ci
npm run build          # type-checks, then writes ../rommarcade/web
cd ..
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e ".[build]"
# EmuLibrary is a required dependency: pip installs the tagged GitHub package.
python packaging/build_desktop.py
```

Local builds print the bare version. To see what a packaged app shows for a stamped build, run
`python packaging/stamp_build.py` before `build_desktop.py`; it rewrites the tracked
`rommarcade/_build.py`, so restore it afterwards (`git checkout -- rommarcade/_build.py`) — a
committed sha would make every later build claim that commit, and the stamp test fails on it.

Linux also needs WebKitGTK and PyGObject from the distribution, plus GStreamer's good plugins for
Jukebox audio, for example on Arch:

```bash
sudo pacman -S webkit2gtk-4.1 python-gobject gst-plugins-good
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
python3 -m unittest discover -s tests -v        # the service, 483 tests
cd frontend && npm test                        # the UI helpers, Vitest
cd frontend && npm run typecheck               # vue-tsc
```

The service suite needs **EmuLibrary on the path**, or a handful of catalogue tests fail with
`catalogue knows no save folder` and look like a broken checkout:

```bash
EMULIBRARY_PATH=/path/to/emulibrary python3 -m unittest discover -s tests -v
```

Locally that is `EMULIBRARY_PATH=/opt/data/workspace/emulibrary`, or `pip install -e` that checkout into the
venv. With it set, the same tree that reports 22 failures reports none; CI pins the package, which is why the
same code is green there and red here.

| Suite | What it holds |
|---|---|
| `tests.test_integration` | A fake RomM server, a throwaway EmuLibrary tree and a laptop-style game-folder setup: pairing, browsing, the games-only filter, cover caching, installs (single and multi-file), the mirrored folder layout, BIOS, launching, save sync, platform creation, the per-platform emulator choice and the deep-link queue end to end. No network. 119 tests. |
| `tests.test_saves_library` | Which save folder an emulator may offer a platform, refusing and re-accepting a save, snapshots and channels, and claiming only on evidence. 41 tests. |
| `tests.test_kiosk` | Kiosk mode against the real HTTP API: the PIN is stored as a hash and never returns to the browser, every mutating route answers 403 without an unlock, the attempt counter backs off and survives a restart, launch and deep links stay open, and the platform visibility filter holds across platforms, roms, the game page and play. 29 tests. |
| `tests.test_jukebox` | The music index, the `/api/music/*` proxies, ranged streaming, soundtrack upload and delete, and the tag work: name parsing, disc handling, per-disc numbering, and the tag round trip through ID3 and Vorbis. 26 tests. |
| `tests.test_launching` | The fullscreen flag table and, above all, its placement: after `argv[0]` normally, after the app id for a `flatpak run …` command, and never in front of a ROM that `-dvd_path` owns. Plus the per-emulator switch, which defaults on. 22 tests. |
| `tests.test_notes_achievements` | Notes read, write, edit and delete through RomM's own endpoints, the 403-versus-401 rule that decides whether a tab is read-only, and the achievement payload: types, locked artwork, counts and the earned/locked split. 20 tests. |
| `tests.test_game_page` | Age-rating labels from provider metadata, the enriched detail payload, similar-game mapping and its stock-RomM fallback, IGDB id lookups, patcher capabilities, and patching: one patch source, ownership, atomic writes, no overwrite, validation and disk-space refusal. 27 tests. |
| `tests.test_updates` | The self-update service: release parsing, which asset fits this platform, install plans, the job's states and the failure messages. 19 tests. |
| `tests.test_emulator_updates` | The emulator update inventory: Flatpak remotes compared, system-owned and AppImage installs named rather than guessed, one update per emulator, the cache, and the job an update starts. 26 tests. |
| `tests.test_collections` | RomM's collection rows, cover and collage proxies, the multipart writes, a rename that keeps its games, and a token that cannot read them saying so. 21 tests. |
| `tests.test_favorites` | Favorites as RomM models them — a user's collection with the flag: picking the caller's own over another account's public one, creating it on the first star, moving one rom in and out, and a token without `collections.write` saying so. 6 tests. |
| `tests.test_mpris` | The jukebox's OS side without a bus: the metadata map the widget reads (object-path track id, absolute artwork, microseconds), the command each MPRIS method means, the queue the page drains, and its bound. 15 tests. |
| `tests.test_core_gate` | Why Play is blocked: a present core, a missing core with no alternative, a missing core beside another installed emulator, a failed core scan, and the fields' trip through the public mapping. 8 tests. |
| `tests.test_desktop_shell` | `desktop.run()` against stand-ins for both pywebview shapes: first-run maximise, saved geometry, an operator-sized window left alone, kiosk fullscreen, geometry saved on resize, and a missing dependency answering with a message. 12 tests. |
| `tests.test_saves_snapshots` | Slot and snapshot conversion, and adoption rules around RomM's channels. 12 tests. |
| `tests.test_audiotags` | Reading and writing tags without losing the embedded cover, and building file names that keep discs apart. 7 tests. |

483 in total, counting the media, inputs, states and upload suites the table leaves out.
None of them need a network or a display; the ones that touch the "server" run a fake
RomM on a loopback port.

The kiosk tests never touch a page: they call the API the way `curl` would, because
a lock that only exists in the DOM is not a lock.

For UI work, run a local service and point a browser at it:

```bash
ROMARCADE_HOME=/tmp/rommarcade-dev python3 -m rommarcade serve --port 8791
```

`dev/mock_stack.py` does that with a fake RomM and an EmuLibrary tree already in place, which is how
the cabinet view and the scroll-restore fix were checked:

```bash
python3 dev/mock_stack.py --port 8791
```

## Copy

Every string a user reads is governed by `docs/voice.md`: the eight rules, the three-part error formula, the banned
phrases. `frontend/scripts/copy-lint.mjs` enforces the mechanical half (banned sentences, em dashes, curly quotes) on
the files a branch touches; `npm run lint:copy` reports the whole tree. Run the self-test after changing a rule.

## Windows installer

A built installer is only proven by running it. `.github/workflows/windows-install.yml` takes a
`desktop.yml` run id, downloads that run's `RomMArcade-windows-x64` artifact, installs it silently,
and asserts five things: the user `Path` naming the install directory once, a fresh process
resolving `RomMArcade` by name *and* the `App Paths` key naming the same exe, `--version` naming the
version **and** the commit the run was built from, a reinstall leaving one entry, and an uninstall
removing the executable, the entry and the key while restoring the previous `Path`. The same
dispatch also installs the published `v0.19.1` as a negative control, which must fail the two PATH
lines — otherwise the script, not the installer, is what passed.

It is deliberately separate from `desktop.yml`: publishing a tag must never be able to hang on an
installer, and a job that takes its subject from a run id can verify any build.

## Layout

```text
rommarcade/
├── config.py       # URLs, server profiles, secrets, atomic config
├── romm.py         # RomM HTTP API client (Bearer/Basic, streams)
├── naming.py       # installer path helpers: ROM names, BIOS targets, install paths
├── emulibrary.py   # the EmuLibrary provider: inventory, BIOS, saves, configs, install jobs
├── emulator_updates.py  # which installed emulators are behind their upstream release
├── cheevos.py      # the RetroAchievements account remembered between sign-ins
├── downloads.py    # threaded queue, atomic writes, safe zip extraction
├── state.py        # installs and play history
├── deeplink.py     # rommarcade:// parsing and the consume-once queue
├── server.py       # local JSON API + static UI
├── desktop.py      # native webview window and local service lifecycle
├── kiosk.py        # PIN hashing, the attempt ladder, the operator session
├── updates.py      # release check, per-platform install plans, the download job
├── mpris.py        # the OS media widget, on Linux session buses only
├── audiotags.py    # ID3/Vorbis read and write, and names that keep discs apart
├── music.py        # the jukebox index over RomM's /music endpoints
├── hardware.py     # device tiers: which platforms a Pi 4/5 should offer
└── web/            # built UI: index.html, kiosk.html, assets/*

frontend/           # Vue 3 + TypeScript source (Vite, Vitest, TanStack Query, PrimeVue, Tailwind)
├── src/api/        # typed client, query keys, shared query client
├── src/components/ # layout, ui, rom, game, collection, platform, settings, jukebox
├── src/composables # status, toasts, downloads, uploads, updates, player, queries
├── src/lib/        # route/path helpers, formatting, persisted view state
├── src/views/      # one file per shelf or page, lazily routed
├── src/kiosk/      # the cabinet entry (no library bundle)
└── tests/          # Vitest specs for the helpers

packaging/
├── build_desktop.py  # PyInstaller build for the current OS
├── RomMArcade.spec   # bundle recipe (app, .app, .exe)
└── install_desktop.sh
```

## Design notes

- A server is a URL. RomM addresses are configurable and can include a sub-path or `/api`.
- EmuLibrary is the emulation provider and a required dependency; it owns inventory, folders,
  update checks and launching. There is no second provider: a config key from an older version
  cannot switch one on.
- Installs and downloads are atomic. A download that is not the expected file is rejected, not
  installed.
- API responses are `no-store`; a stale status panel would otherwise lie about the filesystem.
- Save sync resolves the emulator's real save folder, not the per-platform sibling that looks
  tempting.
