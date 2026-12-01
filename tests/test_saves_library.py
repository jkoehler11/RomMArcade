"""Save sync on the EmuLibrary provider.

The EmuDeck engine matched a game's save by name stem inside one folder. EmuLibrary
names saves the way each emulator does — a RetroArch stem, a Dreamcast product code,
a PSP disc id, a 3DS title id — so these tests pin the two rules that replace it:
the stem match, and an explicit binding for everything the name cannot decide.
"""

from __future__ import annotations

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rommarcade.saves import SaveSyncService, build_library_save_context


def artifact(save_id, filename, rom_key, *, emulator="retroarch", kind="save", is_dir=False,
             path_prefix="/saves", size=8192, title_id=None):
    return {
        "id": save_id,
        "emulator": emulator,
        "emulator_name": emulator.title(),
        "kind": kind,
        "format": "sram" if kind == "save" else "vmu",
        "rom_key": rom_key,
        "filename": filename,
        "path": f"{path_prefix}/{filename}",
        "relative_path": filename,
        "is_dir": is_dir,
        "size_bytes": size,
        "title_id": title_id,
        "sha256": None,
    }


ROM = {
    "id": 168,
    "name": "1942",
    "fs_name_no_ext": "1942 (Japan, USA)",
    "platform_fs_slug": "nes",
    "file_name": "1942 (Japan, USA).zip",
}


class StemMatchTests(unittest.TestCase):
    def test_only_this_games_save_is_taken(self):
        artifacts = [
            artifact("a", "1942 (Japan, USA).srm", "1942 (Japan, USA)"),
            artifact("b", "Contra (USA).srm", "Contra (USA)"),
        ]
        context = build_library_save_context(ROM, artifacts)
        self.assertEqual([save.name for save in context.saves], ["1942 (Japan, USA).srm"])
        self.assertEqual(context.provider, "emulibrary")
        self.assertTrue(context.supported, context.reason)
        self.assertEqual([item["id"] for item in context.bindable], ["b"])

    def test_the_slot_follows_the_extension(self):
        artifacts = [artifact("a", "1942 (Japan, USA).srm", "1942 (Japan, USA)")]
        context = build_library_save_context(ROM, artifacts, slot="autosave")
        self.assertEqual(context.saves[0].slot, "autosave")

    def test_a_sidecar_extension_gets_its_own_slot(self):
        artifacts = [
            artifact("a", "1942 (Japan, USA).srm", "1942 (Japan, USA)"),
            artifact("b", "1942 (Japan, USA).rtc", "1942 (Japan, USA)"),
        ]
        context = build_library_save_context(ROM, artifacts)
        slots = {save.name: save.slot for save in context.saves}
        self.assertEqual(slots["1942 (Japan, USA).srm"], "autosave")
        self.assertNotEqual(slots["1942 (Japan, USA).rtc"], "autosave")


class SharedFolderTests(unittest.TestCase):
    """One directory, many platforms: a file there cannot be offered as bindable."""

    def test_a_shared_folder_save_is_matched_by_name_but_never_offered(self):
        """RetroArch's one saves directory carries every system's files."""
        artifacts = [
            artifact("this", "1942 (Japan, USA).srm", "1942 (Japan, USA)"),
            artifact("other", "Contra (USA).srm", "Contra (USA)"),
        ]
        for item in artifacts:
            item["platform_scope"] = "shared"
        context = build_library_save_context(ROM, artifacts)
        self.assertEqual([save.name for save in context.saves], ["1942 (Japan, USA).srm"],
                         "the name still says whose save this is")
        self.assertEqual(context.bindable, [],
                         "but a file in a shared folder is never offered as a binding: it "
                         "would list the NES saves under Dreamcast")

    def test_a_narrow_folder_is_offered(self):
        artifacts = [artifact("vmu", "T40301N_00_vmu_save_A1.bin", "T40301N", emulator="flycast")]
        artifacts[0]["platform_scope"] = "specific"
        rom = {"id": 9, "name": "Sonic Adventure", "platform_fs_slug": "dreamcast",
               "file_name": "Sonic Adventure.chd", "fs_name_no_ext": "Sonic Adventure"}
        context = build_library_save_context(rom, artifacts)
        self.assertEqual([item["id"] for item in context.bindable], ["vmu"])


class BindingTests(unittest.TestCase):
    """A name cannot decide a VMU or a disc id, so the operator says which one it is."""

    def test_a_binding_wins_over_the_name(self):
        artifacts = [
            artifact("vmu", "T40301N_00_vmu_save_A1.bin", "T40301N_00_vmu_save_A1",
                     emulator="flycast", kind="save"),
            artifact("other", "MK-51035_vmu_save_A1.bin", "MK-51035_vmu_save_A1", emulator="flycast"),
        ]
        rom = {"id": 7, "name": "Sonic Adventure", "platform_fs_slug": "dreamcast",
               "file_name": "Sonic Adventure.chd", "fs_name_no_ext": "Sonic Adventure"}
        context = build_library_save_context(rom, artifacts, binding=["vmu"])
        self.assertEqual([save.name for save in context.saves], ["T40301N_00_vmu_save_A1.bin"])
        self.assertEqual([item["id"] for item in context.bindable], ["other"])

    def test_nothing_matches_so_nothing_is_guessed(self):
        artifacts = [artifact("vmu", "T40301N_00_vmu_save_A1.bin", "T40301N_00_vmu_save_A1",
                              emulator="flycast")]
        rom = {"id": 8, "name": "Crazy Taxi", "platform_fs_slug": "dreamcast",
               "file_name": "Crazy Taxi.chd", "fs_name_no_ext": "Crazy Taxi"}
        context = build_library_save_context(rom, artifacts)
        self.assertEqual(context.saves, [])
        self.assertTrue(context.supported, "a folder exists and can be bound")
        self.assertEqual([item["id"] for item in context.bindable], ["vmu"])

    def test_a_platform_with_no_saves_at_all_says_so(self):
        context = build_library_save_context(ROM, [])
        self.assertEqual(context.saves, [])
        self.assertFalse(context.supported)
        self.assertIn("no save folder", context.reason.lower())


