This release was built from commit `72fc3f7`.

## Why this exists

This is the frameless-chrome pass from #437/#438: the window controls move from a separate strip into the top bar, the sidebar rail carries the brand at the top, and the bar stays put while the page scrolls. 0.21.9 is a pre-release until the desktop and Windows rows are recorded on this artifact and it is promoted to Latest.

## What's new

- **Window controls live in the top bar.** The close/minimize/maximize controls and the search box share one 44 px bar instead of a separate title strip. The bar is sticky: it stays at the top while the page scrolls. The sidebar rail starts at the top and keeps the brand icon + "RomMArcade" wordmark at desktop widths, matching the arrangement James pointed at in RecompLaunches.
- **Narrow windows behave.** Below 700 px the top bar keeps the menu button, search and controls, the close confirmation wraps inside the bar instead of clipping at the 360 px minimum width, and the search input keeps text selection.
- **Restore state.** After maximizing, the maximize control shows a Restore label and the overlapping-squares glyph until the window is restored; a press on a control or in the gaps between controls no longer starts a window drag.

## What was checked before this was published

- On the bump commit: `tests.test_version_identity`, `tests.test_mock_updates` and `tests.test_updates` ran 116 tests OK with 1 skipped; vitest `changes.spec.ts` and `whatsNew.spec.ts` 15 passed; `npm run typecheck` clean; `npm run build` clean.
- On #438: `checks`, `Tauri Linux x86_64` and `Tauri Windows x64` all passed; QA's real-window WebKitGTK artifact rows confirmed frameless, the single topbar at 1024 px, and the Maximize/Restore glyph through compositor state changes. The pointer-driven rows run on this release artifact.

Requires EmuLibrary **1.5.6**.
