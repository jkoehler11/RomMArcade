# The window close control — states and copy

Scope: the `✕` in `frontend/src/components/layout/TitleBar.vue`. It is the only
close affordance when the shell draws its own titlebar (`window.frameless`) and
in kiosk fullscreen, so it is the quit control, not a decoration.

Measured against `origin/main` at `6131fa3`. The deadlock described below was
fixed in #384 (`4153e4c`, on `main` in `7351743`); the section stays because it
is the reason the state in §5 exists — an unpermitted close and a failed one
look the same from the page.

## What ships today

| step | code | what the user sees |
|---|---|---|
| press `✕` | `requestClose()` | — |
| a download is running | `confirming = true` | inline `alertdialog`, two buttons |
| otherwise | `run('close')` → `POST /api/window/close` | all three controls `disabled` for the request |
| response `{supported: true}` | `busy = ''` | **nothing**. The window may be gone, or not. |
| response `{supported: false}` | `busy = ''` | nothing; no sentence names the refusal |
| `window.controls === false` | guard in `requestClose`/`run` | `aria-disabled`, note `#no-window-note` |

Two gaps in that table, both user-visible:

1. **No "it did not close" state.** A resolved request is treated as success. If
   the window survives the request, the control returns to idle and the next
   press does the same thing again; the only signal is the absence of an effect.
2. **The confirm dialog has no keyboard contract.** `role="alertdialog"` with no
   `aria-modal`, no focus move onto "Keep running", no Escape handler. The `✕`
   it replaces is removed from the DOM while focused, so focus falls to the
   document and the next Tab starts from the top of the page.

## The defect behind the missing state (#377, measured)

`GeometrySaver` leaves `_timer` pointing at a timer that has already fired, so
`flush()` — called from `on_closing` on the GTK main loop — decides a write is
pending and calls `save()`, which reads `window.width/height/x/y`. pywebview's
GTK getters `glib.idle_add(...)` onto the main loop and block on a semaphore;
the main loop is the thread inside the `closing` handler. The handler never
returns, `Event.set()` never returns, `BrowserView.close_window()` never
reaches `self.window.destroy()`:

```
[Thread-27] Window.destroy: enter uid master
[Thread-27] gtk.destroy_window: scheduled None
[MainThread] BrowserView.close_window: enter
[MainThread] close_window: closing handlers ['on_closing']
[MainThread] Event.set: enter items 1 lock True
[MainThread] GeometrySaver.flush: timer <Timer(Thread-16, stopped daemon …)>
[MainThread] GeometrySaver.save: enter      ← never returns
```

Consequences that decide the UI spec:

- The page **freezes** as well as the window staying open: the main loop is
  blocked, so no repaint and no input. `/api/status` still answers because the
  HTTP server is its own thread, which is why the API close looked "200 OK".
- It fires for a **compositor close too** (`delete-event` → same `close_window`),
  and after any resize or move event has fired once — the startup resize is
  enough, measured in a headless Wayland seat.
- While the loop is blocked no state can render. The failure state below is for
  a shell that refuses cleanly; it cannot paper over the deadlock.

## States

| # | state | trigger | control | announcement |
|---|---|---|---|---|
| 1 | idle | — | enabled, `aria-label="Close"` | — |
| 2 | hover / focus | pointer over, or keyboard focus | close hover: `#c42b1c` fill, `#fff` glyph; `:focus-visible` ring | — |
| 3 | confirm | `downloads.busy` at press | `alertdialog` replaces the controls | `A download is still running. Close anyway?` — focus on **Keep running**; Esc = Keep running; focus returns to `✕` |
| 4 | pending | request in flight | disabled, `aria-busy="true"` | — |
| 5 | not-closed | request resolved `supported: true`, page still alive after 1500 ms | re-enabled, same label | `role="alert"`, inline in the titlebar, see copy; clears on the next press or after 8 s |
| 6 | unsupported | `controls === false` (browser, preview) | `aria-disabled="true"`, no request sent | `#no-window-note` (existing sentence) |

State 5 is the one to add. The watchdog must be a plain `setTimeout`; the title
strip is not a rAF surface.

## Copy (exact strings — do not paraphrase)

- State 3 question: `A download is still running. Close anyway?`
- State 3 buttons: `Keep running` · `Close anyway`
- State 5, framed window: `The window did not close. Try again, or close it from the system title bar.`
- State 5, kiosk / frameless: `The window did not close. Try again.`
- State 6 note (existing, unchanged): `Preview mode: the browser owns this window, so this control cannot act.`

## Acceptance checks

1. Press `✕` with nothing running → exactly one `POST /api/window/close`; the
   button is `disabled` with `aria-busy="true"` until the window is gone or the
   1500 ms watchdog fires.
2. If the page is still alive at 1500 ms, the button is enabled again, focus is
   still on it, and the state-5 sentence is rendered as `role="alert"`.
3. A second press while state 5 is shown sends the request again and clears the
   alert while pending.
4. With a download running, `✕` opens the dialog, focus is on `Keep running`,
   Esc dismisses it without sending a request, and focus returns to `✕`.
5. `controls === false`: no request is sent from any caller (the three buttons,
   the dialog's confirm, the double-click), and the note is in the DOM.
6. With the shell fixed, the window closes and state 5 is never painted.

Not a 0.21.3 gate row: this PR is docs only. Checks 1–6 belong to the TitleBar
change that implements state 5, and the build to run them on is the artifact
carrying #384 (`7351743`) — there the close works and the page survives long
enough to show the alert only when the shell refuses. Backend fix and gate row
stay in #373 / #377.
