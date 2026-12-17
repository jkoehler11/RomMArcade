"""Uploading a game into a platform: chunking, cancelling, and the scan after."""
import io
import threading
import time
import unittest
from typing import Any
from unittest import mock

from rommarcade.romm import RomMError
from rommarcade.server import App as ServerApp, _read_exactly


class Reader:
    """A socket stand-in: hands back at most `piece` bytes per read."""

    def __init__(self, data: bytes, piece: int = 7):
        self.stream = io.BytesIO(data)
        self.piece = piece

    def read(self, size: int) -> bytes:
        return self.stream.read(min(int(size), self.piece))


EXISTS = "A game with this file name already exists in that platform's folder."


class Client:
    """RomM's chunked upload API, with the states its answers can be in.

    `existing` refuses the first `upload/start` by name. `complete_fails` makes
    `/complete` time out, and `landed` says whether the backend assembled the
    file anyway — the probe after a timed-out /complete answers with the same
    "already exists" refusal when it did.
    """

    UPLOAD_CHUNK = 4

    def __init__(self, fail_chunk=None, forbid_scan=False, existing=False,
                 complete_fails=False, landed=False, start_error=None):
        self.chunks = []
        self.calls = []
        self.fail_chunk = fail_chunk
        self.forbid_scan = forbid_scan
        self.existing = existing
        self.complete_fails = complete_fails
        self.landed = landed
        self.start_error = start_error
        self.completed = False

    def upload_start(self, platform_id, file_name, total_size, total_chunks):
        self.calls.append(("start", platform_id, file_name, total_size, total_chunks))
        if self.start_error is not None:
            raise self.start_error
        if self.existing or (self.complete_fails and self.completed and self.landed):
            raise RomMError(EXISTS, 400)
        return {"upload_id": "probe-1" if self.completed else "abc-123"}

    def upload_chunk(self, upload_id, index, data):
        if self.fail_chunk is not None and index == self.fail_chunk:
            raise RomMError("RomM said no.", 400)
        self.chunks.append((upload_id, index, data))

    def upload_complete(self, upload_id):
        self.calls.append(("complete", upload_id))
        self.completed = True
        if self.complete_fails:
            raise RomMError("The server read timed out while assembling.", 504)

    def upload_cancel(self, upload_id):
        self.calls.append(("cancel", upload_id))

    def scan(self, rom_ids=None, platform_ids=None, scan_type="quick"):
        self.calls.append(("scan", list(platform_ids or []), scan_type))
        if self.forbid_scan:
            raise RomMError("Scanning needs tasks.run.", 403)
        return {"task_id": "task-1"}

    def task(self, task_id):
        self.calls.append(("task", task_id))
        return {"task_id": task_id, "status": "finished"}


class Platform:
    def __init__(self, ident=28):
        self.ident = ident

    def get(self, key):
        return {"active_server": "srv", "servers": [
            {"id": "srv", "url": "http://romm", "auth": "token", "name": "RomM"}]}


class App:
    """Only the pieces upload_rom needs, wired to the real implementation."""

    _cache_forget = ServerApp._cache_forget
    upload_rom = ServerApp.upload_rom
    _upload_landed = ServerApp._upload_landed
    _upload_result = ServerApp._upload_result
    _upload_target = ServerApp._upload_target
    upload_check = ServerApp.upload_check
    _watch_scan = ServerApp._watch_scan
    _scan_after_upload = ServerApp._scan_after_upload

    def __init__(self, client):
        self._client = client
        self._cache = {}
        self._lock = threading.RLock()
        self._scan_state_lock = threading.Lock()
        self._scan_platform_locks = {}
        self._active_upload_scans = {}
        self._upload_rescan = set()
        self._upload_scan_watchers = set()
        self.config = Platform()

    def log(self, message: str) -> None:
        pass

    def client(self, server=None):
        return self._client

    def resolve_platform(self, key):
        return {"id": 28, "slug": key, "fs_slug": key}

    def _cache_clear(self):
        self._cache.clear()


