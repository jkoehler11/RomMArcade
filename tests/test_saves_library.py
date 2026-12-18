"""Save sync on the EmuLibrary provider.

The old folder-shape engine matched a game's save by name stem inside one folder. EmuLibrary
names saves the way each emulator does — a RetroArch stem, a Dreamcast product code,
a PSP disc id, a 3DS title id — so these tests pin the two rules that replace it:
the stem match, and an explicit binding for everything the name cannot decide.
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rommarcade.saves import SaveSyncService, SyncState, build_library_save_context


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


class SwitchTitleTests(unittest.TestCase):
    def test_a_title_id_in_the_dump_name_pairs_the_ryujinx_save(self):
        rom = {
            "id": 220,
            "name": "Captain Toad: Treasure Tracker",
            "file_name": "Captain Toad_ Treasure Tracker v0 (01009BF0072D4000) (BASE).nsp",
            "platform_fs_slug": "switch",
            "platform_slug": "switch",
        }
        artifact = {
            "id": "sv1_switch",
            "emulator": "ryujinx",
            "emulator_name": "Ryujinx",
            "kind": "save",
            "format": "switch-title-save",
            "rom_key": "01009BF0072D4000",
            "filename": "01009BF0072D4000",
            "path": "/home/james/.config/Ryujinx/bis/user/save/0000000000000001/0",
            "relative_path": "0000000000000001/0",
            "is_dir": True,
            "size_bytes": 4096,
            "title_id": "01009BF0072D4000",
            "sha256": None,
        }
        context = build_library_save_context(rom, [artifact])
        self.assertEqual(len(context.saves), 1)
        self.assertEqual(context.saves[0].path, artifact["path"])
        self.assertEqual(context.title_id, "01009BF0072D4000")
        self.assertTrue(context.supported, context.reason)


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

    def test_a_configured_location_outranks_the_catalogue_folder(self):
        # PCSX2's MemoryCards folder can be missing until PCSX2 or the app
        # creates it; the catalogue's native folder exists but PCSX2 never
        # reads it.
        rom = {"id": 191, "name": "Romance of the Three Kingdoms XI",
               "platform_fs_slug": "ps2",
               "file_name": "Romance of the Three Kingdoms XI (USA) (En,Zh).chd",
               "fs_name_no_ext": "Romance of the Three Kingdoms XI (USA) (En,Zh)"}
        locations = [
            {"id": "pcsx2-memcards-native", "path": "/home/james/.config/PCSX2",
             "exists": True, "scope": "card"},
            {"id": "pcsx2-memcards-configured", "configured": True,
             "path": "/home/james/Emulation/saves/pcsx2/saves",
             "exists": False, "scope": "card"},
        ]
        context = build_library_save_context(rom, [], locations=locations)
        self.assertEqual(context.root, "/home/james/Emulation/saves/pcsx2/saves")
        self.assertTrue(context.supported)


SONIC = {"id": 416, "name": "Sonic Adventure", "platform_fs_slug": "dreamcast",
         "file_name": "Sonic Adventure (USA) (En,Ja,Fr,De,Es) (Rev A)",
         "fs_name_no_ext": "Sonic Adventure (USA) (En,Ja,Fr,De,Es) (Rev A)"}


def vmus():
    return [
        artifact("sonic", "T40301N_00_vmu_save_A1.bin", "T40301N_00_vmu_save_A1", emulator="flycast"),
        artifact("other", "MK-51035_vmu_save_A1.bin", "MK-51035_vmu_save_A1", emulator="flycast"),
    ]


def vmu_image(name: str, first_line: str, second_line: str) -> bytes:
    """A 128 KB card holding one save file, described the way a VMU describes it.

    Flycast keeps the directory in block 253 and the file's description in the
    first 32 bytes of its first block: two 16-character lines, the second of which
    is the game's own name.
    """
    data = bytearray(512 * 256)
    entry = bytearray(32)
    entry[0] = 0x33
    entry[2:4] = (40).to_bytes(2, "little")
    entry[4:16] = name.encode("ascii")[:12].ljust(12, b"\x00")
    data[253 * 512:253 * 512 + 32] = entry
    data[40 * 512:40 * 512 + 32] = (
        first_line.encode("ascii")[:16].ljust(16) + second_line.encode("ascii")[:16].ljust(16)
    )
    return bytes(data)


class VmuCardTests(unittest.TestCase):
    """A per-game VMU names its game inside the card, not in its file name."""

    def card(self, *args):
        path = os.path.join(tempfile.mkdtemp(), "card.bin")
        with open(path, "wb") as handle:
            handle.write(vmu_image(*args) if args else b"\x00" * (512 * 256))
        return path

    def test_it_reads_the_game_name_and_the_file_name(self):
        from rommarcade.saves import vmu_contents

        info = vmu_contents(self.card("SONIC2___S01", "MAIN FILE       ", "SONIC ADVENTURE "))
        self.assertEqual(info["title"], "SONIC ADVENTURE")
        self.assertEqual(info["files"], ["SONIC2___S01"])
        self.assertEqual(info["titles"], ["MAIN FILE", "SONIC ADVENTURE"])

    def test_a_card_with_no_save_says_nothing(self):
        from rommarcade.saves import vmu_contents

        self.assertEqual(vmu_contents(self.card()), {})

    def test_a_card_that_is_not_there_says_nothing(self):
        from rommarcade.saves import vmu_contents

        self.assertEqual(vmu_contents("/nonexistent/card.bin"), {})


class LocalHashTests(unittest.TestCase):
    """Every comparison against RomM is on its MD5 `content_hash`."""

    def test_a_library_save_is_hashed_the_way_the_server_hashes_it(self):
        import hashlib

        path = os.path.join(tempfile.mkdtemp(), "MK-51117_vmu_save_A1.bin")
        body = b"VMU" * 500
        with open(path, "wb") as handle:
            handle.write(body)
        item = artifact("vmu", "MK-51117_vmu_save_A1.bin", "MK-51117", emulator="flycast")
        item["path"] = path
        # What the catalogue reports is SHA-256; the sync must use the MD5 RomM stores.
        item["sha256"] = hashlib.sha256(body).hexdigest()
        from rommarcade.saves import _artifact_local_save

        save = _artifact_local_save(item, "autosave")
        self.assertEqual(save.hash, hashlib.md5(body, usedforsecurity=False).hexdigest())
        self.assertEqual(save.extra["sha256"], hashlib.sha256(body).hexdigest())


class AttributionTests(unittest.TestCase):
    """Whose VMU is whose: the server says, another game's claim says no."""

    def test_the_vmu_romm_holds_for_this_game_is_this_games(self):
        context = build_library_save_context(
            SONIC, vmus(), server_names=["T40301N_00_vmu_save_A1.bin"],
        )
        self.assertEqual([save.name for save in context.saves], ["T40301N_00_vmu_save_A1.bin"])
        self.assertEqual([item["id"] for item in context.bindable], ["other"],
                         "the rest of the folder is not this game's to show")

    def test_a_save_another_game_claimed_is_not_offered_here(self):
        context = build_library_save_context(SONIC, vmus(), claimed=["other"])
        self.assertEqual([item["id"] for item in context.bindable], ["sonic"])
        self.assertEqual(context.saves, [], "a different game's VMU never becomes this one's")

    def test_the_server_name_wins_over_nothing_else_matching(self):
        """Crazy Taxi has no server save, so no VMU in the folder is claimed for it."""
        rom = {"id": 404, "name": "Crazy Taxi", "platform_fs_slug": "dreamcast",
               "file_name": "Crazy Taxi (USA).chd", "fs_name_no_ext": "Crazy Taxi (USA)"}
        context = build_library_save_context(rom, vmus(), server_names=[])
        self.assertEqual(context.saves, [])
        self.assertEqual(len(context.bindable), 2)

    def test_an_unclaimed_save_carries_what_it_says_and_when_it_changed(self):
        """The picker needs the card's own game name and its date, not just a code."""
        card = os.path.join(tempfile.mkdtemp(), "MK-51035_vmu_save_A1.bin")
        with open(card, "wb") as handle:
            handle.write(vmu_image("CRAZYTAXI_DC", "Crazy Taxi Data ", "CRAZY TAXI      "))
        items = vmus()
        items[1]["path"] = card
        items[1]["filename"] = os.path.basename(card)
        items[1]["format"] = "vmu"
        items[1]["mtime"] = "2026-12-01T09:08:00Z"
        context = build_library_save_context(SONIC, items)
        row = next(item for item in context.bindable if item["id"] == "other")
        self.assertEqual(row["title"], "CRAZY TAXI")
        self.assertEqual(row["files"], ["CRAZYTAXI_DC"])
        self.assertEqual(row["mtime"], "2026-12-01T09:08:00Z")


