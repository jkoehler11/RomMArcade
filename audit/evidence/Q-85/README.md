# #85 / #83 — a failed rom read is a stale shelf, not an empty library

Captured on `b6e54cb`, Chromium 1440×900. A forwarding proxy sat between the
service and the fake RomM, passing everything and answering **502 only for
`GET /api/roms`** from the moment a flag file appeared; the service was walked
from healthy into a partial outage, not started broken.

| artefact | what it shows |
|---|---|
| `stale-rail-1440.png` | after the 600 s library TTL, the next read rebuilt, failed, and served the **last copy**: `/api/roms` answers `stale: true`, `total: 39`, and the rail reads `Recently added · 39 in library` with **"Showing the last copy RomM sent. The newest games couldn't be re-read just now."** under its title (class `rail-hint hint`). The mock library held 40 entries by then, so 39 is the previous copy, not a fresh one. `This library is empty` is **absent**. |
| `partial-banner-nocache-1440.png` | the same outage from a **cold** start, so there is no copy to fall back on: `/api/roms`, `/api/installs` and `/api/genre-shelves` all answer **502**, and the page shows #81's partial banner — "Some of this page didn't load. Platforms is here. Your installed games and the newest games didn't come back, so those rows are missing." with `Details` (`GET /api/installs · Bad Gateway`, `GET /api/roms?limit=24&sort=newest · Bad Gateway`) and the six platform rails. |

## Timing, measured rather than assumed

`LIBRARY_TTL` is 600 s (`server.py:6416`) and there is no env override, so
`stale: true` is only reachable after the TTL: every explicit rebuild path
(`refresh_library()`, `?fresh=1`) pops the cache first, which leaves no copy and
therefore a 502 instead of a stale shelf. The sequence here was: page loaded
04:26:26 with 39 games → proxy set to fail `/api/roms` at 04:26:32 → a reload at
04:32 and 04:33 still served the cached copy without a hint (`_library_moved()`
swallows the failed probe, so nothing rebuilds early) → at 04:39:07 the rebuild
ran, failed, and the hint appeared. That is the designed behaviour, but it means
a user sees the last copy silently for up to ten minutes before the caveat shows.

The cold-start shot doubles as the first live proof of #81's partial branch,
which was unreachable while `_build_library()` answered 200-empty (#83).

The hero in that shot still says `NO GAMES YET · Your arcade is waiting · Connect
RomMArcade to a RomM server…` above the banner and the rails — filed as #87.