class ChunkingTests(unittest.TestCase):
    def test_a_file_is_split_into_chunks_and_then_completed(self):
        client = Client()
        app = App(client)
        body = bytes(range(10))  # ten bytes, chunks of four: 4 + 4 + 2
        result = app.upload_rom("dreamcast", "game.chd", 10, Reader(body))
        self.assertEqual(result["bytes"], 10)
        self.assertEqual(result["file"], "game.chd")
        self.assertEqual(client.calls[0], ("start", 28, "game.chd", 10, 3))
        self.assertEqual([chunk[1] for chunk in client.chunks], [0, 1, 2])
        self.assertEqual([len(chunk[2]) for chunk in client.chunks], [4, 4, 2])
        self.assertEqual(b"".join(chunk[2] for chunk in client.chunks), body)
        self.assertIn(("complete", "abc-123"), client.calls)
        self.assertEqual(client.calls[-1], ("scan", [28], "quick"))
        self.assertEqual(result["scan_task"], "task-1",
                         "the scan's task id is what the page watches")

    def test_the_upload_is_registered_before_it_is_reported(self):
        client = Client()
        app = App(client)
        app.upload_rom("dreamcat", "game.chd", 3, Reader(b"abc"))
        order = [call[0] for call in client.calls]
        self.assertLess(order.index("complete"), order.index("scan"))

    def test_an_empty_file_is_allowed(self):
        client = Client()
        app = App(client)
        result = app.upload_rom("dreamcast", "empty.bin", 0, Reader(b""))
        self.assertEqual(result["bytes"], 0)
        self.assertEqual(client.calls[0][4], 0, "no chunks, and the session says so")

    def test_a_short_body_cancels_the_session(self):
        client = Client()
        app = App(client)
        with self.assertRaises(Exception) as caught:
            app.upload_rom("dreamcast", "game.chd", 10, Reader(b"abcd"))
        self.assertEqual(getattr(caught.exception, "status", None), 400)
        self.assertIn(("cancel", "abc-123"), client.calls)

    def test_a_rejected_chunk_cancels_and_reports_romm_s_message(self):
        client = Client(fail_chunk=1)
        app = App(client)
        with self.assertRaises(Exception) as caught:
            app.upload_rom("dreamcast", "game.chd", 10, Reader(bytes(range(10))))
        self.assertEqual(getattr(caught.exception, "status", None), 400)
        self.assertIn("RomM said no.", str(caught.exception))
        self.assertIn(("cancel", "abc-123"), client.calls)

    def test_the_scan_task_comes_back_with_the_upload(self):
        client = Client()
        result = App(client).upload_rom("dreamcast", "game.chd", 4, Reader(b"abcd"))
        self.assertTrue(result["scanned"])
        self.assertEqual(result["scan_task"], "task-1")

    def test_a_scan_that_fails_still_leaves_the_file_uploaded(self):
        client = Client(forbid_scan=True)
        app = App(client)
        result = app.upload_rom("dreamcast", "game.chd", 4, Reader(b"abcd"))
        self.assertTrue(result["file"])
        self.assertFalse(result["scanned"])
        self.assertIn("tasks.run", result["scan_error"])

    def test_a_name_with_a_path_is_reduced_to_its_file_name(self):
        client = Client()
        app = App(client)
        result = app.upload_rom("dreamcast", "../../etc/passwd", 4, Reader(b"abcd"))
        self.assertEqual(result["file"], "passwd")
        self.assertEqual(client.calls[0][2], "passwd")


class ScanWatchTests(unittest.TestCase):
    """The upload's scan is what registers the game, so the cache must go after it."""

    def test_a_finished_scan_drops_the_cached_library(self):
        client = Client()
        app = App(client)
        with mock.patch("rommarcade.server.SCAN_WATCH_INTERVAL", 0.05):
            app.upload_rom("dreamcast", "game.chd", 4, Reader(b"abcd"))
            # The upload clears the cache, then RomM's scan registers the file:
            # stand in for the list the page built in between.
            app._cache["library"] = (time.time(), [{"id": 1, "name": "old"}])
            app._cache["platforms"] = (time.time(), [{"id": 28}])
            for _ in range(200):
                if "library" not in app._cache:
                    break
                time.sleep(0.01)
        self.assertNotIn("library", app._cache, "a scanned library must not be served from before the scan")
        self.assertNotIn("platforms", app._cache, "the platform counts moved with the new game")
        self.assertIn(("task", "task-1"), client.calls)

    def test_a_scan_that_could_not_be_queued_watches_nothing(self):
        client = Client(forbid_scan=True)
        app = App(client)
        app.upload_rom("dreamcast", "game.chd", 4, Reader(b"abcd"))
        time.sleep(0.2)
        self.assertNotIn(("task", "task-1"), client.calls)


