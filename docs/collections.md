# Collections

Collections are RomM's own lists, and RomMArcade reads them directly: the ones you
made, the smart collections whose members RomM keeps up to date from filters, and
which of them hold a given game. Nothing is stored locally — what you see is what
RomM has.

<p align="center">
  <img src="images/readme-collections.png" alt="The Collections page" width="100%">
</p>

## The Collections page

**Collections** in the navigation lists every collection this account can see:

- the collection's own cover, or a collage of member covers when it has none,
- how many games it holds,
- badges for **Favourite**, **Smart**, **Virtual** and **Private**.

Favourites sort first; the rest sort by name. Opening one shows its games in the same
grid/list views as the rest of the app, with the usual Play buttons, so a collection
works as a shelf of its own.

## A game's collections

A game page carries a **COLLECTIONS** row under its facts: a chip for each collection
holding the game, and **Add to collection**. The picker lists every collection you own
with a tick box, and a name field at the bottom creates a new collection with this
game already in it. Tick and untick as many as you like, then **Save** — the changes go
out one collection at a time.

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
