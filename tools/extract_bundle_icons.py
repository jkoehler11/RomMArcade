"""Measure the 19 emulator icons taken from the BUILT bundle, not from sources.

Closes the gap QA flagged: `nameicon_contrast.py` reads `icons128/` (copies and
one-off rasterisations of `frontend/src/assets/emulators/*`), so it does not by
itself prove the numbers describe what the app ships.  This script starts from
`rommarcade/web/assets/`:

  1. parse the `id -> icon URL` map out of the built `EmulatorNameIcon-*.js`
     chunk (the app's own table: `/assets/<name>-<hash>.<ext>` for emitted
     files, `data:image/svg+xml,...` for the SVGs under Vite's inline limit);
  2. emitted files are read byte-for-byte from `rommarcade/web/assets/`;
  3. data-URI SVGs are URL-decoded and rasterised at 128x128 in headless
     Chrome (canvas `drawImage`, the same rasteriser the app's `<img>` uses);
  4. every icon is then measured by `nameicon_contrast.measure()` at 18px on
     the `#0f1829` panel and on the plate backgrounds.

Usage:
    python3 extract_bundle_icons.py <repo-root-or-web-dir> [--out DIR]
                                    [--write-json FILE] [--manifest FILE]

Exit code is non-zero if the map has fewer than 19 ids, if any referenced
asset is missing/empty, or if any icon yields no solid pixels at 18px.
`--manifest` writes `<sha256>  <id>.png` for the extracted 128px rasters so a
run on another machine can diff hashes instead of trusting pasted numbers.
"""
import argparse
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from nameicon_contrast import PANEL, PLATES, chip, contrast, measure  # noqa: E402

EXPECTED_IDS = 19


def find_web_dir(arg):
    for cand in (arg, os.path.join(arg, 'rommarcade', 'web'),
                 os.path.join(arg, 'web')):
        if os.path.isdir(os.path.join(cand, 'assets')):
            return cand
    sys.exit(f'no assets/ under {arg!r} (pass the repo root or rommarcade/web)')


def find_chunk(web):
    hits = glob.glob(os.path.join(web, 'assets', 'EmulatorNameIcon-*.js'))
    if len(hits) != 1:
        sys.exit(f'expected one EmulatorNameIcon-*.js chunk, found {hits}')
    return hits[0]


def parse_icon_map(chunk_path):
    """Return {id: url} from the `l={ares:`data:...`,...}` table in the chunk."""
    src = open(chunk_path, encoding='utf-8').read()
    # The icon table is the object literal carrying data: URIs / /assets paths.
    start = src.find('data:image/svg+xml')
    if start < 0:
        sys.exit(f'{chunk_path}: no data:image/svg+xml entry found')
    open_brace = src.rfind('{', 0, start)
    # walk to the matching close brace, skipping quoted strings
    i, depth, quote = open_brace, 0, None
    while i < len(src):
        ch = src[i]
        if quote:
            if ch == '\\':
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in '`\'"':
            quote = ch
        elif ch == '{':
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0:
                break
        i += 1
    body = src[open_brace + 1:i]
    entries = re.findall(r'([A-Za-z0-9_]+)\s*:\s*(`[^`]*`|\'[^\']*\'|"[^"]*")', body)
    icons = {}
    for key, lit in entries:
        val = lit[1:-1]
        if val.startswith('data:image/svg+xml') or val.startswith('/assets/'):
            icons[key] = val
    return icons


def find_chrome():
    env = os.environ.get('CHROME')
    cands = [env] if env else []
    cands += sorted(glob.glob('/opt/hermes/tools/chromium-*/chrome-linux64/chrome'))
    cands += [shutil.which('chromium'), shutil.which('google-chrome'),
              shutil.which('chromium-browser')]
    for c in cands:
        if c and os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    sys.exit('no headless Chrome found; set CHROME=/path/to/chrome')


RASTER_HTML = '''<!doctype html><meta charset="utf-8"><pre id="out"></pre>
<script>
const svgs = %s;
(async () => {
  const out = {};
  const size = 128;
  for (const [id, text] of Object.entries(svgs)) {
    const url = URL.createObjectURL(new Blob([text], {type: 'image/svg+xml'}));
    const img = new Image();
    await new Promise((res, rej) => { img.onload = res; img.onerror = rej; img.src = url; });
    const c = document.createElement('canvas');
    c.width = c.height = size;
    const g = c.getContext('2d');
    g.drawImage(img, 0, 0, size, size);
    out[id] = c.toDataURL('image/png');
    URL.revokeObjectURL(url);
  }
  document.getElementById('out').textContent = JSON.stringify(out);
})();
</script>'''


