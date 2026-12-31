# Development

RomMArcade is a desktop app: Rust (Tauri 2) in `src-tauri/`, a Vue 3 + TypeScript page in
`frontend/`, and [EmuLibrary](emulibrary.md) as a native library. There is no database and no
separate service. The same code builds the desktop app and the [Android preview](android.md).

## Tech stack

| Layer | What it uses |
| --- | --- |
| Shell | [Tauri 2](https://v2.tauri.app/): a frameless WebKitGTK (Linux), WebView2 (Windows) or WKWebView (macOS) window, Android's WebView on phones; single instance, `rommarcade://` deep links, tray |
| Core | Rust 2021: `reqwest` with rustls for RomM, `serde`, `zip`, `image`, `scrypt`/`sha2` for the kiosk PIN, `libloading` for EmuLibrary |
| Page | Vue 3 + TypeScript, Vite, Vue Router, TanStack Query, VueUse, PrimeVue 4 and Tailwind CSS 4, pdf.js for manuals |
| Emulation | [EmuLibrary](emulibrary.md), a C++ library loaded at run time: inventory, BIOS, folders, saves, update checks and launch plans |
| Android | Tauri's mobile target with a small Kotlin plugin (`src-tauri/gen/android/app/src/main/java/com/rommarcade/app/LaunchPlugin.kt`) for intents, storage access and RetroArch's core modules; Gradle |
| Tests | `cargo test` and clippy, Vitest with happy-dom and Vue Test Utils, `vue-tsc`, Python `unittest` for packaging and release checks |
| CI | GitHub Actions: AppImages for Linux x86-64 and aarch64, the macOS package and the Windows installer (`desktop.yml`), a signed APK (`android.yml`) |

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

## Documentation

The guides are in `docs/`, and `README.md` links every one. When a change alters what somebody sees or types, change the
guide in the same pull request. `tests/test_doc_citations.py` fails when a file named in backticks is gone.
`docs/rewrite-parity.md` and `audit/` are records of finished work and stay as they were.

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
├── cli.rs       # app, bigpicture, kiosk, open, status, where, version
├── backend.rs   # starts the pieces below and opens the window
├── commands/    # what the page can ask for
├── domain/      # config, RomM, downloads, saves, updates, kiosk lock
├── front/       # the loopback server for the page, covers, audio and uploads
├── native/      # the EmuLibrary library
└── android.rs   # intents, shared storage and RetroArch cores on Android
src-tauri/gen/android/  # the Android project: manifest, Kotlin plugin, icons

frontend/        # the page: src/views, src/components, src/kiosk (the cabinet)
rommarcade/      # what the packages carry: web/ (built page), native/, data/
packaging/       # icons, the Windows installer, the kiosk unit, CI checks
themes/          # the theme store
tests/           # packaging, release and documentation checks
tools/           # the theme list and the icon checks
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

## The website

`site/` is the public page: plain HTML, CSS and a little JavaScript, with no build step. Look at it with
`python3 -m http.server --directory site`. The `pages` workflow publishes it to GitHub Pages when a change to `site/`
reaches `main`. The folder needs nothing else, so any web server can host it.

The same workflow puts RomMArcade's F-Droid repository beside the page, at `/fdroid/repo`. `packaging/fdroid/build.sh`
makes it from the APK of the release marked **Latest**, and the `fdroid` workflow publishes it again when a release
becomes that. Its texts are in `packaging/fdroid/metadata/`. The release key signs its index too, so a new key would mean
a new address for everyone who added it. A pull request builds it with a throwaway key and publishes nothing.

Its screenshots are copies of the ones in `docs/images/` and `themes/`. Update both when the app changes.
