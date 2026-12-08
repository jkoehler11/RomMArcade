"""The Highscores tab: MAME's own score files, decoded by hi2txt.

The decoder is a program RomMArcade runs, so the tests here use a tiny stand-in
that answers like hi2txt does — the point is the file it is pointed at, the
arguments it gets and the tables that come back, not Java.
"""
import os
import stat
import tempfile
import threading
import unittest
from pathlib import Path

from rommarcade import highscores
from rommarcade.server import App

STUB = """#!/usr/bin/env python3
import os, sys
args = sys.argv[1:]
path = args[-1]
with open(os.environ.get("HIGHSCORE_ARGS", "/dev/null"), "a", encoding="utf-8") as log:
    log.write(" ".join(args) + "\\n")
name = os.path.basename(path)
if os.environ.get("HIGHSCORE_FAIL"):
    print("ERROR: unable to find a structure from the xml definition")
    print("<hi2txt>")
    print("</hi2txt>")
    sys.exit(0)
if not (name.endswith(".hi") or name in ("nvram", "eeprom")):
    print("ERROR: no structure matches " + name)
    print("<hi2txt>")
    print("</hi2txt>")
    sys.exit(0)
print("<hi2txt>")
print('  <table id="TOP SCORES">')
print("    <col>RANK</col><col>SCORE</col><col>NAME</col>")
print("    <row><cell>1</cell><cell>50000</cell><cell>HKR</cell></row>")
print("    <row><cell>2</cell><cell>40000</cell><cell>UCH</cell></row>")
print("  </table>")
print('  <field id="TOP SCORE">50000</field>')
print("</hi2txt>")
"""


