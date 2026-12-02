# Notes and achievements

Two game tabs read straight from RomM: **Notes**, which are RomM's own per-game notes,
and **Achievements**, which are the RetroAchievements that RomM has matched to the game.

<p align="center">
  <img src="images/readme-achievements.png" alt="The achievements tab with filters and earned state" width="100%">
</p>

## Notes

Notes are RomM's notes for that game and that account — the same notes you see in
RomM's web UI. Write one in the app and it appears there; write one there and it is
here next time the tab opens. Each note can be edited in place or deleted.

Create, edit and delete need RomM's `roms.user.write` scope. Without it the tab is
read-only and says so.

## Achievements

The header summarises the set: achievements earned out of the total, points earned
out of the total, hardcore count, and how many are marked progression — plus how many
are missable, in amber, when the game has any. The thin bar under the achievements
count is the share of achievements earned.

Every achievement shows its badge, title, description, its type when RomM knows one,
how many players have earned it, its points, and either a green **Earned** pill with
the date or a grey **Locked** pill. Locked achievements use the greyscale artwork
RetroAchievements publishes for unearned badges, so the list reads the same as RomM's.

### Filters

The filter row matches RomM's:

| Filter | Effect |
| --- | --- |
| **All** | every achievement |
| **Progression** | only what RetroAchievements marks as progression |
| **Missable** | only the ones that can be missed for good |
| **Win Condition** | only the ones that finish the game |
| **Earned** | only what you have earned |
| **Locked** | only what you have not |

A category is single-select; the earned/locked chips toggle, and clicking the active
one clears it. A filter that matches nothing says so rather than looking broken.

### When achievements are empty

Achievements come from RomM, which fills them during a scan when it matches the game
to RetroAchievements. An empty tab means RomM has no match for this file yet — the
usual fix is RomM's own *Identify* on the game, or a rescan. If RomM has the game but
RetroAchievements is not linked to your RomM account, the tab shows a banner saying
so, because nothing can be marked earned until it is.