class UploadCheckTests(unittest.TestCase):
    """The pre-flight a retry depends on: no body is sent to learn this."""

    def test_a_name_romm_holds_is_reported_without_sending_anything(self):
        client = Client(existing=True)
        result = App(client).upload_check("dreamcast", "game.chd", 4)
        self.assertTrue(result["exists"])
        self.assertEqual(client.chunks, [])
        self.assertIn(("scan", [28], "quick"), client.calls)

    def test_a_free_name_closes_its_probe_session(self):
        client = Client()
        result = App(client).upload_check("dreamcast", "game.chd", 4)
        self.assertFalse(result["exists"])
        self.assertIn(("cancel", "abc-123"), client.calls,
                      "the probe session is closed so RomM does not hold a dead upload")
        self.assertNotIn(("scan", [28], "quick"), client.calls,
                         "nothing was uploaded, so there is nothing to scan")

    def test_the_size_decides_the_chunk_count_romm_is_asked_about(self):
        client = Client()
        App(client).upload_check("dreamcast", "game.chd", 10)
        self.assertEqual(client.calls[0], ("start", 28, "game.chd", 10, 3))

    def test_a_rejected_name_that_is_not_a_duplicate_is_reported(self):
        client = Client(start_error=RomMError("Nope.", 500))
        with self.assertRaises(Exception) as caught:
            App(client).upload_check("dreamcast", "game.chd", 4)
        self.assertEqual(getattr(caught.exception, "status", None), 500)


class AlreadyUploadedTests(unittest.TestCase):
    """A file RomM already holds is an upload that landed, not a failure.

    `upload/start` refuses a duplicate name, and a /complete that outlives the
    proxy's read timeout leaves exactly that state behind when the backend
    finished assembling anyway.
    """

    def test_a_name_romm_already_holds_is_reported_as_present(self):
        client = Client(existing=True)
        result = App(client).upload_rom("dreamcast", "game.chd", 4, Reader(b"abcd"))
        self.assertTrue(result["already_present"])
        self.assertEqual(result["bytes"], 0)
        self.assertEqual(client.chunks, [], "a file that is already there costs no bytes")
        self.assertIn(("scan", [28], "quick"), client.calls)

    def test_a_complete_that_timed_out_is_not_a_failure_when_the_file_landed(self):
        client = Client(complete_fails=True, landed=True)
        result = App(client).upload_rom("dreamcast", "game.chd", 4, Reader(b"abcd"))
        self.assertTrue(result["already_present"])
        self.assertEqual(result["bytes"], 4)
        self.assertNotIn(("cancel", "abc-123"), client.calls,
                         "a session whose file landed must not be cancelled")

    def test_a_complete_that_timed_out_and_lost_the_file_is_reported(self):
        client = Client(complete_fails=True, landed=False)
        with self.assertRaises(Exception) as caught:
            App(client).upload_rom("dreamcast", "game.chd", 4, Reader(b"abcd"))
        self.assertEqual(getattr(caught.exception, "status", None), 504)
        self.assertIn(("cancel", "probe-1"), client.calls, "the probe session is closed")
        self.assertIn(("cancel", "abc-123"), client.calls)


class ConcurrentScanTests(unittest.TestCase):
    """#538: two uploads joining one landed file must not overlap scans."""

    def test_two_uploads_on_one_platform_share_one_scan_post(self):
        client = Client()
        app: Any = App(client)
        barrier = threading.Barrier(2)
        results: list = []

        def run() -> None:
            barrier.wait()
            results.append(app._upload_result("dreamcast", 28, "game.chd", "", 4,
                                              already_present=False))

        threads = [threading.Thread(target=run) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        scans = [call for call in client.calls if call[0] == "scan"]
        self.assertEqual(len(scans), 1,
                         "the second uploader joins the in-flight scan instead of starting another")
        self.assertEqual([r["scan_task"] for r in results], ["task-1", "task-1"])


class ReadExactlyTests(unittest.TestCase):
    def test_a_short_socket_read_is_filled_up(self):
        self.assertEqual(_read_exactly(Reader(b"abcdef", piece=2), 5), b"abcde")

    def test_the_end_of_the_body_returns_what_there_was(self):
        self.assertEqual(_read_exactly(Reader(b"abc", piece=2), 10), b"abc")


if __name__ == "__main__":
    unittest.main()
