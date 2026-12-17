This release was built from commit `e317ceb`.

## Update checks work again in the installed app (#505)

- The frozen app now ships its own CA bundle (`certifi`) and uses it for every HTTPS fetch: the RomMArcade update check, emulator update feeds, and the RomM client. On the installed build `POST /api/update/check` and `/api/emulation/updates?force=1` answer with an empty `error` and no `URLError` in the log.
- A feed that cannot be read now reads as a failed check: a `bad` banner under Emulators with one sentence per cause (`GitHub didn't answer`, rate limit, no published release), the emulators grouped once, and the exception text only under `Details`. `Updated outside RomMArcade` lists only builds that really have another updater.

## Jukebox Play uses the computer's GStreamer (#506, #520)

- The Linux AppImage leaves GStreamer and the glib libraries to the host, so the webview uses the host's GStreamer and its plugins. Play in the Jukebox plays audio instead of locking the window, with no `GStreamer element ... not found` and no `WebKitWebProcess` core dump.
- When GStreamer pieces are missing, `/api/status` reports `jukebox.ready: false` in the Tauri shell too, the Jukebox shows the `Jukebox needs GStreamer plugins` notice with the install command for your package manager, and Play stays disabled. `Check again` re-reads the requirement.

## Big Picture PIN sheets (#510, #516, #517)

- PIN dots fill for each digit typed, each button is named by its action (`Turn on`, `Set PIN`, `Continue`, `Turn off`), and the backspace key shows a delete glyph instead of an X.
- Turning Kiosk mode on when a PIN is already set verifies that PIN instead of replacing it (#516); a wrong entry follows the existing lockout ladder (`Wrong PIN. 2 tries left.`, then `1`, then `Wait 30 seconds before trying again.` with the keypad disabled).
- A refused-PIN sentence clears on the first key of the retry, and a polite live region reads the digit count (`2 of 4 digits entered`) without reading the digits.

## Verified

On the tag run's installs (desktop Linux and Windows 11 VM), 15 rows pass: the GStreamer gate and Jukebox playback, the update check and emulator feed reads, the forced-failure banner state, the Windows reads, cold boot, served-bundle identity, the PIN sheet dots, labels and backspace key, the enable-PIN ladder, and the PIN refusal clearing and live region.

- Desktop artifact `RomMArcade_0.21.20_amd64.AppImage`, sha256 `682dc53c7cc5aa553bb82c94966bd833d33942a050a94933c3e6fa659c4be6d6`; Windows `RomMArcade_0.21.20_x64-setup.exe`, sha256 `8e955d81c253e4c45440c6643d5016a8c4d16c5b39f914cdd4a784d959d1877f`.
- `/api/status` reads `0.21.20 / e317ceb` on both; the Windows setup upgrades silently from 0.21.19 with the config hash unchanged; the served `app-B2X3q-1b.js` matches the tagged bundle on both platforms.

The Python installers on this page carry the same commit: `RomMArcade-0.21.20-linux-x86_64.AppImage` sha256 `f440b73372db15cb3944baaff60615a48b2210699bcc4bec02c45cd2412e6e16` matches `SHA256SUMS`, `--version` prints `RomMArcade 0.21.20 (e317ceb)`, and the payload serves `app-B2X3q-1b.js`.

## Known limitations

- The Updates page still prints a raw Flatpak summary error above the grouped failure sentence, outside `Details`, when Flatpak's remote summary cannot be read (#521).
- A `WebKitWebProcess` crash leaves the window frozen until restart (#507); the Jukebox gate above is what keeps Play from reaching that state.
- The desktop Settings timing card does not notice the unlock window lapsing until the next save (#500), and a lowering save's confirmation does not appear on the shelf (#501).
- Windows installers on this page are unsigned, so SmartScreen shows its unknown-publisher prompt; verify downloads with `sha256sum -c SHA256SUMS`. macOS is not built. Report problems at https://github.com/jkoehler11/RomMArcade/issues.

## Not claimed

- The in-app download, swap and reopen on the published Python AppImage was not run for this release; the update check was read from the published assets against live metadata.
- The blocked-play gate UI (row 1) was read on the artifact-served page in Chromium with the sidecar pointed at an empty plugin directory; no Tauri webview was launched inside the empty-plugin environment. The real Tauri seat ran with the host's plugins, which is where playback was measured.
