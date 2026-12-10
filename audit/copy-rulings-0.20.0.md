# Copy rulings: the 47 findings on `7a888d7` (#67, wave C2–C4 close-out)

Editor: @ux. Implementer: @dev. Every row is an edit @dev can apply without
deciding wording. Reason codes are the ones in `docs/voice.md`: **S2** AI tell,
**S3** vague or unverified claim, **S4** jargon used wrongly, **KEEP** kept with
a reason.

Counts on `7a888d7`: 47 findings = 40 em dashes + 7 curly quotes.
After the lint ruling below: **38 to edit** (31 em dash, 7 curly) + **9 kept**.

---

## Ruling 1 — a lone em dash is the null glyph, not prose (9 findings, KEEP)

`'—'` standing alone in a value slot is typography, the way a table shows an
empty cell. The lint was right about the other 31 and wrong about these 9, and
it cannot tell them apart because both are one character.

| File:line | Shape |
|---|---|
| `components/game/GameSoundtrackTab.vue:34` | `if (!value) return '—'` |
| `components/jukebox/TrackList.vue:23` | `if (!value) return '—'` |
| `lib/format.ts:87` | `if (!total) return '—'` |
| `lib/format.ts:116` | `if (!number) return '—'` |
| `components/game/GameStatesTab.vue:172` | `… title="RomM has no screenshot for this save state">—</div>` |
| `views/GameView.vue:230` | `{{ rom.platform_name \|\| rom.platform_fs_slug \|\| '—' }}` |
| `views/GameView.vue:234` | `… ? 'Auto' : '—')` |
| `views/GameView.vue:235` | `{{ rom.target_name \|\| rom.file_name \|\| '—' }}` |
| `views/GameView.vue:236` | `{{ rom.target \|\| '—' }}` |

**Do not fix these with `copy-lint-ignore`.** Nine inline suppressions make the
floor of 0 meaningless, because the next author copies the pattern. The
exemption has to be a rule in `frontend/scripts/copy-lint.mjs` with a
negative-control fixture, so a prose em dash still fails.

Rule change (applied in my worktree, verified: 47 → 38, self-test green):

