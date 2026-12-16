# Name-icon 18px contrast harness

Measurements behind the emulator-name-icon plate rule in #483: which emulator
icons need the light `.92` plate to stay legible at 18px on the dark panel, and
which ones only work unplated. Two scripts and one fixed set of 128px rasters:

| file | what it does |
|---|---|
| `nameicon_contrast.py` | source-side table from `icons128/` (the 19 bundled icons) |
| `extract_bundle_icons.py` | same table from a built `rommarcade/web` bundle, reading the app's own `id -> icon URL` map out of the `EmulatorNameIcon-*.js` chunk |
| `icons128/` | 128x128 RGBA rasters: 9 PNGs copied from `frontend/src/assets/emulators/`, 10 SVG icons rasterised in headless Chrome canvas |
| `table.txt` | expected output of `nameicon_contrast.py` |
| `baseline-bb6837e.json` | expected `extract_bundle_icons.py --write-json` output for the `bb6837e` bundle (the shipped `.18` state) |

Only dependency is Pillow (plus Chrome/Chromium for the SVG icons; the
extractor also accepts `CHROME=/path/to/chrome`).

## Commands

From the repo root:

    python3 tools/nameicon_contrast.py
    python3 tools/nameicon_contrast.py --check tools/table.txt
    python3 tools/extract_bundle_icons.py . --out /tmp/bundle-png \
        --write-json bundle.json --manifest bundle-sha256.txt

`--check` compares the computed numbers against a saved table and exits
non-zero if any row is missing or drifts by more than `--tol` (default 0.02).

`extract_bundle_icons.py` exits non-zero if the chunk's `id -> URL` map has
fewer than 19 ids, a referenced asset is missing or empty, or any icon yields
no solid glyph pixels at 18px. `nameicon_contrast.py` raises on a blank render
the same way, so a 0-byte raster fails loudly instead of dropping a row.

The `checks` workflow runs the source table (diffed against `table.txt`) and,
when the tree contains a bundled `EmulatorNameIcon-*.js` chunk, the extractor
with `--write-json` and `--manifest`, uploading both as the `nameicon-bundle`
artifact. A run on another machine diffs its own JSON/manifest against the
artifact instead of trusting pasted numbers.

## Recipe (pinned)

1. 128x128 RGBA source. PNG icons are copied verbatim from
   `frontend/src/assets/emulators/*.png`. The 10 SVG icons (`ares azahar
   desmume melonds retroarch rpcs3 shadps5 snes9x vita3k xemu`) are rasterised
   in headless Chrome: load the SVG through an `<img>`/Blob URL, `drawImage`
   into a 128x128 canvas, export PNG - the same rasteriser the app's `<img>`
   uses. Four of those SVGs are Vite-inlined as `data:image/svg+xml` URIs in
   the built chunk; the extractor URL-decodes them before rasterising.
2. Composite the glyph over the target background at 128px.
3. LANCZOS downscale to 18x18 (RGB and alpha planes separately).
4. Solid glyph pixel = downsampled alpha >= 200.
5. Per-pixel WCAG 2.x contrast ratio against the background; report the median.

The plain column on solid PNG marks matches resize-first compositing within
0.1; composite-first is used uniformly so the plate and hairline ring are
measured the way the browser paints them. Verified against the original
hand-run numbers: plain xenia 2.43 (2.45), mgba 1.84 (1.85), pcsx2 4.64
(4.64), flycast 3.04 (3.08); plate .92 5.44/7.43/3.44/4.95
(5.52/7.44/3.44/4.95); plate .85 4.63/6.39/2.88/4.24 (4.62/6.40/2.88/4.25).

Plate colours (the plate is `rgba(244,248,252,.92)` over `#0f1829`): .92 ->
`#e2e6eb` (14.16:1 vs `--panel`, 13.22 vs `--panel-2`, 11.86 vs `--panel-3`),
.85 -> `#d2d6dc` (12.19:1 vs `--panel`), .18 -> `#38404f` (1.71:1 - the
shipped state, which lifts mid-tone glyphs toward the plate and makes them
worse).

## Adopted rule (#483, 7 ids)

`PLATE_IDS = xenia, mgba, flycast, xemu, retroarch, snes9x, desmume`

A plated id must reach >= 4.5:1 at 18px and improve by >= +1.0 over unplated.
All seven pass (lowest plated: flycast 4.95; gains: xemu 1.37 -> 10.20,
retroarch 1.41 -> 9.95, desmume 2.57 -> 5.49, snes9x 2.03 -> 5.12, mgba 1.84 ->
7.43, xenia 2.43 -> 5.44, flycast 3.04 -> 4.95).

- `rpcs3` (3.49 -> 4.15) and `shadps5` (3.35 -> 4.29) fail the +1.0 gain: stay
  unplated (tracked in #490).
- `pcsx2` (4.64 -> 3.44), `vita3k` (4.90 -> 3.03) and `melonds` (5.12 -> 2.89)
  are hurt by the plate: stay unplated.
- Bright marks stay unplated on the dark panel: azahar 14.16 vs 1.23, ares
  12.89 vs 1.09, ppsspp 9.31 vs 1.61, dolphin 7.80 vs 1.75, mame 6.38 vs 2.21,
  duckstation 6.24 vs 2.25, cemu 6.18 vs 2.29.