class LearnedSaveTests(unittest.TestCase):
    """The file the emulator wrote while the game ran is that game's save."""

    ROM = SONIC

    def setUp(self):
        self.service = SaveSyncService(config=_Config(), log=lambda message: None)
        self.state_dir = tempfile.mkdtemp()
        self.service.state = SyncState(os.path.join(self.state_dir, "state.json"))

    def library(self, artifacts):
        class Library:
            def __init__(self, items):
                self.items = list(items)
                self.bound = None
                self.invalidated = 0

            def invalidate(self):
                self.invalidated += 1

            def artifacts(self, platform):
                return list(self.items)

            def bindings(self, rom_id):
                return []

            def claimed_elsewhere(self, rom_id):
                return set()

            def bind(self, rom_id, ids):
                self.bound = (int(rom_id), list(ids))

        library = Library(artifacts)
        self.service.library = library
        self.service.library_active = lambda: True
        return library

    def test_only_the_file_that_changed_while_playing_is_claimed(self):
        untouched = artifact("other", "MK-51035_vmu_save_A1.bin", "MK-51035_vmu_save_A1",
                             emulator="flycast")
        untouched["mtime"] = "2026-11-01T10:00:00Z"
        wrote = artifact("sonic", "T40301N_00_vmu_save_A1.bin", "T40301N_00_vmu_save_A1",
                         emulator="flycast")
        wrote["mtime"] = "2026-11-01T10:00:00Z"
        library = self.library([untouched])

        self.service._remember_saves(self.ROM)
        wrote["mtime"] = "2026-12-01T18:30:00Z"
        library.items = [untouched, wrote]
        learned = self.service._learn_saves(self.ROM)

        self.assertEqual(learned, ["sonic"])
        self.assertEqual(library.bound, (416, ["sonic"]),
                         "the game now owns the VMU it wrote, and only that one")

    def test_without_a_baseline_nothing_is_claimed(self):
        library = self.library(vmus())
        self.assertEqual(self.service._learn_saves(self.ROM), [])
        self.assertIsNone(library.bound,
                          "an unclaimed VMU that was already there is someone else's")

    def test_a_save_bound_to_another_game_is_never_taken(self):
        wrote = artifact("other", "MK-51035_vmu_save_A1.bin", "MK-51035_vmu_save_A1", emulator="flycast")
        library = self.library([])
        self.service._remember_saves(self.ROM)
        library.items = [wrote]

        class Claiming(type(library)):
            def claimed_elsewhere(self, rom_id):
                return {"other"}

        claiming = Claiming([wrote])
        self.service.library = claiming
        self.assertEqual(self.service._learn_saves(self.ROM), [])
        self.assertIsNone(claiming.bound)


