This release was built from commit `430805a`.

Patch release: `0.21.25`'s Windows small-display window fit now round-trips at the saved size. A restored window keeps its exact width on every relaunch instead of losing 16 px per launch.

## What's fixed

- Windows: the requested window size is re-applied once after the window is shown and frameless, so a restored launch reopens at the size that was asked (1088×640 on a 1280×800 display, 1161×640 on 1366×768) and the geometry saver records that width instead of a 16 px shorter outer rect (#562, with #558's clamp and working-area `fills` from 0.21.25).

## Verified

All gate rows pass on the tag-run artifacts (tag `v0.21.26`, run 50263032506, `BUILD 430805a`):
- Desktop: `RomMArcade-0.21.26-linux-x86_64.AppImage` sha256 `5879504b5a4f57ebd2ac12c5fbd1a2181c968ec2ec9af4b92613fee1f5f87590`, `AppRun --version` `RomMArcade 0.21.26 (430805a)`, bundle `app-iqGuc1C6.js`; a profile coming from 0.21.24 shows one What's New bullet (the 0.21.25 sentence) and Home renders.
- Windows 11 VM, 1280×800: setup exe sha256 `6d184401a987420ddce061adf8907a48b577f5d8880d8eccb3cb9504e3cc43a8`; fresh launch `(0,0)-(1280,752)` maximized with the controls on screen; Restore to `(26,26)-(1114,666)` 1088×640 exactly, three consecutive relaunches at the identical rect.
- Windows 11 VM, 1366×768: Restore to `(104,104)-(1265,744)` 1161×640 exactly, three consecutive relaunches at the identical rect.
- Windows 11 VM, 1440×900+ in-guest (1920×1080 mode): fresh launch `(0,0)-(1920,1032)`; Restore to 1440×900 exactly; a saved 1200×700 window at (100,50) opened and relaunched at exactly that rect, so width and height both round-trip above the 640 minimum.

## Not claimed

- Windows placement was run at those three display sizes only.
- The superseded `v0.21.25` pre-release is not promoted and should not be installed; its restored window still shrinks 16 px per launch (#562).
