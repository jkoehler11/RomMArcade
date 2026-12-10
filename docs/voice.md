# Voice

The rules user-facing text in RomMArcade has to pass. Short on purpose: every rule here is checkable in review, and
`frontend/scripts/copy-lint.mjs` automates the mechanical ones. This page is the reference for issue #67, not a style
essay.

The reader is someone who has just installed the app on a TV, a Deck, or a Windows desktop, with a RomM server they
may have set up months ago. They are not reading. They are trying to play a game.

## The eight rules

1. **Say the thing.** `is` / `has` / `can`. Not "serves as", "acts as", "provides a means to", "allows you to".
2. **Second person, contractions.** "you can", "can't", "doesn't". "The user" never appears.
3. **Specific beats pleasant.** Name the file, the platform, the next click. "Something went wrong" is banned, and so
   is every variant of it.
4. **Every error has three parts:** what happened, what it means for you, what to do next. Warmer wording never
   deletes the third part. `Try again` is a button, not a sentence.
5. **Never assert a state the app has not verified.** Loading is not empty. A failed request is not an empty library.
   An unchecked update is not "up to date".
6. **No punctuation cosplay.** No em dashes in prose, no curly quotes, no `!`, no emoji, no "Please", "Oops", or
   "Successfully".
7. **Vocabulary is frozen.** RomM, RomMArcade, EmuLibrary, Play Next, Favorites, core, BIOS, platform, kiosk, snapshot,
   hi2txt, soundtrack. Renaming a feature is an IA decision (#51, #52), not a copy decision.
8. **Short is not the same as terse.** A long sentence that carries a fact is fine. Delete words that carry nothing,
   never words that carry facts.

## Register

Plain and dry. The app already has a voice: it tells you what it did and what it needs, and it does not congratulate
you. Cut stiffness, keep the calm. No jokes, no exclamation, no personality that has to be maintained across 400
strings.

## Do / don't, from this repo

| Don't | Do | Why |
|---|---|---|
| The address is not a shelf in this app. | This page doesn't exist. Check the address, or search the library. | A metaphor is not an instruction. |
| No games carry these genres | No games on this server are tagged with these genres. Clear a filter to see more. | "Carry" is the wrong verb for a tag; the user needs a way out. |
| Every platform RomM reports already has games on this server. | Every platform RomM reports already has games. To add a platform, put a game for it in RomM. | A clause stack hides the one fact that matters. |
| RomMArcade cannot reach its own service | RomMArcade can't start: the service behind this window isn't answering. Restart RomMArcade. If it still fails, open the log from the tray menu. | "Its own service" is an internal fact, and the user needs a door. |
| Make one from a game page — open a game and use "Add to collection" — or… | Open a game and use Add to collection. | Three clauses for one click, with the two AI tells on top. |
| Patch applied — the patch checksum did not match | Patched, but the checksum didn't match. Test the ROM before you play it. | The file is written; RomM just couldn't confirm it matches the patch, so "wasn't applied" would be the new lie. |
| Could not reach GitHub to check for updates: `<urlopen error [Errno 111] Connection refused>` | RomMArcade couldn't reach GitHub, so there's no update answer yet. Nothing is wrong with your install. Check your connection; RomMArcade tries again in 15 minutes. | A Python repr is a log line, not an error. Keep it behind Details. |

## The error formula

Three slots, in this order, in one banner or one line:

```
[what happened]           The list of platforms didn't load.
[what it means for you]   RomM answered with an error, so there are no rows to show. Your games are still in RomM.
[what to do next]         Try again. If it keeps failing, check the server in Settings.
```

Rules for the slots:

- The technical text (exception repr, HTTP status without a meaning, stack fragment) goes in a `detail` field, shown
  behind a **Details** disclosure or in the log. It never holds the first sentence.
- Do not name a cause the app has not established. "The server is down" is a claim; "RomM didn't answer" is what you
  saw.
- Keep the retry mechanism visible when it is automatic: "tries again in 15 minutes" is more useful than "later".
- A partial success says what did work: "Platforms loaded, but the newest games didn't."

## Banned phrases (lint, sentence-level)

`something went wrong`, `an error occurred`, `please try again later`, `successfully`, `oops`, `uh oh`, `seamlessly`,
`effortless`, `in order to`, `make sure to`, `note that`, `simply`.

This is not a vocabulary filter. `key`, `core`, `platform`, `enhance` are domain words here: a generic AI-word list
flags half the settings page and teaches nobody anything.

## Mechanical tells (lint, character-level)

- em dash in prose (`—`), curly quotes (`“ ” ‘ ’`), `!` in copy (not in code).
- A lone em dash standing in for a missing value (`return '—'`, `x || '—'`, `>—<`) is a glyph, not a
  sentence, and the lint allows it. It says nothing aloud, though, so a null value a screen reader
  meets needs a real accessible name.
- `…` used as a pause inside a sentence.
- `title=` / `aria-label=` values follow the same rules: they are read aloud to someone who cannot see the button.

## Applied to the update card

The check has four honest answers, and the card may only show one that it knows:

| State | Chip | Body |
|---|---|---|
| never checked, or the answer belongs to another build | `Not checked yet` | "RomMArcade looks at GitHub once every few hours…" + `Check now` |
| reachable, same release | `Up to date` | last-checked line |
| reachable, newer release | `Update available` | notes + install |
| check failed | `Check failed` (warn, not red) | three-part sentence above, raw text behind Details |

Red is for something broken in this install. A failed trip to GitHub is not broken; it is a missing answer, and the
install keeps working.
