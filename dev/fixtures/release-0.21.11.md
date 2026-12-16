This release was built from commit `2754711`.

## Why this exists

0.21.10's pointer row found a pre-existing defect in the opt-in frameless pywebview window: Maximize used `maximize()` for both directions on a backend with no `toggle_maximize`, so a maximized frameless window could not be restored by the Maximize control or a topbar double-click, and the control still read "Maximize" while maximized. 0.21.11 carries #446, which tracks the maximized state and calls `restore()` when needed. The default framed home is unchanged, so this release draws no What's New card. 0.21.11 is a pre-release until the desktop and Windows rows are recorded on this artifact and it is promoted to Latest.

## What's fixed

- **Maximize restores a maximized frameless pywebview window.** `window_control` returns `{supported, maximized}`; a press maximizes when restored and restores when maximized, and a press already at the wanted state is a no-op. The maximized state is seeded from `begin_maximized` and updated by the window's maximized/restored events.
- **Maximize reads Restore on both shells.** `/api/status.window` now carries `maximized` for the first-paint seed, `windowAction` returns it, and the control swaps its label and two-square glyph while the window is maximized. Tauri's `isMaximized()` refresh remains for the shell without `/api/status`.
- **No default-home change.** `CHANGES['0.21.11']` is empty; a framed home on 0.21.10 sees the same app.

## What was checked before this was published

- On #446: `tests.test_desktop_shell` + `tests.test_window_control` 40 tests OK (status seed true/false, maximize -> restore -> maximize -> restore, compositor event flip); vitest 79 files / 547 tests pass; `npm run typecheck` and `npm run build` clean; `checks`, `Tauri Linux x86_64` and `Tauri Windows x64` green.
- On this bump: `tests.test_version_identity` 9 tests OK (1 skipped); `tests.test_mock_updates` + `tests.test_updates` 107 tests OK; vitest `changes.spec.ts` + `whatsNew.spec.ts` 16 passed; typecheck and build clean.

Requires EmuLibrary **1.5.6**.
