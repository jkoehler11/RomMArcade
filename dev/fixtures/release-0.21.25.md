**Superseded before promotion: do not install.** `v0.21.25` passed its desktop and Windows 1280×800 rows but its restored Windows window shrinks 16 px in width on each relaunch (1088 -> 1072 -> 1056), contradicting this release's card line that "a restored window reopens at the same size and position" (#562). `0.21.26` carries #558 plus that width fix. This candidate was never promoted and will not become the current release; `v0.21.24` stays Latest. See #462.

This release was built from commit `ae0e81c`.

Patch release: on a Windows display narrower than 1440 px a fresh launch now opens fully on screen with the window controls in reach, and a restored window reopens at the same size and position.

## What's fixed

- Windows: the default window is clamped to the primary working area (85% of it when the default 1440×900 would exceed it: 1280×800 opens at 1088×640, 1366×768 at 1161×640, 1080p keeps 1440×900). The window is no longer created maximized; it is maximized after mapping into the working area. The geometry saver compares against the working area, so a restored window is saved as restored (#558).

## Gate status

This is a pre-release until the desktop row and the Windows 11 VM rows (1280×800 and 1366×768) pass on the tag-run artifacts. `v0.21.24` remains the current release until then.

## Not claimed

- Windows placement is unit-tested only until the VM rows run: the tests fake the WinForms native form and `System`.
- The two VM display EDIDs do not overlap, so 1280×800 and 1366×768 are two boots; the 1440×900+ check runs in-guest at the 1280×800 EDID.

