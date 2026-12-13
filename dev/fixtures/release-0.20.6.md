This release was built from commit `5328d42`.

## What's new

**A new layout.** RomMArcade has a sidebar and a card catalogue instead of a top bar: a filter strip over a grid of covers, and a game page with a facts panel beside it. Nothing moved out of reach — the same six destinations, the same routes — but the library is easier to scan, and a game's platform, genre, collection, size, install state, saves and last-played time are on one screen instead of spread across tabs.

**Big Picture.** The full-screen, controller-first mode is now called Big Picture. It opens on the platforms that have games installed, sized to be read from across a room; choosing one shows its games as large cards with the name and size, and the pad's directions move, `A` plays, `B` goes back. The hint bar follows the device in hand: keyboard keys until a controller is used, then the three pad keys that work. The 10-foot shelf layout — one shelf per screen, a detail bar for the focused game, a key legend, shoulder buttons to change shelves — is designed and lands in 0.21.0, not here.

**Big Picture settings.** Turn it on or off, set or change the PIN, and choose which platforms the cabinet may show. The platform list is now an explicit `All platforms` choice: ticking it shows everything, unticking it requires at least one platform. Before this release an *empty* list meant "everything", which is how a cabinet curated to one console could quietly show the whole library.

**Big Picture that looks after itself.** An unattended cabinet returns to the shelf **and asks for the PIN again** — before this release it returned to the shelf and stayed unlocked, so a passer-by could change settings. A failed lock (a service restarting, for instance) no longer pretends it worked: the cabinet stays where it is and says `Locking did not go through. The PIN is still active.`

**Wrong-PIN messages that say how many tries are left**, and a countdown when you have to wait. The wait escalates: 30 seconds, then 2 minutes, then 10, then 30. That is deliberate — a lockout that resets would allow 360 guesses an hour.

**One card on the first launch after an upgrade**, dismissible in one action and shown once per version. It never appears on a fresh install (there is no change to explain), never in Big Picture (a cabinet gets the app, not a changelog), and never over an error.

## Upgrading

Your config is migrated automatically on first launch. **Your PIN, your platform list and your failed-attempt counter all carry over** — there is nothing to re-enter, and a cabinet that had been rate-limited stays rate-limited. The old `kiosk` section is mirrored for one more release, so rolling back to 0.20.5 does not unlock your cabinet.

`/kiosk` still works and still loads Big Picture, so an autostart entry or a pinned shortcut is not broken by the rename.

## Known limitations

- **The frameless title bar is Windows-only in this release.** On Linux RomMArcade keeps the window frame your desktop draws, because the drag handler that a frameless X11 window needs is not finished. The layout is the same either way.
- **Saves, states and BIOS are not searchable from a cabinet that has no EmuDeck folder configured.** The library and search report what they can actually see; with no folder chosen there is nothing to report.
- **A crash log lives in your data directory** (`rommarcade.log`), not in the system journal.
- **Big Picture is a platform wall and game cards in this release.** The 10-foot shelf layout, the key legend and the shoulder buttons arrive in 0.21.0; nothing is unreachable today, but the screen is not yet the one designed for a cabinet. A controller can move, play and go back; it cannot change shelves yet.

## Numbers

- **972 tests on CI (3.12), `skipped=7`** — the tag's own run, which is the number quoted here; 986 on a clean venv with 3.14 (`skipped=10`). The difference is the interpreter and the environment probes, not coverage.
- **336 frontend tests in 52 files**, typecheck clean via `npm run typecheck`.
- **Warm search p95 42.3 ms** over the 20 000-row pool (10 000 games + 10 000 tracks) against a 200 ms budget. This is not the release audit's `2k-row p95` (8.0 ms), which is a growth denominator rather than the same benchmark.
- **`RomMArcade 0.20.6 (5328d42)`** read back from the published AppImage, and `sha256sum -c SHA256SUMS` OK (x86_64: `3780524221135fe9…`).
- **Upgrade measured on the artifacts**: a 0.20.5 AppImage created the config (v1, kiosk on, PIN set, platforms `["snes"]`, two failed attempts), and the 0.20.6 AppImage read it as v2 with the lock intact, the PIN verifying, the allowlist preserved, the `kiosk` mirror written, and no `pin_hash` or `pin_salt` in `GET /api/config`.

