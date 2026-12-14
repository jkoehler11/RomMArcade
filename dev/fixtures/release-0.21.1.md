This release was built from commit `7e19dfd`. **It is a pre-release, and 0.21.2 supersedes it.**

## What works, measured

A pad connected before Big Picture opens is now seen. 0.21.0's notes asked you to connect the controller *after* the cabinet was open, because this WebKitGTK build exposes no gamepad to the page. This build reads the pad on the Python side and pushes it over the app bridge, so a cold-booted cabinet has its controller from the first press.

Measured on the published x86_64 AppImage, pad attached before launch, on two real display seats (a nested kwin, once as an X11 client and once Wayland-native): three presses delivered `1 → 2 → 4` edges, the last being a tap's press and release. Every press arrived.

The shelves also answer to the arrows, so a pad without shoulder buttons can still switch between them. `LB`/`RB` are unchanged.

## Known limitations this build carries

Both are cabinet exit-path defects, and both are fixed in 0.21.2.

- **A second controller makes `Hold B` dead.** One pad's state is shared across every pad, so with two attached the hold is reset before it can be measured and the press reads as a tap: the exit sheet never opens. Measured workaround: unplug the second controller, or open the exit sheet with `Start`+`Select`, which still works with two pads attached. Do not use `B` to close that sheet with a second controller present — the idle pad's release reads as a tap on every frame, so it acts as a back gesture rather than a dismiss.
- **`B` held while the window is minimized** opens the PIN sheet on restore: the hold is measured from arrival, so the hidden time counts as one. Release before minimizing.

## One seat caveat, and it is about the seat

On a headless wlroots output (`cage` with `WLR_BACKENDS=headless`) the bridge delivers the first press and nothing after it: the webview call never returns on that seat. Two real display seats delivered every press on this same artifact. If you test in a headless compositor, that is the compositor, not the build.

## Not claimed

No controller support on Windows has been measured. No press on this artifact came from a hand: the rows used kernel-level (uinput) devices, which enter the same read path. Nothing has been tested with a pad that reports no standard mapping.

Full changelog: https://github.com/jkoehler11/RomMArcade/compare/v0.21.0...v0.21.1
