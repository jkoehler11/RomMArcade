"""A transfer that was running when the app quit must not be forgotten.

The queue lived in memory, so closing the window mid-install left an orphaned
`.part` on disk and nothing in the Activities tray after the restart: the game
simply was not installed.  These tests pin the queue file and the continuation
of a partial download, both the 206 answer RomM gives and the 200 a proxy that
ignores Range would.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rommarcade.downloads import DownloadManager

PAYLOAD = b"a" * 4096


class _State:
    def __init__(self):
        self.installs = {}

    def install_for(self, rom_id):
        return self.installs.get(int(rom_id))

    def record_install(self, rom, path, size, platform):
        self.installs[int(rom["id"])] = {"rom_id": int(rom["id"]), "path": path, "size": size}


class _Response:
    def __init__(self, data: bytes, status: int = 200, total: int | None = None, offset: int = 0):
        self.status = status
        self.headers = {"Content-Length": str(len(data))}
        if status == 206:
            self.headers["Content-Range"] = f"bytes {offset}-{offset + len(data) - 1}/{total or len(data)}"
        self._data = data
        self._at = 0

    def read(self, amount: int = -1) -> bytes:
        chunk = self._data[self._at:self._at + amount]
        self._at += len(chunk)
        return chunk

    def close(self) -> None:
        pass


class _Client:
    """Serves PAYLOAD, honouring Range only when `ranged` is set."""

    def __init__(self, ranged: bool = True):
        self.ranged = ranged
        self.offsets: list[int] = []

    def open_content(self, rom_id, file_name, file_ids=None, offset=0):
        self.offsets.append(int(offset))
        if offset and self.ranged:
            return _Response(PAYLOAD[offset:], status=206, total=len(PAYLOAD), offset=offset)
        return _Response(PAYLOAD)

    def rom(self, rom_id):
        return {"id": int(rom_id), "name": "Game", "fs_size_bytes": len(PAYLOAD),
                "files": [{"file_name": "Game.nes", "is_top_level": True}]}

    def firmware(self, platform_id):
        return []


def _rom():
    return {
        "id": 7, "name": "Game", "fs_size_bytes": len(PAYLOAD), "platform_slug": "nes",
        "platform_fs_slug": "nes",
        "files": [{"file_name": "Game.nes", "file_size_bytes": len(PAYLOAD), "is_top_level": True,
                   "category": "game"}],
    }


class TransferResumeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.queue = os.path.join(self.root, "transfers.json")
        self.mapping = {"platform": "nes", "dir": "nes", "path": os.path.join(self.root, "roms", "nes")}
        self.dest = os.path.join(self.mapping["path"], "Game.nes")

    def manager(self, client):
        manager = DownloadManager(_State(), os.path.join(self.root, "app.log"), 1,
                                  on_rom_installed=None, queue_path=self.queue)
        # Wait for the worker before the temp dir is removed: a running job
        # writing into it during cleanup is a teardown error, not a test result.
        self.addCleanup(lambda: (manager.shutdown(), manager._pool.shutdown(wait=True)))
        return manager, client

    def wait_queue(self, expected: int, timeout: float = 5.0) -> list[dict]:
        """Read the queue file until it holds `expected` entries."""
        deadline = time.time() + timeout
        rows: list[dict] = []
        while time.time() < deadline:
            rows = self.pending() if os.path.exists(self.queue) else []
            if len(rows) == expected:
                return rows
            time.sleep(0.02)
        return rows

    def wait(self, manager, job_id, timeout=10.0):
        deadline = threading.Event()
        for _ in range(int(timeout * 100)):
            job = next((row for row in manager.list() if row["id"] == job_id), None)
            if job and job["status"] in ("done", "error", "canceled"):
                return job
            deadline.wait(0.01)
        self.fail("the job never finished")

    def pending(self):
        with open(self.queue, "r", encoding="utf-8") as handle:
            return json.load(handle)

    def test_an_unfinished_install_is_queued_for_the_next_launch(self):
        client = _Client()
        manager, client = self.manager(client)
        job = manager.enqueue_rom(_rom(), self.mapping, client)
        row = next(entry for entry in self.wait_queue(1) if entry["id"] == job["id"])
        self.assertEqual(row["kind"], "rom")
        self.assertEqual(row["rom_id"], 7)
        self.assertEqual(row["platform"], "nes")
        self.assertIn(row["status"], ("queued", "downloading"))
        # Finished work is history, not a queue entry.
        self.wait(manager, job["id"])
        self.assertEqual(self.wait_queue(0), [])

    def test_a_finished_install_is_not_resumed(self):
        manager, client = self.manager(_Client())
        job = manager.enqueue_rom(_rom(), self.mapping, client)
        self.wait(manager, job["id"])
        self.assertEqual(self.wait_queue(0), [])

    def test_a_restart_resumes_the_transfer_where_it_stopped(self):
        part = self.dest + ".part"
        os.makedirs(os.path.dirname(part), exist_ok=True)
        with open(part, "wb") as handle:
            handle.write(PAYLOAD[:1024])
        with open(self.queue, "w", encoding="utf-8") as handle:
            json.dump([{"id": "j-old", "kind": "rom", "rom_id": 7, "platform": "nes",
                        "name": "Game", "dest": self.dest, "total": len(PAYLOAD),
                        "status": "downloading"}], handle)
        client = _Client(ranged=True)
        manager, client = self.manager(client)
        entry = manager.pending()[0]
        job = manager.resume(entry, client, self.mapping)
        self.assertTrue(job["resumed"])
        self.wait(manager, job["id"])
        self.assertEqual(client.offsets[-1], 1024, "asked for the bytes it was missing")
        with open(self.dest, "rb") as handle:
            self.assertEqual(handle.read(), PAYLOAD, "the kept prefix was not written twice")

    def test_a_server_without_range_starts_the_file_over(self):
        part = self.dest + ".part"
        os.makedirs(os.path.dirname(part), exist_ok=True)
        with open(part, "wb") as handle:
            handle.write(PAYLOAD[:1024])
        manager, client = self.manager(_Client(ranged=False))
        job = manager.enqueue_rom(_rom(), self.mapping, client)
        self.wait(manager, job["id"])
        with open(self.dest, "rb") as handle:
            self.assertEqual(handle.read(), PAYLOAD)

    def test_a_cancelled_transfer_is_not_resumed(self):
        manager, client = self.manager(_Client())
        job = manager.enqueue_rom(_rom(), self.mapping, client)
        manager.cancel(job["id"])
        self.wait(manager, job["id"])
        self.assertEqual(self.wait_queue(0), [])

    def test_an_entry_that_cannot_be_resumed_is_dropped(self):
        with open(self.queue, "w", encoding="utf-8") as handle:
            json.dump([{"id": "j-gone", "kind": "rom", "rom_id": 99, "platform": "nes",
                        "name": "Gone"}], handle)
        manager, client = self.manager(_Client())

        def boom(_rom_id):
            raise RuntimeError("not on this server")

        client.rom = boom
        with self.assertRaises(RuntimeError):
            manager.resume(manager.pending()[0], client, {"platform": "nes"})
        manager.forget("j-gone")
        self.assertEqual(manager.pending(), [])


class ResumeAfterRestartTests(unittest.TestCase):
    """The app's own glue: look each entry up, and drop the ones that are gone."""

    def app(self, pending, mapping=None, failure=None):
        from rommarcade.server import App

        class _Store:
            def platform_mapping(self, platform, emulator=None):
                if mapping is None:
                    return None
                return mapping

        class _Downloads:
            def __init__(self):
                self.forgotten = []
                self.resumed = []

            def pending(self):
                return list(pending)

            def resume(self, entry, client, mapping=None):
                if failure:
                    raise failure
                self.resumed.append((entry["id"], mapping))
                return {"id": "j-new"}

            def forget(self, job_id):
                self.forgotten.append(job_id)

        app = object.__new__(App)
        app.downloads = _Downloads()
        app.emulibrary = _Store()
        app.client = lambda *args, **kwargs: object()
        app.log = lambda message: None
        return app

    def run_resume(self, app):
        from rommarcade.server import App as _App

        _App._resume_transfers(app)
        import time
        for _ in range(100):
            if app.downloads.resumed or app.downloads.forgotten:
                return
            time.sleep(0.01)
        self.fail("the resume thread did nothing") if hasattr(self, "fail") else None

    def test_an_unfinished_install_is_requeued_with_its_mapping(self):
        app = self.app([{"id": "j-1", "kind": "rom", "rom_id": 7, "platform": "nes", "name": "Game"}],
                       mapping={"platform": "nes"})
        self.run_resume(app)
        self.assertEqual(app.downloads.resumed, [("j-1", {"platform": "nes"})])

    def test_an_entry_whose_game_is_gone_is_dropped(self):
        app = self.app([{"id": "j-2", "kind": "rom", "rom_id": 99, "platform": "nes", "name": "Gone"}],
                       failure=RuntimeError("404"))
        self.run_resume(app)
        self.assertEqual(app.downloads.forgotten, ["j-2"])


if __name__ == "__main__":
    unittest.main()
