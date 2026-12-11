# Evidence

Every image here is a claim about a specific build. These files make the claim checkable.

## The sidecar rule (mandatory)

Any screenshot offered as a gate row carries a sidecar JSON beside it, or it is not evidence:

```json
{"file": "...", "binary": "...", "binary_sha256": "...", "version": "0.19.0",
 "pid": 1234, "port": 8894, "captured": "2026-12-09T22:31Z",
 "method": "nested kwin / CDP / get_snapshot", "size": "990x640"}
```

`version` must come from the running process (`/api/status`), not from the filename, the release page, or the
folder it was copied from. The workstation has a second RomMArcade installed (0.18.9 at the time of 0.19.0)
with the same window title; `spectacle -a` captured it and the numbers looked perfect. Only `ss -ltnp` plus
`/api/status` caught it. A sidecar would have caught it before anyone looked.

## What is here

| path | what it is | engine | build |
|---|---|---|---|
| `webkitgtk-1000.png`, `-1280.png` | **before** W1-min: header overflow, search field clipped at 1000 | WebKitGTK 4.1 (very narrow, 990 client) | `0.18.10` tree at `5e35d6f` |
| `w1min-1000.png`, `-1920.png` | **after** W1-min: header complete, status pills icon-only at the floor | **WebKitGTK 4.1** via `audit/gtk_probe.py` | `0.18.10` tree + W1-min |
| `art-1000/1280/1920.png` | the published 0.19.0 artifact's own bundle, rendered at 990/1270/1910 client | WebKitGTK via `gtk_probe.py` against the AppImage's own service | `v0.19.0` AppImage `dab4fecb…` |
| `appimage/win-1000/1280/1920.png` | the published artifact in its **pywebview GTK window**, in a nested compositor | WebKitGTK in pywebview | `v0.19.0` AppImage `dab4fecb…` (`appimage/provenance.json`) |
| `Q11/` | boot cases: 503, 8 s delay, hang; before and after the deadline | Chromium | `ui/declutter` |
| `about-up-to-date-990.png` | Settings → About, **up to date** on the current release: the version line names `0.20.2 (e1e82c0)` on both sides, chip `UP TO DATE`, no install button and no install sentence. The *after* of the pair whose *before* is `about-build-stamp-1000.png` | Chromium (CDP device metrics) | `0.20.2` tree `03bba22`; the bundle is the released one by `audit/RELEASE.md` post-tag row 7. The sidecar's third row is a **DOM read of the facts panel**, which sits below the fold in the PNG and is labelled as such (`about-up-to-date-990.json`) |

## Two captures that are history, not stale

Both were flagged as needing regeneration when the build stamp came back. Neither is wrong, and
regenerating either would erase a record:

- **`about-build-stamp-1000.png`** (sidecar `build-stamp-1000.json`) documents **#62's defect**: a
  stamped `0.19.0` build shown a green `UP TO DATE`, because the updater compared versions and not
  builds. It is the *before* of that fix. `about-up-to-date-990.png` is the after.
- **`Q-70/about-update-card-1440.png`** photographs an error state in which the answered version
  (`0.19.0`) differs from the running one (`0.19.1`). The build stamp is **correctly absent** there:
  `UpdateCard` only prints `status.build` when the card's version equals the running one. Its claim is
  the chip and the banner, both of which it still makes.
| `about-rebuild-990.png` | the About card's **rebuild** state — the only card a 0.20.0 machine could be in after the second build of 0.20.0 — with the state note under the version line and the primary action 30 px above the fold | Chromium at 990x640, scroll 0, against `dev/mock_stack.py --updates rebuild --build aaae71d` | `0.20.0 (aaae71d)` on tree `03bba22`; card source and bundle unchanged at `1f1df12` |

The `art-*` and `appimage/*` rows are the same binary; the first is the bundle measured, the second is the
window photographed. The before/after pair for B1 in **Chromium** is `w1min-*`-adjacent and lives in
`audit/shots/` (untracked by design, ~3 MB).

## The two AppImage sets, and the rebuild rule

`appimage/provenance.json` carries both sets: `bundle_render` (`art-*`, client-exact `get_snapshot()`) and
`window` (`win-*`, the pywebview window in a nested compositor), under one `artifact_sha256`.

That sha pins the **published `v0.19.0` asset** (`dab4fecb…`). It did not transfer from rc2 (`f5f6be0a…`):
PyInstaller and AppImage embed timestamps, so the rebuild differs, and every image here was re-captured from
the published binary rather than reused. `superseded` in `provenance.json` records the rc2 sha and the reason.

Before claiming an AppImage row for a *different* build:

```bash
audit/evidence/appimage/verify_artifact.sh <downloaded-final-AppImage>
```

`OK` means the pixels belong to that binary; `MISMATCH` means they belong to rc2 and the row needs one fresh
capture (`capture_window.sh` + `gtk_probe.py`, about five minutes). A filename is not provenance.

## Reproducing

- Chromium numbers: `audit/measure.js` against `dev/mock_stack.py`.
- WebKitGTK numbers: `audit/gtk_probe.py <w> <h> <url> <out.png>` on a machine with a Wayland session.
- The packaged window: `audit/evidence/appimage/provenance.json` records the exact command and why the
  capture had to happen in a nested compositor.
