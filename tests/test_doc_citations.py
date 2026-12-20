"""The files the docs name exist (#207).

Not a markdown checker: only paths in backticks that start with one of this
repository's folders, with or without a line number, and `make`-style globs.
`docs/rewrite-parity.md` and `audit/` describe trees that are gone.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FOLDERS = "src-tauri|frontend|rommarcade|packaging|tests|dev|tools|docs|audit|plugin|\\.github"
CITED = re.compile(rf"`((?:{FOLDERS})/[\w./*-]+?)(?::(\d+))?`")
#: Made by a build, so not in the repository.
BUILT = ("src-tauri/target/", "src-tauri/gen/", "frontend/node_modules/")


def stale(text: str, root: Path = ROOT) -> list[str]:
    """Every citation in `text` that names nothing."""
    out = []
    for path, line in CITED.findall(text):
        if path.startswith(BUILT):
            continue
        found = sorted(root.glob(path.rstrip("/")))
        if not found:
            out.append(path)
        elif line and len(found[0].read_text(encoding="utf-8").splitlines()) < int(line):
            out.append(f"{path}:{line}")
    return out


class DocCitations(unittest.TestCase):
    def test_every_file_the_docs_name_exists(self) -> None:
        docs = [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))]
        self.assertGreater(len(docs), 5)
        for doc in docs:
            if doc.name == "rewrite-parity.md":
                continue
            with self.subTest(doc=doc.name):
                self.assertEqual(stale(doc.read_text(encoding="utf-8")), [])

    def test_a_stale_citation_is_named(self) -> None:
        text = "`tests/gone.py`, `README.md`, `docs/kiosk.md:999999`, `docs/kiosk.md:1`, `tests/*.py`"
        self.assertEqual(stale(text), ["tests/gone.py", "docs/kiosk.md:999999"])


if __name__ == "__main__":
    unittest.main()