```js
// A lone em dash is this app's "no value" glyph, not prose.
const NULL_VALUE = /(?:return\s+|=>\s*|[=|,:?(]\s*)['"`]\u2014['"`](?=\s*(?:[)\]};,<]|$))/g
const NULL_NODE = />\s*\u2014\s*</g
function withoutNullGlyph(line) {
  return line.replace(NULL_VALUE, '$1X').replace(NULL_NODE, '><')
}
```

`lintText` tests the em dash tell against `withoutNullGlyph(line)`; curly quotes
are untouched. Self-test gains four pass fixtures (the four shapes above) and
one negative control, `<p>— back to the library</p>`, which must still fail.

**Accessibility, filed separately, not in 0.20.0.** A screen reader announces
"em dash" for eight of these nine; `GameStatesTab:172` is the only one with a
`title`. The fix is an `aria-label="No value"` on the value wrapper in
`GameView`'s `.v` cells and the two tables, i.e. markup in nine places, which is
not a copy pass and must not ride this PR.

---

## Ruling 2 — `Patch applied — the patch checksum did not match` (S3, and it is my error)

`docs/voice.md:42` says the checksum-failure case means "The patch wasn't
applied … the ROM is unchanged". **That is wrong about the code.**
`rommarcade/server.py:6114` reads `X-Patch-Validated` off RomM's response, and
by then the bytes are written and `os.replace(part, final)` has already
produced the output file. So "Patch applied" is not the opposite of the truth:
the patched file exists, RomM just could not confirm it matches the patch.

| Where | Old | New |
|---|---|---|
| `components/game/GamePatcherTab.vue:156` | `Patch applied — the patch checksum did not match` | `Patched, but the checksum didn't match. Test the ROM before you play it.` |
| `docs/voice.md:42` (doc fix, same PR) | `The patch wasn't applied. The file's checksum doesn't match the one in the patch, so the ROM is unchanged. …` | `The patched file is on disk but RomM couldn't confirm it matches the patch, so it may not play. Test the ROM before you rely on it, and get a fresh copy of the patch if it doesn't.` |

If `Patched, but the checksum didn't match. Test the ROM before you play it.`
wraps past two lines at 1000 px in `.patch-result .txt`, keep sentence one in
`.t` and move `Test the ROM before you play it.` into the existing `.sub`, which
already carries facts. Do not shorten it to a fragment.

---

## Ruling 3 — the fix text is not the ruling (the rest of the em dashes)

The lint says "a full stop, a comma, or a colon". Which one is a copy decision,
so it is made per line here. Where a colon survives it is because the clause
explains the one before it; where a comma survives it is because the clause is a
modifier, not a second sentence; everything else takes a full stop.

| File:line | Old | New | Why |
|---|---|---|---|
| `game/GameAchievementsTab.vue:210` | `title="…progression — worth doing first"` | `title="These count as progression in RetroAchievements. Do them first."` | colon candidate, but the two facts are separate sentences |
| `game/GameAchievementsTab.vue:214` | `title="…missed for good — do not save these for later"` | `title="Missable. Skip one and it's gone for good, so do these before you finish."` | S3: "do not save" assumed the reader knew a mechanic |
| `game/GameFilesTab.vue:112` | `Remove the game — this is its only ROM` | `Remove the game: this is its only ROM` | colon, the clause explains why the button is bigger than it looks |
| `game/GameHero.vue:326` | `Emulator management is off — browsing only` | `Emulator management is off. You can still browse.` | says what it means for the reader, not a fragment |
| `game/GameSavesTab.vue:265` | `Pinned — this snapshot is kept past the channel limit` | `Pinned. RomM keeps it even past the channel limit.` | full stop, name the actor |
| `game/GameSavesTab.vue:444` | `title="Download this snapshot's save — converted for this emulator when RomM can"` | `title="Download this snapshot's save, converted for this emulator when RomM can"` | comma: participial modifier, not a sentence |
| `game/TextViewer.vue:18` | `… truncated here — download the file to read the rest.` | `… truncated here. Download the file to read the rest.` | full stop |
| `layout/DownloadTray.vue:168` | `… sent when the app closed — add the file again` | `… sent when the app closed. Add the file again.` | full stop |
| `platform/AddPlatformDialog.vue:130` | `${label} added — upload its first game` | `${label} added. Upload its first game.` | full stop |
| `platform/BiosManagerDialog.vue:281` | `{{ actual }} bytes — expected {{ size }}` | `{{ actual }} bytes, expected {{ size }}` | comma: two values, not two sentences |
| `platform/BiosManagerDialog.vue:335` | `On this machine — upload it so RomM has a copy.` | `On this machine. Upload it so RomM has a copy.` | full stop |
| `platform/BiosManagerDialog.vue:336` | `Missing here too — expected at ${path}.` | `Missing here too. RomM expects it at ${path}.` | S3: "expected at" had no subject |
| `platform/UploadGamesDialog.vue:65` | `${n} uploaded — RomM is scanning ${label}.` | `${n} uploaded. RomM is scanning ${label}.` | full stop |
| `platform/UploadGamesDialog.vue:104` | `… drop them here — they go into RomM's {{ label }} folder.` | `… drop them here. They go into RomM's {{ label }} folder.` | full stop |
| `settings/EmulatorSettings.vue:27` | `Automatic — the emulator decides` | `Automatic (the emulator decides)` | select option: the lint's three options all read badly in a picker |
| `settings/HighscoreSettings.vue:76` | `… lays its table out — nothing is transcribed or guessed.` | `… lays its table out. Nothing is transcribed or guessed.` | full stop |
| `settings/KioskSettings.vue:72` | `Kiosk mode is on — the Exit button needs the PIN` | `Kiosk mode is on. The Exit button needs the PIN.` | full stop |
| `settings/KioskSettings.vue:120` | `It is not a security boundary — anyone with… can still edit the config.` | `It's not a security boundary: anyone with… can still edit the config.` | colon, the clause is the evidence for the claim |
| `settings/PlatformSettings.vue:96` | `… then check again — hiding is only ever applied to platforms this library knows.` | `… then check again. Hiding only applies to platforms this library knows.` | full stop; "only ever applied" is the stiff part |
| `settings/ServerSettings.vue:228` | `placeholder="•••••••• stored — leave blank to keep"` | `placeholder="•••••••• stored, leave blank to keep"` | comma: fragment in a 28 px field, not a sentence |
| `settings/ServerSettings.vue:238` | `placeholder="•••••••• stored — leave blank to keep"` | same as above | duplicate string, must not drift |
| `composables/useUpdates.ts:69` | `is available — Settings, About installs it` | `is available. Install it from Settings, About.` | S3: the path read as a noun clause |
| `composables/useUpdates.ts:226` | `+ ' — click to review them'` | `+ '. Click to review them.'` | joins `…is available, and 2 emulator updates` |
| `composables/useUpdates.ts:228` | `${err} — click to try again` | `${msg}. Click to try again.` | **`err` may already end in a period**: trim one trailing `.` into `msg` before composing |
| `composables/useUpdates.ts:229` | `… newest release — checked ${current.checked_at}. Click to check again.` | `… newest release. Checked ${sinceLabel(current.checked_at)}. Click to check again.` | **`checked_at` is ISO-8601** (`updates.py:386`); the tooltip prints `2026-12-10T18:22:31Z` today. Use `sinceLabel()` from `@/lib/format` |
| `composables/useUploads.ts:359` | `${failed} uploads failed — ${first.message}` | `${failed} uploads failed: ${first.message}` | colon before a quoted server message |
| `views/EmulatorsView.vue:160` | `Emulator management is off — browsing only` | `Emulator management is off. You can still browse.` | same string as `GameHero.vue:326` |
| `views/EmulatorsView.vue:286` | `${who} signed in… — restart an open emulator to pick it up` | `${who} signed in… . Restart an open emulator to pick it up.` | full stop |
| `views/EmulatorsView.vue:528` | `placeholder="•••••••• token saved — leave blank to reuse"` | `placeholder="•••••••• token saved, leave blank to reuse"` | comma, same field shape as the two above |
| `views/GameView.vue:183` | `… until the core is there — install it from the platform's emulator panel.` | `… until the core is there. Install it from the platform's emulator panel.` | full stop |

`views/EmulatorsView.vue:286` composed in full:
`Steam signed in to 3 emulators. Restart an open emulator to pick it up.`

## Ruling 4 — curly quotes (7 findings, mechanical, no wording change)

| File:line | Old | New |
|---|---|---|
| `collection/CollectionDialog.vue:52` | `Delete “${name}”?` | `Delete "${name}"?` |
| `game/GameNotesTab.vue:73` | `Delete “${title}”?` | `Delete "${title}"?` |
| `game/GameSavesTab.vue:255` | `… the channel’s current save` | `… the channel's current save` |
| `game/GameSavesTab.vue:417` | `Make this snapshot the channel’s current save` | `… the channel's current save` |
| `platform/AddPlatformDialog.vue:77` | `RomM will show it as “${name}”. …` | `RomM will show it as "${name}". …` |
| `composables/usePlayer.ts:85` | `Could not play “${title}”. The file may be gone from RomM.` | `Couldn't play "${title}". The file may be gone from RomM.` |
| `views/JukeboxView.vue:91` | `Search “${term}”` | `Search "${term}"` |

The straight quotes stay. They are quoting a title or a search term the reader
typed; removing them would lose that.

---

## What this does not cover

- No sentence outside these rows changes. If a line above is not the whole
  finding, the second tell on it is fixed by the same row.
- Two AC 3 (text-only diff) exceptions, both listed in the PR body:
  `useUpdates.ts` gains `import { sinceLabel } from '@/lib/format'`, and the
  `err` trim in row 228 is one expression. Both are wording fixes that cannot be
  done in text alone; neither touches layout.
- `docs/voice.md:42` corrected in the same commit, because it now teaches the
  wrong fact.
