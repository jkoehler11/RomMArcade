This release was built from commit `1b11faf`.

## Search, from anywhere

`Cmd/Ctrl+K` opens search over whatever you are reading: games, soundtracks, saves, states, BIOS files and installed games in one list, grouped by type and counted.

- Arrow keys walk the rows, `→` moves into that row's actions, `Enter` opens it, and `Esc` or the `✕` closes search and puts the cursor back where it was. Browser Back closes it too.
- It is one grid and one live region, so a screen reader hears `12 games, 3 soundtracks` and every failure sentence exactly once, including "no matches".
- A type that could not be read says so and shows no count. A floor never renders as a total.
- A RomM without the music API says the server does not offer soundtracks. A RomMArcade with the emulator manager switched off says that, and offers the button that turns it back on, instead of blaming RomM.
- The manual a game has is a field on its row, opened from the row.
- Retry runs without rewriting the sentence you are reading.

## Verified on this commit

- `909` Python tests and `39` frontend suites, both green in the workflow that built these files.
- A warm search over 20k rows at p95 `29.8 ms`, against the 200 ms budget, with no contention note.
- Both Linux payloads ran here. The x86_64 asset reports `RomMArcade 0.20.5 (1b11faf)`, and its checksum matches `SHA256SUMS`.

## Sizes

The payload now carries one CPU's native core instead of both, so the Linux files are smaller than 0.20.4 even with a new feature in them:

| asset | 0.20.4 | 0.20.5 |
|---|---|---|
| linux-x86_64 | 25,283,064 | 25,033,208 |
| linux-aarch64 | 24,451,592 | 24,185,352 |
| windows-x64-setup | 15,729,057 | 15,752,862 |

## Known limitations

- With no EmuDeck folder configured at all, saves, states and BIOS report zero rather than unknown, because nothing raises in that case. Tracked as #222; until it lands, a machine that has never had a deck will claim it looked and found nothing. A machine with a deck configured is accurate.
- Soundtracks need a RomM with the music API. Without one the panel says so rather than hiding the group.
