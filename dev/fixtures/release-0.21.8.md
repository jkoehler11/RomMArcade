This release was built from commit `18d9f44`.

## Why this exists

The UI batch since 0.21.7: the RecompLauncher-shaped layout, the catalog Library, the shared action menu, the Downloads / Achievements / Updates destinations, play time and a per-game Troubleshoot sheet, plus Jukebox's GStreamer check and Clear all on Downloads. 0.21.8 is a pre-release until the desktop and Windows rows are recorded on this artifact and it is promoted to Latest.

## What's new

- **Launcher-shaped shell.** A collapsible left sidebar with pinning for games, a catalog Library with a filter strip and cover grid, a reworked game page with its primary action in the hero, and one action menu shared by cards and the game page.
- **Downloads, Achievements and Updates are destinations.** Downloads lists active and recent jobs, with Clear all for completed and cancelled rows. Achievements shows totals and per-game earned counts from the signed-in RetroAchievements account. Updates moved into the sidebar, with a launch notice when a release is waiting.
- **Play time and Troubleshoot.** Installed games record play time from the launched emulator's process; the Overview shows a 14-day chart and totals, and the action menu offers Reset Play Time and Troubleshoot. Troubleshoot checks game files, write access, disk space, emulator/BIOS state and the last launch log.
- **Big Picture and Settings.** Big Picture has its own sidebar button; with kiosk mode off it opens unlocked and Exit returns to the library. Settings now sits on one horizontal tab strip.
- **Jukebox and Downloads fixes.** On Linux the Jukebox probes GStreamer before offering playback and names the missing package instead of hanging WebKitGTK. Downloads cancel takes effect immediately, a toast appears once, and a retry starts fresh.

## What was checked before this was published

- On the bump commit: `tests.test_version_identity`, `tests.test_mock_updates` and `tests.test_updates` ran 115 tests OK with 1 skipped; vitest `changes.spec.ts` and `whatsNew.spec.ts` 15 passed; `npm run typecheck` clean; copy-lint 0 findings in 135 files; `npm run build` clean.
- On the merged branches: Python suite and Vitest suites passed on the desktop; `desktop.yml` checks green on the bump PR.

Requires EmuLibrary **1.5.6**.
