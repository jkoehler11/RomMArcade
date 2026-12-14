**This build opens to a blank window: the library never loads. Install 0.20.8 instead, which is the current release.** The what-s-new card replaced the page in the shell, so no view renders. It is kept here as a prerelease for diagnosis, and the fix is #335.

This release was built from commit `80ac515`.

A patch release for one shipped defect, plus two states that were wrong on a cabinet with no server.

## What's fixed

**The "what's new" card did not appear for anyone upgrading from 0.20.5.** A config written by 0.20.5 has no record of the last version seen, and the card read that absence as a fresh install — so the only people it was written for never saw it. A config that still calls the mode `kiosk` is now proof that someone was here before, and the card appears once. If your cabinet had been rate-limited, that carries over too.

**Big Picture with no RomM server set up now says so.** Before this release a locked cabinet with no server bounced to the desktop setup screen, which is a keyboard surface on a device with no keyboard, and the sentence the cabinet already had — `This cabinet has no RomM server set up.` / `Set it up on the desktop.` — could never be shown. It now renders with a single `Leave Big Picture` control, which asks for the PIN only if a PIN exists.

**A lock with no PIN no longer locks.** Turning Big Picture on without setting a PIN enabled a lock that refused every settings write with `Enter the PIN …` on a cabinet that had no PIN to enter. Writes stay open until a PIN exists, and the shell still renders.

**The pad hint says `Move`, not `D-pad`**, because the stick drives the same intents.

## Upgrading

Nothing to do. Configs migrate on first launch and this release changes no config keys beyond what 0.20.6 already migrated.

## Known limitations

Unchanged from 0.20.6, and stated here rather than omitted:

- **The frameless title bar is Windows-only.** On Linux RomMArcade keeps the window frame your desktop draws; the drag handler a frameless X11 window needs is not finished.
- **Saves, states and BIOS are not searchable from a cabinet with no EmuDeck folder configured.**
- **A crash log lives in your data directory** (`rommarcade.log`), not in the system journal.
- **Big Picture is a platform wall and game cards.** The 10-foot shelf layout, the key legend, shoulder buttons and `Hold B` arrive in 0.21.0. A controller can move, play and go back; it cannot change shelves yet.

## Notes

**If you are already on 0.20.6 you will not see a card.** Nothing in 0.20.7 is visible on the screen you are on, and the card says what changed for *you* rather than what changed in the release — so its entry is deliberately empty. The card appears for 0.20.5 and older.

## Numbers

- **974 tests on CI (3.12), `skipped=7`** — the tag's own run.
- **`RomMArcade 0.20.7 (80ac515)`** read back from the published AppImage, and the `BUILD` asset carries the same commit.
- Upgrade path checked on the artifacts: a 0.20.6 home boots 0.20.7 with `previous_version` reading its own version and no card, and a 0.20.5 home is read as `0.20.5` so the card draws once.