class DownloadNamingTests(unittest.TestCase):
    """A restore has to land on the name the emulator reads, not the ROM's name."""

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.service = SaveSyncService(config=_Config(), log=lambda message: None)
        self.service.state = SyncState(os.path.join(tempfile.mkdtemp(), "state.json"))

    def client(self, body):
        class Response:
            headers = {"Content-Type": "application/octet-stream"}

            def read(self, _size=None):
                return body

            def close(self):
                pass

        class Client:
            def open_save_content(self, save_id, device_id=None, optimistic=False):
                return Response()

        return Client()

    def test_a_vmu_is_restored_under_its_own_name(self):
        item = {"do": "download", "slot": "autosave",
                "op": {"save_id": 5, "file_name": "T40301N_00_vmu_save_A1.bin",
                       "server_content_hash": "abc"}}
        self.service._download(self.client(b"VMU" * 100), "server", 416, item, {},
                               self.root, "Sonic Adventure (USA)", named=True)
        self.assertEqual(os.listdir(self.root), ["T40301N_00_vmu_save_A1.bin"])

    def test_emu_deck_still_names_a_save_after_the_rom(self):
        item = {"do": "download", "slot": "autosave",
                "op": {"save_id": 6, "file_name": "1942 (Japan, USA).srm",
                       "server_content_hash": "abc"}}
        self.service._download(self.client(b"SRM" * 100), "server", 168, item, {},
                               self.root, "1942 (Japan, USA)", named=False)
        self.assertEqual(os.listdir(self.root), ["1942 (Japan, USA).srm"])

    def test_a_memory_card_drops_romms_version_tag(self):
        # PCSX2 opens Mcd001.ps2; the timestamp RomM appends is a display name.
        item = {"do": "download", "slot": "autosave",
                "op": {"save_id": 7,
                       "file_name": "Mcd001 [2026-12-18_15-41-27-043].ps2",
                       "server_content_hash": "abc"}}
        self.service._download(self.client(b"CARD" * 100), "server", 191, item, {},
                               self.root,
                               "Romance of the Three Kingdoms XI (USA) (En,Zh)",
                               named=True)
        self.assertEqual(os.listdir(self.root), ["Mcd001.ps2"])


