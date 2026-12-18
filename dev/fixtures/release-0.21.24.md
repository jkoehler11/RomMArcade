This release was built from commit `ce8e57d`.

Patch release: the Jukebox bar is fixed at the bottom with its offsets read from the measured bar height, a locked Big Picture cabinet stops re-locking and re-toasting every two minutes, and an emulator update check failure names the failure with the raw error under Details.

## What's fixed

- The Jukebox bar sits at the bottom of the window again with the minimise pill (#550); the last row of a page scrolls clear of it, and the Activities tray and toasts sit above it when the bar wraps on a narrow window (#526, #553).
- When an emulator update check fails, the Updates page says it couldn't check the installed emulators for updates, with the raw Flatpak/HTTP error under a closed Details (#521).
- A Big Picture cabinet that is already locked no longer POSTs `/api/kiosk/lock` and toasts "Big Picture locked after inactivity." every idle window; the lock and toast fire only on a real transition, while the Exit sheet still closes on idle (#551).
- On a Tauri shell, a crashed web process reloads the window on its current route, and three failures in 60 s show a native dialog and exit (#507).

## Verified

Both gate rows pass on the tag-run artifacts (tag `v0.21.24`, run 50232501248, `BUILD ce8e57d`):
- Desktop: `RomMArcade-0.21.24-linux-x86_64.AppImage` sha256 `b753df6229eb428238df8730dc4ac5ddda4f2e216495b9939fcd1e0fddae0587`, `AppRun --version` `RomMArcade 0.21.24 (ce8e57d)`, bundle `app-mydqn8Sr.js`; #550/#553 bar and wrapped-bar offsets at 1440×813, 1024×640 and 800×640; #521 Updates with a dead HTTPS proxy; #551 locked cabinet across two idle windows; #507 guard on the tag run's `tauri-linux-x86_64` artifact.
- Windows 11 VM: `RomMArcade-0.21.24-windows-x64-setup.exe` sha256 `0e1a202762be75a3f38e8d6c04688835133d2c019e6bbf56d59b26e5c93873df`, install and identity `0.21.24 (ce8e57d)`, fresh-profile frameless window (`WS_CAPTION` absent), controls, drag, minimise/restore, maximise and close.

## Not claimed

- On a display narrower than 1440 px (seen on the 1280×800 VM), a fresh Windows launch opens the default 1440×900 maximized form with the controls off-screen at the right edge (#558); the row's real-mouse Close click landed only after Restore and dragging the window. Pre-existing, not a 0.21.24 regression, fix targeted at the next patch.
- The published Linux asset is the PyInstaller build (Python shell), not Tauri, so #507's guard ships in the tag run's Tauri artifact and not in the published AppImage; see #272.
- #507's 20 s reload-deadline branch is unit-tested only; Windows and macOS have no renderer-exit hook yet (#549).
