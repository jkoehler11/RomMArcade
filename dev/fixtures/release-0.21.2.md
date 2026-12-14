This release was built from commit `bd4aac0`. It is a pre-release until its artifact rows exist; 0.21.0 stays the current release until then.

## What it fixes

Three defects on the cabinet's exit path, all live on 0.21.0:

- **`Hold B` works with two controllers attached.** One pad's state was shared across every pad, so with two attached the hold was reset before it could be measured and the press read as a tap. The sheet never opened.
- **Coming back to a minimised cabinet no longer opens the exit sheet by itself.** A `B` held while the window was hidden used to be measured from the moment the window came back, so the hidden time counted as a hold. The hold is now timed from the wire, and hiding the window drops the press.
- **A `B` release with no matching press does nothing**, instead of navigating back.
- The legend follows the pad when the engine owns it, rather than only latching once.

The controller reader added in 0.21.1 is unchanged in this build.

## What was checked before this was published

- qa, on the #376 build, with each row red on the parent commit: hold 1.2 s with a second pad idle (`sheets 0` to `sheets 1`), press then minimise 3 s then restore then release (`sheets 1` to `sheets 0`) with a plain 1.0 s hold as the control, and the sheet closing on its on-screen button.
- The published x86_64 AppImage: `sha256sum -c` against `SHA256SUMS`, payload `--version` prints `RomMArcade 0.21.2 (bd4aac0)`.
- The release gate, both platforms and both directions: `v0.21.2` draws the library and the 0.20.6 control still fails the same assertions.

## Not claimed

A controller on Windows is still unmeasured. The rows above ran through the engine path or the single-source hook; the packaged artifact rows are run before this is promoted. Presses in every row came from kernel-level devices, not hands. A pad with no standard mapping is still unclassified.

Full changelog: https://github.com/jkoehler11/RomMArcade/compare/v0.21.1...v0.21.2
