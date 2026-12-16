This release was built from commit `274151c`.

## Why this exists

0.21.11 is superseded before promotion: on its pywebview artifact the Restore control flipped its label while the window stayed maximized. pywebview 6.2.1's `Window.restore()` is for minimized windows and has no GTK unmaximize. 0.21.12 carries #450, which calls the native unmaximize through the GTK loop, waits for the window state event, and reports the actual state; plus #449, which keeps install/uninstall buttons and play time fresh without a platform cache rebuild. 0.21.12 is a pre-release until the desktop and Windows rows are recorded on this artifact and it is promoted to Latest.

## What's fixed

- **Restore really unmaximizes the frameless pywebview window.** `window_control` calls the native `maximize`/`unmaximize` on GTK via `GLib.idle_add`, waits up to 1 s for the window's maximized/restored event, and returns that actual boolean. If the window manager refuses the unmaximize, the state stays `maximized: true` and the label stays Restore instead of flipping to a false Maximize.
- **`/api/status.window.maximized` follows the window.** The value comes from the same event-backed state, not a requested state; WinForms/Qt/macOS keep the existing `Window.maximize()`/`restore()` path.
- **Install/uninstall controls update at once (#449).** Cached platform rows and game details are patched in place instead of rebuilding the platform list, and game detail/saves/play time refresh on window focus.
- **No default-home card line.** `CHANGES['0.21.12']` is empty; a framed home on 0.21.11 sees the same app.

## What was checked before this was published

- On #450: `tests.test_desktop_shell` + `tests.test_window_control` 42 tests OK (GTK-shaped native unmaximize round-trip with event-synced replies, refusing WM keeps the flag); `checks`, `Tauri Linux x86_64` and `Tauri Windows x64` green.
- On #449: vitest 79 files / 549 tests, `vue-tsc` clean, Python 1089 tests pass (8 skipped).
- On this bump: `tests.test_version_identity` 9 tests OK (1 skipped); `tests.test_mock_updates` + `tests.test_updates` 107 tests OK; vitest `changes.spec.ts` + `whatsNew.spec.ts` 16 passed; typecheck and build clean.

Requires EmuLibrary **1.5.6**.
