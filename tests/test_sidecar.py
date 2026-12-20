"""The headless sidecar entry (`rommarcade sidecar`).

The Tauri shell spawns this child instead of owning a pywebview window.  It
must bind loopback only, honour ``--port 0`` with the port the OS assigned,
publish the handshake in the ready file (stdout is unusable in a windowed
Windows build), and exit when its parent is gone.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

from rommarcade import PRODUCT, __version__, kiosk, sidecar
from rommarcade.config import ConfigStore
from rommarcade.sidecar import write_ready_file


def _start_sidecar(home: str, ready: str) -> subprocess.Popen:
    env = {**os.environ, "ROMARCADE_HOME": home}
    return subprocess.Popen(
        [sys.executable, "-m", "rommarcade", "sidecar", "--port", "0", "--ready-file", ready],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        env=env,
        text=True,
    )


def _wait_ready(path: str, proc: subprocess.Popen, timeout: float = 30.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as handle:
                return json.load(handle)
        if proc.poll() is not None:
            detail = proc.stderr.read() if proc.stderr else ""
            raise AssertionError(f"sidecar exited early with {proc.returncode}: {detail}")
        time.sleep(0.05)
    raise AssertionError("ready file never appeared")


class SidecarTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="rommarcade-sidecar-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        self.ready = os.path.join(self.tmp, "run", "sidecar.json")

    def _stop(self, proc: subprocess.Popen) -> None:
        if proc.poll() is None:
            if proc.stdin:
                try:
                    proc.stdin.close()
                except OSError:
                    pass
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
        if proc.stderr:
            proc.stderr.close()

    def test_ready_file_handshake_and_loopback_status(self):
        proc = _start_sidecar(self.home, self.ready)
        self.addCleanup(self._stop, proc)
        data = _wait_ready(self.ready, proc)
        self.assertEqual(set(data) >= {"port", "pid", "version", "build"}, True, data)
        self.assertEqual(data["pid"], proc.pid)
        self.assertEqual(data["version"], __version__)
        self.assertIsInstance(data["build"], str)
        self.assertGreater(data["port"], 0)
        self.assertNotEqual(data["port"], 8790, "port 0 must not fall back to the configured port")
        self.assertTrue(os.path.isabs(data["log_path"]) and os.path.exists(data["log_path"]))
        with urllib.request.urlopen(f"http://127.0.0.1:{data['port']}/api/status", timeout=10) as response:
            status = json.loads(response.read() or b"{}")
        self.assertEqual(status.get("product"), PRODUCT)

    def test_listens_on_loopback_only(self):
        proc = _start_sidecar(self.home, self.ready)
        self.addCleanup(self._stop, proc)
        data = _wait_ready(self.ready, proc)
        try:
            lan = socket.gethostbyname(socket.gethostname())
        except OSError:
            lan = ""
        if not lan or lan.startswith("127."):
            self.skipTest("no non-loopback local address to probe")
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(2)
        try:
            with self.assertRaises(OSError, msg="sidecar answered on a non-loopback address"):
                sock.connect((lan, data["port"]))
        finally:
            sock.close()

    def test_stdin_close_makes_the_child_exit(self):
        proc = _start_sidecar(self.home, self.ready)
        self.addCleanup(self._stop, proc)
        _wait_ready(self.ready, proc)
        assert proc.stdin is not None
        proc.stdin.close()
        self.assertEqual(proc.wait(timeout=20), 0)

    def test_the_shell_session_opens_and_closes_the_write_gate(self):
        """The Rust core owns the unlock; the routes here must follow it."""
        os.makedirs(self.home, exist_ok=True)
        with mock.patch.dict(os.environ, {"ROMARCADE_HOME": self.home}):
            store = ConfigStore()
            secret = kiosk.hash_pin("4821")
            store.set_kiosk_secret(secret["pin_salt"], secret["pin_hash"])
            store.update({"lock": {"enabled": True}})
        proc = _start_sidecar(self.home, self.ready)
        self.addCleanup(self._stop, proc)
        port = _wait_ready(self.ready, proc)["port"]

        def write() -> int:
            request = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/config", method="PUT",
                data=b'{"ui": {"view": "list"}}',
                headers={"Content-Type": "application/json"},
            )
            try:
                with urllib.request.urlopen(request, timeout=20) as response:
                    return response.status
            except urllib.error.HTTPError as exc:
                exc.close()
                return exc.code

        def settles_at(line: str, expected: int) -> None:
            proc.stdin.write(line)
            proc.stdin.flush()
            deadline = time.time() + 10
            while (got := write()) != expected and time.time() < deadline:
                time.sleep(0.05)
            self.assertEqual(got, expected, line)

        self.assertEqual(write(), 403)
        settles_at("operator 600.000\n", 200)
        settles_at("operator 0.000\n", 403)

    def test_unreadable_shell_lines_leave_the_gate_alone(self):
        session = kiosk.OperatorSession(10)
        for line in (b"", b"operator", b"operator soon", b"operator inf", b"operator nan", b"other 600"):
            sidecar.shell_line(line, session)
            self.assertFalse(session.valid(None), line)
        sidecar.shell_line(b"operator 600.000", session)
        self.assertTrue(session.valid(None))
        session.revoke_all()
        self.assertFalse(session.valid(None))

    def test_port_zero_still_gets_a_port_when_8790_is_taken(self):
        holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        holder.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            holder.bind(("127.0.0.1", 8790))
            holder.listen(1)
        except OSError:
            holder.close()
            self.skipTest("8790 is already occupied on this machine")
        self.addCleanup(holder.close)
        proc = _start_sidecar(self.home, self.ready)
        self.addCleanup(self._stop, proc)
        data = _wait_ready(self.ready, proc)
        self.assertNotEqual(data["port"], 8790)
        with urllib.request.urlopen(f"http://127.0.0.1:{data['port']}/api/status", timeout=10) as response:
            self.assertEqual(json.loads(response.read() or b"{}").get("product"), PRODUCT)

    @unittest.skipUnless(os.name == "posix", "process liveness probe is POSIX-only")
    def test_killing_the_parent_leaves_no_orphan(self):
        # A stand-in parent that spawns the sidecar with an open stdin pipe and
        # then sleeps until killed, as a crashed shell would leave it.
        parent_proc_file = os.path.join(self.tmp, "parent.pid")
        script = (
            "import os, subprocess, sys, time\n"
            f"child = subprocess.Popen([sys.executable, '-m', 'rommarcade', 'sidecar', '--port', '0', "
            f"'--ready-file', {self.ready!r}], stdin=subprocess.PIPE)\n"
            f"open({parent_proc_file!r}, 'w').write(str(os.getpid()))\n"
            "time.sleep(120)\n"
        )
        parent = subprocess.Popen(
            [sys.executable, "-c", script],
            env={**os.environ, "ROMARCADE_HOME": self.home},
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            data = _wait_ready(self.ready, parent)
            child_pid = int(data["pid"])
            os.kill(parent.pid, signal.SIGKILL)
            parent.wait(timeout=10)
            deadline = time.time() + 20
            while time.time() < deadline:
                try:
                    os.kill(child_pid, 0)
                except ProcessLookupError:
                    break
                time.sleep(0.1)
            else:
                self.fail("sidecar child survived its parent")
        finally:
            if parent.poll() is None:
                parent.kill()
                parent.wait(timeout=5)

    def test_write_ready_file_replaces_atomically(self):
        target = os.path.join(self.tmp, "nested", "ready.json")
        write_ready_file(target, {"port": 1})
        write_ready_file(target, {"port": 2})
        with open(target, "r", encoding="utf-8") as handle:
            self.assertEqual(json.load(handle), {"port": 2})
        leftovers = [name for name in os.listdir(os.path.dirname(target)) if ".tmp." in name]
        self.assertEqual(leftovers, [])


class AudioGateTests(unittest.TestCase):
    """The sidecar App arms the Jukebox's GStreamer gate only on Linux (#520)."""

    def _flag_when_run_starts_serving(self, platform: str) -> bool:
        seen: list[bool] = []
        app = mock.MagicMock()
        app.jukebox_audio_check = False

        def server(*_args, **_kwargs):
            seen.append(bool(app.jukebox_audio_check))
            raise OSError("test stops before the listener")

        with mock.patch.object(sidecar.sys, "platform", platform), \
                mock.patch("rommarcade.config.ConfigStore"), \
                mock.patch("rommarcade.server.App", return_value=app), \
                mock.patch("rommarcade.server.Handler"), \
                mock.patch("rommarcade.server.Server", side_effect=server):
            self.assertEqual(sidecar.run(port=0), 1)
        self.assertEqual(len(seen), 1, "the listener construction is where the flag is read")
        return seen[0]

    def test_linux_arms_the_gate(self):
        self.assertTrue(self._flag_when_run_starts_serving("linux"))

    def test_windows_and_macos_leave_the_gate_off(self):
        self.assertFalse(self._flag_when_run_starts_serving("win32"))
        self.assertFalse(self._flag_when_run_starts_serving("darwin"))


if __name__ == "__main__":
    unittest.main()