class ServiceTests(unittest.TestCase):
    """A guessed-folder rule must not be applied to a catalogue that knows the paths."""

    def setUp(self):
        self.service = SaveSyncService(config=_Config(), log=lambda message: None)

    def test_a_plain_folder_rule_is_not_used_for_the_library(self):
        reason = self.service.unsupported({"launcher": "flycast"})
        self.assertTrue(reason, "EmuDeck keeps its own unsupported list")

    def test_the_library_provider_has_no_emudeck_rule(self):
        self.service.library = object()
        self.service.library_active = lambda: True
        self.assertEqual(self.service.unsupported({"launcher": "flycast"}), "")

    def test_the_context_comes_from_the_library_when_it_is_active(self):
        class Stub:
            def context(self, rom, slot, server_names=()):
                from rommarcade.saves import SaveContext

                return SaveContext(kind="library", root="/saves", stem="1942", provider="emulibrary")

        self.service.library = Stub()
        self.service.library_active = lambda: True
        context = self.service.save_context("server", ROM, {"launcher": "retroarch"}, "autosave")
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
                self.refused = {}

            def artifacts(self, platform):
                return [{"id": "a"}, {"id": "b"}]

            def bindings(self, rom_id):
                return []

            def refuse(self, rom_id, ids):
                self.refused.setdefault(int(rom_id), set()).update(ids)

            def accept(self, rom_id, ids):
                self.refused.get(int(rom_id), set()).difference_update(ids)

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
        self.assertEqual(calls["changed"], [None],
                         "a bind changes what every game on this platform is offered, so "
                         "every panel's cached answer goes, not just this one's")
        self.assertEqual(stub.library.invalidated, 1)
        self.assertIn("local", payload)

    def test_unbinding_leaves_the_save_off_for_good(self):
        stub, calls = self._server()
        stub.library.bindings = lambda rom_id: ["a"]
        stub.bind_rom_saves(404, {"artifacts": []})
        self.assertEqual(stub.library.refused.get(404), {"a"},
                         "the panel claims a save whose name is certain, so a save the "
                         "operator took off needs remembering")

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


