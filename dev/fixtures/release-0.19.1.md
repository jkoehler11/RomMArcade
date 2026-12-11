# RomMArcade 0.19.1

Patch release. Five fixes from the first week of 0.19.0 being in public hands, plus a build stamp so a bug report can identify itself.

## Fixed

- **"Try again" actually retries.** A failed reachability probe is no longer cached, so the boot overlay's retry re-probes immediately instead of replaying the same failure for twenty seconds, and switching servers no longer shows the previous server's name.
- **The Jukebox no longer claims your library is empty while it is still loading.** Loading, empty and error are now three separate states, and the empty sentence appears only after a successful answer with zero items. Settings → Platforms had the same false-empty and is fixed too.
- **Try again waits for one request, not four.** A user-initiated retry no longer inherits the query client's automatic retry fan-out; the first, automatic load keeps its backoff, so a flaky server still recovers on its own.
- **A dropped upload says what happened**: "The connection to RomM dropped before the file finished uploading. Nothing was saved - try again." instead of a message about a socket.
- **An install record with no owner no longer blocks later installs** at that path, and the skip is logged with the row and path so a lost file has something to point at.

## Added

- **`--version` works in the packaged build.** It answered `unrecognized arguments` in 0.19.0 because the desktop entry prefixed `app` to every argument. It now prints `RomMArcade 0.19.1 (commit)` for a CI build and `RomMArcade 0.19.1` from a source checkout.
- **Build identity**: the commit a binary was built from is baked in at packaging time, so two builds of the same version no longer print the same line. It is visible in `--version`, in `GET /api/status` (`build`), and in **Settings → About**, which is the only one a Windows user can reach.

## Reporting a bug

Include your **whole version line, parentheses and all** — Settings → About, or `RomMArcade --version` in a terminal. Two people on `0.19.1` can be on different builds, and the `(abc1234)` is the only part that tells them apart.

This release was built from commit `261342c`.

## Install

Windows: `RomMArcade-0.19.1-windows-x64-setup.exe`. **This build is unsigned**, so Windows will show *"Windows protected your PC"* on first run — choose **More info → Run anyway**. Unknown publisher is expected; verify the download first:

```
sha256sum -c SHA256SUMS          # or: certutil -hashfile <file> SHA256
```

Linux: `RomMArcade-0.19.1-linux-x86_64.AppImage`, same checksum. Minimum window 1000×640.

## Requirements

- RomM 5.x.
- Authentication: either a RomM API token (Bearer) or a username + password (HTTP Basic). `collections.write` is required for Play Next / Favorites-style writes; a read-only token is refused explicitly at the point of the write rather than failing silently.

## Known issues

- Navigation is hidden below 860 px in **browser-fallback mode** (when the desktop webview fails to load and the app opens in your system browser). The packaged window cannot reach that width.
- Upload double-submit: verified against ROMulus v0.1.5 at the source (the upload path is byte-identical to upstream) and against a modelled server in the test suite. A second simultaneous upload of one file is refused by the destination claim and reported as already present — one game, not two. Not executed against a live RomM.
- The bundled typecheck baseline carries 36 pre-existing type errors; the ratchet prevents new ones.
- `RomMArcade app --version` is still an error; `--version` is the global flag.
- "Up to date" still compares versions only, so two builds of one version look identical to the update check. Tracked for 0.20.0.

## Not shipped

**macOS.** The pkg target still builds by hand but is not shipped or tested; there is no WKWebView gate row.

## Windows verification pending

The Windows installer and its updater path have not been exercised in this release or in 0.19.0; the 0.18.10 → 0.19.x update runs as soon as a console session is available, and any breakage will be followed by a patch release. Report anything you hit.

