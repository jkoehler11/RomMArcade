# States for #75, #77 and the update error text

Companion to `audit/ux/states-0.19.2.html` (open it in a browser; every string below is rendered there). Written against
`efc2400` / 0.19.1. Voice rules: `docs/voice.md`.

Three defects, three shapes, one shared piece: **an error the user can read and act on, with the machine text behind a
disclosure.** No layout changes, no new illustrations, no new pages.

---

## 1. What changes, in copy

| # | File | Today | New | Code |
|---|---|---|---|---|
| 1 | `LibraryView.vue:187` (empty state) | This library is empty / RomM has no games on this server yet, or the account cannot see any. Add games to RomM and refresh. | kept for the true-empty case, one edit: “Add games to RomM, then refresh.” | S1 |
| 2 | `LibraryView.vue` (new error state) | — | **Your library didn't load** / RomM answered with an error, so there are no rows to show. Your games are still on the server. + `Try again`, `Server settings`, `Details` | new |
| 3 | `LibraryView.vue` (new partial banner) | — | **Some of this page didn't load.** / Platforms and installed games are here. The newest games didn't come back, so that row is missing. + `Try again`, `Details` | new |
| 4 | `ServerSettings.vue:198` | No server yet. | No server yet. Add the address of your RomM server below. | S3 |
| 5 | `ServerSettings.vue` (unreachable line) | raw `server.error` | RomM didn't answer at {url}. Check the address and that RomM is running. | S4 |
| 6 | `ServerSettings.vue` (after a save) | stale line from mount | derived: `Server saved.` + the state of the server now on disk | new |
| 7 | `updates.py:382` | Could not reach GitHub to check for updates: `<urlopen error [Errno 111] Connection refused>` | RomMArcade couldn't reach GitHub. It checks again in {n} minutes. | S4 |
| 8 | `updates.py` 403/429 branch | GitHub rate-limited the update check. RomMArcade will try again later. | GitHub is rate-limiting the update check. It tries again in {n} minutes. | S1 |
| 9 | `useUpdates.ts:193` (pill label) | Check failed | Update check failed | S3 |
| 10 | `useUpdates.ts:228` (pill title) | {raw error} — click to try again | {human error} Click to try again. | S2 |
| 11 | `useUpdates.ts:86` (toast) | Update check failed: {raw error} | RomMArcade couldn't reach GitHub. | S3 |

Rows 7–8 and 10–11 are the same sentence: the pill and the toast must not restate it in their own words. One string
from the server, rendered where it fits.

Reason codes: S1 stiff, S2 AI tell / punctuation cosplay (the em dash in an `aria-label`), S3 vague or unverified, S4
machine text where a sentence belongs.

---

## 2. `#75` — the Library cannot tell “failed” from “empty”

**Rule being broken:** voice rule 5. `LibraryView.vue:96-107` derives `loading` from `isPending` and `isEmpty` from “no
rows”, so a failed query lands on the empty state and asserts a fact the app never established.

**Fix, three branches, no new layout:**

```ts
const failed = computed(() => platformsQuery.isError.value
  || installsQuery.isError.value || recentQuery.isError.value)
const hasRows = computed(() => withGames.value.length || recent.value.length
  || installs.value.length || shelvesQuery.rows.value.length)

// 1. error, nothing to show  -> error EmptyState
// 2. error, something to show -> rows + one banner above the rails
// 3. no error, no rows        -> the existing empty state
```

Part of the page is still useful when only `/api/roms` failed, so branch 2 must not swallow the rails. The banner names
which part is missing, not “some error occurred”.

**EmptyState gets two optional props, nothing else:**

```ts
withDefaults(defineProps<{
  glyph?: IconName; title: string; body?: string
  tone?: 'plain' | 'bad'   // 'plain' = today's look, byte-identical
  detail?: string          // machine text; renders the Details disclosure
}>(), { glyph: 'cart', body: '', tone: 'plain', detail: '' })
```

`.empty.bad` in `states-0.19.2.html` is the exact CSS to add to `assets/arcade.css` (border `rgba(255,95,120,.34)`,
solid instead of dashed, glyph tile tinted red). `details` copy is the word `Details`, lowercase sentence? No: `Details`,
sentence case, no colon.

**Why red here and amber on the update card:** this box is the whole page and the server is not answering, which is a
real failure of this install. A failed trip to GitHub leaves a working install without an answer. Same formula, different
weight. Do not paint “couldn't reach GitHub” red.

---

## 3. `#77` — the status line is computed once

