# Genres

RomM scrapes a genre list for every game, and RomMArcade turns that one field into two
things a shelf wants: **rows on the home page built from what this machine plays**, and a
**pill filter on every page that lists games**. Nothing is stored locally — the labels,
the row order and the filter all come from RomM's metadata plus this machine's own play
history.

## Genre rows on the home page

Below **Platforms**, the library shows a rail per genre, in Netflix's shape:

- the **genres you play most lead**. A play is counted per genre each time a game is
  launched, so two plays of a Role-playing game put **Role-playing (RPG) games** above a
  genre played once;
- a genre with only one or two games behind it is skipped while there are larger ones
  left, because a two-card row reads as a bug;
- the library's biggest genres **top the shelf up** to six rows, so a single play does
  not shrink the home page to one rail;
- each rail says how many you have played: *1 played · 8 games*. **See all** opens that
  genre's own page at `/genre/<name>`.

A machine that has never launched a game gets the same rails, ordered by library size
instead of plays; the row then carries just the game count.

## The genre filter

Every page that lists games carries an **Add genre** dropdown next to the grid:

| Page | Filtered |
| --- | --- |
| The catalog (`/library`) | by the server, across the library, alongside the platform pills |
| A platform | by the server, within that platform's games |
| Recently added (`/all/recent`) | by the server, across the library |
| Search results | by the server, on top of the search term |
| A collection (including RomM's generated ones) | by the server, within the collection |
| Continue playing, Installed | in place — those lists are already on the page |

The catalog's filter strip uses a single genre picker with the same counts instead of the pill
row, because its strip already carries the platform pills and the sort; switching platform clears
the genre pick. The dropdown only offers labels the page's games actually carry, with a count, so
a pick never lands on an empty grid. Picking one adds a **pill**; the pills are the filter, not a
summary of it:

- pick **several** and the grid shows games with **any** of them, like RomM's own filter;
- **×** on a pill removes just that one; **Clear** appears once there are two;
- the choice is remembered per shelf in this browser, the way the layout and the sort are,
  so coming back to a platform does not silently show the whole library again;
- a pick with no matches says so and offers one button to clear the filter, rather than
  looking like an empty library.

## Game pages and the Emulators page

A game page's **Manage emulator** opens the Emulators page already inspecting that game's
platform. The same rule holds for the platform page's emulator banners: the platform travels
in the address as `?platform=<slug>`, choosing another platform in the dropdown rewrites it,
and a link whose platform this library does not have falls back to the provider's default.

## The API

| Route | Returns |
| --- | --- |
| `GET /api/genres[?platform=<slug>]` | `{genres: [{name, count}], total}` — the dropdown's labels, biggest first |
| `GET /api/genre-shelves?limit=&per=` | `{rows: [{genre, title, plays, total, items}], basis, played}` — the home rails |
| `GET /api/roms?genre=A&genre=B` | the list, filtered; repeated `genre` values are a union |
| `GET /api/collections/<id>/roms?genre=` | the same filter inside a collection |

Every rom row in a list now carries `genres`, so a card, a filter pill and a row all agree
on the labels without a second request. `basis` is `plays` when the rails followed this
machine's history and `library` when they fell back to the library's own sizes.