def rasterise_svgs(svgs, tmpdir):
    """{id: svg text} -> {id: PNG bytes} via headless Chrome canvas drawImage."""
    import base64
    # Chrome needs an absolute file:// URL; --out may be relative to the cwd.
    html = os.path.abspath(os.path.join(tmpdir, 'raster.html'))
    with open(html, 'w', encoding='utf-8') as f:
        f.write(RASTER_HTML % json.dumps(svgs))
    chrome = find_chrome()
    proc = subprocess.run(
        [chrome, '--headless', '--no-sandbox', '--disable-gpu',
         '--virtual-time-budget=8000', '--dump-dom', 'file://' + html],
        capture_output=True, text=True, timeout=120)
    m = re.search(r'<pre id="out">(.*?)</pre>', proc.stdout, re.S)
    if not m or not m.group(1):
        sys.exit(f'chrome rasterisation produced no output: {proc.stderr[-400:]}')
    data = json.loads(m.group(1).replace('&amp;', '&').replace('&lt;', '<')
                      .replace('&gt;', '>').replace('&quot;', '"'))
    return {k: base64.b64decode(v.split(',', 1)[1]) for k, v in data.items()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('path', help='repo root or rommarcade/web')
    ap.add_argument('--out', help='write the extracted 128px PNGs here')
    ap.add_argument('--write-json', help='write {id: {plain, plate.92, ...}} JSON')
    ap.add_argument('--manifest', help='write a sha256 manifest of the extracted PNGs')
    args = ap.parse_args()

    web = find_web_dir(args.path)
    chunk = find_chunk(web)
    icons = parse_icon_map(chunk)
    if len(icons) != EXPECTED_IDS:
        sys.exit(f'{chunk}: parsed {len(icons)} icon ids, expected '
                 f'{EXPECTED_IDS}: {sorted(icons)}')

    outdir = args.out or tempfile.mkdtemp(prefix='nameicon-bundle-')
    os.makedirs(outdir, exist_ok=True)

    svgs, files = {}, {}
    for i, url in icons.items():
        if url.startswith('data:'):
            svgs[i] = urllib.parse.unquote(url.split(',', 1)[1])
        else:
            p = os.path.join(web, url.lstrip('/'))
            if not os.path.isfile(p) or os.path.getsize(p) == 0:
                sys.exit(f'{i}: referenced asset {url} missing or empty at {p}')
            files[i] = p

    for i, p in files.items():
        src = p
        if p.endswith('.svg'):
            png = rasterise_svgs({i: open(p, encoding='utf-8').read()}, outdir)[i]
        else:
            png = open(p, 'rb').read()
        open(os.path.join(outdir, i + '.png'), 'wb').write(png)
    if svgs:
        for i, png in rasterise_svgs(svgs, outdir).items():
            open(os.path.join(outdir, i + '.png'), 'wb').write(png)

    bgs = {'plain': PANEL}
    for k, a in PLATES.items():
        bgs[k] = chip(a)
    for k, bg in bgs.items():
        if bg is not PANEL:
            print(f'{k} -> #{round(bg[0]):02x}{round(bg[1]):02x}{round(bg[2]):02x}'
                  f'  vs panel {contrast(bg, PANEL):.2f}:1')
    print(f'bundle: {chunk}')
    print(f'{"id":12s} {"kind":4s} ' + ' '.join(f'{k:>7s}' for k in bgs))
    result = {}
    for i in sorted(icons):
        p = os.path.join(outdir, i + '.png')
        kind = 'svg' if (i in svgs or files.get(i, '').endswith('.svg')) else 'png'
        vals = {}
        for k, bg in bgs.items():
            vals[k] = measure(p, bg)[0]
        result[i] = vals
        print(f'{i:12s} {kind:4s} ' + ' '.join(f'{vals[k]:7.2f}' for k in bgs))
    print(f'extracted -> {outdir}  ({len(icons)} icons)')
    if args.write_json:
        json.dump(result, open(args.write_json, 'w'), indent=1, sort_keys=True)
    if args.manifest:
        with open(args.manifest, 'w', encoding='utf-8') as f:
            for i in sorted(icons):
                p = os.path.join(outdir, i + '.png')
                digest = hashlib.sha256(open(p, 'rb').read()).hexdigest()
                f.write(f'{digest}  {i}.png\n')


if __name__ == '__main__':
    main()
