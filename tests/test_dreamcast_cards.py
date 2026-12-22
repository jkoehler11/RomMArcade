"""RetroArch's Dreamcast cards stay in the catalogue RomMArcade carries.

They were added to this copy alone (#638) and went missing when it was next
replaced with EmuLibrary's (#640).  Both names are ones the Flycast core has
been seen to write, and the row has to be the Dreamcast's own: RetroArch keeps
every system in one folder, so a shared row cannot say whose a card is.
"""

import json
import unittest
from fnmatch import fnmatchcase
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CARDS = ("MK-51035.A1.bin", "MK-51035_vmu_save_A1.bin")


class DreamcastCards(unittest.TestCase):
    def test_every_retroarch_card_folder_is_searched_for_them(self):
        catalogue = json.loads((ROOT / "rommarcade/native/catalog.json").read_text(encoding="utf-8"))
        retroarch = next(e for e in catalogue["emulators"] if e["id"] == "retroarch")
        rows = [row for row in retroarch["locations"] if row.get("kind") == "memory_card"]
        folders = {row["path"] for row in rows}
        self.assertTrue(folders)
        for card in CARDS:
            found = {
                row["path"]
                for row in rows
                if row.get("platforms") == ["dreamcast"]
                and any(fnmatchcase(card, glob) for glob in row["globs"])
            }
            self.assertEqual(found, folders, card)


if __name__ == "__main__":
    unittest.main()
