This release was built from commit `02c60db`.

This release is the cabinet. Big Picture now opens on shelves instead of one platform wall, the pad can move between them, and the whole screen was re-scaled for a television rather than a desk.

## What's new

**Shelves.** Recently played, Installed, and Platforms, one per screen. Recently played joins history against what is still installed and de-duplicates, and a history row whose game is gone is not drawn (the shelf says `Installed only` rather than leaving a tile nobody can press). A machine that has never played anything opens on Platforms exactly as every earlier version did, so a fresh cabinet is never an empty grid with nothing focusable.

**The pad does things now.** `LB`/`RB` cycle the shelves, the tab row is the same list for a pointer as a `tablist` with `aria-selected`, and `B` is a tap or a hold: tap goes back, an 800 ms hold opens the exit sheet. The legend follows what the build actually implements and drops `LB`/`RB` on a cabinet with a single shelf.

**Ten-foot type and layout.** The card name is 22 px (it is the choice, and it now outranks the 18 px tab naming the shelf), the legend that teaches `Hold B` is 18 px instead of 10.5, the file-size line is gone at ten-foot because a controller cannot do anything with it, a long RomM title is clamped to 3 lines (2 under 820 px) so a tile's height stops being a property of the longest string in the library, and the legend sits inside the broadcast safe area instead of 14 px from the edge where real sets crop.

**The PIN sheet.** A refusal now disables the field for the wait the service asked for and shows the remaining time as the submit label, re-derived from the server's own number when you close and reopen it rather than restarting at 30. The service's sentence renders verbatim, above the keypad, and at expiry it becomes "You can try again" announced politely instead of a stale alert.

**Smaller fixes.** Dismissing the what's-new card now lands focus on the page rather than on `<body>`. The boot clock and every deferred focus call are owned and cleared on unmount.

## The upgrade card

Coming from 0.20.8, the first launch draws one line about the shelf layout. Coming from 0.20.5 or earlier you also get the 0.20.6 layout line, because you never saw that card.

## Controllers on the Linux AppImage, and this is the one honest gap

Measured on the published AppImage, on a real Plasma session, with a physical Xbox 360 pad attached and readable:

- A pad that is **already connected when the window opens is not seen by the page at all**. `navigator.getGamepads()` returns zero, `gamepadconnected` never fires, and nothing in the app can change that: this WebKitGTK build (2.54.4) exposes no gamepad setting.
- Connecting the pad **after** the cabinet is open works: the udev add is picked up in about three seconds, and the pad then reports 4 axes and 17 buttons with the standard mapping.

So on this build, **connect the controller after Big Picture is open**, and everything below works. A cabinet that boots with the pad already plugged in will ignore it, and the legend stays in its keyboard form until the pad is seen. Reading the pad on the Python side and pushing it over the app bridge is the fix, and it is the next release's work rather than this one's.

There is no controller claim for this AppImage beyond that. Windows uses a different engine and has not been measured with a pad.

## What was checked before this was promoted

Both rows were run against the published assets, not against a build tree.

- **Linux x86_64**, on the desktop against a real RomM with 37 platforms: sha256 matches `SHA256SUMS`, runtime and payload both report `RomMArcade 0.21.0 (02c60db)`, the library drew 132 cards across 10 sections, the card carried the new sentence with a link to this tag on the launch that crossed the version, and a real reload of the second launch showed the same library with no card.
- **Windows x64**, in the Win11 VM, upgrading a real 0.20.8 install: sha256 matches the installer line in `SHA256SUMS`, the Inno log ends `Installation process succeeded.`, `--version` reports `RomMArcade 0.21.0 (02c60db)`, the config migrated to `ui.last_seen_version: 0.21.0` with the server, theme, sort order and view intact, and `config.json.broken` is byte-identical before and after rather than merely unchanged.
- **The release gate**: the `platform-row` dispatch renders the published artifacts on both platforms, the 0.21.0 subject must draw the page and the card's one bullet, and the v0.20.6 control must still fail the same assertions with the card in place of the page, so green means the row can tell the two apart.

## Installing

| Platform | File | Notes |
|---|---|---|
| Linux x86_64 | `RomMArcade-0.21.0-linux-x86_64.AppImage` | `chmod +x`, then run |
| Linux aarch64 | `RomMArcade-0.21.0-linux-aarch64.AppImage` | same |
| Windows x64 | `RomMArcade-0.21.0-windows-x64-setup.exe` | per-user install, no admin prompt |

Windows builds are not code-signed, so the installer trips SmartScreen: **Windows protected your PC**, then **More info**, then **Run anyway**. `SHA256SUMS` covers every asset:

```
sha256sum -c SHA256SUMS
```

## Known limitations

- **Controllers on the Linux AppImage** need to be connected after Big Picture opens, as above.
- **1024x600 cabinets** still cannot show the whole PIN sheet: half the keypad and the page itself sit outside the window (#359). 1280x720 and 1080p are clean.
- **Past a minute** the lockout readout still counts in seconds (`343s`) rather than `5:43` (#354).
- **`Exit` is the first tab stop** on the cabinet, ahead of the games (#357).
- **A second controller makes `Hold B` dead.** One pad's state is shared across every pad, so with two attached the hold is reset before it can be measured and the press reads as a tap: the exit sheet never opens. Measured workaround: unplug the second controller, or open the exit sheet with `Start`+`Select`, which still works with two pads attached. Do not use `B` to close that sheet while a second controller is present: the idle pad's release reads as a tap on every frame, so it acts as a back gesture rather than a dismiss (#375).
- **`B` held while the window is minimized** opens the PIN sheet on restore: the hold is measured from arrival, so the hidden time counts as a hold. Release before minimizing. Reproduced on 0.21.1 through this same code, not yet on a 0.21.0 seat (#375).

