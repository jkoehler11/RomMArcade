#!/usr/bin/env python3
"""Count what a rendered page actually holds, from a dumped DOM.

    dom_counts.py <dump.html> [<dump2.html>] --chunk <assets/app-xxxx.js>

Prints one JSON object: game-card count, the number of direct element children
of `.view`, the loaded `assets/app-*.js`, and (with two dumps) whether the two
agree.  Exits 1 when the two dumps disagree, because one snapshot of a page
that paints in stages is the reading that reported a working build as blank.
"""
from __future__ import annotations

import json
import re
import sys
from html.parser import HTMLParser

TAG_RE = re.compile(r"<[^>]+>")
ENTITIES = {"&amp;": "&", "&lt;": "<", "&gt;": ">", "&quot;": '"', "&#39;": "'",
            "&apos;": "'", "&nbsp;": " "}


def _text(html: str) -> str:
    plain = TAG_RE.sub(" ", html)
    for entity, char in ENTITIES.items():
        plain = plain.replace(entity, char)
    return " ".join(plain.split())


def card_facts(html: str) -> dict:
    """What the what's-new card says, and whether the page is the cabinet.

    A cabinet screen is also `0` game cards, so a control row that only counts
    cards passes on a page that has nothing to do with the defect. These are
    the facts that decide which screen was measured.
    """
    facts = {"present": False, "heading": None, "items": [], "href": None,
             "kiosk": bool(re.search(r'class="kiosk[\s"]', html))}
    idx = html.find('class="whats-new')
    if idx == -1:
        return facts
    end = html.find("</section>", idx)
    seg = html[idx:end if end != -1 else len(html)]
    facts["present"] = True
    m = re.search(r"<strong[^>]*>(.*?)</strong>", seg, re.S)
    if m:
        facts["heading"] = _text(m.group(1))
    facts["items"] = [_text(item) for item in re.findall(r"<li[^>]*>(.*?)</li>", seg, re.S)]
    for anchor in re.findall(r"<a\b[^>]*>", seg):
        if "wn-link" not in anchor:
            continue
        href = re.search(r'href="([^"]*)"', anchor)
        if href:
            facts["href"] = href.group(1)
            break
    return facts


VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link",
        "meta", "param", "source", "track", "wbr"}


class Counts(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[str] = []
        self.game_cards = 0
        self.view_depth: int | None = None
        self.view_children = 0
        self.view_found = False
        self.card = False
        self.app: str | None = None
        self.view_index: int | None = None
        self.view_closed = False

    def handle_starttag(self, tag, attrs):
        d = dict(attrs)
        classes = (d.get("class") or "").split()
        src = d.get("src") or ""
        if tag == "script" and "/assets/app-" in src:
            self.app = src
        if "game-card" in classes:
            self.game_cards += 1
        if "whats-new" in classes:
            self.card = True
        if not self.view_found and "view" in classes:
            self.view_found = True
            self.view_depth = len(self.stack)
        elif (self.view_found and not self.view_closed
              and self.view_depth is not None
              and len(self.stack) == self.view_depth + 1):
            self.view_children += 1
        if tag not in VOID:
            self.stack.append(tag)
            if self.view_found and self.view_index is None:
                self.view_index = len(self.stack)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        # Stop counting at the close of the element that owns `.view`: the shell
        # keeps laying out siblings after it, and they sit at the same stack
        # depth (the jukebox bar's eight <path> elements were counted as route
        # children before this).
        if (not self.view_closed and self.view_index is not None
                and len(self.stack) == self.view_index and self.stack[-1] == tag):
            self.view_closed = True
        if self.stack and self.stack[-1] == tag:
            self.stack.pop()
        elif tag in self.stack:
            while self.stack and self.stack.pop() != tag:
                pass


def read(path: str) -> Counts:
    c = Counts()
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        c.feed(fh.read())
    return c


def main() -> int:
    args = sys.argv[1:]
    chunk = ""
    if "--chunk" in args:
        i = args.index("--chunk")
        chunk = args[i + 1]
        del args[i:i + 2]
    want_card = "--card" in args
    if want_card:
        del args[args.index("--card")]
    dumps = args
    out: dict = {"dumps": []}
    for path in dumps:
        c = read(path)
        entry = {"file": path, "game_cards": c.game_cards,
                 "view_children": c.view_children, "card": c.card,
                 "view_found": c.view_found, "app": c.app}
        if want_card:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                entry["card_facts"] = card_facts(fh.read())
        out["dumps"].append(entry)

    if len(dumps) > 1:
        a, b = out["dumps"][0], out["dumps"][1]
        out["stable"] = (a["game_cards"] == b["game_cards"]
                         and a["view_children"] == b["view_children"])
        out["app_stable"] = a["app"] == b["app"]
    if chunk:
        out["chunk_expected"] = chunk
        out["chunk_matches"] = bool(out["dumps"]) and all(
            (d["app"] or "").endswith(chunk) for d in out["dumps"])
    print(json.dumps(out, indent=1))
    if out.get("stable") is False:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
