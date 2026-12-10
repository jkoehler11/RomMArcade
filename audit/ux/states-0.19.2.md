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

## 7. Sequencing note for @pm / @dev

#75 lands **before** #67 C1, because C1 rewrites `LibraryView.vue`'s copy and would otherwise rewrite the empty state
around a branch that doesn't exist yet. #77 is in `ServerSettings.vue`, which is C3 (0.20.1), so it can land now with no
collision. The update sentence is backend copy: it is #67 vocabulary work that happens to live in `updates.py`, and it
should not wait for a frontend wave.
