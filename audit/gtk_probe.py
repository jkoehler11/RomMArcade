"""Open a RomMArcade URL in WebKitGTK at an exact viewport size and report the
shell's measurements from inside that engine.

    python3 gtk_probe.py <width> <height> <url>

Prints one line: READY <json>.  Then holds the window for 20s so a screenshot
can be taken from outside, then quits.  WebKitGTK is the engine the Linux
AppImage ships; Chromium numbers do not earn that row.
"""
import json
import sys

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("WebKit2", "4.1")
from gi.repository import GLib, Gtk, WebKit2  # noqa: E402

WIDTH = int(sys.argv[1])
HEIGHT = int(sys.argv[2])
URL = sys.argv[3]
OUT = sys.argv[4] if len(sys.argv) > 4 else ""

# The status bar eats viewport height in the packaged window; here the webview
# IS the viewport, so the numbers are about layout, not chrome accounting.
JS = r"""
JSON.stringify({
  innerWidth: innerWidth,
  innerHeight: innerHeight,
  title: (document.querySelector('.game-title') || {}).textContent || null,
  ua: navigator.userAgent,
  bar: (() => {
    const b = document.querySelector('.topbar');
    if (!b) return null;
    const r = b.getBoundingClientRect();
    return {
      width: Math.round(r.width),
      scroll: b.scrollWidth,
      client: b.clientWidth,
      over: b.scrollWidth - b.clientWidth,
      clipped: [...b.children]
        .filter((el) => { const x = el.getBoundingClientRect(); return x.width > 0 && x.right > r.right + 1; })
        .map((el) => (el.className || '').split(' ').pop())
    };
  })(),
  doc: { scroll: document.documentElement.scrollWidth, client: document.documentElement.clientWidth },
  tabs: (() => {
    const t = document.querySelector('.game-tabs');
    if (!t) return null;
    const r = t.getBoundingClientRect();
    return { top: Math.round(r.top), below: Math.round(innerHeight - (r.top + r.height)) };
  })()
})
"""


def main():
    win = Gtk.Window(title="rommarcade-gtk-probe")
    win.set_default_size(WIDTH, HEIGHT)
    view = WebKit2.WebView()
    view.set_size_request(WIDTH, HEIGHT)
    win.add(view)
    win.show_all()
    win.resize(WIDTH, HEIGHT)

    state = {"printed": False}

    def report(view_, result, _user):
        if state["printed"]:
            return
        state["printed"] = True
        try:
            js = view_.run_javascript_finish(result)
            raw = js.get_js_value().to_string()
            # WebKit wraps a JSON string in JSON quotes; unwrap then re-emit.
            payload = json.loads(raw) if raw.startswith('"') else raw
            print("READY " + (payload if isinstance(payload, str) else json.dumps(payload)), flush=True)
        except Exception as exc:  # noqa: BLE001
            print("ERROR " + repr(exc), flush=True)
        GLib.timeout_add_seconds(20, Gtk.main_quit)

    def snap(view_, result, _user):
        # Render the webview itself, not the screen: on a Wayland desktop a
        # screen grab proves which window was on top, not what WebKit drew.
        try:
            surface = view_.get_snapshot_finish(result)
            if OUT:
                surface.write_to_png(OUT)
                print("SNAP " + OUT, flush=True)
        except Exception as exc:  # noqa: BLE001
            print("SNAP-ERROR " + repr(exc), flush=True)

    def measure():
        view.run_javascript(JS, None, report, None)
        try:
            view.get_snapshot(WebKit2.SnapshotRegion.VISIBLE, WebKit2.SnapshotOptions.NONE, None, snap, None)
        except Exception as exc:  # noqa: BLE001
            print("SNAP-ERROR " + repr(exc), flush=True)
        return False

    def on_load(view_, event):
        if event == WebKit2.LoadEvent.FINISHED:
            # Boot overlay + first status/api round trip before measuring.
            GLib.timeout_add_seconds(6, measure)
        return False

    view.connect("load-changed", on_load)
    view.load_uri(URL)
    GLib.timeout_add_seconds(45, Gtk.main_quit)
    Gtk.main()


if __name__ == "__main__":
    main()
