This release was built from commit `af60a40`. It is the current release: the four artifact rows below ran against the published assets and passed before `releases/latest` moved here.

## Why this exists

0.21.3 closes the window and then parks the process in the browser fallback, opening a browser tab instead of exiting. Restoring one guard fixes it, and 0.21.4 carries that with everything 0.21.3 had.

## What it fixes

- **Closing the window exits the app again.** When the close-before-load branch was split out, the `loaded` guard fell off the fallback condition, so every close after the page had loaded matched "the page never showed" and parked the process. The guard is back (#387); 0.21.3 is superseded and stays unpublished as a current release.
- **The window closes on KDE Wayland** (from 0.21.3): the titlebar close, the compositor's close and `POST /api/window/close` each end the app. The handler bound to `closing` returned `False` with nothing to save, which pywebview reads as "cancel this close"; and permitting the close exposed a second defect where the geometry save read the window's properties on the GTK main loop and deadlocked. Geometry is now cached from the resize and move events and written without touching the window on the close path.
- **Closing the window before the page loads exits cleanly** (from 0.21.3): rc 0, no browser tab, no parked loop. The fallback for a page that genuinely never paints is kept and now ends on SIGTERM, SIGINT or SIGHUP.
- **The pad wire reports a stall instead of looking healthy** (from 0.21.3): reader re-arm, an emitter with a deadline, and `queued`, `inflight`, `age_ms`, `wedged` in `/api/status`'s pad block.
- 0.21.2's cabinet fixes are in this build: `Hold B` with two controllers attached, a hold across a minimised window, and a stray release.

## What was checked before this was published

- On the bump commit: `tests/test_version_identity`, `tests/test_mock_updates` and `tests/test_desktop_shell` ran 73 tests OK with 1 skipped; `vitest tests/changes.spec.ts` 8 passed; `npm run build` clean; `desktop.yml` on the tag `v0.21.4` is success, and `platform-row` on `af60a40` passed all six jobs (both platforms, both directions).
- The fallback decision has four rows now: closed before load exits without a browser, loaded then closed exits without a browser, loaded with no close event exits without a browser, and the genuine never-painted fallback opens the browser and ends on a signal. The second and third fail against 0.21.3's `desktop.py`.
- The published artifacts: `BUILD` reads `af60a40`, all three asset digests match `SHA256SUMS` (`8bf49ed3…` x86_64 AppImage, `97e34ac9…` aarch64 AppImage, `f03a42e6…` windows exe), and the extracted x86_64 payload prints `RomMArcade 0.21.4 (af60a40)`.

## Rows recorded on the published v0.21.4 artifact (`BUILD` = `af60a40`)

| row | result |
|---|---|
| Linux x86_64 AppImage integrity | `sha256sum -c SHA256SUMS` OK; `AppRun --version` → `RomMArcade 0.21.4 (af60a40)`; `/api/status.version` 0.21.4 |
| `POST /api/window/close` (cage, headless Wayland) | `200 {"supported": true}`; `/api/status` refused 56 ms later; `pgrep` empty; log `RomMArcade desktop closed` |
| Compositor close (nested KWin, Wayland-native, three window geometries) | `/api/status` refused 101 ms / 95 ms / 98 ms after the close; `pgrep` empty; log `RomMArcade desktop closed` |
| Wayland resize-then-close inside the 0.6 s debounce | exit 98 ms after the close; config carries the pending `{width 1120, height 684}`; relaunch reopens at frame 1120x720 (client 1120x684) |
| Pad edge across the close | warm-up edge `delivered 1`; no status sample before exit showed `inflight`, `age_ms`, `wedged` or `dropped`; process gone 56 ms after the request. The wedge signature of 0.21.3 (`inflight "left"`, `age_ms 4254`, `emit wedged after 2884ms`) is gone |
| `bluewake-win11`: real 0.21.0 → 0.21.4 upgrade | exact 0.21.0 control install verified first; upgrade exit 0; Inno log ends `Installation process succeeded.`; registry `0.21.4`; `--version` → `RomMArcade 0.21.4 (af60a40)`; config preserved; library draws against the real RomM server; close via `POST /api/window/close` ends `/api/status`, spawns no browser process and exits the process |

Two facts about those rows, kept because they bound what is claimed:

- On Wayland the window's `x`/`y` are not honoured by the compositor, so the resize-then-close row asserts width and height only; the stale `x`/`y` write is #391.
- On Windows the close logged, stopped serving and left no browser process, but the process itself took ~3.7–4.1 s to disappear (Linux: 56–101 ms). It is noted in #392, not a failed row.

## Not claimed

- **Every controller press is not delivered.** The status reporting above is real; the third press still does not reach the page. That work is #375.
- A controller on Windows is still unmeasured.

Full changelog: https://github.com/jkoehler11/RomMArcade/compare/v0.21.3...v0.21.4
