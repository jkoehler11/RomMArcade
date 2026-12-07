"""Disc archives: extracting an install and picking the entry an emulator can open.

A Saturn/PSX game can arrive from RomM as one archive of a cue sheet plus its
tracks.  An emulator cannot mount a disc from inside an archive, so these tests
pin the two behaviours that make such a game playable: the install is the
extracted folder, and the launch path is the cue (or m3u) inside it.
"""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import zipfile
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rommarcade import media
from rommarcade.downloads import DownloadManager
from rommarcade.state import StateStore


def _write(path: str, data: bytes = b"\x00" * 64) -> str:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(data)
    return path


def _zip(path: str, members: dict[str, bytes]) -> str:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with zipfile.ZipFile(path, "w") as bundle:
        for name, data in members.items():
            bundle.writestr(name, data)
    return path


def _seven_zip(path: str, source_dir: str) -> str:
    seven = shutil.which("7z") or shutil.which("7za")
    if not seven:
        raise unittest.SkipTest("7z is not installed")
    subprocess.run([seven, "a", "-y", path, "."], cwd=source_dir, check=True,
                   capture_output=True)
    return path


class PickEntryTests(unittest.TestCase):
    def test_cue_wins_over_tracks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _write(os.path.join(tmp, "Game (Track 1).bin"))
            cue = _write(os.path.join(tmp, "Game.cue"), b'FILE "Game (Track 1).bin" BINARY\n')
            self.assertEqual(media.pick_entry(tmp), cue)

    def test_m3u_wins_over_cue_for_multidisc(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _write(os.path.join(tmp, "Game (Disc 1).cue"))
            _write(os.path.join(tmp, "Game (Disc 2).cue"))
            m3u = _write(os.path.join(tmp, "Game.m3u"))
            self.assertEqual(media.pick_entry(tmp), m3u)

    def test_cue_named_after_folder_wins(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            game = os.path.join(tmp, "Panzer Dragoon II Zwei (USA)")
            _write(os.path.join(game, "A.cue"))
            wanted = _write(os.path.join(game, "Panzer Dragoon II Zwei (USA).cue"))
            self.assertEqual(media.pick_entry(game), wanted)

    def test_tracks_alone_are_not_a_disc(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _write(os.path.join(tmp, "Game (Track 1).bin"))
            self.assertEqual(media.pick_entry(tmp), "")


class PlayablePathTests(unittest.TestCase):
    def test_plain_file_is_unchanged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            disc = _write(os.path.join(tmp, "Game.chd"))
            self.assertEqual(media.playable_path(disc), disc)

    def test_directory_yields_entry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cue = _write(os.path.join(tmp, "Game.cue"))
            self.assertEqual(media.playable_path(tmp), cue)

    def test_cartridge_folder_yields_the_rom_not_the_readme(self) -> None:
        # A zip of one ROM plus a readme installs as a folder; handing that
        # folder to a cartridge core is "Failed to load content".
        with tempfile.TemporaryDirectory() as tmp:
            folder = os.path.join(tmp, "1942 (Japan, USA)")
            os.makedirs(folder)
            rom = _write(os.path.join(folder, "1942 (Japan, USA).nes"))
            _write(os.path.join(folder, "Readme.txt"))
            _write(os.path.join(folder, "cover.png"))
            self.assertEqual(media.playable_path(folder), rom)

    def test_folder_with_several_roms_stays_a_folder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _write(os.path.join(tmp, "A.gb"))
            _write(os.path.join(tmp, "B.gb"))
            self.assertEqual(media.playable_path(tmp), tmp)

    def test_single_file_archive_stays_an_archive(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            archive = _zip(os.path.join(tmp, "Game.zip"), {"Game.gba": b"\x00" * 32})
            self.assertEqual(media.playable_path(archive), archive)

    def test_multi_file_archive_is_extracted_once(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            archive = _zip(
                os.path.join(tmp, "Game.7z.zip"),
                {
                    "Game/Game.cue": b'FILE "Game (Track 1).bin" BINARY\n',
                    "Game/Game (Track 1).bin": b"\x00" * 32,
                },
            )
            entry = media.playable_path(archive)
            self.assertTrue(entry.endswith("Game.cue"), entry)
            self.assertEqual(os.path.dirname(entry), os.path.join(tmp, "Game.7z"))
            self.assertTrue(os.path.isfile(os.path.join(tmp, "Game.7z", "Game (Track 1).bin")))
            before = os.path.getmtime(entry)
            self.assertEqual(media.playable_path(archive), entry)
            self.assertEqual(os.path.getmtime(entry), before)

    def test_seven_zip_of_a_disc_is_extracted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "src", "Game")
            _write(os.path.join(source, "Game.cue"), b'FILE "Game (Track 1).bin" BINARY\n')
            _write(os.path.join(source, "Game (Track 1).bin"))
            archive = _seven_zip(os.path.join(tmp, "Game.7z"), os.path.join(tmp, "src"))
            entry = media.playable_path(archive)
            self.assertTrue(entry.endswith("Game.cue"), entry)

    def test_archive_members_of_multi_file_archive(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            archive = _zip(os.path.join(tmp, "Game.zip"), {"a.cue": b"x", "a.bin": b"y"})
            self.assertTrue(media.is_multi_file_archive(archive))
            self.assertEqual(len(media.archive_members(archive)), 2)

    def test_a_romset_archive_is_launched_as_the_archive(self) -> None:
        """A MAME set is a zip of loose ROM files and is the ROM itself."""
        with tempfile.TemporaryDirectory() as tmp:
            archive = _zip(
                os.path.join(tmp, "pacman.zip"),
                {
                    "pacman.5e": b"\x00" * 32,
                    "pacman.5f": b"\x00" * 32,
                    "pacman.6e": b"\x00" * 32,
                },
            )
            self.assertFalse(media.is_disc_archive(archive))
            self.assertEqual(media.playable_path(archive), archive)
            self.assertFalse(os.path.exists(os.path.join(tmp, "pacman")))

    def test_disc_entry_member_ranks_a_cue_above_a_track(self) -> None:
        members = [("Game.bin", 10), ("Game.cue", 1), ("Game.m3u", 1)]
        self.assertEqual(media.disc_entry_member(members), "Game.m3u")
        self.assertEqual(media.disc_entry_member([("a.bin", 1), ("b.iso", 1)]), "b.iso")
        self.assertEqual(media.disc_entry_member([("a.5e", 1)]), "")

    def test_repack_romset_rebuilds_the_archive(self) -> None:
        """An older install left the set unpacked; playing it repairs it once."""
        with tempfile.TemporaryDirectory() as tmp:
            folder = os.path.join(tmp, "pacman")
            _write(os.path.join(folder, "pacman.5e"))
            _write(os.path.join(folder, "pacman.5f"))
            archive = media.repack_romset(folder)
            self.assertEqual(archive, os.path.join(tmp, "pacman.zip"))
            self.assertFalse(os.path.isdir(folder))
            with zipfile.ZipFile(archive) as bundle:
                self.assertEqual(sorted(bundle.namelist()), ["pacman.5e", "pacman.5f"])

    def test_repack_romset_leaves_a_disc_and_a_nested_tree_alone(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            disc = os.path.join(tmp, "disc")
            _write(os.path.join(disc, "Game.cue"), b'FILE "Game.bin" BINARY\n')
            _write(os.path.join(disc, "Game.bin"))
            self.assertEqual(media.repack_romset(disc), "")
            self.assertTrue(os.path.isdir(disc))
            nested = os.path.join(tmp, "nested")
            _write(os.path.join(nested, "inner", "Game.nsp"))
            self.assertEqual(media.repack_romset(nested), "")
            self.assertTrue(os.path.isdir(nested))

    def test_unsafe_member_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            archive = _zip(os.path.join(tmp, "Evil.zip"), {"../escape.cue": b"x", "b.bin": b"y"})
            with self.assertRaises(media.MediaError):
                media.extract_archive(archive, os.path.join(tmp, "out"))
            self.assertFalse(os.path.exists(os.path.join(tmp, "escape.cue")))


class _Response:
    def __init__(self, payload: bytes, content_type: str):
        self.headers = {"Content-Length": str(len(payload)), "Content-Type": content_type}
        self._buffer = io.BytesIO(payload)

    def read(self, size: int) -> bytes:
        return self._buffer.read(size)

    def close(self) -> None:
        pass


class _Client:
    def __init__(self, payload: bytes, content_type: str):
        self._payload = payload
        self._content_type = content_type

    def open_content(self, rom_id: int, file_name: str) -> _Response:
        return _Response(self._payload, self._content_type)


class ArchiveInstallTests(unittest.TestCase):
    """Downloading a disc archive must install a folder, not the archive."""

    def _rom(self, file_name: str) -> dict:
        return {
            "id": 11,
            "name": "Panzer Dragoon II Zwei (USA)",
            "fs_name": file_name,
            "fs_name_no_ext": os.path.splitext(file_name)[0],
            "has_multiple_files": False,
            "files": [{"file_name": file_name, "is_top_level": True, "category": "game"}],
        }

    def _install(self, tmp: str, payload: bytes, content_type: str, file_name: str,
                 platform: str = "saturn"):
        state = StateStore(os.path.join(tmp, "state.json"))
        manager = DownloadManager(state, os.path.join(tmp, "launcher.log"))
        rom = self._rom(file_name)
        mapping = {"path": os.path.join(tmp, "roms", platform), "platform": platform}
        from rommarcade.naming import install_path

        dest = install_path(rom, mapping)
        job = manager._new_job(kind="rom", name=rom["name"], platform=platform, dest=dest, total=0)
        manager._download_rom(job, rom, mapping, _Client(payload, content_type), threading.Event())
        return dest, state, rom

    def test_zip_of_a_disc_is_installed_as_a_folder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            payload_path = _zip(
                os.path.join(tmp, "payload.zip"),
                {
                    "Game/Game.cue": b'FILE "Game (Track 1).bin" BINARY\n',
                    "Game/Game (Track 1).bin": b"\x00" * 32,
                },
            )
            with open(payload_path, "rb") as handle:
                payload = handle.read()
            dest, state, rom = self._install(tmp, payload, "application/zip", "Game.zip")
            folder = os.path.splitext(dest)[0]
            self.assertTrue(os.path.isdir(folder), dest)
            self.assertFalse(os.path.exists(dest))
            self.assertTrue(os.path.isfile(os.path.join(folder, "Game.cue")))
            install = state.install_for(rom["id"])
            self.assertEqual(install["path"], folder)
            self.assertEqual(media.playable_path(folder), os.path.join(folder, "Game.cue"))

    def test_seven_zip_of_a_disc_is_installed_as_a_folder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "src", "Game")
            _write(os.path.join(source, "Game.cue"), b'FILE "Game (Track 1).bin" BINARY\n')
            _write(os.path.join(source, "Game (Track 1).bin"))
            archive = _seven_zip(os.path.join(tmp, "payload.7z"), os.path.join(tmp, "src"))
            with open(archive, "rb") as handle:
                payload = handle.read()
            dest, state, rom = self._install(tmp, payload, "application/x-7z-compressed", "Game.7z")
            folder = os.path.splitext(dest)[0]
            self.assertTrue(os.path.isdir(folder), dest)
            self.assertTrue(os.path.isfile(os.path.join(folder, "Game.cue")))
            self.assertEqual(state.install_for(rom["id"])["path"], folder)

    def test_single_file_archive_is_installed_as_a_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            payload_path = _zip(os.path.join(tmp, "payload.zip"), {"Game.gba": b"\x00" * 32})
            with open(payload_path, "rb") as handle:
                payload = handle.read()
            dest, state, rom = self._install(tmp, payload, "application/zip", "Game.zip")
            self.assertTrue(os.path.isfile(dest), dest)
            self.assertEqual(state.install_for(rom["id"])["path"], dest)

    def test_romset_archive_is_installed_as_an_archive(self) -> None:
        """An arcade set is a zip of loose ROMs: installed as the zip, not a folder."""
        with tempfile.TemporaryDirectory() as tmp:
            payload_path = _zip(
                os.path.join(tmp, "payload.zip"),
                {"pacman.5e": b"\x00" * 32, "pacman.5f": b"\x00" * 32},
            )
            with open(payload_path, "rb") as handle:
                payload = handle.read()
            dest, state, rom = self._install(
                tmp, payload, "application/zip", "pacman.zip", platform="arcade"
            )
            self.assertTrue(os.path.isfile(dest), dest)
            self.assertFalse(os.path.isdir(os.path.splitext(dest)[0]))
            self.assertEqual(state.install_for(rom["id"])["path"], dest)
            self.assertEqual(media.playable_path(dest), dest)


class Ps3DiscTreeTests(unittest.TestCase):
    """A PS3 dump is a folder tree; RPCS3 opens the one holding PS3_GAME."""

    def test_a_wrapped_tree_boots_from_the_inner_folder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            install = os.path.join(tmp, "Dragon's Crown (USA, Asia)")
            inner = os.path.join(install, "Dragon's Crown (USA, Asia)")
            _write(os.path.join(inner, "PS3_GAME", "USRDIR", "EBOOT.BIN"))
            _write(os.path.join(inner, "PS3_DISC.SFB"))
            _write(os.path.join(install, "Vimm's Lair.txt"), b"notes")
            self.assertEqual(media.disc_root(install), inner)
            self.assertEqual(media.playable_path(install), inner,
                             "the emulator gets the tree, not the wrapper")

    def test_a_flat_tree_is_returned_unchanged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _write(os.path.join(tmp, "PS3_GAME", "USRDIR", "EBOOT.BIN"))
            _write(os.path.join(tmp, "PS3_DISC.SFB"))
            self.assertEqual(media.playable_path(tmp), tmp)

    def test_a_readme_beside_the_wrapper_still_flattens(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            inner = os.path.join(tmp, "Dragon's Crown (USA, Asia)")
            _write(os.path.join(inner, "PS3_GAME", "USRDIR", "EBOOT.BIN"))
            _write(os.path.join(inner, "PS3_DISC.SFB"))
            _write(os.path.join(tmp, "Vimm's Lair.txt"), b"notes")
            media.flatten_single_dir(tmp)
            self.assertTrue(os.path.isdir(os.path.join(tmp, "PS3_GAME")))
            self.assertFalse(os.path.exists(inner))
            self.assertTrue(os.path.isfile(os.path.join(tmp, "Vimm's Lair.txt")))

    def test_a_disc_root_is_never_flattened(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _write(os.path.join(tmp, "PS3_GAME", "USRDIR", "EBOOT.BIN"))
            _write(os.path.join(tmp, "PS3_DISC.SFB"))
            media.flatten_single_dir(tmp)
            self.assertTrue(os.path.isdir(os.path.join(tmp, "PS3_GAME")),
                            "PS3_GAME must keep its parent: it is the disc root")


class TarBackedSevenZipTests(unittest.TestCase):
    """A machine with no 7-Zip tools still has libarchive as `tar` on Windows."""

    def test_members_are_listed_through_tar(self) -> None:
        with mock.patch.object(media.shutil, "which", side_effect=lambda name: "/usr/bin/tar" if name == "tar" else None):
            with mock.patch.object(media.subprocess, "run") as run:
                run.return_value = mock.Mock(
                    returncode=0,
                    stdout="Die Hard Arcade (USA).cue\nDie Hard Arcade (USA) (Track 01).bin\n",
                    stderr="",
                )
                members = media.archive_members("/games/Die Hard Arcade (USA).7z")
        self.assertEqual([name for name, _size in members],
                         ["Die Hard Arcade (USA).cue", "Die Hard Arcade (USA) (Track 01).bin"])

    def test_a_seven_zip_is_extracted_with_tar(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            archive = os.path.join(tmp, "game.7z")
            _write(archive)
            target = os.path.join(tmp, "out")
            with mock.patch.object(media.shutil, "which", side_effect=lambda name: "/usr/bin/tar" if name == "tar" else None):
                with mock.patch.object(media.subprocess, "run") as run:
                    run.return_value = mock.Mock(returncode=0, stdout="", stderr="")
                    media._extract_seven_zip(archive, target)
            args = run.call_args[0][0]
            self.assertEqual(args[:2], ["/usr/bin/tar", "-xf"])
            self.assertIn("-C", args)


if __name__ == "__main__":
    unittest.main()
