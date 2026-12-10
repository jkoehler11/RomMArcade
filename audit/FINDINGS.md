# Findings ledger

IDs are the shared vocabulary: **B** = defect, **W** = design change. They never fork — @pm mirrors these
rows 1:1 into GitHub issues, and nothing gets a second number.

Commit audited: `ac9e7ea` (0.18.10). Evidence: `audit/shots/` (not committed, ~3 MB), measurements from
`audit/measure.js` against `dev/mock_stack.py`. Judge: the run is only valid if the fixture title is
`Metroid Prime` and the bar is visible (`not booted` rows are void, not passes).

## Defects

| ID | Sev | Boundary (where it does **not** reproduce) | Repro | Evidence | Status |
|----|-----|-------------------------------------------|-------|----------|--------|
| B1 | P1 | **Chromium: viewport ≤ 1540 px (fits ≥ 1560). WebKitGTK: failed at 1000 and 1280, fitted at 1540.** 1920 maximised unaffected in both. 1540 is a Chromium-only edge, not a shared gate width. | `/#/` at 1000×640 → `document.querySelector('.topbar').scrollWidth` = 1514 vs `clientWidth` 990 (524 px off-screen). At 1440: 1532 vs 1430. | `shots/home-1440.png`, `shots/game-1440.png`, `shots/home-1000.png`, `evidence/w1min-1000.png` | **Fixed by W1-min** — 0 px overflow at 1000/1120/1280/1366/1440/1540/1560/1920 in Chromium and in WebKitGTK (990 client). W1 proper (Section menu) is post-launch |
| B2 | P3 | Only reachable via `desktop.py` `fallback_to_browser` or `rommarcade serve` | Break the webview load → app opens in the system browser → resize to 760 → `getComputedStyle('.topnav').display === 'none'`, no replacement. `app.log` shows `window: the page never showed` when the fallback fires. | measured at 760 (`navDisplay: none`) | **Open**, low priority |
| B3 | P1 | — | `/game/134` at 1000×640: tab row `rect.top` was 580–592 on a 640 px window → zero content below it. | `shots/game-1000.png` (before), `shots/after-game-1000.png` | **Fixed** in W3/W4 (470, 126 px visible) |
| B5 | P2 | — | `JukeboxView.vue` and `SettingsView.vue` contain no `PageSkeleton`/`EmptyState` (source scan); slow server → blank panel, empty soundtrack → player bar over nothing. | `shots/settings-1440.png` | **Open** — W6 |
| B6 | P3 | — | `GameView.vue` tabs were `<button>` with no `role`/`aria-selected`; `App.vue` nav marked active by class only. | DOM dump in the round-2 reply | **Closed** by W4 — now guarded by `tests/a11yState.spec.ts` |

### B1 in the shipping engine (WebKitGTK)

Measured on `james-theliomira` (KWin Wayland, RX 6600/RADV) with `audit/gtk_probe.py`: a GTK window
holding a `WebKit2.WebView` at an exact size, loading the app through an `ssh -R` tunnel to the mock stack,
then `run_javascript` + `get_snapshot` — the webview renders itself, so the artefact does not depend on
which window happened to be on top. Raw rows: `audit/evidence/webkitgtk.json`.

| viewport | bar client | bar scroll | overflow | clipped children (**content loss first**) | tabTop | below tabs |
|----------|-----------|-----------|----------|------------------------------------------|--------|-----------|
| 1000×640 | 990 | 1422 | **432** | **searchbox**, update pill, server pill, refresh | 470 | 126 |
| 1280×800 | 1270 | 1433 | **163** | server pill, refresh | 479 | 277 |
| 1540×800 | 1530 | 1530 | **0** | none — *machine-specific, see below* | 482 | 274 |

Chromium at the same widths, for contrast — same rule, different loss:

| viewport | overflow | clipped |
|----------|----------|---------|
| 1000 | 524 | 13 elements including searchbox, update, server, refresh |
| 1280 | 262 | 8: server, refresh and ancestors |
| 1440 | 102 | 5: update, server, refresh |
| 1540 | 2 | 1: refresh |

