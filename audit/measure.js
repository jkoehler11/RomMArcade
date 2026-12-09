/* RomMArcade — layout probe.
 *
 * Paste into the DevTools console of a running app (or call from CDP) and it
 * measures the shell and the tab strip at every width we gate on, across the
 * routes that carry chrome.  Zero dependencies, works in Chromium and WebKit.
 *
 *   await __measure()                       // default widths + fixture routes
 *   await __measure({ widths:[1000] })      // narrow the run
 *   copy(__lastRun)                         // the JSON, for the bug report
 *
 * Why iframes: a 1000px-wide iframe is a 1000px-wide *viewport* — media queries
 * and clamp() resolve against it — so the probe can test seven widths in one
 * window without resizing anything or touching window.open.
 *
 * The point is the numbers, not the pictures: `barOverflow > 0` or
 * `docOverflow > 0` at a gated width is a failure that a screenshot would hide.
 */
(() => {
  const BASE = location.origin + location.pathname;
  // Routes that carry the app chrome. A route that is missing here is a route
  // nobody measured — add it rather than assuming it inherits.
  const ROUTES = [
    ['/', 'library'],
    ['/platforms', 'platforms'],
    ['/installed', 'installed'],
    ['/collections', 'collections'],
    ['/jukebox', 'jukebox'],
    ['/emulators', 'emulators'],
    ['/settings', 'settings'],
    ['/game/134', 'game'],
  ];
  // 1920 is the maximised first paint on a 27" display; 1000x640 is
  // desktop.py's min_size; 760 is where the nav currently disappears.
  const WIDTHS = [1920, 1440, 1366, 1280, 1000, 860, 760];
  const HEIGHT = 640;      // min_size height: the worst vertical case
  const SETTLE = 750;

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  function measureDoc(win, route, width) {
    const doc = win.document;
    const bar = doc.querySelector('.topbar');
    const nav = doc.querySelector('.topnav');
    const tabs = doc.querySelector('.game-tabs');
    const title = doc.querySelector('.game-title, h1');
    const out = {
      width,
      route,
      title: title ? title.textContent.trim() : '',
      // horizontal integrity
      barScroll: bar ? bar.scrollWidth : null,
      barClient: bar ? bar.clientWidth : null,
      barOverflow: bar ? bar.scrollWidth - bar.clientWidth : null,
      clippedInBar: 0,
      docScroll: doc.documentElement.scrollWidth,
      docClient: doc.documentElement.clientWidth,
      docOverflow: doc.documentElement.scrollWidth - doc.documentElement.clientWidth,
      // the narrow-width nav question
      navDisplay: nav ? win.getComputedStyle(nav).display : 'absent',
      // vertical integrity of the game page
      tabTop: null,
      tabBelowFold: null,
      // hierarchy: how many things claim to be primary
      primaryButtons: doc.querySelectorAll('.btn.primary').length,
      // states
      skeletons: doc.querySelectorAll('.skel, .skeleton').length,
    };
    if (bar) {
      const br = bar.getBoundingClientRect();
      out.clippedInBar = [...bar.querySelectorAll('*')].filter((el) => {
        const r = el.getBoundingClientRect();
        return r.width > 0 && r.right > br.right + 1;
      }).length;
    }
    // Boot overlay: v-show keeps .topbar in the DOM with display:none, so a
    // zero-width bar means "measured too early", not "fits". Never let that
    // become a pass.
    out.barVisible = bar ? bar.getBoundingClientRect().width > 4 : false;
    if (bar && !out.barVisible) out.error = 'not booted';
    if (tabs) {
      const tr = tabs.getBoundingClientRect();
      out.tabTop = Math.round(tr.top);
      out.contentBelowTabs = Math.round(HEIGHT - (tr.top + tr.height));
      // B3's real test: a tab strip at the bottom edge with nothing under it.
      out.tabBelowFold = out.contentBelowTabs < 120;
    }
    return out;
  }

  async function waitFor(win, route) {
    const started = Date.now();
    while (Date.now() - started < 6000) {
      const doc = win.document;
      const bar = doc.querySelector('.topbar');
      const ready = bar && bar.getBoundingClientRect().width > 4 && doc.querySelector('.view');
      const settled = !doc.querySelector('.skel, .skeleton');
      if (ready && settled) return true;
      await sleep(120);
    }
    return false;
  }

  async function __measure(opts = {}) {
    const widths = opts.widths || WIDTHS;
    const routes = opts.routes || ROUTES;
    const rows = [];
    const host = document.createElement('div');
    host.id = '__measure_host';
    host.style.cssText = 'position:fixed;inset:0;z-index:2147483647;background:#05060b;overflow:auto;padding:0';
    document.documentElement.appendChild(host);

    for (const width of widths) {
      const frame = document.createElement('iframe');
      frame.style.cssText = `width:${width}px;height:${HEIGHT}px;border:0;display:block;background:#070910`;
      host.appendChild(frame);
      frame.src = BASE + '#/';
      await new Promise((r) => (frame.onload = r));
      await waitFor(frame.contentWindow, '/');
      for (const [route] of routes) {
        frame.contentWindow.location.hash = '#' + route;
        await sleep(SETTLE);
        await waitFor(frame.contentWindow, route);
        try {
          rows.push(measureDoc(frame.contentWindow, route, width));
        } catch (err) {
          rows.push({ width, route, error: String(err) });
        }
      }
      frame.remove();
    }
    host.remove();

    // ---- verdict, so a human does not have to eyeball 56 rows ----
    const fails = rows.filter((r) => r.error || r.barOverflow > 0 || r.docOverflow > 0 || r.tabBelowFold);
    const summary = {
      gatedWidths: widths,
      rows: rows.length,
      failing: fails.length,
      byRule: {
        barOverflow: rows.filter((r) => r.barOverflow > 0).map((r) => `${r.route}@${r.width}`),
        docOverflow: rows.filter((r) => r.docOverflow > 0).map((r) => `${r.route}@${r.width}`),
        tabBelowFold: rows.filter((r) => r.tabBelowFold).map((r) => `${r.route}@${r.width}`),
        notBooted: rows.filter((r) => !r.barVisible).map((r) => `${r.route}@${r.width}`),
        navHidden: rows.filter((r) => r.navDisplay === 'none').map((r) => `${r.route}@${r.width}`),
      },
      // The fixture pin: /game/134 must stay the same game or tabTop stops
      // meaning anything across runs.
      fixture: rows.filter((r) => r.route === '/game/134').map((r) => `${r.width}:${r.title}`),
    };
    console.log(JSON.stringify(summary, null, 1));
    console.table(rows.map((r) => ({
      w: r.width, route: r.route, barOver: r.barOverflow, docOver: r.docOverflow,
      clipped: r.clippedInBar, nav: r.navDisplay, tabTop: r.tabTop, belowTabs: r.contentBelowTabs,
      primaries: r.primaryButtons,
    })));
    window.__lastRun = { summary, rows };
    return summary;
  }

  window.__measure = __measure;
  return 'layout probe ready — run: await __measure()';
})();
