This release was built from commit `ed9da45`.

**Superseded by 0.21.20. Do not install this release. Install 0.21.20 instead.**

## What works in this build

The two failures reported on 0.21.17 are fixed here, measured on the tag-run installs:

- Update checks trust the system network again: `POST /api/update/check` and `/api/emulation/updates?force=1` answer with empty `error` and no `URLError` in the service log. The Updates page shows a failed check as a failed check (grouped sentence, detail under `Details`) instead of listing the emulator under `Updated outside RomMArcade`.
- The Linux AppImage starts again: GStreamer and the glib libraries are left to the host, so WebKitGTK uses the host's GStreamer and its plugins. Jukebox Play plays audio on Arch with no `GStreamer element ... not found` and no `WebKitWebProcess` core dump.
- Big Picture's PIN sheets fill a dot per digit, name each button by its action, and show a delete glyph on the last key.

12 of the 13 gate rows passed on the tag-run installs.

## What is wrong

Row 7 failed: the Tauri sidecar never arms the Jukebox GStreamer gate. `rommarcade/sidecar.py` never sets `jukebox_audio_check` (only the pywebview shell does), so `server.py` answers `jukebox: {ready: true}` regardless. Measured on the installed 0.21.19 AppImage with `GST_PLUGIN_SYSTEM_PATH` on an empty directory: `gst-inspect` lists only the 2 static elements and `audio_requirements.check(fresh=True)` returns `ready: false`, while `/api/status?fresh=1` answers `jukebox: {ready: true}`, the Jukebox page shows no notice, and Play stays enabled. A Linux host with GStreamer libraries and no plugin packages would still be offered Play and could wedge the webview on press. Tracked in #520.

One minor finding from row 4 is filed separately as #521: a raw Flatpak summary error prints above the grouped failure sentence, outside `Details`.

## What replaces it

#520 is the one-line fix in the sidecar plus a test that the sidecar arms the gate on Linux. It ships in 0.21.20, which also carries the PIN-refusal sheets from #517 that landed on `main` before the cut.

This release stays published as a pre-release so the record stays reachable. It will not become the current release, and it is not offered to the in-app updater: `/releases/latest` answers `v0.21.20` with `prerelease: false`.