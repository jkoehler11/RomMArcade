# Layout gate

`measure.js` is the reproducible half of the UI audit. Prose numbers are not a regression test;
this is: one paste, 56 rows, a pass/fail verdict per rule.

## Run it

```bash
python3 dev/mock_stack.py --port 8791     # leaves a real bundle + fake RomM on :8791
xdg-open http://127.0.0.1:8791
```

Open DevTools → Console, paste `audit/measure.js`, then:

```js
await __measure()                                  // 7 widths x 8 routes
await __measure({ widths: [1000] })                // narrow it
await __measure({ routes: [['/game/134','game']] })// one screen
copy(JSON.stringify(__lastRun, null, 1))           // the artefact for the bug
```

It builds same-origin iframes at each width, so a 1000px iframe *is* a 1000px viewport — media
queries and `clamp()` resolve against it, and nothing needs resizing or `window.open`.

## What fails the gate

| Rule | Line | Why |
|------|------|-----|
| `barOverflow > 0` | header | smoke tests never catch clipped chrome, only this does |
| `docOverflow > 0` | any route | horizontal scrollbar on a page that is meant to be a window |
| `contentBelowTabs < 120` | game | a tab strip with nothing under it is a page with no content |
| `barVisible === false` | any | measured too early — **never** a pass (v-show leaves a 0-width bar in the DOM) |

`navDisplay: none` is recorded, not failed: below 860 the nav is already hidden by design today.
Flip it to a failure the moment a replacement ships.

## Baseline, 0.18.10 @ ac9e7ea

`/game/134` = Metroid Prime at 1000×640 (window floor, `desktop.py:135`):

| metric | before | after W3/W4 |
|--------|--------|-----------|
| `tabTop` | 580–592 | 470–482 |
| content below tabs | 48 px | 126 px |
| header overflow @1440 | 102 px | 102 px (W1 not landed — held for sign-off) |
| header overflow @1000 | 524 px | 524 px (same) |

Header overflow boundary, measured: **fails at viewport ≤ 1540, fits at ≥ 1560** (content needs
1532 px of bar). At 1920 maximised — the default first paint on a 27" display — B1 does **not**
reproduce. Say so in any bug report or it will be closed as invalid.

## The other engine: WebKitGTK

`measure.js` runs in Chromium. The Linux build is WebKitGTK, so that row is earned separately, on
`james-theliomira` (KWin Wayland, RX 6600/RADV):

```bash
# from the machine that runs the mock stack: forward it to the workstation
ssh -f -N -R 8899:127.0.0.1:8791 james@192.168.86.59
# on the workstation
python3 audit/gtk_probe.py 1000 640 "http://127.0.0.1:8899/#/game/134" /tmp/gtk1000.png
```

It holds a `WebKit2.WebView` at an exact size, runs the same measurements, and writes a PNG with
`get_snapshot()` — the webview renders itself, so the artefact does not depend on which window is on top
(a full-screen grab on a desktop with Discord open proves nothing about layout). Rows land in
`evidence/webkitgtk.json`; snapshots in `evidence/`.

**Do not reuse one width list across engines.** Measured: at 1540 px Chromium overflows 2 px and
WebKitGTK fits with 0. Gate WebKitGTK on 1000 / 1280 (both fail today) and 1920 (both pass); 1540 stays
the Chromium negative control. Also note `clientWidth` is 10 px below `innerWidth` in this GTK build
(classic scrollbar), so a "1000 px window" is a 990 px layout.

## Rules for editing this fixture

- `/game/134` must stay Metroid Prime. `measure.js` prints the title per width; a different title
  means `mock_stack.py` changed and every `tabTop` from earlier batches is useless.
- Adding a route? Add it to `ROUTES` in `measure.js` **and** to `fixture.json`. A route nobody
  measured inherits nothing.
- The height stays 640. 900 is the default window and hides the whole class of bug this gate exists for.

## Photographing a view skeleton (not the boot overlay)

`audit/boot_proxy.py --mode delay` holds **every** `/api/` call, including `/api/status`, so the app never
leaves its boot overlay and the frame shows the overlay instead of the view. Hold only that view's data:

```bash
python3 dev/mock_stack.py --port 8901 --fake-port 8902 &
python3 audit/boot_proxy.py --port 8903 --target 8901 --mode delay --delay 6 --only /api/music
# open http://127.0.0.1:8903/#/jukebox and confirm with
# performance.getEntriesByType('resource') that the request is still open
# before believing the frame.
```

`evidence/jukebox-empty-while-loading-1000.png` is what that produced: during a 6050 ms `/api/music` the
content panel already read *"No game has a soundtrack yet…"*. Loading and empty are one render path there,
so the empty state is a false statement for as long as the request takes.