class ServiceTests(unittest.TestCase):
    """The EmuDeck rule must not be applied to a catalogue that knows the paths."""

    def setUp(self):
        self.service = SaveSyncService(config=_Config(), log=lambda message: None)

    def test_emudeck_rules_still_apply_to_emudeck(self):
        reason = self.service.unsupported({"launcher": "flycast"})
        self.assertTrue(reason, "EmuDeck keeps its own unsupported list")

    def test_the_library_provider_has_no_emudeck_rule(self):
        self.service.library = object()
        self.service.library_active = lambda: True
        self.assertEqual(self.service.unsupported({"launcher": "flycast"}), "")

    def test_the_context_comes_from_the_library_when_it_is_active(self):
        class Stub:
            def context(self, rom, slot):
                from rommarcade.saves import SaveContext

                return SaveContext(kind="library", root="/saves", stem="1942", provider="emulibrary")

        self.service.library = Stub()
        self.service.library_active = lambda: True
        context = self.service.save_context("server", ROM, {"launcher": "retroarch"}, "", "autosave")
        self.assertEqual(context.provider, "emulibrary")
        self.assertEqual(context.root, "/saves")


class BindRouteTests(unittest.TestCase):
    """The route writes a binding, drops the caches, and answers with the new state."""

    def _server(self):
        from rommarcade.server import App

        calls = {"changed": [], "saves": 0}

        class Library:
            def __init__(self):
                self.invalidated = 0

            def artifacts(self, platform):
                return [{"id": "a"}, {"id": "b"}]

            def invalidate(self):
                self.invalidated += 1

        class Stub:
            bind_rom_saves = App.bind_rom_saves
            log = lambda self, message: None

            def __init__(self):
                self.config = _Config()
                self.library = Library()

                class Sync:
                    library = self.library

                self.save_sync = Sync()

            def rom_detail(self, rom_id):
                return {"id": rom_id, "platform_fs_slug": "dreamcast"}

            def rom_saves(self, rom_id):
                calls["saves"] += 1
                return {"rom_id": rom_id, "local": ["bound: " + ",".join(
                    calls.get("ids") or [])]}

            def _saves_changed(self, rom_id=None):
                calls["changed"].append(rom_id)

        stub = Stub()
        return stub, calls

    def test_bind_writes_the_binding_and_forgets_the_cached_answer(self):
        stub, calls = self._server()
        payload = stub.bind_rom_saves(404, {"artifacts": ["a"]})
        self.assertEqual(stub.config.bound, (404, ["a"]))
        self.assertEqual(calls["changed"], [404],
                         "a bind must not be hidden by the 15 s panel cache")
        self.assertEqual(stub.library.invalidated, 1)
        self.assertIn("local", payload)

    def test_an_unknown_save_id_is_refused(self):
        from rommarcade.server import HttpError

        stub, _calls = self._server()
        with self.assertRaises(HttpError):
            stub.bind_rom_saves(404, {"artifacts": ["nope"]})


class BindingStoreTests(unittest.TestCase):
    """`update()` merges, so unbinding needs its own write path."""

    def setUp(self):
        import tempfile

        from rommarcade.config import ConfigStore

        self.store = ConfigStore(os.path.join(tempfile.mkdtemp(), "config.json"))

    def test_bind_then_unbind_leaves_nothing_behind(self):
        self.store.set_save_bindings(404, ["sv1_a"])
        self.assertEqual(self.store.get()["save_sync"]["bindings"], {"404": ["sv1_a"]})
        self.store.set_save_bindings(404, [])
        self.assertEqual(self.store.get()["save_sync"]["bindings"], {},
                         "an empty binding must remove the entry, not merge to nothing")

    def test_another_games_binding_survives(self):
        self.store.set_save_bindings(404, ["sv1_a"])
        self.store.set_save_bindings(405, ["sv1_b"])
        self.store.set_save_bindings(404, [])
        self.assertEqual(self.store.get()["save_sync"]["bindings"], {"405": ["sv1_b"]})

    def test_it_survives_a_reload(self):
        from rommarcade.config import ConfigStore

        self.store.set_save_bindings(404, ["sv1_a"])
        again = ConfigStore(self.store._path)
        self.assertEqual(again.get()["save_sync"]["bindings"], {"404": ["sv1_a"]})


class _Config:
    def __init__(self):
        self.last = {}

    def get(self):
        return {"save_sync": {}}

    def update(self, payload):
        self.last = payload

    def set_save_bindings(self, rom_id, ids):
        self.bound = (int(rom_id), list(ids))


if __name__ == "__main__":
    unittest.main()
