"""The payload floor gate is in the workflow, on both Linux legs.

`audit/RELEASE.md` row 11 stopped being a description and became a gate, and a
gate that lives only in a workflow file can be dropped by an edit nobody
notices: the tests below read the workflow and assert the wiring that makes the
row true.

Two details are load-bearing and each has cost somebody a wrong number:

* `--arch` is per leg.  Every payload carries a core for the other CPU, so an
  unfiltered scan of the aarch64 AppImage reads its x86-64 `libemulibrary.so`
  and reports 2.38 for a payload that is 2.35 (#168).
* the subject is the built AppImage, not the source tree.  A scan of the
  checkout measures whatever native cores are committed, not what ships.
"""

from __future__ import annotations

import os
import re
import unittest
from pathlib import Path

WORKFLOW = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    ".github",
    "workflows",
    "desktop.yml",
)


def workflow() -> str:
    with open(WORKFLOW, encoding="utf-8") as handle:
        return handle.read()


def gate_step(text: str) -> str:
    """The body of the step that runs the floor gate, from its name to the next step."""
    start = text.find("- name: The payload's glibc floor")
    if start < 0:
        raise AssertionError("desktop.yml has no 'The payload's glibc floor' step")
    following = text.find("\n      - name:", start + 1)
    return text[start:following if following > 0 else len(text)]


class GateIsWired(unittest.TestCase):
    def test_both_linux_legs_declare_their_own_architecture(self) -> None:
        text = workflow()
        self.assertRegex(text, r"- os: ubuntu-22\.04\n(?:.*\n)*?\s+elfarch: x86_64")
        self.assertRegex(text, r"- os: ubuntu-22\.04-arm\n(?:.*\n)*?\s+elfarch: aarch64")

    def test_the_gate_runs_on_the_built_appimage(self) -> None:
        step = gate_step(workflow())
        self.assertIn("dist/*.AppImage", step, "the gate must measure the artifact it ships")
        self.assertIn("--appimage-extract", step)
        self.assertIn("packaging/ci/elf_floor.py", step)

    def test_each_leg_passes_its_own_arch(self) -> None:
        step = gate_step(workflow())
        self.assertIn('--arch "${{ matrix.elfarch }}"', step)

    def test_the_ceiling_is_the_one_row_11_states(self) -> None:
        step = gate_step(workflow())
        self.assertIn("--max-above 2.35", step)

    def test_a_failed_measurement_is_a_failed_job(self) -> None:
        """Exit 1 is over the ceiling and exit 2 is nothing measured; neither
        may be swallowed, which is what `|| true` or `continue-on-error` does."""
        step = gate_step(workflow())
        self.assertNotIn("|| true", step)
        self.assertNotIn("continue-on-error", step)
        self.assertNotRegex(step, r"(?m)^\s+if:.*always\(\)")


if __name__ == "__main__":
    unittest.main()

class WindowsInstallDispatchTests(unittest.TestCase):
    """Row 4's dispatch cannot produce a false red about its own default (#234).

    `expect-version` defaulted to the previous release, so a dispatch by run id
    compared a correct installer to a two-release-old number and reddened the
    harness.  The input has no default now, `validate` names it, and the row's
    command passes it.
    """

    ROOT = Path(__file__).resolve().parents[1]

    def _workflow(self) -> str:
        return (self.ROOT / ".github" / "workflows" / "windows-install.yml").read_text()

    def test_expect_version_has_no_default(self):
        block = self._workflow().split("expect-version:", 1)[1].split("control-tag:", 1)[0]
        # The comment explaining why there is no default mentions the word;
        # only a YAML key at the input's indentation counts.
        self.assertNotRegex(block, r"(?m)^\s{8}default:",
                            "a default here is a stale version that reds a correct installer")

    def test_validate_names_the_missing_input(self):
        source = self._workflow()
        self.assertIn("expect-version is empty", source)
        self.assertIn("there is deliberately no default", source)

    def test_the_row_command_passes_it(self):
        row = (self.ROOT / "audit" / "RELEASE.md").read_text()
        command = [line for line in row.splitlines() if "windows-install.yml -f run-id=" in line]
        self.assertTrue(command, "row 4's dispatch command is missing")
        for line in command:
            self.assertIn("-f expect-version=", line, "the documented invocation must pass the version")