def _stub(folder: Path) -> str:
    path = folder / "hi2txt-stub"
    path.write_text(STUB, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
    return str(path)


class _Config:
    def __init__(self, section=None):
        self.data = {"active_server": "srv", "highscores": dict(section or {})}

    def get(self):
        return self.data


class _Library:
    """EmuLibrary's save-folder answer, one row per location.

    A row is a path, or a `(format, emulator, path)` tuple when the test cares
    what kind of location it is.  `missing=True` marks the folder as one the
    library reports but this machine does not have.
    """

    def __init__(self, *roots, missing=False):
        self.rows = []
        for root in roots:
            if isinstance(root, tuple):
                fmt, emulator, path = root
            else:
                fmt, emulator, path = "mame-nvram", "mame", root
            row = {"path": str(path), "format": fmt, "emulator": emulator}
            if missing:
                row["exists"] = False
            self.rows.append(row)

    def locations(self, platform):
        return [dict(row) for row in self.rows]


def _rom(rom_id=1, name="altbeast.zip"):
    return {"id": rom_id, "name": "Altered Beast", "files": [{"file_name": name,
                                                              "category": "game"}],
            "platform_fs_slug": "arcade", "platform_slug": "arcade"}


class MachineNameTests(unittest.TestCase):
    def test_the_machine_is_the_file_name_without_its_zip(self):
        self.assertEqual(highscores.game_name(_rom()), "altbeast")

    def test_a_romm_name_without_a_file_still_gives_the_machine(self):
        rom = {"id": 2, "fs_name": "ddonpach.zip"}
        self.assertEqual(highscores.game_name(rom), "ddonpach")

    def test_a_name_with_no_safe_characters_is_not_guessed(self):
        self.assertEqual(highscores.game_name({"id": 3, "fs_name": " ../../etc/passwd"}),
                         "passwd")


class SupportTests(unittest.TestCase):
    def test_hi2txt_machines_are_known_without_the_tool(self):
        self.assertIn("altbeast", highscores.supported_games())
        self.assertTrue(highscores.is_supported("DDONPACH"))
        self.assertFalse(highscores.is_supported("definitely-not-a-mame-set"))

    def test_an_installed_db_is_the_answer_when_there_is_one(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "db"
            db.mkdir()
            (db / "altbeast.xml").write_text("<hi2txt/>", encoding="utf-8")
            decoder = highscores.Decoder(command=("hi2txt",), definitions=str(db),
                                         hiscore_dat="", label="hi2txt", kind="hi2txt")
            self.assertTrue(highscores.is_supported("altbeast", decoder=decoder))
            # A definition missing from the db in use is the tool's answer, even
            # when the bundled list names the machine.
            self.assertFalse(highscores.is_supported("ddonpach", decoder=decoder))


class ScoreFileTests(unittest.TestCase):
    def test_mame_keeps_the_file_under_the_machine_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            machine = Path(folder) / "nvram" / "altbeast"
            machine.mkdir(parents=True)
            (machine / "nvram").write_bytes(b"\x01" * 128)
            found = highscores.find_score_file("altbeast", [Path(folder)])
            self.assertEqual(found, machine / "nvram")

    def test_the_hiscore_plugin_file_is_found_too(self):
        with tempfile.TemporaryDirectory() as folder:
            hi = Path(folder) / "hi"
            hi.mkdir()
            (hi / "1941.hi").write_bytes(b"\x00" * 64)
            found = highscores.find_score_file("1941", [Path(folder)])
            self.assertIsNotNone(found)
            self.assertEqual(found, hi / "1941.hi")

    def test_retroarchs_per_core_folder_is_found(self):
        # The FBNeo core writes saves/fbneo/<machine>.hi, and the save root the
        # catalogue reports is `saves` — a parent of the folder holding the file.
        with tempfile.TemporaryDirectory() as folder:
            core = Path(folder) / "fbneo"
            core.mkdir()
            (core / "robocop.hi").write_bytes(b"\x00" * 165)
            (Path(folder) / "snes9x").mkdir()
            found = highscores.find_score_file("robocop", [Path(folder)])
            self.assertIsNotNone(found)
            self.assertEqual(found, core / "robocop.hi")

    def test_a_mame_profile_inside_a_save_root_is_found(self):
        with tempfile.TemporaryDirectory() as folder:
            machine = Path(folder) / "mame" / "nvram" / "robocop"
            machine.mkdir(parents=True)
            (machine / "eeprom").write_bytes(b"\x00" * 32)
            found = highscores.find_score_file("robocop", [Path(folder)])
            self.assertIsNotNone(found)
            self.assertEqual(found, machine / "eeprom")

    def test_the_newest_file_is_the_one_a_player_wants(self):
        with tempfile.TemporaryDirectory() as folder:
            machine = Path(folder) / "nvram" / "1941"
            machine.mkdir(parents=True)
            (machine / "nvram").write_bytes(b"\x00" * 8)
            (machine / "eeprom").write_bytes(b"\x00" * 8)
            os.utime(machine / "nvram", (1000, 1000))
            os.utime(machine / "eeprom", (2000, 2000))
            self.assertEqual(highscores.find_score_file("1941", [Path(folder)]).name,
                             "eeprom")

    def test_a_machine_that_was_never_played_has_no_file(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "nvram").mkdir()
            self.assertIsNone(highscores.find_score_file("pacman", [Path(folder)]))

    def test_a_root_without_nvram_is_not_an_error(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertIsNone(highscores.find_score_file("pacman", [Path(folder)]))


class ParseTests(unittest.TestCase):
    def test_tables_and_fields_are_read_from_the_xml(self):
        parsed = highscores.parse_output(
            '<hi2txt><table id="A"><col>RANK</col><col>SCORE</col>'
            "<row><cell>1</cell><cell>50000</cell></row></table>"
            '<field id="TOP SCORE">50000</field></hi2txt>')
        self.assertEqual(parsed["tables"][0]["id"], "A")
        self.assertEqual(parsed["tables"][0]["columns"], ["RANK", "SCORE"])
        self.assertEqual(parsed["tables"][0]["rows"], [["1", "50000"]])
        self.assertEqual(parsed["fields"], [{"id": "TOP SCORE", "value": "50000"}])

    def test_an_error_line_before_the_document_is_the_reason(self):
        parsed = highscores.parse_output(
            "ERROR: unable to find a structure\n<hi2txt>\n</hi2txt>\n")
        self.assertEqual(parsed["tables"], [])
        self.assertIn("unable to find a structure", parsed["error"])

    def test_a_broken_document_is_reported_not_raised(self):
        parsed = highscores.parse_output("<hi2txt><table>")
        self.assertEqual(parsed["tables"], [])
        self.assertTrue(parsed["error"])


class DecodeTests(unittest.TestCase):
    def test_the_tool_gets_the_definitions_and_asks_for_xml(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            stub = _stub(root)
            args_log = root / "args"
            os.environ["HIGHSCORE_ARGS"] = str(args_log)
            try:
                machine = root / "nvram" / "altbeast"
                machine.mkdir(parents=True)
                (machine / "nvram").write_bytes(b"\x00" * 32)
                decoder = highscores.Decoder(command=(stub,), definitions=str(root),
                                             hiscore_dat="", label="hi2txt", kind="hi2txt")
                parsed = highscores.decode(decoder, machine / "nvram", "altbeast")
            finally:
                os.environ.pop("HIGHSCORE_ARGS", None)
            self.assertTrue(parsed["tables"])
            line = args_log.read_text(encoding="utf-8").strip()
            self.assertIn("-descr", line)
            self.assertIn("-xml", line)
            self.assertIn("-r", line)
            self.assertEqual(parsed["tables"][0]["rows"][0], ["1", "50000", "HKR"])

    def test_a_file_named_after_the_machine_is_staged_for_the_definition(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            stub = _stub(root)
            machine = root / "nvram"
            machine.mkdir()
            (machine / "altbeast.nv").write_bytes(b"\x00" * 32)
            decoder = highscores.Decoder(command=(stub,), definitions=str(root),
                                         hiscore_dat="", label="hi2txt", kind="hi2txt")
            parsed = highscores.decode(decoder, machine / "altbeast.nv", "altbeast")
            self.assertTrue(parsed["tables"], "the copy is named nvram, so the stub reads it")
            self.assertEqual((machine / "altbeast.nv").read_bytes(), b"\x00" * 32,
                             "the player's file is never rewritten")


class ReadTests(unittest.TestCase):
    def _service(self, folder, section=None, *roots):
        root = Path(folder) / "mame"
        for path in roots:
            path.mkdir(parents=True, exist_ok=True)
        return highscores.HighScores(_Config(section), lambda message: None,
                                     _Library(root)), root

    def test_a_saved_table_is_read_and_attributed_to_its_file(self):
        with tempfile.TemporaryDirectory() as folder:
            service, root = self._service(folder)
            os.environ["ROMARCADE_HI2TXT"] = _stub(Path(folder))
            try:
                machine = root / "nvram" / "altbeast"
                machine.mkdir(parents=True)
                (machine / "nvram").write_bytes(b"\x00" * 32)
                data = service.read(_rom())
            finally:
                os.environ.pop("ROMARCADE_HI2TXT", None)
            self.assertEqual(data["state"], "ok")
            self.assertEqual(data["game"], "altbeast")
            self.assertEqual(data["tables"][0]["columns"], ["RANK", "SCORE", "NAME"])
            self.assertEqual(data["fields"][0]["id"], "TOP SCORE")
            self.assertEqual(data["source"]["name"], "nvram")
            self.assertTrue(data["supported"])

    def test_a_retroarch_save_folder_is_a_root_like_any_other(self):
        # An arcade platform is usually played through RetroArch's FBNeo core:
        # its save location is format "auto", not MAME's, and was being skipped.
        with tempfile.TemporaryDirectory() as folder:
            service = highscores.HighScores(_Config(), lambda message: None,
                                            _Library(("auto", "retroarch", folder)))
            self.assertEqual([str(p) for p in service.roots("arcade")], [folder])

    def test_a_folder_that_is_not_there_is_not_searched(self):
        with tempfile.TemporaryDirectory() as folder:
            service = highscores.HighScores(_Config(), lambda message: None,
                                            _Library(("auto", "retroarch", folder)))
            service.library = _Library(("auto", "retroarch", folder), missing=True)
            self.assertEqual(service.roots("arcade"), [])

    def test_no_file_yet_says_so_plainly(self):
        with tempfile.TemporaryDirectory() as folder:
            service, _root = self._service(folder)
            os.environ["ROMARCADE_HI2TXT"] = _stub(Path(folder))
            try:
                data = service.read(_rom())
            finally:
                os.environ.pop("ROMARCADE_HI2TXT", None)
            self.assertEqual(data["state"], "no-file")
            self.assertIn("has not saved a high score", data["reason"])

    def test_a_game_hi2txt_does_not_describe_is_not_offered(self):
        with tempfile.TemporaryDirectory() as folder:
            service, _root = self._service(folder)
            data = service.read(_rom(name="a-rom-romm-made-up.zip"))
            self.assertFalse(data["supported"])
            self.assertEqual(data["state"], "unsupported")

    def test_without_the_tool_the_saved_file_is_still_named(self):
        with tempfile.TemporaryDirectory() as folder:
            os.environ.pop("ROMARCADE_HI2TXT", None)
            service, root = self._service(folder)
            machine = root / "nvram" / "altbeast"
            machine.mkdir(parents=True)
            (machine / "nvram").write_bytes(b"\x00" * 32)
            original = highscores.find_decoder
            highscores.find_decoder = lambda section=None: None
            service._decoder = highscores._UNSET
            try:
                data = service.read(_rom())
            finally:
                highscores.find_decoder = original
                service._decoder = highscores._UNSET
            self.assertEqual(data["state"], "no-decoder")
            self.assertEqual(data["source"]["name"], "nvram")
            self.assertFalse(data["decoder"]["installed"])

    def test_a_file_the_tool_cannot_read_reports_its_reason(self):
        with tempfile.TemporaryDirectory() as folder:
            os.environ["ROMARCADE_HI2TXT"] = _stub(Path(folder))
            os.environ["HIGHSCORE_FAIL"] = "1"
            try:
                service, root = self._service(folder)
                machine = root / "nvram" / "altbeast"
                machine.mkdir(parents=True)
                (machine / "nvram").write_bytes(b"\x00" * 32)
                data = service.read(_rom())
            finally:
                os.environ.pop("ROMARCADE_HI2TXT", None)
                os.environ.pop("HIGHSCORE_FAIL", None)
            self.assertEqual(data["state"], "unreadable")
            self.assertIn("unable to find a structure", data["reason"])

    def test_the_setting_can_turn_the_whole_tab_off(self):
        with tempfile.TemporaryDirectory() as folder:
            service, _root = self._service(folder, {"enabled": False})
            data = service.read(_rom())
            self.assertFalse(data["enabled"])
            self.assertFalse(data["supported"])
            self.assertEqual(data["state"], "unsupported")


class _App:
    rom_highscores = App.rom_highscores
    _cache_get = App._cache_get
    _cache_set = App._cache_set

    def __init__(self, client, service):
        self._cache = {}
        self._lock = threading.RLock()
        self.config = _Config()
        self._client = client
        self.highscores = service

    def client(self, server=None):
        return self._client

    def log(self, message):
        pass


class _Client:
    def __init__(self, rom):
        self.rom_row = dict(rom)

    def rom(self, rom_id):
        return dict(self.rom_row)


class EndpointTests(unittest.TestCase):
    def test_the_endpoint_answers_for_the_rom_romm_knows(self):
        with tempfile.TemporaryDirectory() as folder:
            service = highscores.HighScores(_Config(), lambda message: None, _Library(folder))
            app = _App(_Client(_rom()), service)
            data = app.rom_highscores(1)
            self.assertEqual(data["rom_id"], 1)
            self.assertEqual(data["game"], "altbeast")
            self.assertIn("tables", data)

    def test_the_answer_is_cached_until_asked_for_fresh(self):
        class Counting(highscores.HighScores):
            reads = 0

            def read(self, rom, fresh=False):
                Counting.reads += 1
                return {"rom_id": rom["id"], "calls": Counting.reads}

        with tempfile.TemporaryDirectory() as folder:
            service = Counting(_Config(), lambda message: None, _Library(folder))
            app = _App(_Client(_rom()), service)
            first = app.rom_highscores(1)
            second = app.rom_highscores(1)
            third = app.rom_highscores(1, fresh=True)
            self.assertEqual(first["calls"], 1)
            self.assertEqual(second["calls"], 1, "a second look is served from the cache")
            self.assertEqual(third["calls"], 2, "a refresh reads the file again")


if __name__ == "__main__":
    unittest.main()
