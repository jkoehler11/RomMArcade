"""Reproducible 18px emulator-name-icon contrast table for RomMArcade.

Recipe (matches @ux's published numbers on the shipped PNG icons within 0.08):
  1. source raster = 128x128 RGBA, one PNG per bundled icon in icons128/
     (the ten SVG icons were rasterised once in headless Chrome via
     <img src=svg> -> canvas 128x128, the same rasteriser the app's <img> uses)
  2. composite the glyph over the target background at 128px
  3. LANCZOS downscale to 18x18 (RGB plane + alpha plane separately)
  4. select pixels whose downsampled alpha >= 200 ("solid glyph pixels")
  5. per-pixel WCAG 2.x contrast against the background; report the median.

It raises if an icon yields no solid pixels, so a blank/0-byte render fails
loudly instead of silently dropping a row.
"""
import argparse, os, sys
from PIL import Image

PANEL = (0x0f, 0x18, 0x29)
WHITE = (244, 248, 252)
PLATES = {'plate.92': 0.92, 'plate.85': 0.85, 'plate.18': 0.18,
          'plate.100': 1.0}
HERE = os.path.dirname(os.path.abspath(__file__))
ICONS = os.path.join(HERE, 'icons128')
SVG_IDS = {'xemu', 'rpcs3', 'azahar', 'retroarch', 'shadps5', 'snes9x',
           'vita3k', 'desmume', 'ares', 'melonds'}


def srgb_lin(c):
    c = c / 255.0
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def lum(rgb):
    r, g, b = rgb
    return 0.2126 * srgb_lin(r) + 0.7152 * srgb_lin(g) + 0.0722 * srgb_lin(b)


def contrast(a, b):
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def over(fg, a, bg):
    return tuple(fg[i] * a + bg[i] * (1 - a) for i in range(3))


def chip(alpha, panel=PANEL):
    return tuple(alpha * c + (1 - alpha) * p for c, p in zip(WHITE, panel))


def median(xs):
    xs = sorted(xs)
    n = len(xs)
    return xs[n // 2] if n % 2 else 0.5 * (xs[n // 2 - 1] + xs[n // 2])


def measure(path, bg, size=18, athr=200):
    im = Image.open(path).convert('RGBA')
    if im.size != (128, 128):
        im = im.resize((128, 128), Image.LANCZOS)
    w, h = im.size
    base = Image.new('RGB', (w, h))
    bp, sp = base.load(), im.load()
    for y in range(h):
        for x in range(w):
            R, G, B, A = sp[x, y]
            bp[x, y] = tuple(round(v) for v in over((R, G, B), A / 255.0, bg))
    br = base.resize((size, size), Image.LANCZOS)
    ar = im.split()[3].resize((size, size), Image.LANCZOS)
    px, ap = br.load(), ar.load()
    vals = [contrast(px[x, y], bg)
            for y in range(size) for x in range(size) if ap[x, y] >= athr]
    if not vals:
        raise RuntimeError(f'{path}: no solid glyph pixels at {size}px '
                           f'(blank or 0-byte render)')
    return median(vals), len(vals)


def table():
    ids = sorted(f[:-4] for f in os.listdir(ICONS) if f.endswith('.png'))
    if len(ids) != 19:
        print(f'WARNING: {len(ids)} icons in {ICONS}, expected 19', file=sys.stderr)
    bgs = {'plain': PANEL}
    for k, a in PLATES.items():
        bgs[k] = chip(a)
    for k, bg in bgs.items():
        if bg is not PANEL:
            print(f'{k} -> #{round(bg[0]):02x}{round(bg[1]):02x}{round(bg[2]):02x}'
                  f'  vs panel {contrast(bg, PANEL):.2f}:1')
    print(f'{"id":12s} {"src":4s} ' + ' '.join(f'{k:>7s}' for k in bgs))
    rows = []
    for i in ids:
        p = os.path.join(ICONS, i + '.png')
        vals = [measure(p, bgs[k])[0] for k in bgs]
        rows.append((i, vals))
        print(f'{i:12s} {"svg" if i in SVG_IDS else "png":4s} '
              + ' '.join(f'{v:7.2f}' for v in vals))
    return rows


def parse_table(text):
    rows = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[1] in ('png', 'svg'):
            rows[parts[0]] = tuple(float(x) for x in parts[2:])
    return rows


def check_against(rows, path, tol):
    want = parse_table(open(path, encoding='utf-8').read())
    got = {i: tuple(v) for i, v in rows}
    bad = []
    for i in sorted(set(got) | set(want)):
        a, b = got.get(i), want.get(i)
        if a is None or b is None or len(a) != len(b) or \
                any(abs(x - y) > tol for x, y in zip(a, b)):
            bad.append((i, a, b))
    if bad:
        for i, a, b in bad:
            print(f'{i}: computed {a} != {path} {b}', file=sys.stderr)
        sys.exit(f'{len(bad)} row(s) outside {tol} of {path}')


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', metavar='TABLE',
                    help='compare rows against a saved table, exit non-zero on drift')
    ap.add_argument('--tol', type=float, default=0.02,
                    help='allowed absolute difference for --check (default 0.02)')
    args = ap.parse_args()
    rows = table()
    if args.check:
        check_against(rows, args.check, args.tol)
