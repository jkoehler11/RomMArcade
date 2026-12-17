This release was built from commit `47361d9`.

## Cabinet timing in Big Picture settings

Settings then Big Picture now has a cabinet timing card with two fields, both enforced before and reachable now:

- **Return to the shelf after** (seconds, up to 3600). `0` turns the timer off, so an untouched cabinet stays unlocked.
- **Operator unlock lasts** (minutes, 1 to 240). Saving a shorter window ends the current unlock on that save: the cabinet returns to the shelf and the PIN is asked for again. Raising it leaves the current unlock in place.

One Save covers the pair, and Enter in either field saves. A value outside the range settles on what the server stored: typing `500` in `Operator unlock lasts` lands the field on `240`. A non-whole number is refused inline and nothing is written. When the unlock window has already lapsed while the card is open, Save answers with the locked card, keeps what you typed, and asks for the PIN; after the PIN, Save goes through.

## Fixed

- The desktop shell no longer falls back to the boot splash when the lock engages mid-session: a lowering save swaps to the Big Picture shelf.
- Focus stays on the field after Enter-save and on the Save button after clicking it, through the busy state.

## Verified on the tag run's artifacts

Rows 1 to 10 ran on the tag run's Tauri artifacts installed on the desktop and the Windows 11 VM:

- Desktop `RomMArcade_0.21.17_amd64.AppImage`, sha256 `7ad234abe2b6bd17c702539564c5a26f868874d95a9246c115ba98d10b5d553e`, `/api/status` `0.21.17 / 47361d9`.
- Windows `RomMArcade_0.21.17_x64-setup.exe`, sha256 `fb33af459bd3c5b5f0d843276407c5e6809b10fac8a3208c5fad222b39719a7e`, silent upgrade over 0.21.16, `DisplayVersion 0.21.17`, config hash unchanged.
- Measured on those installs: `idle_seconds 500` saved as 500 and `unlock_minutes 500` settling on 240; `7.5` refused with 0 PUTs; `0` keeping the cabinet unlocked past a 13.2 s observation while a 5 s control timer answered `authorized:false` at 5.5 s; lowering 30 to 3 landing on `/kiosk` with `unlock_minutes 3, authorized false`, no boot overlay, reload staying on the shelf; a real 1-minute lapse with a dirty `46` answering 403, painting the locked card, keeping `46`, then Save 200 after the PIN; the served bundle `app-SiexrDjj.js` matching the tagged bundle on both platforms, and the what's new card drawing the single 0.21.17 line on a Big Picture home.

The Python installers on this page carry the same commit: `RomMArcade-0.21.17-linux-x86_64.AppImage` sha256 `7a728bb086d93d2e2ad595d3fc093c2d52631a3fbdd2c375d1fd9bdcafeea1df` matches `SHA256SUMS`, `--version` prints `RomMArcade 0.21.17 (47361d9)`, and the extracted payload serves the same `app-SiexrDjj.js`.

- Update check read on the published assets against the live release metadata: the published 0.21.16 AppImage answers `available: true`, `latest 0.21.17`, `build 47361d9`, asset `RomMArcade-0.21.17-linux-x86_64.AppImage`, `install_kind: bundle`; the published 0.21.17 payload answers `available: false`.

## Known limitations

- The desktop Settings card does not observe the unlock window lapsing by itself; the next save is refused with the locked state and the card paints it then. The write gate holds throughout because the route refuses writes (tracked in #500).
- Saving a lower unlock window returns to the shelf, and the `Cabinet timing saved` confirmation paints in the desktop frame for about 15 ms before the swap. The shelf shows none (tracked in #501).
- The Tauri installers for this version are not on this page; they build from the same tag and are installed by hand. The Windows installer on this page is unsigned, so SmartScreen shows its unknown-publisher prompt; verify the download with `sha256sum -c SHA256SUMS`. macOS is not built.

## Not claimed

- The in-app install and restart on the published Python AppImage was not run for this release. The check half above was read on the published assets; the download, swap and reopen were not exercised. The Tauri installer family becomes the published one with the flip tracked in #272 and #462.
