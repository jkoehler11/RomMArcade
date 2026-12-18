# Building the Tauri shell

Phase 0 of the Tauri 2 rewrite (#264, issue #265) adds a small Tauri application in
`src-tauri/`. It replaces pywebview as the desktop window in the `-tauri` build; the
Python service and the PyInstaller release stay the default until the later phases
flip the domains and cut over.

The Tauri window loads the committed Vue bundle from `rommarcade/web`, which is the
same `frontendDist` the Python desktop shell serves. In Phase 0 the shell starts
without a Python process and answers one command, `app_status`:

```json
{ "version": "0.21.26", "build": "", "runtime": "tauri" }
```

`version` is read from `pyproject.toml` and `build` from `rommarcade/_build.py` — the
same stamp `packaging/stamp_build.py` writes before the Python build. The frontend
logs the answer once on boot, and the same value is printed to the terminal when the
shell starts.

## What is in the bundle

- `src-tauri/`: Tauri 2 config, capabilities, Rust sources and icons.
- The main window is frameless (`decorations: false`) with a drag strip
  (`TitleBar`), eight invisible resize edges (`TauriResizeEdges`), F11 fullscreen
  through the shell, single-instance focus and `rommarcade://` deep links.
- `src-tauri/tauri.conf.json` ships `rommarcade/native/libemulibrary.so`,
  `emulibrary.dll` and `libemulibrary.dylib` as resources under `native/`.
  `cargo test` checks those source files are present.

## Sidecar payload

The Tauri bundle ships the Python service as a slim sidecar payload built by
`python packaging/build_sidecar.py` (spec: `packaging/Sidecar.spec`, entry:
`packaging/sidecar_entry.py`). It is a onedir PyInstaller tree at
`dist/sidecar/RomMArcadeSidecar/` and staged into the tracked, mostly-gitignored
`src-tauri/resources/sidecar/` directory, which `bundle.resources` copies into the
installer as the `sidecar/` resource directory:

- `<resource_dir>/sidecar/RomMArcadeSidecar` (Linux) or
  `<resource_dir>/sidecar/RomMArcadeSidecar.exe` (Windows)
- `<resource_dir>/sidecar/_internal/` — Python runtime, EmuLibrary, web assets,
  native cores; no PyGObject, GTK or WebKit libraries (`packaging/ci/sidecar_slim.py`
  fails the build if any are listed).

`src-tauri/resources/sidecar/` is tracked with a `.gitkeep` only, so `cargo
clippy`, `cargo test` and a shell-only `tauri build` validate the resource path
without a payload; the staged payload is gitignored. `build_sidecar.py` must run
before `npx tauri build` for the installers to carry the sidecar. The sidecar is
started as `RomMArcadeSidecar --port 0 --ready-file <path>` and reports its
bound port and pid in that file (see `rommarcade/sidecar.py`).

## Sidecar supervision

The Rust shell owns the sidecar lifecycle (`src-tauri/src/backend.rs`): it
spawns the payload from `<resource_dir>/sidecar/`, holds the child's stdin open
as the parent-liveness channel, waits up to 10 s for the ready file and
`/api/status` to answer with `product: RomMArcade`, then navigates the window to
`http://127.0.0.1:<port>/` (the `remote.urls` entry in
`src-tauri/capabilities/default.json` allows that origin; the app permissions in
`src-tauri/permissions/app.toml` allow `app_status` and `backend_retry` from it).
`app_status` reports `backend` (`bundled`/`absent`), `backend_error` and
`log_path`. A failed probe leaves the window on the embedded bundle; an
unexpected exit afterwards navigates back to it. `backend_retry` respawns the
sidecar.

## Tray and closing the window

A tray icon (`src-tauri/src/tray.rs`) stays beside the clock. Closing the main
window hides it to the tray instead of quitting, so the sidecar and any
running installs, downloads or uploads keep going; a left click on the icon
brings the window back. The tray menu opens Home, Library, Installed,
Activities, Emulators or Settings in the window, and **Quit RomMArcade** exits
for real and shuts the sidecar down (the same path as exiting when the tray
could not be created). The webview receives tray destinations as the
`tray-navigate` event and routes to them.

## Renderer recovery

A dead `WebKitWebProcess` used to leave the window painted and inert while
the sidecar kept answering (#507).  `src-tauri/src/webview_guard.rs` hooks
WebKitGTK's `web-process-terminated` signal on the main webview, remembers
the live route (including the hash) and loads it again on the GTK main loop;
a finished reload is logged with its latency.  A renderer that fails again
inside 60 s is retried at most twice, and a reload that does not finish
loading within 20 s counts as a failure of its own.  The third failure stops
the loop: the shell shows a native message naming the reason and closes when
it is dismissed.  Every termination, reload, completion and give-up prints a
`rommarcade:` line on stdout or stderr.

The hook is Linux-only today: WebView2 and WKWebView renderer-failure events
are not wired yet, so Windows and macOS keep the previous behaviour.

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

- Windows: the MSVC build tools with the Windows SDK, WebView2 (included with
  Windows 10/11) and the Rust MSVC toolchain.

## Build locally

From the repository root:

```bash
npm ci                          # Tauri CLI
(cd frontend && npm ci)         # Vue build dependencies
python packaging/stamp_build.py # optional: stamp the commit into the shell
npx tauri build --bundles appimage   # Linux
npx tauri build --bundles nsis       # Windows
```

The bundle links the committed `rommarcade/web` output; rebuild the UI first with
`(cd frontend && npm run build)` after changing `frontend/`.

Artifacts:

- Linux: `src-tauri/target/release/bundle/appimage/RomMArcade_*.AppImage`
- Windows: `src-tauri/target/release/bundle/nsis/RomMArcade_*-setup.exe`

Run the Linux build:

```bash
chmod +x src-tauri/target/release/bundle/appimage/RomMArcade_*.AppImage
./src-tauri/target/release/bundle/appimage/RomMArcade_*.AppImage
```

In Phase 0 the existing Vue page loads from the bundle and reports that its local
service is not running, which is expected: the Python service is not sidecarred
yet. The window itself is the deliverable. Drag the titlebar, drag any edge to
resize, press F11 to toggle fullscreen, and launch the binary a second time to see
the first window raise and focus. With a desktop launcher or `xdg-open`, open
`rommarcade://game/1`; the running console prints `rommarcade: deep link [...]`.

## CI

`.github/workflows/desktop.yml` has a `tauri` job (matrix `Tauri Linux x86_64` and
`Tauri Windows x64`) that runs on pull requests, `main`, release branches and tags:

- `npm ci`, `npm test` and `npm run typecheck` in `frontend/`
- `npm ci` at the root for the Tauri CLI
- `cargo fmt --manifest-path src-tauri/Cargo.toml -- --check`
- `cargo clippy --manifest-path src-tauri/Cargo.toml --all-targets -- -D warnings`
- `cargo test --manifest-path src-tauri/Cargo.toml`
- `python packaging/stamp_build.py`, then `npx tauri build --bundles <appimage|nsis>`

Each leg uploads its installer as `tauri-linux-x86_64` or
`tauri-windows-x64`. The existing PyInstaller `build` and `release` jobs are
unchanged and still produce the default release assets; the release job only
downloads `RomMArcade-*` artifacts so the Tauri installers never attach to a
release page.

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
