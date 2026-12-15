"""Canceling an install, then installing the same game again.

A downloading job used to keep its `downloading` status until its worker
noticed the cancel flag.  A worker waiting on a slow RomM content response (up
to the 90 s socket timeout) never did, so the Downloads page kept the Cancel
button on a 0% row and the next Install joined that same dying job (`shared`)
instead of starting a new transfer.  These tests pin the three pieces of the
fix: cancel returns an immediately-canceled job, a blocked read is woken, and a
retry gets its own job whose files the old worker cannot clobber.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rommarcade.downloads import DownloadManager  # noqa: E402
from rommarcade.state import StateStore  # noqa: E402

PAYLOAD = b"x" * 4096


class _Response:
    def __init__(self, data: bytes = PAYLOAD):
        self.status = 200
        self.headers = {"Content-Length": str(len(data)), "Content-Type": "application/octet-stream"}
        self._data = data
        self._at = 0
        self.closed = threading.Event()

    def read(self, amount: int = -1) -> bytes:
        chunk = self._data[self._at:self._at + amount]
        self._at += len(chunk)
        return chunk

    def close(self) -> None:
        self.closed.set()


class _StallingResponse(_Response):
    """Serves one chunk, then blocks until the test releases the read."""

    def __init__(self, data: bytes = PAYLOAD):
        super().__init__(data)
        self.reads = 0
        self.blocked = threading.Event()
        self.release = threading.Event()

    def read(self, amount: int = -1) -> bytes:
        self.reads += 1
        if self.reads == 1:
            return super().read(min(amount if amount > 0 else 1024, 1024))
        if self.reads == 2:
            self.blocked.set()
            self.release.wait(timeout=10)
        return super().read(amount)


class _FakeSocket:
    def __init__(self) -> None:
        self.shutdown_event = threading.Event()
        self.how = None

    def shutdown(self, how) -> None:
        self.how = how
        self.shutdown_event.set()


class _SocketResponse(_Response):
    """A response whose read blocks until its socket is shut down."""

    def __init__(self) -> None:
        super().__init__(PAYLOAD)
        self.read_started = threading.Event()
        self.sock = _FakeSocket()
        self.fp = SimpleNamespace(raw=SimpleNamespace(_sock=self.sock))

    def read(self, amount: int = -1) -> bytes:
        self.read_started.set()
        if not self.sock.shutdown_event.wait(timeout=10):
            raise AssertionError("the cancel never shut the socket down")
        raise OSError("Bad file descriptor")


def _rom() -> dict:
    return {
        "id": 7,
        "name": "Game",
        "platform_slug": "nes",
        "platform_fs_slug": "nes",
        "fs_size_bytes": len(PAYLOAD),
        "files": [{
            "file_name": "Game.nes", "file_size_bytes": len(PAYLOAD),
            "is_top_level": True, "category": "game",
        }],
    }


class CancelAndRetryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.mapping = {
            "platform": "nes", "dir": "nes",
            "path": os.path.join(self.root, "roms", "nes"),
        }
        os.makedirs(self.mapping["path"], exist_ok=True)
        self.dest = os.path.join(self.mapping["path"], "Game.nes")
        self.state = StateStore(os.path.join(self.root, "state.json"))

    def manager(self, client, concurrency: int = 2) -> DownloadManager:
        manager = DownloadManager(
            self.state, os.path.join(self.root, "app.log"), concurrency=concurrency,
            queue_path=os.path.join(self.root, "transfers.json"),
        )
        self.addCleanup(lambda: (manager.shutdown(), manager._pool.shutdown(wait=True)))
        return manager

    def wait_status(self, manager: DownloadManager, job_id: str, wanted=("done", "error", "canceled"),
                    timeout: float = 10.0) -> dict:
        deadline = time.time() + timeout
        job = None
        while time.time() < deadline:
            job = next((row for row in manager.list() if row["id"] == job_id), None)
            if job and job["status"] in wanted:
                return job
            time.sleep(0.01)
        self.fail(f"job {job_id} never reached {wanted}: {job}")

    def wait_until(self, predicate, timeout: float = 5.0, message: str = "condition") -> None:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate():
                return
            time.sleep(0.01)
        self.fail(f"timed out waiting for {message}")

    def test_cancel_of_a_blocked_open_is_immediate_and_a_retry_is_a_new_job(self) -> None:
        # The shape in the report: RomM has not sent headers yet (stuck at 0%),
        # the user cancels, then presses Install again.
        started = threading.Event()
        release = threading.Event()

        class Client:
            def __init__(self) -> None:
                self.calls = 0

            def open_content(self, rom_id, file_name, offset=0):
                self.calls += 1
                if self.calls == 1:
                    started.set()
                    release.wait(timeout=10)
                    raise RuntimeError("The RomM server timed out.")
                return _Response()

        client = Client()
        manager = self.manager(client, concurrency=1)
        job = manager.enqueue_rom(_rom(), self.mapping, client)
        self.assertTrue(started.wait(5), "the first worker never reached the server")

        canceled = manager.cancel(job["id"])
        assert canceled is not None
        self.assertEqual(canceled["status"], "canceled", "cancel must answer with the job already canceled")
        self.assertIsNotNone(canceled.get("finished_at"))
        self.assertTrue(manager.active_install_for(7) is None, "a canceled job must not own the rom")
        queue_path = os.path.join(self.root, "transfers.json")
        with open(queue_path, encoding="utf-8") as handle:
            pending = json.load(handle)
        self.assertEqual(pending, [], "a canceled job must not be resumed after a restart")

        retry = manager.enqueue_rom(_rom(), self.mapping, client)
        self.assertNotEqual(retry["id"], job["id"], "the retry must be its own job, not the dying one")
        self.assertFalse(retry.get("shared"), retry)
        self.assertIn(retry["status"], ("queued", "downloading"))

        release.set()  # the old open eventually errors out; it must unwind quietly
        done = self.wait_status(manager, retry["id"])
        self.assertEqual(done["status"], "done", done)
        self.assertEqual(done["id"], retry["id"])
        old = next(row for row in manager.list() if row["id"] == job["id"])
        self.assertEqual(old["status"], "canceled", "the old worker must not overwrite canceled with error")
        self.assertTrue(os.path.isfile(self.dest))
        with open(self.dest, "rb") as handle:
            self.assertEqual(handle.read(), PAYLOAD)
        self.assertFalse(os.path.exists(self.dest + ".part"))

    def test_cancel_mid_stream_stops_the_worker_and_leaves_nothing_installed(self) -> None:
        stalling = _StallingResponse()

        class Client:
            def __init__(self) -> None:
                self.calls = 0
                self.done = threading.Event()

            def open_content(self, rom_id, file_name, offset=0):
                self.calls += 1
                if self.calls == 1:
                    return stalling
                # The retry does not resume from the canceled job's `.part`.
                self.done.set()
                return _Response()

        client = Client()
        manager = self.manager(client)
        job = manager.enqueue_rom(_rom(), self.mapping, client)
        self.assertTrue(stalling.blocked.wait(5), "the worker never block on the second chunk")

        canceled = manager.cancel(job["id"])
        assert canceled is not None
        self.assertEqual(canceled["status"], "canceled")
        stalling.release.set()

        old = self.wait_status(manager, job["id"], wanted=("canceled",))
        self.assertEqual(old["status"], "canceled")
        self.wait_until(lambda: stalling.closed.is_set(), message="the old response to close")
        self.assertFalse(os.path.exists(self.dest), "a canceled download must not land")
        self.assertFalse(os.path.exists(self.dest + ".part"), "a canceled download must clean its partial")

        retry = manager.enqueue_rom(_rom(), self.mapping, client)
        self.assertNotEqual(retry["id"], job["id"])
        done = self.wait_status(manager, retry["id"])
        self.assertEqual(done["status"], "done", done)
        self.assertTrue(client.done.is_set())
        with open(self.dest, "rb") as handle:
            self.assertEqual(handle.read(), PAYLOAD)

    def test_cancel_wakes_a_read_blocked_in_the_response_socket(self) -> None:
        response = _SocketResponse()

        class Client:
            def open_content(self, rom_id, file_name, offset=0):
                return response

        client = Client()
        manager = self.manager(client, concurrency=1)
        job = manager.enqueue_rom(_rom(), self.mapping, client)
        self.assertTrue(response.read_started.wait(5), "the worker never started reading")

        canceled = manager.cancel(job["id"])
        assert canceled is not None
        self.assertEqual(canceled["status"], "canceled")
        self.wait_until(lambda: response.closed.is_set(), message="the blocked worker to unwind")
        self.assertTrue(response.sock.shutdown_event.is_set(), "cancel must wake the blocked socket")
        old = next(row for row in manager.list() if row["id"] == job["id"])
        self.assertEqual(old["status"], "canceled")
        self.assertFalse(os.path.exists(self.dest))
        self.assertFalse(os.path.exists(self.dest + ".part"))

    def test_old_canceled_worker_cannot_delete_the_retry_partial(self) -> None:
        # Two workers overlap on one destination for a moment: the canceled one
        # holds the destination lock while blocked, the retry opens its response
        # and waits for the lock.  The old cleanup must finish before the retry
        # writes, or it would unlink the retry's `.part` out from under it.
        stalling = _StallingResponse()
        second_open = threading.Event()

        class Client:
            def __init__(self) -> None:
                self.calls = 0

            def open_content(self, rom_id, file_name, offset=0):
                self.calls += 1
                if self.calls == 1:
                    return stalling
                second_open.set()
                return _Response()

        client = Client()
        manager = self.manager(client, concurrency=2)
        job = manager.enqueue_rom(_rom(), self.mapping, client)
        self.assertTrue(stalling.blocked.wait(5))
        self.assertTrue(os.path.exists(self.dest + ".part"), "the first chunk should be on disk")
        canceled = manager.cancel(job["id"])
        assert canceled is not None
        self.assertEqual(canceled["status"], "canceled")
        retry = manager.enqueue_rom(_rom(), self.mapping, client)
        self.assertNotEqual(retry["id"], job["id"])
        self.assertTrue(second_open.wait(5), "the retry worker should have opened its response")
        # The retry cannot be done while the canceled worker still holds the
        # destination: it is waiting for `.part` ownership to clear.
        self.assertNotEqual(next(r for r in manager.list() if r["id"] == retry["id"]).get("status"), "done")

        stalling.release.set()
        done = self.wait_status(manager, retry["id"])
        self.assertEqual(done["status"], "done", done)
        with open(self.dest, "rb") as handle:
            self.assertEqual(handle.read(), PAYLOAD)
        self.assertFalse(os.path.exists(self.dest + ".part"))
        old = next(row for row in manager.list() if row["id"] == job["id"])
        self.assertEqual(old["status"], "canceled")


if __name__ == "__main__":
    unittest.main()