Two things follow, both of which change the gate:

1. **B1 is real in the shipped engine, and in the worst way at the window floor**: at 990 px of client width
   WebKitGTK clips *the search field itself*, not just the status pills — Chromium 1000 kept search visible
   and pushed only the pills off. `clientWidth` is 990 for a 1000 px window, i.e. this GTK build uses a
   classic 10 px scrollbar, so the effective width is always 10 px less than the window.
2. **1540 px is not a shared gate width.** Chromium overflows 2 px there; WebKitGTK fits with 0. A single
   width list across engines would produce a false failure on one and a false pass on the other. Gate
   WebKitGTK on 1000 and 1280 (both fail today) and 1920 (both pass); keep 1540 as the Chromium-only
   negative control.

   The GTK pass at 1540 is **machine-specific**, not a WebKitGTK property: it depends on that machine's
   fontconfig resolution and GTK text metrics, which decide whether the searchbox's flex basis shrinks far
   enough to fit. It is evidence that the boundary floats between engines; it is **not** a claim that
   WebKitGTK is cleaner than Chromium, and it must not enter the gate or the release notes.

W3/W4 hold in WebKitGTK: tabTop 470/479 against Chromium's 470/482, content below the tabs 126 px at the
floor. The fold fix is not a Chromium artefact.

### B7 · The typecheck checked nothing — P1 · **Fixed**

`vue-tsc --noEmit` against the root tsconfig checks zero files: it is `{"files": [], "references": [...]}`
and without `-b` or `-p` tsc has nothing to do, so it exited 0 for as long as it has existed. Every
"typecheck green" in this project's history — including four rounds of mine — was vacuous.

Turned on, it reported **95 errors** — but 59 of those were `tests/**/*.ts` compiled by `tsconfig.node.json`
with `lib: ["ES2023"]` and no `@/*` alias, so every test file "could not find module @/api/client" or
"could not find name window". Giving that project the DOM lib and the alias took **95 -> 36** and made the
tests genuinely typechecked.

Three of the remainder were real:
- `lib/saveArtifact.ts` declared `Record<string, unknown>`, which a typed interface like `SaveRow` cannot
  satisfy - `saveArtifactDate(save)` had never type-checked (fixed).
- `AllView.vue` read `continueEntries.length` on a `ComputedRef`, so the "Continue playing" header rendered
  **"undefined games played from this machine"** (fixed - B8 below).
- `TS2345` (argument not assignable), the class that hid the first one, is now **zero** project-wide.

Status: `npm run typecheck` runs `vue-tsc -b --noEmit` behind `scripts/typecheck-ratchet.mjs`, which fails
when the count exceeds `typecheck-baseline.txt` (**36** at freeze) and cannot be raised to make a build pass.
`npm run build` is `npm run typecheck && vite build`, so the ratchet runs before vite writes the bundle.
**Closed with #48:** the count reached 0, the ratchet script and its baseline file are deleted, and
`npm run typecheck` is the plain `vue-tsc -b --noEmit` that now fails on any new error.
Evidence: `audit/RELEASE-0.19.0.md` section Controls and section Triage (the 0.19.0 record; today's
gate is `audit/RELEASE.md`).

### B8 - "Continue playing" said "undefined games played" - P2 - **Fixed**

`AllView.vue:97` used `continueEntries.length` where `continueEntries` is a `ComputedRef`; `.length` is
undefined on the ref, so the sub-heading on `/all/continue` rendered "undefined games played from this
machine". Found by triaging the typecheck remainder, not by looking at the screen - which is the argument for
doing the triage.

### B9 · Boot has no upper bound and no escape — P2 · **Fixed**

