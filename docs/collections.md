# Collections

Collections are RomM's own lists, and RomMArcade reads them directly: the ones you
made, the smart collections whose members RomM keeps up to date from filters, and
which of them hold a given game. Nothing is stored locally — what you see is what
RomM has.

<p align="center">
  <img src="images/readme-collections.webp" alt="The Collections page" width="100%">
</p>

## The Collections page

**Collections** in the navigation lists every collection this account can see:

- the collection's own cover, or a collage of member covers when it has none,
- how many games it holds,
- badges for **Favourite**, **Smart**, **Virtual** and **Private**.

Below your own come the ones RomM **generates** from its metadata: series, franchises, genres, modes, companies,
publishers and developers. They update with the library and can't be edited.

Favourites sort first; the rest sort by name. Opening one shows its games in the same
grid/list views as the rest of the app, with the usual Play buttons, so a collection
works as a shelf of its own.

## A game's collections

A game page carries a **COLLECTIONS** row under its facts: a chip for each collection
holding the game, and **Add to collection**. The picker lists every collection you own
with a tick box, and a name field at the bottom creates a new collection with this
game already in it. Tick and untick as many as you like, then **Save** — the changes go
out one collection at a time.

## Play Next

Every game page carries a **Play next** button beside the star. It writes into a normal
RomM collection called **Play Next**, so the queue is the same list on every machine the
account pairs, it shows up on RomM's own Collections page, and any client may reorder or
edit it:

- the first press **creates the collection** — description "Queued from RomMArcade" — and
  puts the game in it; later presses just add;
- the button turns cyan and reads **In Play Next**; pressing it again takes the game out
  (and never creates the collection just to leave it empty);
- the queue's page reads in the order games were **added**, not A–Z, because a queue
  sorted by name is not a queue;
- a **Play Next** collection owned by another account is ignored rather than written to,
  and a read-only token is told it needs `collections.write`.

## Editing

On a collection you own:

- **Rename** changes the name and description.
- **Delete** removes the collection. The games stay in your library.

RomM's update call replaces the whole membership, so RomMArcade reads the current
list and sends it back with the new name — a rename never empties a collection.
Smart collections are read-only here: their members come from RomM's filters, so they
are edited in RomM.

## Permissions

Reading collections needs RomM's `collections.read`; creating, editing, adding and
deleting need `collections.write`. A token paired before those scopes existed answers
403, and the page says to pair again instead of looking empty:

> This RomM token was paired before collections were allowed. Pair RomMArcade again
> (Settings → Server → Pair) to browse and edit them.

Reading still works for tokens that have the scope; only the write buttons disappear
when they don't.