class OfferingTests(unittest.TestCase):
    """One folder, two platforms: only the platform the folder belongs to offers it.

    Flycast writes VMUs for Dreamcast and for Naomi arcade boards, so an arcade
    game's picker used to list five Dreamcast cards as its own unclaimed saves.
    """

    def library(self, platforms):
        from rommarcade.saves import LibrarySaves

        item = artifact("vmu", "MK-51035_vmu_save_A1.bin", "MK-51035", emulator="flycast")
        item["platform_scope"] = "specific"

        class Service:
            def saves(inner, platform, checksum=True, **kwargs):
                return {"saves": [dict(item)], "count": 1}

            def platform_info(inner, platform):
                return {"platform": platform, "known": True,
                        "emulators": [{"id": "flycast", "platforms": platforms}]}

        return LibrarySaves(Service(), _Config(), lambda message: None)

    def test_the_platform_the_folder_belongs_to_offers_it(self):
        library = self.library(["dreamcast", "arcade"])
        context = library.context(SONIC, "autosave")
        self.assertEqual([entry["id"] for entry in context.bindable], ["vmu"])

    def test_the_other_platform_of_the_same_folder_offers_nothing(self):
        library = self.library(["dreamcast", "arcade"])
        arcade = {"id": 478, "name": "Bubble Bobble", "platform_fs_slug": "arcade",
                  "file_name": "bublbobl.zip", "fs_name_no_ext": "bublbobl"}
        context = library.context(arcade, "autosave")
        self.assertEqual(context.bindable, [],
                         "an arcade game must not offer a Dreamcast card as its own")

    def test_a_platform_the_catalogue_does_not_describe_offers_what_it_has(self):
        from rommarcade.saves import LibrarySaves

        item = artifact("vmu", "MK-51035_vmu_save_A1.bin", "MK-51035", emulator="flycast")
        item["platform_scope"] = "specific"

        class Service:
            def saves(inner, platform, checksum=True, **kwargs):
                return {"saves": [dict(item)], "count": 1}

            def platform_info(inner, platform):
                raise RuntimeError("no catalogue")

        library = LibrarySaves(Service(), _Config(), lambda message: None)
        context = library.context(SONIC, "autosave")
        self.assertEqual([entry["id"] for entry in context.bindable], ["vmu"],
                         "no answer is not a reason to hide a save")


class IdentifyTests(unittest.TestCase):
    """A card that names its own game is claimed — but only when that name is sure."""

    def service(self, games):
        from rommarcade.saves import LocalSave, SaveContext

        service = SaveSyncService(config=_Config(), log=lambda message: None)
        service.state = SyncState(os.path.join(tempfile.mkdtemp(), "state.json"))

        class Library:
            def __init__(inner):
                inner.bound = {}
                inner.refusals = {}
                inner.items = []

            def bindings(inner, rom_id):
                return list(inner.bound.get(int(rom_id), []))

            def refused(inner, rom_id):
                return set(inner.refusals.get(int(rom_id), []))

            def claimed_elsewhere(inner, rom_id):
                return {ident for key, ids in inner.bound.items() if key != int(rom_id)
                        for ident in ids}

            def bind(inner, rom_id, ids):
                inner.bound[int(rom_id)] = list(ids)

            def context(inner, rom, slot, server_names=()):
                return SaveContext(kind="library", root="/saves", stem="x", provider="emulibrary",
                                   bindable=list(inner.items))

        library = Library()
        service.library = library
        service.library_active = lambda: True

        class Client:
            def roms(inner, platform_ids=None, limit=500, offset=0, **kwargs):
                return {"items": games, "total": len(games)}

        return service, library, Client()

    def card(self, title, ident="vmu"):
        return {"id": ident, "name": "T40301N_00_vmu_save_A1.bin", "title": title}

    def test_a_unique_game_name_is_claimed_for_that_game(self):
        service, library, client = self.service(
            [{"id": 409, "name": "Jet Grind Radio"}, {"id": 416, "name": "Sonic Adventure"}])
        library.items = [self.card("JET GRIND RADIO")]
        claimed = service._claim_identified(client, {**SONIC, "platform_id": 28, "id": 409},
                                            type("C", (), {"bindable": library.items})())
        self.assertEqual(library.bound.get(409), ["vmu"])
        self.assertTrue(claimed and claimed[0]["this_game"])

    def test_a_name_a_sequel_extends_is_not_claimed(self):
        """Sonic Adventure 2's card says "SONIC ADVENTURE"; claiming it would lose a save."""
        service, library, client = self.service(
            [{"id": 416, "name": "Sonic Adventure"}, {"id": 417, "name": "Sonic Adventure 2"}])
        library.items = [self.card("SONIC ADVENTURE")]
        service._claim_identified(client, {**SONIC, "platform_id": 28},
                                  type("C", (), {"bindable": library.items})())
        self.assertEqual(library.bound, {})

    def test_a_card_naming_another_game_is_claimed_for_it(self):
        service, library, client = self.service(
            [{"id": 404, "name": "Crazy Taxi"}, {"id": 416, "name": "Sonic Adventure"}])
        library.items = [self.card("CRAZY TAXI")]
        claimed = service._claim_identified(client, {**SONIC, "platform_id": 28},
                                            type("C", (), {"bindable": library.items})())
        self.assertEqual(library.bound.get(404), ["vmu"], "claimed for the game it names")
        self.assertFalse(claimed[0]["this_game"])

    def test_a_save_taken_off_a_game_is_not_claimed_again(self):
        service, library, client = self.service(
            [{"id": 409, "name": "Jet Grind Radio"}])
        library.refusals[409] = ["vmu"]
        library.items = [self.card("JET GRIND RADIO")]
        claimed = service._claim_identified(client, {**SONIC, "platform_id": 28, "id": 409},
                                            type("C", (), {"bindable": library.items})())
        self.assertEqual(library.bound, {}, "unbinding must stick")
        self.assertEqual(claimed, [])

    def test_a_save_another_game_already_claimed_is_left_alone(self):
        service, library, client = self.service(
            [{"id": 404, "name": "Crazy Taxi"}, {"id": 416, "name": "Sonic Adventure"}])
        library.bound[404] = ["vmu"]
        library.items = [self.card("CRAZY TAXI")]
        service._claim_identified(client, {**SONIC, "platform_id": 28},
                                  type("C", (), {"bindable": library.items})())
        self.assertEqual(library.bound.get(404), ["vmu"])


