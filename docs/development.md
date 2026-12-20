# Development

RomMArcade is a desktop app: Rust (Tauri 2) in `src-tauri/`, a Vue 3 + TypeScript page in
`frontend/`, and [EmuLibrary](emulibrary.md) as a native library. There is no database and no
separate service.

## Run it

Rust, Node (see `frontend/package.json` for the version) and, on Linux, the WebKitGTK 4.1
development files. [Building the app](building-tauri.md) names the packages.

```bash
npm ci && npm --prefix frontend ci
npm run tauri dev
```

The app uses your real settings unless it gets a home of its own:

```bash
ROMARCADE_HOME=/tmp/rommarcade-dev npm run tauri dev
```

`python3 dev/mock_romm.py` starts a fake RomM server with a few dozen invented games. It prints the
address and the client token to pair with.

The built page is committed in `rommarcade/web/`. After changing `frontend/`, run
`npm --prefix frontend run build` and commit the result; CI fails when the two differ.

## Tests

```bash
cargo test --manifest-path src-tauri/Cargo.toml      # the app
npm --prefix frontend test                           # the page, Vitest
npm --prefix frontend run typecheck                  # vue-tsc
python3 -m unittest discover -s tests                # packaging and release checks
```

None of them needs a RomM server or a display.

A command the page can call is listed in four places: the function in `src-tauri/src/commands/`, the
handler list in `lib.rs`, the permission in `src-tauri/permissions/app.toml`, and the kiosk lock's
tests in `commands/lock.rs`, which say whether a locked cabinet may use it.

## Copy

Every string a user reads is governed by `docs/voice.md`: the eight rules, the three-part error formula, the banned
phrases. `frontend/scripts/copy-lint.mjs` enforces the mechanical half (banned sentences, em dashes, curly quotes) on
the files a branch touches; `npm run lint:copy` reports the whole tree. Run the self-test after changing a rule.

## Windows installer

Every build installs the released 0.21.27 and updates it with the new installer
(`packaging/ci/windows_upgrade.ps1`). `windows-asset-check.yml` does the same for a published
release: download, checksum, install, the bare `RomMArcade` name, and uninstall.

## Layout

```text
src-tauri/src/
├── cli.rs       # app, kiosk, open, status, where, version
├── backend.rs   # starts the pieces below and opens the window
├── commands/    # what the page can ask for
├── domain/      # config, RomM, downloads, saves, updates, kiosk lock
├── front/       # the loopback server for the page, covers, audio and uploads
└── native/      # the EmuLibrary library

frontend/        # the page: src/views, src/components, src/kiosk (the cabinet)
rommarcade/      # what the packages carry: web/ (built page), native/, data/
packaging/       # icons, the Windows installer, the kiosk unit, CI checks
dev/             # the fake RomM server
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
