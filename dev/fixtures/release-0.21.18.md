This release was built from commit `d85fbfa`.

**Superseded by 0.21.20. Do not install this release. Install 0.21.20 instead.**

## What is wrong

The Linux AppImage in this release does not start on Arch. It exits 127 before any window with:

```
rommarcade-tauri: symbol lookup error: /usr/lib/libgstreamer-1.0.so.0: undefined symbol: g_sort_array
```

The release unbundled GStreamer so the webview would use the host's libraries and plugins, but the AppImage still carried Ubuntu 24.04's `libglib-2.0.so.0`. On Arch the host's GStreamer 1.28 loads the bundled glib and needs `g_sort_array`, which that glib lacks (glib 2.90 has it).

Because the shell dies before the window paints, the Linux half of this release's fixes, the Updates page check failures and Jukebox Play, could not be run on this build. The audit only got as far as the AppImage contents: no GStreamer libraries and no plugin directory, bundled `libglib-2.0.so.0` exporting no `g_sort_array`, host GStreamer 1.28.10-2 requiring it.

## What works

The Windows installer installs over 0.21.17, keeps the config, and passed the installed-build checks for the update check, the emulator feed reads and the served bundle identity. macOS is not built.

## What replaces it

The fix is on `main` as #515: the AppImage also leaves glib, gobject, gio, gmodule, pcre2 and mount to the host alongside GStreamer, its build asserts those files are absent from the built AppImage, and it shipped in 0.21.20; 0.21.19 carried it but was superseded in turn by #520's sidecar fix.

This release stays published as a pre-release so the record of the failure stays reachable. It will not become the current release, and it is not offered to the in-app updater: `/releases/latest` answers `v0.21.20` with `prerelease: false`.

## Not claimed

- Rows on the Linux AppImage for the Updates page failure state, the Jukebox Play path and the blocked-play notice were not run on this build; they run on 0.21.19.