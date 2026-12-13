#!/usr/bin/env python3
"""Click the what's-new card's dismiss control over CDP and read the page either side.

    dom_dismiss.py <remote-debugging-port> <page-url>

`--dump-dom` cannot click, so the one interaction a person has with that card
was never asserted on either platform. This drives a headless Chrome that is
already running with `--remote-debugging-port` and prints one JSON object:

    {"card_before": 1, "card_after": 0, "view_children_before": 9,
     "view_children_after": 8, "view_children_delta": -1,
     "game_cards_before": 56, "game_cards_after": 56,
     "active_after": "BODY", "ok": true}

`ok` is true only when the card was there, the click removed it, `.view` lost
exactly that one child and kept its grid, and the page is still drawn. The card
is itself a direct child of `.view`, so "the page is unchanged" is a delta of
-1 with an unchanged `.game-card` count, not a delta of 0 — the issue that
asked for this row said "unchanged" and the DOM disagrees.

`active_after` is reported, never asserted here: after `Got it` the dismissed
node is unmounted, so a build without the focus fix (#343/#344) parks focus on
`<body>` and a build with it does not. The caller knows which release it is
judging and asserts accordingly.
"""
from __future__ import annotations

import asyncio
import json
import sys
import urllib.request

READ = r"""(() => {
  const wn = document.querySelector('.whats-new');
  const view = document.querySelector('.view');
  const a = document.activeElement;
  return {
    card: wn ? 1 : 0,
    view_children: view ? view.childElementCount : -1,
    game_cards: document.querySelectorAll('.game-card').length,
    heading: wn ? ((wn.querySelector('strong') || {}).textContent || '') : '',
    active: a ? (a.tagName + (a.className ? '.' + String(a.className).split(' ')[0] : '')) : '',
  };
})()"""

CLICK = r"""(() => {
  const b = document.querySelector('.whats-new .btn');
  if (!b) return 'no button';
  b.click();
  return 'clicked';
})()"""


async def main() -> int:
    if len(sys.argv) < 3:
        print("usage: dom_dismiss.py <debug-port> <page-url>", file=sys.stderr)
        return 2
    port, url = sys.argv[1], sys.argv[2]

    import websockets

    ws_url = ""
    for _ in range(60):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=3) as fh:
                targets = json.load(fh)
        except Exception:
            targets = []
        pages = [t for t in targets if t.get("type") == "page" and url.split("#")[0] in (t.get("url") or "")]
        if pages:
            ws_url = pages[0]["webSocketDebuggerUrl"]
            break
        await asyncio.sleep(1)
    if not ws_url:
        print(json.dumps({"ok": False, "error": f"no page target for {url} on {port}"}))
        return 1

    counter = 0

    async def evaluate(ws, expression):
        nonlocal counter
        counter += 1
        await ws.send(json.dumps({"id": counter, "method": "Runtime.evaluate",
                                  "params": {"expression": expression,
                                             "returnByValue": True,
                                             "awaitPromise": True}}))
        while True:
            msg = json.loads(await ws.recv())
            if msg.get("id") == counter:
                return (msg.get("result", {}).get("result") or {}).get("value")

    async with websockets.connect(ws_url, max_size=8 * 1024 * 1024) as ws:
        await ws.send(json.dumps({"id": 100000, "method": "Runtime.enable"}))
        # A working page paints in stages: the card can be up while the grid is
        # still empty, and a reader that stops at "card is there" clicks into a
        # half-drawn page and then reports the empty grid as the dismiss's
        # fault. Sampled on a hosted runner: card 1, `.view` 2 children,
        # `.game-card` 0 at the moment of the first read. So wait for the grid
        # too, and for two consecutive reads that agree before touching it.
        before = None
        last = None
        previous = None
        for _ in range(90):
            value = await evaluate(ws, READ)
            if value:
                last = value
                painted = (value.get("card") == 1 and (value.get("game_cards") or 0) > 0
                           and (value.get("view_children") or 0) > 1)
                if painted and previous and previous.get("game_cards") == value.get("game_cards") \
                        and previous.get("view_children") == value.get("view_children"):
                    before = value
                    break
                previous = value if painted else None
            await asyncio.sleep(1)
        if not before:
            print(json.dumps({"ok": False,
                              "error": "the page never finished painting (card and grid together)",
                              "last_read": last}))
            return 1

        clicked = await evaluate(ws, CLICK)
        if clicked != "clicked":
            print(json.dumps({"ok": False, "error": clicked, "card_before": before["card"]}))
            return 1

        after = None
        for _ in range(30):
            value = await evaluate(ws, READ)
            if value and value.get("card") == 0:
                after = value
                break
            await asyncio.sleep(1)
        if not after:
            print(json.dumps({"ok": False, "error": "the card survived the dismiss click",
                              "card_before": before["card"]}))
            return 1

        out = {
            "card_before": before["card"],
            "card_after": after["card"],
            "view_children_before": before["view_children"],
            "view_children_after": after["view_children"],
            "view_children_delta": after["view_children"] - before["view_children"],
            "game_cards_before": before["game_cards"],
            "game_cards_after": after["game_cards"],
            "active_after": after["active"],
            "heading": before["heading"],
        }
        # The card is itself a direct child of `.view`, so dismissing it removes
        # exactly one child; what must not move is the grid. The focus half is
        # reported and judged by the caller, because a release that predates
        # the focus fix cannot be failed for not having it.
        out["ok"] = (out["card_before"] == 1 and out["card_after"] == 0
                     and out["view_children_delta"] == -1
                     and out["view_children_after"] >= 1
                     and out["game_cards_before"] > 0
                     and out["game_cards_after"] == out["game_cards_before"])
        print(json.dumps(out))
        return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