class PanelSyncedTests(unittest.TestCase):
    """A channel's current save carries no slot; the same bytes still mean in step."""

    def service(self, rows):
        from rommarcade.saves import LocalSave, SaveContext

        service = SaveSyncService(config=_Config(), log=lambda message: None)
        save = LocalSave(path="/saves/MK-51117_vmu_save_A1.bin",
                         name="MK-51117_vmu_save_A1.bin", slot="autosave",
                         size=1024, hash="f1ba845a41aa705b1e97952b7a026db1")

        class Library:
            def context(inner, rom, slot, server_names=()):
                return SaveContext(kind="library", root="/saves", stem="MK-51117",
                                   saves=[save], provider="emulibrary")

            def bindings(inner, rom_id):
                return []

            def artifacts(inner, platform):
                return []

        class Client:
            def saves(inner, rom_id=None, **kwargs):
                return rows

            def rom(inner, rom_id):
                return {**SONIC_2, "files": [
                    {"id": 133323, "file_name": "Sonic Adventure 2 (US).chd", "category": "game"},
                ]}

            def channels(inner, rom_file_id=None, **kwargs):
                return []

            def heartbeat(inner):
                return {"SAVE_SYNC": {"SNAPSHOT_RETENTION": 10,
                                      "SNAPSHOT_BRANCH_LIFETIME_DAYS": 30}}

        service.library = Library()
        service.library_active = lambda: True
        service.identity = lambda client, server: {"device_id": ""}
        return service, Client()

    def test_the_channel_current_holding_these_bytes_is_synced(self):
        row = {"id": 92, "slot": None, "content_hash": "f1ba845a41aa705b1e97952b7a026db1",
               "file_name": "MK-51117_vmu_save_A1.bin", "updated_at": "2026-12-01T19:30:55+00:00"}
        service, client = self.service([row])
        data = service.saves_for(SONIC_2, {"launcher": "flycast"}, client, {"id": "server"})
        self.assertTrue(data["synced"])

    def test_different_bytes_are_not_synced(self):
        row = {"id": 92, "slot": None, "content_hash": "another",
               "file_name": "MK-51117_vmu_save_A1.bin", "updated_at": "2026-12-01T19:30:55+00:00"}
        service, client = self.service([row])
        data = service.saves_for(SONIC_2, {"launcher": "flycast"}, client, {"id": "server"})
        self.assertFalse(data["synced"])


SONIC_2 = {"id": 417, "name": "Sonic Adventure 2", "platform_fs_slug": "dreamcast",
           "file_name": "Sonic Adventure 2 (US).chd", "fs_name_no_ext": "Sonic Adventure 2 (US)"}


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
