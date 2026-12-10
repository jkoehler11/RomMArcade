"""The concurrent-upload case, run against a server that models the real one.

Q4 was unanswerable for as long as the mock had no chunk or complete endpoint,
so the only evidence was a source reading. The mock now encodes what ROMulus
v0.1.5 actually does (byte-identical to upstream on this path):

  * `start` refuses a name only when the file is already in the platform folder,
    with the sentence the client string-matches on;
  * chunks are staged per session, so two `start` calls for one name both open;
  * `/complete` claims the destination with O_CREAT|O_EXCL, so exactly one
    session writes and the loser is told 409 without leaving bytes behind;
  * a platform upload creates no ROM row - the scan after it does.

That makes the answer testable rather than arguable: one game, one
"already there", never two rows and never a corrupted file.
"""

import json
import os
import socket
import subprocess
import sys
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rommarcade.romm import RomMClient, RomMError  # noqa: E402

GAMECUBE = 4
DATA = b"MOCK-CHUNK-" * 512
NAME = "QA Upload Race.gc"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class UploadRaceTests(unittest.TestCase):
    proc: subprocess.Popen

    @classmethod
    def setUpClass(cls) -> None:
        # Two ports: the mock stack puts its RomMArcade front-end on --port and
        # the fake RomM on --fake-port. The upload case belongs to the fake, so
        # pin it rather than guessing which of the two answered.
        cls.app_port, cls.romm_port = free_port(), free_port()
        cls.proc = subprocess.Popen(
            [sys.executable, os.path.join(ROOT, "dev", "mock_stack.py"),
             "--port", str(cls.app_port), "--fake-port", str(cls.romm_port)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True,
        )
        deadline = time.time() + 30
        url = f"http://127.0.0.1:{cls.romm_port}/api/platforms"
        auth = {"Authorization": "Bearer rmm_mocktoken"}
        while time.time() < deadline:
            try:
                request = urllib.request.Request(url, headers=auth)
                with urllib.request.urlopen(request, timeout=2) as response:
                    if response.status == 200:
                        break
            except OSError:
                time.sleep(0.2)
        else:
            cls.proc.kill()
            raise AssertionError("the fake RomM did not come up on %d" % cls.romm_port)
        # The front-end takes longer than the fake (it builds an EmuLibrary);
        # wait for it too, or the app-level case races a socket that isn't open.
        app_url = f"http://127.0.0.1:{cls.app_port}/api/status"
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(app_url, timeout=2) as response:
                    if response.status == 200:
                        break
            except OSError:
                time.sleep(0.2)
        else:
            cls.proc.kill()
            raise AssertionError("the RomMArcade front-end did not come up on %d" % cls.app_port)
        cls.client = RomMClient(f"http://127.0.0.1:{cls.romm_port}",
                                {"mode": "token", "token": "rmm_mocktoken"})

    @classmethod
    def tearDownClass(cls) -> None:
        cls.proc.terminate()
        try:
            cls.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            cls.proc.kill()

    def total(self) -> int:
        return int(self.client.json("GET", "/api/roms",
                                    params={"platform_id": GAMECUBE})["total"])

    def test_two_sessions_racing_one_name_produce_one_file(self) -> None:
        # Settle the library first: another test may have left an unscanned file,
        # and "the count moved by exactly one" has to mean this upload only.
        self.client.json("POST", "/api/tasks/scan", body={})
        before = self.total()
        sessions = [self.client.upload_start(GAMECUBE, NAME, len(DATA), 1) for _ in range(2)]
        self.assertEqual(len({s["upload_id"] for s in sessions}), 2,
                         "both sessions must open: no file exists yet, which is the whole race")

        outcomes: list[object] = []
        lock = threading.Lock()

        def finish(upload_id: str, barrier: threading.Barrier) -> None:
            self.client.upload_chunk(upload_id, 0, DATA)
            barrier.wait()
            try:
                self.client.upload_complete(upload_id)
                result: object = "completed"
            except RomMError as exc:
                result = exc.status
            with lock:
                outcomes.append(result)

        barrier = threading.Barrier(2)
        threads = [threading.Thread(target=finish, args=(s["upload_id"], barrier))
                   for s in sessions]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        self.assertEqual(sorted(map(str, outcomes)), ["409", "completed"],
                         "exactly one session may claim the destination: %r" % (outcomes,))

        # No row from the upload: this endpoint never creates one.
        self.assertEqual(self.total(), before,
                         "a platform upload must not create a ROM row")

        # The observable the app's recovery path reads: a fresh start now sees
        # the winner's file and refuses in the server's own words.
        with self.assertRaises(RomMError) as caught:
            self.client.upload_start(GAMECUBE, NAME, len(DATA), 1)
        self.assertEqual(caught.exception.status, 400)
        self.assertIn("already exists", str(caught.exception).lower())

        # The scan is what turns the file into a game - one, not two.
        self.client.json("POST", "/api/tasks/scan", body={})
        self.assertEqual(self.total(), before + 1)

    def test_the_refusal_is_the_servers_sentence(self) -> None:
        """A paraphrase here would test the app against our wording."""
        with self.assertRaises(RomMError) as caught:
            self.client.upload_start(GAMECUBE, "Sonic Adventure (USA).chd", 1024, 1)
        self.assertEqual(caught.exception.status, 400)
        self.assertEqual(str(caught.exception).split(": ", 1)[-1],
                         "File Sonic Adventure (USA).chd already exists")

    def test_a_binary_chunk_body_is_not_parsed_as_json(self) -> None:
        """The old do_PUT called json.loads on every body and killed any upload."""
        session = self.client.upload_start(GAMECUBE, "QA Binary.gc", len(DATA), 1)
        self.client.upload_chunk(session["upload_id"], 0, DATA)  # raises on 500
        self.client.upload_complete(session["upload_id"])


    # -- the same case, through RomMArcade's own endpoint -------------------

    def app_total(self) -> int:
        with urllib.request.urlopen(
                f"http://127.0.0.1:{self.app_port}/api/roms?platform=nes&limit=1", timeout=10) as response:
            return int(json.loads(response.read())["total"])

    def post_upload(self, name: str, data: bytes, out: list) -> None:
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.app_port}/api/platforms/nes/upload"
            f"?name={urllib.parse.quote(name)}&size={len(data)}",
            data=data, method="POST",
            headers={"Content-Type": "application/octet-stream"})
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                payload = json.loads(response.read())
                out.append((response.status, bool(payload.get("already_present"))))
        except urllib.error.HTTPError as exc:
            out.append((exc.code, exc.read()[:200].decode("utf-8", "replace")))
        except Exception as exc:  # noqa: BLE001
            out.append(("ERR", f"{type(exc).__name__}: {exc}"))

    def test_two_simultaneous_uploads_through_the_app_create_one_game(self) -> None:
        """Q4, answered where it was asked: two POSTs, one game.

        Run on NES, not GameCube: the fake-level cases above left files in the
        GameCube folder, and their scan would move that count for reasons that
        have nothing to do with this test.

        The app streams both into RomM; the server's O_EXCL claim rejects the
        second write, and the app's landed-probe reports it as already there
        rather than as a failure. One game row, no duplicate, no error page.
        """
        before = self.app_total()
        data = b"QA-RACE-BYTES-" * 2048
        results: list = []
        barrier = threading.Barrier(2)

        def run() -> None:
            barrier.wait()
            self.post_upload("QA Through App.nes", data, results)

        threads = [threading.Thread(target=run) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=180)

        self.assertEqual(len(results), 2, results)
        self.assertEqual([status for status, _ in results], [200, 200],
                         "neither upload should surface an error: %r" % (results,))
        created = [flag for _, flag in results]
        self.assertEqual(sorted(created), [False, True],
                         "exactly one is the creator, the other joins it: %r" % (results,))
        self.assertEqual(self.app_total(), before + 1,
                         "two simultaneous uploads must produce one game, not two")


if __name__ == "__main__":
    unittest.main()
