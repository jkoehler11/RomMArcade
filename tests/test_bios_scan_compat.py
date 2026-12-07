"""The BIOS summary against a catalogue that predates `scan_bios(extra_dirs=...)`.

This app asks `emulibrary.core.bios.scan_bios` for a platform's BIOS list and,
on a RetroArch platform, passes the folders RetroArch's own config names.  A
catalogue older than the one this code was written against has no `extra_dirs`
parameter: the call raised TypeError, the caller caught it and answered with an
empty summary, and every platform whose BIOS needs that scan lost its list and
its platform-page button.  Both shapes have to work.

The scanner is replaced in `sys.modules` rather than on an installed package, so
the two signatures are what this test pins and nothing else is required.
"""

from __future__ import annotations

import os
import sys
import types
import unittest
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rommarcade.emulibrary import EmuLibraryService  # noqa: E402

GROUP = {
    "required": True,
    "missing": [],
    "files": [{"name": "gba_bios.bin", "required": True, "status": "valid", "found": {}}],
}
EXTRA_DIR = "/opt/retroarch/system"


def service(extras=(EXTRA_DIR,)):
    """An adapter with the four things `bios()` reads, and no catalogue file."""
    adapter = object.__new__(EmuLibraryService)
    adapter.log = lambda _message: None
    adapter._catalog = SimpleNamespace(
        emulators={"retroarch": SimpleNamespace(id="retroarch")},
        find_emulator=lambda _name: None,
    )
    adapter._platform_id = lambda value: "gba"  # noqa: ARG005 - mirrors the real signature set
    adapter._env = lambda: object()
    adapter._retroarch_config_dirs = lambda key: list(extras)  # noqa: ARG005
    return adapter


class ScanSignature(unittest.TestCase):
    def run_bios(self, scanner, extras=(EXTRA_DIR,)):
        """`bios()` with the given scanner installed as `emulibrary.core.bios`."""
        modules = {}
        for name in ("emulibrary", "emulibrary.core", "emulibrary.core.bios"):
            modules[name] = types.ModuleType(name)
        modules["emulibrary.core.bios"].scan_bios = scanner
        saved = {name: sys.modules.get(name) for name in modules}
        sys.modules.update(modules)
        try:
            return service(extras).bios("gba", "retroarch")
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module

    def test_a_scanner_without_extra_dirs_still_answers(self):
        calls = {}

        def scanner(catalog, platform_id, env, emulator_id=None):
            calls["emulator_id"] = emulator_id
            return {"groups": [GROUP]}

        result = self.run_bios(scanner)
        self.assertEqual(calls["emulator_id"], "retroarch")
        self.assertEqual(len(result["groups"]), 1)
        self.assertTrue(result["platform_known"])

    def test_a_scanner_with_extra_dirs_receives_them(self):
        calls = {}

        def scanner(catalog, platform_id, env, emulator_id=None, extra_dirs=None):
            calls["extra_dirs"] = extra_dirs
            return {"groups": [GROUP]}

        self.run_bios(scanner)
        self.assertEqual(calls["extra_dirs"], [EXTRA_DIR])

    def test_a_scanner_with_extra_dirs_is_not_given_an_empty_list(self):
        calls = {}

        def scanner(catalog, platform_id, env, emulator_id=None, extra_dirs=None):
            calls["extra_dirs"] = extra_dirs
            return {"groups": [GROUP]}

        self.run_bios(scanner, extras=())
        self.assertIsNone(calls["extra_dirs"])


if __name__ == "__main__":
    unittest.main()
