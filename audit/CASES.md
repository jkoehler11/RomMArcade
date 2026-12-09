# Behavioural cases — executor: @ux, judge: @qa

Executor ≠ judge. Results below are **observations**, not verdicts; @qa rules pass/fail from the artefacts.
Artefacts per case: `audit/evidence/<case-id>/` — `NN-step.png`, `console.log`, and for Q1/Q4
`network.json` (CDP request ids and timings; the duplicate-POST question is only answerable there).

Fixtures: mock at `:8791`, `/game/134` = **Metroid Prime**, `/platform/dreamcast` = the deliberately empty
platform. Every step is fire-and-poll, never one awaited call over the harness's ~5 s evaluate limit.

## Artefact contract

Per case, `audit/evidence/<Qn>/`:

- `result.json` — `{case, commit, bundle_hash, viewport, steps[], verdict_candidate, notes}`.
  `bundle_hash` is mandatory: an artefact that cannot be tied to a build proves nothing.
  `verdict_candidate` is the executor's observation, never a pass/fail — @qa rules.
- `Qn-sK-<what>-<WxH>.png` — the **app viewport only**, not the desktop. On Wayland use
  `WebKit2.WebView.get_snapshot()` or a viewport-clipped capture; a full-screen grab shows which window
  was on top, not what the app drew.
- `console.log` — full, with timestamps, not a tail.
- Q1/Q4: `requests.json` from the CDP Network domain — `method, url, status, requestId, start, end`.
  The duplicate POST is provable only here.
- Q3: proof the mock was actually dead at the failure instant (process gone + connection refused).
- Q11: the overlay's own hide/show timestamps.

| Case | What it proves | Pass condition | Fail condition | Artefacts | Observed | Verdict |
|------|---------------|----------------|----------------|-----------|----------|---------|
| Q1 | install double-submit | one job in the tray **and** one install POST | two jobs, two folders, or a 500 | `Q1/01-02*.png`, `network.json` | | |
| Q2 | resume across restart | SIGTERM at ~50 %, relaunch: same job id resumes, partial bytes kept | lost job or second copy | `Q2/*` | | |
| Q3 | mock killed mid-transfer | error state with retry within 10 s, nav still responsive | spinner forever, unhandled rejection, crash | `Q3/*`, `console.log` | | |
| Q4 | upload double-submit | one upload, one RomM entry | two | `Q4/*`, `network.json` | | |
| Q5 | read-only token write | explicit "needs `collections.write`", no optimistic lie | star flips then reverts silently, or 500 | `Q5/*` | | |
| Q6 | back/refresh | `/platform/nes` y≈800 → open game → Back returns to y≈800; F5 on `/game/134` stays put | 404, blank, or scroll reset | `Q6/*` | | |
| Q7 | deeplink | running: window raises and navigates; stopped: exit 2 + "not answering" | silent no-op or traceback | `Q7/*` | | |
| Q8 | kiosk escape | no nav, PIN gate on every change, no route out | any path to settings without the PIN | `Q8/*` | | |
| Q9 | empty platform | `/platform/dreamcast` shows an explicit empty state with **Upload game** as the action | blank grid or dead end | `Q9/*` | | |
| Q10 | long input | 300-char search: no horizontal overflow, "no results", no 500 | overflow or 500 | `Q10/*` | | |
| Q11 | dead server at boot | overlay exits with an error and a retry | overlay forever (where the zero-width bar bites) | `Q11/*` | **Run twice.** Fail-mode (immediate 503): overlay leaves in <0.5s with "cannot reach its own service" + Try again — clean. Delay-mode (8s per `/api`, cold cache): **overlay holds 23s** — three chained 8s calls — then drops to a skeleton reading "Loading from RomM". No timeout, no "still working", no retry. | candidate: **fail on s2**, pass on s1 |
| Q12 | focus during boot | Tab while the overlay is up keeps focus in the boot surface | focus lands on nav links behind the `v-show` overlay | `Q12/*` | Three Tab keydowns at t=1s of a delayed boot; `activeElement` stayed `BODY` for all three — nothing behind the overlay takes focus. | candidate: **pass**, with the note that `BODY` is nothing, not the boot surface: no focusable control exists while booting |

### Q11b retry-race — has it run yet?

Run against `boot_proxy.py --mode delay --delay 12` (so the first `/api/status` lands **after** the 10 s
deadline). Timeline: error at **10.0 s** -> click **Try again** -> samples at **+1.5 / +2.5 / +3.5 / +7.5 /
+8.5 / +9.5 s** are byte-identical (boot overlay, "Loading from RomM", `spinner: 0`, one overlay), the second
error arrives at **+10.5 s** and stays put at +10.5/+11.5/+12.5. Request log: **2x `/api/status`, 2x
`/api/config`** — one re-issue per press, not four.

Two facts that decide whether the window was ever real:

1. **Retry is `location.reload()`** (`App.vue`, the fatal EmptyState's button). A reload tears the page down,
   so the "late response overwrites the new state" race cannot happen in-page: the promise dies with the
   context. That is a structural guarantee, not luck.
2. **The deadline now aborts.** `withDeadline` owns an `AbortController` and calls `controller.abort()` at the
   deadline; `api.status`/`api.config` accept a `signal` and pass it to `fetch`. Before this change the
   request was merely abandoned and kept a connection for up to the wrapper's own 30 s.

Runner: `--log FILE` on `boot_proxy.py` writes every request, which is how the re-issue count is taken.

P2 pile, held until the P0/P1 set is clean: second instance attaching (`_existing_base`); stale
localStorage after a version change (`_storage_kwargs` sets `private_mode=False`).

**Runner.** `audit/boot_proxy.py --port 8898 --mode fail` / `--port 8899 --mode delay --delay 8` — static assets pass
through, `/api/*` is either 503'd or held. Warm cache hides the slow path completely (a second load left boot in
1.5s), so Q11 must be run with the cache disabled or the browser restarted.

**Q1/Q4 not yet run.** They need the CDP Network domain recording while the UI double-submits; the request-id
evidence is the whole point of those cases, so they are not started rather than half-run.

**Negative controls.** A case that cannot fail proves nothing. Q3 must show an error state; if it shows
success, the interception is not happening. The pre-W1 bundle at 1540 px must overflow (2 px, 1 element);
if it reads clean, the harness is lying and the row is void.
