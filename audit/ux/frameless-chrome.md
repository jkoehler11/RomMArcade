# Frameless window chrome — match RecompLaunches (rail brand + topbar drag band)

Scope: the Tauri/frameless window chrome, `frontend/src/components/layout/AppShell.vue`
+ `TitleBar.vue`. Measured against `origin/main` at `ad751b6` with
`?window=preview` (dev/mock_stack.py, headless Chromium 1× at 1280×800 and 480×800).
Mockup: `audit/ux/frameless-chrome.html` (rendered: `frameless-chrome.png`;
frames measured in headless Chromium: topbar `top=0 h=44` at rest and after
`scrollTop=300`, sidebar bottom `800/800`, status bottom `784/800`, brand text
137 px, 3/3 controls in view, 0 px overflow at 360).

## What ships today (measured, not eyeballed)

| element | measurement at 1280×800 | problem |
|---|---|---|
| `.titlebar` | rect `0,0 1270×42`, `position: static` | the only drag region and all three window controls scroll away: at `scrollY=300` its rect is `y=-300` |
| `.sidebar` | `height: 100vh` from `y=42` → bottom `842` on an 800 viewport | `.side-status` measures `y=804` (below the fold); the footer is clipped by exactly the strip height at rest |
| `.titlebar-brand` | 34 px wide, `.brand-text` rect `0×0`, `display: none` | the global `@media (max-width: 1280px)` rule in `arcade.css` hides the wordmark, leaving an unlabelled cart glyph where the reference has the rail brand |
| Maximize button | `aria-label="Maximize"` before and after maximizing | label and glyph never change; a frameless window has no system chrome to compensate |
| narrow (fresh load at 480) | strip 48 px, ☰ `12,7 34×34`, controls `332,7 130×34` | works, but it is still a separate strip |

## The reference arrangement (James's screenshot)

The logo lives at the top of the left rail, level with the window controls.
There is no full-width titlebar with its own brand and no border under a
separate strip: the top 44 px of the window belongs to the app — the rail's
brand on the left, the pane's topbar in the middle, the window controls at the
top right. Arrangement only: no RecompLaunches markup, styles or strings.

## Build — exact

1. **Remove the standalone strip.** The frameless path no longer renders a
   full-width `TitleBar` above `.shell`. `WindowControls.vue` (the three
   buttons plus the existing `close-confirm` / `close-alert` markup and
   handlers, strings unchanged) moves into `.topbar`.
2. **Sidebar is full height from the top edge.** Drop the `!frameless`
   condition from the `.brand` `v-if` so the rail brand is shown at wide
   widths (it is already the 18 px glyph + `RomM` / `Arcade` wordmark, and the
   folded rail already hides the text). Sidebar keeps `position: sticky; top: 0;
   height: 100vh`; with nothing above it the footer lands on the viewport
   bottom.
3. **`.topbar` becomes the drag band when frameless** (also while `width < 700`):
   ```css
   position: sticky; top: 0; z-index: 30;
   height: 44px; padding: 4px 8px; gap: .5rem; flex-wrap: nowrap;
   background: var(--bg);            /* opaque: page content scrolls under it */
   border-bottom: 1px solid var(--line);
   ```
   - Drag: `-webkit-app-region: drag` on the bar, `no-drag` on
     `:is(a, button, input, .searchbox, .search-trigger)`. Keep the existing
     `pointerdown` → `api.windowAction('drag')` path on the bar background for
     WebKitGTK (ignore presses starting on a no-drag element), and double-click
     on a non-no-drag target → maximize toggle.
   - Window controls are the last flex child with `margin-left: auto`
     (`.window-controls`, 3 × 42×34, 2 px gap = 130 px). No padding hack, no
     overlay.
4. **Narrow (<700).** The topbar carries ☰ again (remove the `!frameless`
   gate on `.menu-btn`), then the search trigger, then controls. Measured room
   at 360: `8 + 36 + 8 + 34 + 8 + 130 + 8 = 232 ≤ 360`; the drawer keeps the
   brand and its own ✕.
5. **States** (same strings as today, relocated):
   - `confirming` / `notClosed`: inline left of the controls at ≥700 px
     (`margin-left: auto` on the confirm, controls after it). Below 700 px it
     would not fit next to ☰ + search + controls: place it as an overlay bar
     `position: absolute; top: 44px; left: 8px; right: 8px; max-width:
     calc(100% - 16px); flex-wrap: wrap; white-space: normal; background:
     var(--panel); border: 1px solid var(--line); border-radius: 10px;
     padding: 8px 10px; z-index: 31;` with the same two buttons, same focus
     rules (`Keep running` focused on open, Escape cancels, focus returns to
     ✕). **Amended 2026-12-15:** the earlier draft only said `right: 8px` and
     no wrap; measured on #438 at the 360 px window floor that renders the
     confirm 396 px wide at `x=-54`, clipping the left of the sentence. The
     left anchor and wrap are required, not optional.
   - Maximized (Tauri only): Maximize becomes `aria-label="Restore"`, title
     "Restore", glyph two overlapping 9 px squares; state read from
     `getCurrentWindow().isMaximized()` and refreshed on resize. The pywebview
     path keeps "Maximize".
   - Fullscreen: unchanged from today.
6. **Focus order** (wide): search → header-slot controls → Minimize →
   Maximize → Close. The brand link precedes them in the sidebar. Focus rings
   use the existing token; the bar's opaque `--bg` is the backdrop.

## Acceptance checks

Run with the mock stack and `?window=preview`; geometry in frame coordinates.

1. No `.titlebar` node in the DOM; at 1280 the only band above the page is
   `.topbar` (`top 0`, `height 44`).
2. At `scrollY=300` the `.topbar` rect is still `top 0` and each of the three
   control rects is byte-identical to its `scrollY=0` rect.
3. At rest at 1280×800: `.sidebar` bottom = 800; `.side-status` bottom ≤ 800.
4. At 1280 `.sidebar .brand-text` width > 0 and the brand's top is ≤ 24 px
   from the window top.
5. Fresh load at 480×800 and 360×800: `.topbar .menu-btn` 34–36 px square
   opens the drawer; the last control's right edge is 8 px inside the topbar's
   right padding edge (past the scrollbar gutter when one is shown);
   `scrollWidth === clientWidth`.
6. Maximize toggles the label to "Restore" and back (Tauri).
7. While a download runs, ✕ opens the confirm, focus lands on "Keep running",
   Escape closes it and returns focus to ✕; the dismiss/retry watchdog paths
   are unchanged.
8. Press-drag on empty topbar background starts a window move; press-drag in
   the search field selects text; double-click on the search field does not
   toggle maximize.
