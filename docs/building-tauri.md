# Building the app

The app in `src-tauri/` is a Tauri 2 window over a Rust core (#264). It needs no
Python.

The page is the committed Vue bundle in `rommarcade/web`. It asks for its data
through Tauri commands, and loads itself, pictures, music and uploads from a small
server inside the app (`src-tauri/src/front/`), which listens on a free loopback port
and answers only the app's own window.

`--version` prints the number in `src-tauri/Cargo.toml` and the commit in
`ROMMARCADE_BUILD`, which CI sets while it builds. A local build names no commit.

## What is in the bundle

- `src-tauri/`: Tauri 2 config, capabilities, Rust sources and icons.
- The main window is frameless (`decorations: false`) with a drag strip
  (`TitleBar`), eight invisible resize edges (`TauriResizeEdges`), F11 fullscreen
  through the shell, single-instance focus and `rommarcade://` deep links.
- `src-tauri/tauri.conf.json` ships EmuLibrary's catalogue files, and
  `tauri.<platform>.conf.json` the library for that platform. An ARM build adds
  `--config src-tauri/tauri.aarch64.conf.json`.

## Command line

| Command | Does |
| --- | --- |
| `rommarcade` or `rommarcade app` | opens the window |
| `rommarcade bigpicture` | opens in Big Picture, full screen, this time; the setting stays as it is |
| `rommarcade kiosk [--platform nes,snes]` | opens the cabinet full screen and locks it for this run |
| `rommarcade open <url>` | opens a `rommarcade://` link, in the running app if there is one |
| `rommarcade status` | prints the version, the server, who is signed in, and the emulators |
| `rommarcade where` | prints the config and data folders |
| `rommarcade version` | prints the version |

`--bigpicture` and `--kiosk` do the same as the commands. On a machine that is not set up yet,
both open the setup full screen and go on to what was asked for when it is done. A cabinet with a
PIN stays on the cabinet page instead. Started any other way, the setup is in its own window.

On Windows the app is not a console program, so a terminal shows none of this output
unless it is passed on or sent to a file: `rommarcade status | Out-String` in PowerShell.

## Tray and closing the window

A tray icon (`src-tauri/src/tray.rs`) stays beside the clock. Closing the main
window hides it to the tray instead of quitting, so any
running installs, downloads or uploads keep going; a left click on the icon, or
**Open RomMArcade** in its menu, brings the window back. The tray menu also opens Home, Library, Installed,
Activities, Emulators or Settings in the window, and **Quit RomMArcade** exits
for real. The webview receives tray destinations as the
`tray-navigate` event and routes to them.

## Renderer recovery

A dead `WebKitWebProcess` used to leave the window painted and inert while
the app kept answering (#507).  `src-tauri/src/webview_guard.rs` hooks
WebKitGTK's `web-process-terminated` signal on the main webview, remembers
the live route (including the hash) and loads it again on the GTK main loop;
a finished reload is logged with its latency.  A renderer that fails again
inside 60 s is retried at most twice, and a reload that does not finish
loading within 20 s counts as a failure of its own.  The third failure stops
the loop: the shell shows a native message naming the reason and closes when
it is dismissed.  Every termination, reload, completion and give-up prints a
`rommarcade:` line on stdout or stderr.  On Windows the same rule hangs on
WebView2's `ProcessFailed`; when the whole WebView2 browser process is gone
there is nothing to reload, and the app says so and closes.

macOS has no such hook yet.

## Prerequisites

- Node.js 22.12 or newer (the same requirement as `frontend/package.json`).
- Rust stable with `rustfmt` and `clippy`.
- Linux: WebKitGTK 4.1, GTK 3, librsvg and the usual Tauri build tools. On Arch:

  ```bash
  sudo pacman -S --needed base-devel webkit2gtk-4.1 gtk3 librsvg patchelf \
    xdotool openssl
  ```

  On Ubuntu 24.04:

  ```bash
  sudo apt-get install -y libwebkit2gtk-4.1-dev libgtk-3-dev librsvg2-dev \
    patchelf build-essential curl wget file libxdo-dev libssl-dev \
    libayatana-appindicator3-dev
  ```

- macOS: the Xcode command line tools (`xcode-select --install`), and
  `rustup target add aarch64-apple-darwin x86_64-apple-darwin` for the universal build.
- Windows: the MSVC build tools with the Windows SDK, WebView2 (included with
  Windows 10/11) and the Rust MSVC toolchain.

## Build locally

From the repository root:

```bash
npm ci                          # Tauri CLI
(cd frontend && npm ci)         # Vue build dependencies
npx tauri build --bundles appimage   # Linux
npx tauri build --no-bundle          # Windows, then the installer step in desktop.yml
# macOS, then the package the updater opens
npx tauri build --target universal-apple-darwin --bundles app
packaging/macos/build_pkg.sh src-tauri/target/universal-apple-darwin/release/bundle/macos/RomMArcade.app dist
```

The bundle links the committed `rommarcade/web` output; rebuild the UI first with
`(cd frontend && npm run build)` after changing `frontend/`.

Artifacts:

- Linux: `src-tauri/target/release/bundle/appimage/RomMArcade_*.AppImage`
- macOS: `dist/RomMArcade-<version>-macos-universal.pkg`. The app inside is signed ad hoc, which
  Apple silicon needs to run it at all; it has no developer certificate and is not notarised.
- Windows: `src-tauri/target/release/rommarcade-tauri.exe`, which
  `packaging/windows/RomMArcade.iss` puts in a setup as `RomMArcade.exe`. It stays an
  Inno Setup installer because the Python releases update themselves by running it
  with Inno's flags and reopening the same file.

Run the Linux build:

```bash
chmod +x src-tauri/target/release/bundle/appimage/RomMArcade_*.AppImage
./src-tauri/target/release/bundle/appimage/RomMArcade_*.AppImage
```

## CI

`.github/workflows/desktop.yml` has a `tauri` job (matrix `Tauri Linux x86_64`,
`Tauri Linux aarch64`, `Tauri macOS universal` and `Tauri Windows x64`) that runs on pull requests, `main`, release branches and tags:

- `npm ci`, `npm test` and `npm run typecheck` in `frontend/`
- `npm ci` at the root for the Tauri CLI
- `cargo fmt --manifest-path src-tauri/Cargo.toml -- --check`
- `cargo clippy --manifest-path src-tauri/Cargo.toml --all-targets -- -D warnings`
- `cargo test --manifest-path src-tauri/Cargo.toml`
- the AppImage, the macOS package or the Windows setup
- on Linux, that the AppImage holds no Python, needs no glibc newer than 2.35, answers
  `--version` and `status`, and opens its window
- on macOS, that the package installs, both halves of the app need no more than macOS 11, answer
  `--version` and `status`, and the app opens its window (`packaging/ci/macos_check.sh`)
- on Windows, that the setup upgrades an installed 0.21.27 and the app opens its window

Each leg uploads its installer as `RomMArcade-linux-x86_64`, `RomMArcade-linux-aarch64`,
`RomMArcade-macos-universal` or `RomMArcade-windows-x64`.

`.github/workflows/android.yml` runs clippy for `aarch64-linux-android` and builds a universal
release APK (aarch64, armv7 for Google TV boxes, and x86-64), signs it and uploads it as `rommarcade-android`.

## Android

The Android project lives in `src-tauri/gen/android/`. Building it needs the Android SDK with its
licences accepted, the NDK (`NDK_HOME`), Java 21 and the Rust Android targets:

```bash
rustup target add aarch64-linux-android armv7-linux-androideabi x86_64-linux-android
npm ci
npx tauri android build --apk --target aarch64 --target armv7 --target x86_64
```

The unsigned APK lands in `src-tauri/gen/android/app/build/outputs/apk/universal/release/`.
`packaging/android/sign.sh` signs it with the release key, which CI has as the repository secrets
`ANDROID_KEYSTORE_BASE64` and `ANDROID_KEYSTORE_PASSWORD`. Keep a copy of that key somewhere safe:
without it no installed copy can be updated again. `packaging/android/lineage.bin` says the release
key follows from the debug key that signed releases up to 0.26.0, so Android 9 and later install over
them. A pull request from a fork has no secrets and gets the debug key. For a build to debug on a
phone, add `--debug`. [Android](android.md) covers what the app does on a phone.

## Releasing

Set the same version in `src-tauri/Cargo.toml` (and its lock), `src-tauri/tauri.conf.json`, and both
`package.json` files and their locks; `tests/test_version_identity.py` fails when one is missed. Add
the release's lines to `frontend/src/lib/changes.ts`.

A `v*` tag then builds the installers and publishes them as a **prerelease** with `SHA256SUMS`
and `BUILD`. Installed copies are offered it once it is made the latest release by hand. The same tag
builds the Android APK (`android.yml`, called from `desktop.yml`) and attaches it, listed in
`SHA256SUMS` with the rest.

Only the macOS package may be missing. GitHub gives up on the Mac job when no Mac is free for about
15 minutes, and the release then goes out without it and says so in its notes. To add it later, run
the failed job again with `gh run rerun <run> --failed`: that attaches the package, updates
`SHA256SUMS` and takes the line out of the notes. When any other installer is missing, nothing is
published.

## Testing the Rust side alone

```bash
cargo fmt --manifest-path src-tauri/Cargo.toml -- --check
cargo clippy --manifest-path src-tauri/Cargo.toml --all-targets -- -D warnings
cargo test --manifest-path src-tauri/Cargo.toml
```

The tests cover `app_status` (version shape, build stamp and runtime name) and the
three native resource paths. `app_status` can also be called from the webview's
console as `window.__TAURI__.core.invoke('app_status')` thanks to
`withGlobalTauri`.
