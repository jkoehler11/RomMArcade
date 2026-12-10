"""#50: the Node that builds and tests the UI must satisfy the floor we declare.

`frontend/package.json` asks for `>=22.12.0`; the workflow pinned 20.  On that
runner `npm ci` warns `EBADENGINE` on every install, and a failing vitest run
dies in the reporter (`Map.groupBy is not a function`) instead of printing the
assertion, so the first red PR after a tag is unreadable.

This test is the guard rather than a comment in the YAML: pin an unsupported
Node again and the suite says so, with the numbers, before a release depends on
it.
"""

from __future__ import annotations

import json
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACKAGE = os.path.join(ROOT, "frontend", "package.json")
WORKFLOWS = os.path.join(ROOT, ".github", "workflows")


def _version(text: str) -> tuple[int, int, int]:
    parts = [int(part) for part in re.findall(r"\d+", text)[:3]]
    parts += [0] * (3 - len(parts))
    return (parts[0], parts[1], parts[2])


def _floor(engines: str) -> tuple[int, int, int] | None:
    match = re.search(r">=\s*(\d+(?:\.\d+)*)", engines or "")
    return _version(match.group(1)) if match else None


def _pins() -> list[tuple[str, str]]:
    """(file, pinned version) for every `node-version:` in the workflows."""
    found: list[tuple[str, str]] = []
    for name in sorted(os.listdir(WORKFLOWS)):
        if not name.endswith((".yml", ".yaml")):
            continue
        with open(os.path.join(WORKFLOWS, name), encoding="utf-8") as handle:
            for line in handle:
                match = re.match(r"\s*node-version:\s*[\"']?([0-9][0-9.]*)[\"']?\s*$", line)
                if match:
                    found.append((name, match.group(1)))
    return found


class NodeFloor(unittest.TestCase):
    def setUp(self) -> None:
        with open(PACKAGE, encoding="utf-8") as handle:
            engines = json.load(handle).get("engines", {}).get("node", "")
        self.engines = engines
        self.floor = _floor(engines)
        if self.floor is None:
            self.skipTest(f"no minimum Node declared in frontend/package.json ({engines!r})")

    def test_every_workflow_pins_a_supported_node(self) -> None:
        pins = _pins()
        self.assertTrue(pins, "no node-version found in .github/workflows — has the file moved?")
        for name, pin in pins:
            self.assertGreaterEqual(
                _version(pin),
                self.floor,
                f"{name} pins node {pin}, but frontend/package.json requires {self.engines}. "
                "On an older Node `npm ci` warns EBADENGINE and vitest's failure reporter raises "
                "`Map.groupBy is not a function` instead of printing the assertion (#50).",
            )


if __name__ == "__main__":
    unittest.main()
