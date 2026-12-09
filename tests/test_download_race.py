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

import os
import sys
import tempfile
import threading
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from rommarcade.downloads import DownloadManager  # noqa: E402
from rommarcade.state import StateStore  # noqa: E402


class _BlockingClient:
    """A client that never finishes, so every job stays in flight."""

    def __init__(self) -> None:
        self.started = threading.Event()
        self.release = threading.Event()
        self.calls: list[str] = []
        self._lock = threading.Lock()

    def download(self, *_args, **_kwargs):
        with self._lock:
            self.calls.append("download")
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
_TMP_ROOT = tempfile.mkdtemp(prefix="dl-race-dest-")
MAPPING = {
    "platform": "gc",
    "name": "Nintendo GameCube",
    "dir": "roms/ngc",
    "path": os.path.join(_TMP_ROOT, "roms", "ngc"),
    "exists": True,
}


class ConcurrentInstallTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp(prefix="dl-race-")
        os.makedirs(os.path.join(self.tmp, "roms", "ngc"), exist_ok=True)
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
                job = self.jobs.enqueue_rom(ROM, MAPPING, self.client)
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

    def test_a_finished_install_still_dedupes_by_file(self) -> None:
        # The old path: the file is on disk, so the answer is already-<rom>.
        target = os.path.join(self.tmp, "roms", "ngc", "Metroid Prime.iso")
        with open(target, "wb") as handle:
            handle.write(b"x" * 16)
        self.store.record_install(ROM, target, 16, "gc")
        job = self.jobs.enqueue_rom(ROM, MAPPING, self.client)
        self.assertEqual(job["id"], "already-134")
        self.assertTrue(job.get("already"))


if __name__ == "__main__":
    unittest.main()
