"""Clear All on the Downloads page drops only finished and canceled jobs.

Done and canceled rows live for the run, not on disk, so clearing them is a
queue-list operation.  Active work and failed rows stay: a failure is still
there to read.
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rommarcade.downloads import DownloadManager  # noqa: E402
from rommarcade.state import StateStore  # noqa: E402


class ClearFinishedTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.queue_path = os.path.join(self.root, "transfers.json")
        self.manager = DownloadManager(
            StateStore(os.path.join(self.root, "state.json")),
            os.path.join(self.root, "app.log"),
            queue_path=self.queue_path,
        )
        self.addCleanup(lambda: (self.manager.shutdown(), self.manager._pool.shutdown(wait=True)))

    def job(self, name: str, status: str, **extra):
        job = self.manager._new_job(
            kind="rom", name=name, platform="nes", dest=os.path.join(self.root, name), total=1, **extra,
        )
        self.manager._update(job, status=status)
        return job

    def test_clear_all_keeps_active_and_failed_rows(self) -> None:
        done = self.job("Done", "done", rom_id=1)
        canceled = self.job("Canceled", "canceled", rom_id=2)
        failed = self.job("Failed", "error", rom_id=3)
        active = self.job("Active", "queued", rom_id=4)

        removed = self.manager.clear_finished()

        self.assertEqual(set(removed), {done["id"], canceled["id"]})
        left = {row["id"] for row in self.manager.list()}
        self.assertEqual(left, {failed["id"], active["id"]})
        self.assertEqual(self.manager.clear_finished(), [], "a second press is a no-op")

    def test_clear_all_leaves_the_resumable_queue_alone(self) -> None:
        done = self.job("Done", "done", rom_id=1)
        active = self.job("Active", "queued", rom_id=4)
        self.manager.clear_finished()
        self.assertNotIn(done["id"], [row["id"] for row in self.manager.list()])
        pending = self.manager.pending()
        self.assertEqual([row["id"] for row in pending], [active["id"]])


if __name__ == "__main__":
    unittest.main()