`statusLine` is a `ref` seeded at mount (`ServerSettings.vue:35-38`) and only ever written by `test()`. After a
successful `save()` + `refresh()` the component re-reads the server but the line still shows the mount-time sentence.

**Shape:**

```ts
const testNote = ref<{ text: string; tone: '' | 'good' | 'bad' } | null>(null)
const statusLine = computed(() => testNote.value?.text ?? describe(server.value))
const statusTone = computed(() => testNote.value?.tone ?? (server.value.reachable ? 'good' : server.value.error ? 'bad' : ''))
```

- `test()` sets `testNote` (`Testing…`, then the result, including the 400 sentence from #73).
- `save()` clears `testNote` **before** the `refresh()` await, so the line describes the server now on disk.
- `describe()` returns the row 5 sentence for unreachable, never `server.error` raw: `RomMError` text is *usually* a
  sentence, but it is a server-side string that can carry a hostname and an exception, and the settings page is where a
  user goes when it is broken.

**States table** (rows 1-7 in the board) is the acceptance list: no server, reachable, unreachable, testing, test failed,
saved + re-probe failed, saved + reachable. The last three are the ones no test covers today.

---

## 4. The update error text, humanised once

`updates.py:382` interpolates the exception. It reaches the user three times: About card, header pill `title`, toast.

**Server side:** classify, keep the repr as a field, never in the sentence.

```python
def _failure_text(exc: BaseException) -> tuple[str, str]:
    """(sentence, detail) for a failed release check."""
```

| exception | sentence |
|---|---|
| `URLError` whose `reason` is `ConnectionRefusedError` / `gaierror` | RomMArcade couldn't reach GitHub. It checks again in {n} minutes. |
| `TimeoutError` / `socket.timeout` after the 20 s call | GitHub didn't answer in time. It checks again in {n} minutes. |
| SSL / certificate error | RomMArcade couldn't verify GitHub's certificate. Check the system clock, then try again. |
| HTTPError 403/429 | GitHub is rate-limiting the update check. It tries again in {n} minutes. |
| HTTPError 404 | GitHub has no published RomMArcade release to compare against. |
| anything else | The update check failed. It tries again in {n} minutes. |

`{n}` comes from #74's failure backoff, so the sentence cannot promise a cadence the retry loop doesn't keep: the caller
passes the wait it just scheduled. `snapshot()` gains `"error_detail": ...` beside `"error"`; the raw string is
unchanged in the log line, which already names the attempt.

**Front end:** `Banner` gains the same optional `detail` prop, `UpdateCard` passes `info.error` as `text` and
`info.error_detail` as `detail`, the pill's `title` is `{info.error} Click to try again.` with no em dash, and the toast
is the sentence alone. Nothing in the frontend re-words the server's sentence: that is how you get three versions of one
failure.

---

## 5. Accessibility, measured

Contrast on the real tokens (WCAG AA body text needs 4.5):

| pair | ratio |
|---|---|
| `--muted` #8d97bb on `--panel` #0e1222 | 6.45 |
| `--muted-2` #7a84a7 on `--panel` (the `Details` summary) | 5.04 |
| `--red` #ff5f78 on `--panel` (glyph + border) | 6.35 |
| banner text `#e8d9b4` on the amber tint | 13.0 |
| banner text `#ffd9df` on the red tint | 14.4 |

- `<details><summary>` is focusable and toggles with Enter/Space in Chromium and WebKitGTK; do not replace it with a div.
- The error block replaces content after a retry, so it carries `aria-live="polite"` on the banner (partial case) and
  `role="status"` on the empty-state body. Focus is not stolen: nobody gets moved off the button they pressed.
- The pill's `aria-label` is the same sentence as `title`, so a screen reader hears the failure once, not a filedump.
- Touch: `btn.small` is 32 px high, under the 44 px target. The phone-width web UI uses small buttons in banners; the
  banner's `Try again` should be full `btn` on widths under 520 px. One media query, no markup change.

---

## 6. Acceptance for whoever implements

1. `/api/platforms` 502, no other rows → **“Your library didn't load”** with `Try again` and `Server settings`; never
   “This library is empty”. `Details` reveals the status line and reason.
2. Only `/api/roms` 502 → rails still render, banner names the missing row, `Try again` refetches only the failed query.
3. Zero platforms, all queries 200 → unchanged empty state (the current test stays green).
4. Save a valid URL in Settings with a stale red line → line recomputes from the new server, `Server saved` toast and a
   green line in the same second; no manual reload.
5. Kill the RomM server, open Settings → “RomM didn't answer at …”, not a Python repr; restore it, `Test` → green.
6. `ROMMARCADE_UPDATE_API` on a dead port, boot → About says the humanised sentence, `Details` has the repr, pill is
   **amber** with `Update check failed`, `title` has no em dash, toast is one sentence.
7. `grep -n "urlopen\|Errno\|Traceback" frontend/src` → no hits; `python -m unittest discover -s tests` and
   `npx vitest run` at or above baseline (any assertion that matched a raw error string moves to the new sentence, with
   a one-line justification).
8. 390 px: both strings wrap inside the box, both actions stay visible (screenshot, not by eye).

## 8. The update pill stays quiet while the server is offline (@pm's rule)

`ServerPill.vue` already turns **Offline** red the moment `server.reachable` is false, and on the same machine the update
check fails at the same moment. Two red "can't reach" markers for one cause is noise, and after #74 the check retries on
its own clock, so silence in the chrome is honest.

| server | update check | label | class | glyph | title |
|---|---|---|---|---|---|
| offline | failed | `Check for updates` | `quiet` | `refresh` | Last update check failed. Click for details. |
| online | failed | `Update check failed` | `warn` | `alert` | {server sentence} Click to try again. |
| any | available | unchanged | `hot` | `download` | unchanged |

Order is load-bearing: `jobActive → checking → available → emulator updates → error`. Only the **error** branch consults
the server. Suppressing "Update 0.20.0 is available" because the server is offline would hide the one thing the user can
act on.

The card is **not** suppressed. About is where someone goes to ask, and it owns the retry sentence; the chrome just stops
repeating it. This is a change to `useUpdates.ts` (`label`/`classes`/`glyph`/`title`), plus one test per row, and it
lands with C1 because C1 rewrites those strings anyway.

## 9. Describe the server from a code, not from a guess

@dev is right that a 401 currently reads as "didn't answer". `_describe_http_error` already writes
`The RomM server refused those credentials.` with `status=401`, but `server_status()` drops the status, so the settings
line and the pill title fall back to address advice for someone whose address is perfect.

`server_status()` gains `"error_code": exc.status` (0 when there is no HTTP answer at all). `describe()` switches on it:

| code | line |
|---|---|
| 0 / connection refused / DNS / timeout | RomM didn't answer at {url}. Check the address and that RomM is running. |
| 401 | RomM answered, but it refused the credentials for this server. Check the username and password in Settings. |
| 403 | RomM answered, but this account isn't allowed to read the library. Ask a RomM admin for access. |
| 404 | RomM answered 404 at {url}/api/heartbeat. Check the address's path. |
| 5xx | RomM answered with an error ({code}). The library can't load until RomM recovers. |

The same table feeds the boot overlay's failure text and the `ServerPill` title, so a 401 says "credentials" in all three
places. Strings stay in one module (`frontend/src/lib/serverError.ts`, ~30 lines) rather than three computed properties.

## 10. Two sentences from #73 and #83

**#73.** `The server URL's path can't contain spaces. Use %20 instead of a space.` →
**`The server URL can't contain spaces. Replace each space with %20.`**
"Path" is wrong when the space is in the query (@qa's nit), and "Use %20 instead of a space" assumes the reader knows
the address is parsed. "Replace each space with %20" says what to type. Nobody meets this string except by pasting an
address; they need the rule, not the noun.

**#83.** If the answer is a `stale` field rather than a 502, the rail keeps its rows and says so in a **hint**, not a
banner: `Showing the last copy RomM sent. The newest games couldn't be re-read just now.` Placed under the rail title, in
the rail's own line, not centred in the page. Ordering being minutes old does not stop anyone picking a game; a banner is
for "there is nothing here". The hint must never appear with `This library is empty`.

## 11. Two corrections to my own board

- **40 px is fine for a banner action.** I quoted 44 px as if it were a rule. WCAG 2.2 AA (2.5.8) asks 24×24; 44 is Apple's
  guidance, and this is a desktop app with a 1000×640 floor. `.btn` at 40 px passes. The one case worth handling is the
  phone-width web UI, where the banner action goes **full width** (`width:100%` under 520 px) rather than taller: the
  target becomes ~350×40, which is the area that matters for a thumb.
- **The false empty state is #83, not leftover copy.** With #81 merged, `Your arcade is waiting` next to a rail with
  platforms is a backend defect (`_build_library()` swallowing `RomMError`), and the copy pass must not "fix" it by
  deleting the empty state.

## 12. Acceptance, continued

9. Server unreachable + failed check → pill is `quiet`, label `Check for updates` in `textContent`/`aria-label` (§15: the
   label is `display:none` at ≤1541 px, so pixels cannot prove this), title carries "Last update check failed"; About still
   shows the amber sentence.
10. Server reachable + failed check → pill is `warn` (amber, per §15) with `Update check failed` in `textContent`.
11. Available update + server offline → pill still `hot` with the version. (The suppression never outranks an update.)
12. `error_code` 401 → settings line and pill title say credentials; `config.json` and the library page unchanged.
13. #73: a space in the query gets the same sentence as a space in the path, and that sentence says "URL", not "path".

## 14. What #84 changed, and the three things it gets wrong

`retry_text()` builds the wait from the real backoff, so the sentence can't promise a cadence the loop doesn't keep.
Good, and it settles the `{n}` question I left open. The `lead + " RomMArcade will try again {retry}"` composition is the
right shape. Five rulings:

| #84's string | ruling |
|---|---|
| `GitHub couldn't be reached for the update check.` | **Trim.** The card is the update card; "for the update check" carries nothing. → `GitHub couldn't be reached.` |
| `RomMArcade will try again in about 15 minutes.` | **Third person about the app, in the sentence right after the failure.** → `It tries again in about 15 minutes.` |
| `GitHub has no published RomMArcade release to compare against.` | **Attribute the claim.** The app has not verified that no release exists; GitHub answered 404. → `GitHub says RomMArcade has no published releases.` |
| `GitHub is limiting how often the release list can be checked.` | **Keep, one word.** `GitHub is limiting how often RomMArcade can check for releases.` Naming the app is more specific than "the release list". |
| `GitHub answered the update check with an error (HTTP {code}).` | **Keep.** The status code is the only fact here, and the retry clause makes it actionable. |

The reassurance ("your install is fine") does **not** belong in any of these sentences: it is the same clause four times,
and boilerplate inside a variable string is how copy drifts. It goes once, in the card, as a constant `hint` under the
banner whenever `error` is set:

> Your library and settings are unaffected.

So the full card reads: `GitHub couldn't be reached. It tries again in about 15 minutes.` / `Your library and settings are
unaffected.` / `Details` / `Check now`. Three lines, no repetition, and a reader who has just been told something failed
is told what still works.

## 15. The pill is icon-only at every window size that ships

`assets/arcade.css:1186` hides `.update-pill .label` and `.server-pill span` at **≤1541 px**, and the desktop floor is
1000×640. So at every size a user actually runs, the update pill is a 36 px circle: no words, no version. Two
consequences:

- **Acceptance items 9/10 must be asserted on `textContent` and `aria-label`**, not on pixels, or a correct build looks
  like a failure. @qa is right. Screenshots prove the tone and the glyph and nothing else.
- **The glyph now carries the message.** `refresh` (quiet) vs `alert` (failed) vs `download` (available) must differ in
  *shape*, not just colour, because colour is the only other cue a colour-blind user gets. The three are already
  distinct; the rule is that C1 must not touch the glyph set.

And one real defect the class name hides: `.update-pill.warn` is `var(--red)` (`#ff5f78`), the same red as the offline
server pill. Everywhere else in the app `.warn` is amber (`.chip.warn`, `Banner tone="warn"`). Making the failed check
amber is therefore a **colour fix, not a new class**: `.update-pill.warn` → `color: var(--amber); border-color:
rgba(255,200,87,.3); background: rgba(255,200,87,.06)`. `hot` already owns that tint for "update available", so the two
ambers must stay distinguishable: `hot` keeps its pulse and its `download` glyph, `warn` gets the `alert` triangle and no
animation.

The boot overlay is a different surface and #82 is right to leave it alone: that failure is RomMArcade's own service not
answering, not RomM refusing a request, so none of the reason codes apply. Its copy ("RomMArcade cannot reach its own
service") is row 4 of #67's table and gets the `docs/voice.md` sentence in C1, not in a server-status PR.

## 13. Sequencing note for @pm / @dev

#75 is in review as #81 and must merge before #67 C1, because C1 rewrites `LibraryView.vue`'s copy and would otherwise
rewrite the empty state around a branch that doesn't exist yet. §8 and §10 (the pill's quiet state, the 401 line, the
`%20` sentence) land with C1: C1 rewrites those same strings, so splitting them into a fifth bundle-carrying PR only
buys another `rommarcade/web` conflict. #77 is in `ServerSettings.vue`, which is C3 (0.20.1), so it can land now with no
collision. The update sentence is backend copy: it is #67 vocabulary work that happens to live in `updates.py`, and it
should not wait for a frontend wave.