Found by Q11 run twice. With `/api/*` answering 503 immediately the overlay leaves in **< 0.5 s** with
"RomMArcade cannot reach its own service" and a **Try again** — correct. With each `/api/*` held for 8 s,
the overlay holds for **23 s** (three chained 8 s calls) and then drops to a skeleton reading "Loading from
RomM", with no timeout, no "still working", and no retry. A server that *hangs* rather than answers slowly
never resolves at all. During the wait nothing is focusable: three Tabs keep `activeElement` on `BODY` (Q12
passes the hypothesis that focus never lands behind the `v-show` overlay, but `BODY` is not the boot surface
— there is simply no escape).

Warm cache hides it entirely: a second load through the same 8 s proxy left boot in 1.5 s, which is why no
Chromium smoke run ever caught it. Evidence: `audit/evidence/Q11/` (`result.json`, both snapshots),
`audit/boot_proxy.py`.

Fixed in this branch: `useStatus.load()` requests status and config **in parallel** (they were sequential, so a
slow server was paid for twice) under a **10 s deadline**, and after 4 s the overlay says "Still connecting to
your RomM server…". Verified against a hanging backend (`boot_proxy.py --mode hang`): the note appears at
**t=4.0 s**, the overlay leaves at **t=10.1 s** with "The RomMArcade service did not answer within 10s" and a
**Try again**. Evidence: `audit/evidence/Q11/`, `Q11-s3-hang-deadline-1280x800.png`.

### W1-min (shipped instead of W1)

Not an IA change — six destinations, the search box and all three status controls stay. At ≤1541 px the
status pills drop their labels (icon + `title` + `aria-label`), ≤1280 hides the brand wordmark, ≤1120 tightens
nav padding, and the search box may shrink to 110 px. Measured after: 0 px overflow at every width from
1000 to 1920 in Chromium, and 0 px at 990/1270/1910 client width in WebKitGTK. The breakpoint is 1541 rather
than 1560 because 1542–1560 fit *with* labels: a 1560 breakpoint would have dropped them for 19 px of window
that did not need it, which is a recognition cost the P1 never asked for. W1 (a labelled "Section ▾"
menu) remains the better answer at 1000 px and stays post-launch.

Not filed: **contrast**. Measured `--muted` 6.89:1, `--muted-2` 5.39:1, `--muted-2` on panel 5.04:1,
primary label on cyan 12.76:1 — all pass. Do not open a contrast ticket against this app.

## Design changes

| ID | Change | Screens | Effort | Mockup | Status |
|----|--------|---------|--------|--------|--------|
| W1 | Header: one status cluster, `Refresh` moves to the Library page header, six destinations behind a "Section ▾" menu < 1120 px | all | M | `mockups/shell.html` variant A | **Held** — needs James's yes (IA change). Acceptance: no clipped element 1000–1540, no regression at 1920, menu keyboard-reachable with visible focus + `aria-expanded` |
| W2 | Game hero: one primary (`Install & play`), three secondaries (`Details`, `Favorite`, `⋯`); lifetime controls into the menu | `/game/:id` | M | `mockups/gamepage.html` | **Approved by @pm, awaiting James** — same PR |
| W3 | Hero height: art 168–220 px, title clamp 24–40 px | `/game/:id` | S | same | **Landed** |
| W4 | Sticky tab strip + ARIA (`tablist`/`tab`/`aria-selected`/`aria-controls`, `aria-current`) | `/game/:id`, all | S | same | **Landed**, guarded by `tests/a11yState.spec.ts` |
| W5 | Kill the extra primaries: `/all/:kind` 3→1, `/platform/:slug` 2→1, home hero 2→1 | `/`, `/all`, `/platform` | S | — | Open |
| W6 | States for Jukebox + Settings | `/jukebox`, `/settings` | S | — | Open |
| W7 | ARIA on tabs and nav | all | S | — | **Landed** (== W4's second half) |
| W8 | Home rails: cap at 3 before the first "See all" | `/` | S | — | Open |

Post-launch, issued not built: **game-page tab merge** (Saves+States, Files+Media). @pm has ruled it out
of 1.0 so it does not travel with W2.
