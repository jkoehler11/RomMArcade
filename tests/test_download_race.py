"""Q1: two clients, one ROM, one destination - only one writer may win.

Two windows can be open on one service (`desktop.py`'s `_existing_base()` makes a
second launch attach to the running one), so "the user clicked twice" is not the
only way to get here; two Install buttons in two windows is enough.

The dedupe in `enqueue_rom` used to require the file to be *already on disk*
(`install_for()` + `os.path.exists()`), so nothing looked at jobs that were
queued or downloading: N clicks, N writers, one destination, one corrupted file.

Run this before the fix and it fails with five distinct job ids.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from rommarcade.downloads import DownloadManager  # noqa: E402
from rommarcade.naming import InstallError  # noqa: E402
from rommarcade.state import StateStore  # noqa: E402


class _BlockingClient:
    """A client that never finishes, so every job stays in flight."""

    def __init__(self) -> None:
        self.started = threading.Event()
        self.release = threading.Event()
        self.calls: list[str] = []
        self._lock = threading.Lock()

    def open_content(self, rom_id, file_name, offset=0):
        """The worker's first real act: opening the ROM's bytes.

        Counting this - not the enqueue - is what makes "one writer" testable;
        the previous fake implemented `download`, which the manager never calls,
        so `calls` stayed empty and the assertion would have proven nothing.
        """
        with self._lock:
            self.calls.append(f"open:{rom_id}:{file_name}:{offset}")
        self.started.set()
        self.release.wait(timeout=10)
        raise RuntimeError("test client released")


ROM = {
    "id": 134,
    "name": "Metroid Prime",
    "platform_id": 13,
    "fs_size_bytes": 1024,
    "files": [{"file_name": "Metroid Prime.iso", "is_top_level": True}],
}
def mapping_for(root: str) -> dict[str, object]:
    """The destination lives inside the test's own tmp tree, not a module one."""
    return {
        "platform": "gc",
        "name": "Nintendo GameCube",
        "dir": "roms/ngc",
        "path": os.path.join(root, "roms", "ngc"),
        "exists": True,
    }


class ConcurrentInstallTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp(prefix="dl-race-")
        os.makedirs(os.path.join(self.tmp, "roms", "ngc"), exist_ok=True)
        self.mapping = mapping_for(self.tmp)
        self.store = StateStore(os.path.join(self.tmp, "state.json"))
        self.jobs = DownloadManager(
            self.store,
            log_file=os.path.join(self.tmp, "dl.log"),
            concurrency=2,
            queue_path=os.path.join(self.tmp, "queue.json"),
        )
        self.client = _BlockingClient()

    def tearDown(self) -> None:
        self.client.release.set()
        self.jobs.shutdown()

    def test_five_simultaneous_installs_of_one_rom_are_one_job(self) -> None:
        count = 5
        barrier = threading.Barrier(count)
        results: list[dict] = []
        errors: list[BaseException] = []
        lock = threading.Lock()

        def click() -> None:
            barrier.wait(timeout=10)
            try:
                job = self.jobs.enqueue_rom(ROM, self.mapping, self.client)
            except BaseException as exc:  # noqa: BLE001 - surfaced below
                with lock:
                    errors.append(exc)
                return
            with lock:
                results.append(job)

        threads = [threading.Thread(target=click) for _ in range(count)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=15)

        self.assertEqual(errors, [], f"enqueue_rom raised: {errors[:2]}")
        self.assertEqual(len(results), count, "every caller must get a job back")

        ids = {job["id"] for job in results}
        self.assertEqual(
            len(ids),
            1,
            f"one destination, {len(ids)} writers: {sorted(ids)}",
        )
        self.assertEqual(
            [job["dest"] for job in results].count(results[0]["dest"]),
            count,
            "all five callers must be pointed at the same destination",
        )
        # One id is not the invariant - one writer is.  Wait for the worker to
        # pick the job up, then count what actually reached the client: a
        # regression that returns a single id while submitting twice would pass
        # every assertion above and still write the file twice.
        self.assertTrue(self.client.started.wait(5), "the job never reached the client")
        self.assertEqual(len(self.client.calls), 1, f"{len(self.client.calls)} writers started")
        # Exactly one caller started it; the other four must be told they joined.
        self.assertEqual(
            [bool(job.get("shared")) for job in results].count(False),
            1,
            f"exactly one caller started the job: {[job.get('shared') for job in results]}",
        )

    def test_a_different_rom_with_the_same_destination_is_refused(self) -> None:
        # Two RomM entries, one file name, one path: a hack beside its base game
        # is the shape the app otherwise supports.  Handing the second caller
        # the first game's bytes would be worse than the corruption it avoids,
        # so this refuses and names the job that owns the destination.
        first = self.jobs.enqueue_rom(ROM, self.mapping, self.client)
        self.assertTrue(self.client.started.wait(5), "the first job never started")
        hack = dict(ROM, id=191, name="Metroid Prime (Hack)")

        with self.assertRaises(InstallError) as caught:
            self.jobs.enqueue_rom(hack, self.mapping, self.client)

        payload = caught.exception.payload
        self.assertTrue(payload.get("dest_conflict"), payload)
        self.assertEqual(payload.get("active_job_id"), first["id"])
        self.assertEqual(payload.get("active_rom_id"), 134)
        self.assertEqual(payload.get("dest"), first["dest"])
        self.assertEqual(len(self.jobs.list()), 1, "no second job may be enqueued")
        self.assertEqual(len(self.client.calls), 1, "no second writer may start")

    def test_installing_another_rom_over_a_finished_one_is_refused(self) -> None:
        # The sequential shape of the same collision, and the likelier one: rom
        # 134 finished an hour ago, its file is on disk, rom 191 resolves to the
        # same path, and nothing in the queue is active to notice.  Without this
        # guard the download ends in os.replace() over the base game.
        target = os.path.join(self.tmp, "roms", "ngc", "Metroid Prime.iso")
        with open(target, "wb") as handle:
            handle.write(b"base game bytes")
        self.store.record_install(ROM, target, 16, "gc")

        hack = dict(ROM, id=191, name="Metroid Prime (Hack)")
        with self.assertRaises(InstallError) as caught:
            self.jobs.enqueue_rom(hack, self.mapping, self.client)

        payload = caught.exception.payload
        self.assertTrue(payload.get("dest_conflict"), payload)
        self.assertEqual(payload.get("existing_rom_id"), 134)
        self.assertEqual(payload.get("existing_name"), "Metroid Prime")
        self.assertEqual(payload.get("dest"), target)
        self.assertEqual(self.jobs.list(), [], "no job may be queued for the collision")
        self.assertEqual(len(self.client.calls), 0, "no writer may start")
        with open(target, "rb") as handle:
            self.assertEqual(handle.read(), b"base game bytes", "the base game must be untouched")

        # Re-installing the rom that owns the file still answers already-<rom>.
        same = self.jobs.enqueue_rom(ROM, self.mapping, self.client)
        self.assertEqual(same["id"], "already-134")
        self.assertTrue(same.get("already"))

    def test_a_finished_install_still_dedupes_by_file(self) -> None:
        # The old path: the file is on disk, so the answer is already-<rom>.
        target = os.path.join(self.tmp, "roms", "ngc", "Metroid Prime.iso")
        with open(target, "wb") as handle:
            handle.write(b"x" * 16)
        self.store.record_install(ROM, target, 16, "gc")
        job = self.jobs.enqueue_rom(ROM, self.mapping, self.client)
        self.assertEqual(job["id"], "already-134")
        self.assertTrue(job.get("already"))


    def test_an_install_record_with_no_owner_does_not_claim_the_path(self) -> None:
        # A state file written by hand (or damaged) can hold an install row with
        # no rom_id.  The ownership guard coerced that to 0, which never equals a
        # real rom id, so the row looked like another game's install and refused
        # every later install at that path - with no rom to name and no way out
        # in the UI.  The row owns nothing, so it must not block.
        target = os.path.join(self.tmp, "roms", "ngc", "Metroid Prime.iso")
        with open(target, "wb") as handle:
            handle.write(b"orphan bytes")
        state_path = os.path.join(self.tmp, "state.json")
        with open(state_path, "w", encoding="utf-8") as handle:
            json.dump(
                {
                    "installs": {
                        "0": {"rom_id": 0, "name": "", "path": target, "size": 12},
                    },
                    "history": [],
                },
                handle,
            )
        store = StateStore(state_path)
        self.assertEqual(len(store.installs()), 1, "the corrupt row must load, or the test proves nothing")
        jobs = DownloadManager(
            store,
            log_file=os.path.join(self.tmp, "dl-orphan.log"),
            concurrency=1,
            queue_path="",
        )
        try:
            hack = dict(ROM, id=191, name="Metroid Prime (Hack)")
            job = jobs.enqueue_rom(hack, self.mapping, self.client)
        finally:
            jobs.shutdown()
        self.assertEqual(job["rom_id"], 191, f"an unowned row blocked a normal install: {job}")
        with open(os.path.join(self.tmp, "dl-orphan.log"), encoding="utf-8") as handle:
            log = handle.read()
        self.assertIn("ignoring install record with no rom_id (0)", log, "the skipped row must be named in the log")
        self.assertIn(target, log, "the log line must name the path a user could lose")


if __name__ == "__main__":
    unittest.main()
