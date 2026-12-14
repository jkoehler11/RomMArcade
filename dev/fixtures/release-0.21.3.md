**Superseded by 0.21.4.** On this build the window closes and the process then enters the browser fallback instead of exiting. A close after the page has loaded reaches the `page never showed` branch, because the `loaded` guard was dropped from the fallback condition when the close-before-load branch was split out (#387). The close itself is fixed here; the exit is not. 0.21.3 is not promoted, and 0.21.4 carries the restored guard. The gate rows listed at the bottom fail on this artifact and were moved to 0.21.4's tag.

---

This release was built from commit `364deeb`. It is a pre-release until its artifact rows exist; 0.21.0 stays the current release until then.

## What it fixes

The window closes on KDE Wayland, and the process exits.

- **The titlebar close, the compositor's close and `POST /api/window/close` all end the app.** The geometry handler bound to `closing` returned `False` when there was nothing to save, and pywebview reads a `False` return as "cancel this close". It now returns nothing.
- **The close no longer deadlocks on the way out.** Permitting the close exposed a second defect: the geometry save read the window's properties from inside the close callback, on the GTK main loop, which blocks that loop and freezes the page while the process stays up and `/api/status` keeps answering. Geometry is now cached from the resize and move events and written without touching the window on the close path, and the debounce timer's handle is cleared when it fires. The same deadlock in the update handover's `_shut_down` is gone with it.
- **Closing the window before the page loads exits cleanly**: rc 0, no browser tab, no process parked in a loop only SIGKILL ended. The fallback for a page that genuinely never paints is kept, and its loop now ends on SIGTERM, SIGINT or SIGHUP.
- **The pad wire reports a stall instead of looking healthy.** A reader that loses its device is re-armed, a hanging call into the page costs one edge instead of freezing the reader, and `/api/status`'s pad block gains `queued`, `inflight`, `age_ms` and `wedged`, with `last_error` naming the stall. A wedged wire now reads `wedged true` where 0.21.2 read `dropped 0, last_error ""`.
- 0.21.2's cabinet fixes are in this build: `Hold B` with two controllers attached, a hold across a minimised window, and a stray release.

## What was checked before this was published

- On the bump commit: `tests/test_version_identity`, `tests/test_mock_updates` and `tests/test_desktop_shell` ran 72 tests OK with 1 skipped; `vitest tests/changes.spec.ts` 8 passed; `npm run build` clean; the release gate run on the tag is green.
- The desktop shell rows for the deadlock: a fake window whose geometry properties raise is never asked for them while the close runs, and `_shut_down` closes it without reaching its 5 s backstop. Both fail on `6131fa3`'s `desktop.py`.
- Seat probes before an artifact existed: a titlebar close on the fixed tree logs `RomMArcade desktop closed` and the process is gone about 120 ms later; on `6131fa3` the main thread sits in `gtk.get_size` under `on_closing` and a pad edge afterwards reports `wedged true`.
- The published artifacts: `BUILD` reads `364deeb` and all three asset digests match `SHA256SUMS`.

## Not claimed

- The artifact rows run before this is promoted: compositor close and `POST /api/window/close` on the published AppImage, resize-then-close writing width and height, a pad edge arriving during the close window, and the Windows 11 VM upgrade. They did not pass on this build and run on 0.21.4's tag instead.
- **Every controller press is not delivered.** The status reporting above is real; the third press still does not reach the page. That work is #375.
- A controller on Windows is still unmeasured.

Full changelog: https://github.com/jkoehler11/RomMArcade/compare/v0.21.2...v0.21.3
