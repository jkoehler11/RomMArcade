"""The pad bridge's pure half (#366).

WebKitGTK does not expose a pad that was attached before the page loaded, so
the cabinet reads the pad from the kernel and pushes edges in.  These rows pin
the two things that can drift silently: the event mapping, and the vocabulary
the page and this module have to share.
"""

from __future__ import annotations

import os
import re
import struct
import tempfile
import threading
import time
import unittest
from pathlib import Path

from rommarcade import padbridge


def event(kind: int, code: int, value: int) -> bytes:
    return padbridge.EVENT.pack(0, 0, kind, code, value)


class DecodeTests(unittest.TestCase):
    def test_reads_one_input_event(self) -> None:
        self.assertEqual(padbridge.decode(event(1, 0x130, 1)), (1, 0x130, 1))

    def test_a_partial_record_is_not_an_event(self) -> None:
        self.assertIsNone(padbridge.decode(event(1, 0x130, 1)[:12]))

    def test_the_record_is_the_size_the_kernel_writes(self) -> None:
        # 24 bytes on both shipped architectures; a mismatch here reads as a pad
        # that emits nothing rather than as a decoding bug.
        self.assertEqual(padbridge.EVENT_SIZE, 24)


class MappingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.state: dict[str, object] = {}

    def fire(self, kind: int, code: int, value: int) -> list[str]:
        return padbridge.edges_for(kind, code, value, self.state)

    def test_a_press_fires_once_and_autorepeat_does_not(self) -> None:
        self.assertEqual(self.fire(1, padbridge.BTN_SOUTH, 1), ["a"])
        self.assertEqual(self.fire(1, padbridge.BTN_SOUTH, 2), [])
        self.assertEqual(self.fire(1, padbridge.BTN_SOUTH, 2), [])
        self.assertEqual(self.fire(1, padbridge.BTN_SOUTH, 0), [])
        self.assertEqual(self.fire(1, padbridge.BTN_SOUTH, 1), ["a"])

    def test_b_reports_both_edges(self) -> None:
        # Tap is back and hold is leave, so the screen needs the release too.
        self.assertEqual(self.fire(1, padbridge.BTN_EAST, 1), ["b-press"])
        self.assertEqual(self.fire(1, padbridge.BTN_EAST, 0), ["b-release"])
        self.assertEqual(self.fire(1, padbridge.BTN_EAST, 0), [])

    def test_the_shoulders_fire_on_press(self) -> None:
        self.assertEqual(self.fire(1, padbridge.BTN_TL, 1), ["lb"])
        self.assertEqual(self.fire(1, padbridge.BTN_TR, 1), ["rb"])
        self.assertEqual(self.fire(1, padbridge.BTN_TL, 2), [])

    def test_the_hat_fires_a_direction_once_per_change(self) -> None:
        self.assertEqual(self.fire(3, padbridge.ABS_HAT0X, -1), ["left"])
        self.assertEqual(self.fire(3, padbridge.ABS_HAT0X, -1), [])
        self.assertEqual(self.fire(3, padbridge.ABS_HAT0X, 0), [])
        self.assertEqual(self.fire(3, padbridge.ABS_HAT0X, -1), ["left"])
        self.assertEqual(self.fire(3, padbridge.ABS_HAT0Y, 1), ["down"])

    def test_back_and_start_together_are_the_exit_sheet(self) -> None:
        self.assertEqual(self.fire(1, padbridge.BTN_SELECT, 1), [])
        self.assertEqual(self.fire(1, padbridge.BTN_START, 1), ["exit"])
        self.assertEqual(self.fire(1, padbridge.BTN_START, 0), [])
        self.assertEqual(self.fire(1, padbridge.BTN_SELECT, 0), [])
        # Start alone is the controller's own leave/exit-game press.
        self.assertEqual(self.fire(1, padbridge.BTN_START, 1), ["start"])
        self.assertEqual(self.fire(1, padbridge.BTN_START, 2), [])
        self.assertEqual(self.fire(1, padbridge.BTN_START, 0), [])
        self.assertEqual(self.fire(1, padbridge.BTN_SELECT, 1), [])
        self.assertEqual(self.fire(1, padbridge.BTN_START, 1), ["exit"])

    def test_dpad_reported_as_buttons_walks_like_a_hat(self) -> None:
        # #370: some pads report the d-pad as BTN_DPAD_* and have no hat axis.
        self.assertEqual(self.fire(1, padbridge.BTN_DPAD_LEFT, 1), ["left"])
        self.assertEqual(self.fire(1, padbridge.BTN_DPAD_LEFT, 2), [])
        self.assertEqual(self.fire(1, padbridge.BTN_DPAD_LEFT, 0), [])
        self.assertEqual(self.fire(1, padbridge.BTN_DPAD_DOWN, 1), ["down"])
        # The same direction from the hat while the d-pad is down is one edge.
        self.assertEqual(self.fire(3, padbridge.ABS_HAT0Y, 1), [])
        self.assertEqual(self.fire(1, padbridge.BTN_DPAD_DOWN, 1), [])
        self.assertEqual(self.fire(1, padbridge.BTN_DPAD_DOWN, 0), [])
        self.assertEqual(self.fire(3, padbridge.ABS_HAT0Y, 0), [])

    def test_an_arcade_stick_axis_moves_and_its_buttons_play_and_back(self) -> None:
        # A USB arcade stick reports ABS_X/ABS_Y and joystick buttons instead
        # of a hat and gamepad face buttons.
        self.assertEqual(self.fire(3, padbridge.ABS_X, 32767), ["right"])
        self.assertEqual(self.fire(3, padbridge.ABS_X, 32767), [])
        self.assertEqual(self.fire(3, padbridge.ABS_X, 0), [])
        self.assertEqual(self.fire(3, padbridge.ABS_X, -32768), ["left"])
        self.assertEqual(self.fire(3, padbridge.ABS_X, 0), [])
        self.assertEqual(self.fire(3, padbridge.ABS_Y, 32767), ["down"])
        self.assertEqual(self.fire(3, padbridge.ABS_Y, 0), [])
        self.assertEqual(self.fire(1, padbridge.BTN_TRIGGER, 1), ["a"])
        self.assertEqual(self.fire(1, padbridge.BTN_TRIGGER, 0), [])
        self.assertEqual(self.fire(1, padbridge.BTN_THUMB, 1), ["b-press"])
        self.assertEqual(self.fire(1, padbridge.BTN_THUMB, 0), ["b-release"])

    def test_a_narrow_axis_range_is_seen_through_its_own_limits(self) -> None:
        # A cheap arcade board with 0..255 axes never reaches the -32768
        # quarter threshold; with the kernel's range, centre drift stays quiet
        # and a full throw is a direction.
        state: dict[str, object] = {}
        ranges = {padbridge.ABS_X: (0, 255), padbridge.ABS_Y: (0, 255)}
        self.assertEqual(padbridge.edges_for(3, padbridge.ABS_X, 200, state, ranges=ranges), ["right"])
        self.assertEqual(padbridge.edges_for(3, padbridge.ABS_X, 128, state, ranges=ranges), [])
        self.assertEqual(padbridge.edges_for(3, padbridge.ABS_X, 40, state, ranges=ranges), ["left"])
        self.assertEqual(padbridge.edges_for(3, padbridge.ABS_Y, 200, state, ranges=ranges), ["down"])
        self.assertEqual(padbridge.edges_for(3, padbridge.ABS_Y, 250, state, ranges=ranges), [])

    def test_a_nintendo_pad_uses_its_labelled_a_and_b(self) -> None:
        state: dict[str, object] = {}
        # Switch's labelled A is the east/right face button (Linux BTN_EAST).
        self.assertEqual(padbridge.edges_for(1, padbridge.BTN_EAST, 1, state, profile="nintendo"), ["a"])
        self.assertEqual(padbridge.edges_for(1, padbridge.BTN_EAST, 0, state, profile="nintendo"), [])
        self.assertEqual(padbridge.edges_for(1, padbridge.BTN_SOUTH, 1, state, profile="nintendo"), ["b-press"])
        self.assertEqual(padbridge.edges_for(1, padbridge.BTN_SOUTH, 0, state, profile="nintendo"), ["b-release"])

    def test_keyboard_and_mouse_codes_are_ignored(self) -> None:
        # The same device family reports keys; a pad node that also carries a
        # keyboard must not move the shelf on a keystroke.
        self.assertEqual(self.fire(1, 30, 1), [])


class DiscoveryTests(unittest.TestCase):
    """The half that failed on real hardware, from captured lines.

    Both masks below are copies of what sysfs printed on the machine that
    found the bug, not fixtures written to suit the parser: a hand-built
    low-word-first mask reproduces the shipped bug and passes.
    """

    #: `event11`, the X-Box 360 pad.
    PAD_KEY = "7cdb000000000000 0 0 0 0"
    PAD_ABS = "3003f"
    #: `event4`, `RustDesk UInput Keyboard`: a key-only node.  A virtual
    #: keyboard can announce BTN_SOUTH as well, which is why the key mask alone
    #: is not a pad; the row below uses this node's shape rather than a mask
    #: typed to suit the parser.
    KEYBOARD_KEY = "1000f400 10000000 0 0 0 0 0"

    def _node(self, root: Path, name: str, key: str | None, abs_: str | None = None) -> None:
        node = root / name / "device" / "capabilities"
        node.mkdir(parents=True)
        if key is not None:
            (node / "key").write_text(key, encoding="utf-8")
        if abs_ is not None:
            (node / "abs").write_text(abs_, encoding="utf-8")

    def test_the_captured_pad_line_has_its_south_button_set(self) -> None:
        # sysfs prints most-significant word first: 0x7cdb000000000000 is bits
        # 256-319, so BTN_SOUTH (304) is bit 48 *of that first word*.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._node(root, "event11", self.PAD_KEY, self.PAD_ABS)
            self.assertTrue(padbridge._capabilities(str(root), "event11") >> padbridge.BTN_SOUTH & 1,
                            "BTN_SOUTH is not set in the captured pad line")
            self.assertTrue(padbridge.is_pad(str(root), "event11"))

    def test_the_south_button_alone_is_not_a_pad(self) -> None:
        # The pad's own captured key mask, with no absolute axis: the exact
        # shape a virtual keyboard that announces every key code presents.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._node(root, "event4", self.PAD_KEY)   # no `abs` file
            self.assertTrue(padbridge._capabilities(str(root), "event4") >> padbridge.BTN_SOUTH & 1,
                            "the row needs BTN_SOUTH set, or it proves nothing")
            self.assertFalse(padbridge.is_pad(str(root), "event4"))

    def test_a_key_with_no_axes_is_not_a_pad(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._node(root, "event11", self.PAD_KEY)   # no `abs` file
            self.assertFalse(padbridge.is_pad(str(root), "event11"))

    def test_finds_only_the_node_that_is_a_pad(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._node(root, "event4", self.KEYBOARD_KEY)
            self._node(root, "event0", "0 0 0 0 0 0 0 0", self.PAD_ABS)
            self.assertEqual(padbridge.find_pads(str(root)), [])

            self._node(root, "event11", self.PAD_KEY, self.PAD_ABS)
            self.assertEqual(padbridge.find_pads(str(root)), ["/dev/input/event11"])

    def test_a_node_with_no_capability_file_is_not_a_pad(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._node(root, "event0", None)
            self.assertEqual(padbridge.find_pads(str(root)), [])

    def test_a_missing_sysfs_is_an_empty_list_not_an_error(self) -> None:
        self.assertEqual(padbridge.find_pads("/nonexistent/input"), [])


class ReaderTests(unittest.TestCase):
    def test_a_recorded_stream_becomes_edges(self) -> None:
        with tempfile.NamedTemporaryFile(delete=False) as handle:
            handle.write(event(1, padbridge.BTN_SOUTH, 1))
            handle.write(event(3, padbridge.ABS_HAT0X, 1))
            handle.write(event(1, padbridge.BTN_SOUTH, 0))
            path = handle.name
        fired: list[str] = []
        reader = padbridge.PadReader(path, lambda name, _at: fired.append(name))
        thread = threading.Thread(target=reader.run, daemon=True)
        thread.start()
        time.sleep(0.2)
        reader.stop()
        thread.join(timeout=1.0)
        os.unlink(path)
        self.assertEqual(fired, ["a", "right"])


class VocabularyTests(unittest.TestCase):
    """The page's edge names and this module's are one list, not two."""

    def test_every_name_this_module_emits_exists_in_the_page(self) -> None:
        source = (Path(__file__).resolve().parents[1] / "frontend" / "src" / "lib" / "padIntent.ts").read_text(encoding="utf-8")
        # `PadName` is what an intent is decided on; `PadEvent` is what the edge
        # function emits, and B's two edges live there.  Both are the page's
        # vocabulary, so the union is what this module may say.
        page: set[str] = set()
        for pattern in (r"export type PadName =([^\n]+)", r"export type PadEvent =([^\n]+)"):
            match = re.search(pattern, source)
            self.assertIsNotNone(match, f"padIntent.ts no longer declares {pattern}")
            page |= set(re.findall(r"'([a-z-]+)'", match.group(1) if match else ""))
        emitted = set(padbridge.edge_names())
        self.assertTrue(emitted <= page, f"the page cannot name {sorted(emitted - page)}")
        # And the direction names are the ones `directionOf` narrows.
        self.assertTrue({"up", "down", "left", "right"} <= page)


class DeliveryTests(unittest.TestCase):
    """The ring the page pulls from, and the cursor it acknowledges (#375)."""

    def bridge(self, **kwargs) -> padbridge.PadBridge:  # noqa: ANN001
        return padbridge.PadBridge(log=kwargs.pop("log", lambda _m: None), **kwargs)

    def test_an_edge_waits_in_the_ring_until_the_page_pulls_it(self) -> None:
        bridge = self.bridge()
        bridge.deliver("a")
        status = bridge.status()
        # Read from the kernel but not yet acknowledged by the page.
        self.assertEqual(status["delivered"], 0)
        self.assertEqual(status["queued"], 1)
        self.assertEqual(status["inflight"], "a")
        self.assertEqual(status["dropped"], 0)
        result = bridge.poll(since=0, wait=0, client="c1")
        self.assertEqual([edge["name"] for edge in result["edges"]], ["a"])
        self.assertEqual(result["edges"][0]["seq"], 1)
        self.assertGreaterEqual(result["edges"][0]["age_ms"], 0)
        # Naming the cursor in the next poll is the ack.
        bridge.poll(since=1, wait=0, client="c1")
        status = bridge.status()
        self.assertEqual(status["delivered"], 1)
        self.assertEqual(status["queued"], 0)
        self.assertEqual(status["inflight"], "")

    def test_the_ring_is_bounded_and_eviction_is_counted_dropped(self) -> None:
        bridge = self.bridge(ring=2)
        bridge.deliver("a")
        bridge.deliver("b")
        bridge.deliver("c")
        result = bridge.poll(since=0, wait=0, client="c1")
        self.assertEqual([edge["name"] for edge in result["edges"]], ["b", "c"])
        self.assertEqual(bridge.status()["dropped"], 1)

    def test_a_readonly_poll_does_not_acknowledge(self) -> None:
        bridge = self.bridge()
        bridge.deliver("a")
        bridge.poll(since=1, wait=0, readonly=True)
        self.assertEqual(bridge.status()["delivered"], 0)

    def test_no_ack_for_two_seconds_names_the_oldest_edge(self) -> None:
        clock = [100.0]
        bridge = self.bridge(clock=lambda: clock[0], stale=2.0)
        bridge.deliver("b-press")
        clock[0] += 2.5
        status = bridge.status()
        self.assertEqual(status["inflight"], "b-press")
        self.assertGreaterEqual(int(status["age_ms"]), 2500)
        self.assertIn("no ack for", str(status["last_error"]))
        self.assertTrue(status["wedged"])
        # A later poll that acks clears the warning.
        bridge.poll(since=1, wait=0, client="c1")
        after = bridge.status()
        self.assertEqual(after["last_error"], "")
        self.assertFalse(after["wedged"])

    def test_a_hidden_window_is_not_reported_as_no_ack(self) -> None:
        clock = [100.0]
        bridge = self.bridge(clock=lambda: clock[0], stale=2.0)
        bridge.poll(since=0, wait=0, client="c1", visible=False)
        bridge.deliver("a")
        clock[0] += 5.0
        status = bridge.status()
        self.assertEqual(status["last_error"], "")
        self.assertFalse(status["wedged"])

    def test_a_waiting_poll_returns_as_soon_as_an_edge_arrives(self) -> None:
        bridge = self.bridge()
        threading.Timer(0.05, lambda: bridge.deliver("a")).start()
        started = time.monotonic()
        result = bridge.poll(since=0, wait=500, client="c1")
        elapsed = time.monotonic() - started
        self.assertEqual([edge["name"] for edge in result["edges"]], ["a"])
        self.assertLess(elapsed, 0.4, "the long-poll slept past the edge")

    def test_the_drop_log_latch_resets_after_an_ack(self) -> None:
        lines: list[str] = []
        bridge = self.bridge(ring=1, log=lines.append)
        bridge.deliver("a")
        bridge.deliver("b")            # evicts a -> one log line
        bridge.poll(since=2, wait=0, client="c1")
        bridge.deliver("c")            # a fresh drop after recovery logs again
        bridge.deliver("d")
        self.assertEqual(len([line for line in lines if "fell behind" in line]), 2)

    def test_readers_counts_open_devices_not_visible_nodes(self) -> None:
        bridge = self.bridge()
        reader = padbridge.PadReader("/dev/input/event99", bridge.deliver)
        bridge._readers = {"/dev/input/event99": reader}
        bridge.pads = ["/dev/input/event11", "/dev/input/event12"]
        # Two nodes, one reader, and the reader never opened: the status has to
        # say that rather than repeat the kernel's view.
        self.assertEqual(bridge.status()["pads"], 2)
        self.assertEqual(bridge.status()["readers"], 0)
        reader.opened = True
        self.assertEqual(bridge.status()["readers"], 1)
        # A reader that has left is not reading (#375): the field used to say
        # "open" for as long as the node stayed in sysfs.
        reader.opened = False
        self.assertEqual(bridge.status()["readers"], 0)

    def test_edges_carry_their_kernel_read_time(self) -> None:
        clock = [500.0]
        bridge = self.bridge(clock=lambda: clock[0])
        bridge.deliver("b-press", at=500.0)
        clock[0] += 0.8
        result = bridge.poll(since=0, wait=0, client="c1")
        # An edge that waited 800 ms before being pulled says so, so the page
        # can measure a hold from the kernel event rather than its arrival.
        self.assertGreaterEqual(result["edges"][0]["age_ms"], 800)


class ReaderLivenessTests(unittest.TestCase):
    """A pad whose reader leaves gets another one (#375).

    @hermes' fixture measured the shape: a node still in `find_pads()` whose
    reader had exited reported `pads 1, readers 1` with zero `pad-*` threads, and
    nothing ever started a reader again.  A directory is the portable version of
    "open succeeds, read fails" - the ACL revocation without the root.
    """

    def test_a_reader_that_left_clears_opened(self) -> None:
        with tempfile.NamedTemporaryFile(delete=False) as handle:
            handle.write(event(1, padbridge.BTN_SOUTH, 1))
            path = handle.name
        reader = padbridge.PadReader(path, lambda name, _at: None)
        thread = threading.Thread(target=reader.run, daemon=True)
        thread.start()
        time.sleep(0.1)
        self.assertTrue(reader.opened, "the reader never opened a readable file")
        reader.stop()
        thread.join(timeout=1.0)
        self.assertFalse(reader.opened, "a reader that has left still reported open")
        os.unlink(path)

    def test_the_scan_loop_is_what_replaces_it(self) -> None:
        # The row above drives `_supervise` directly, so it proves the policy and
        # not that the running bridge applies it: a scan loop that never called
        # it would pass that row and still leave the pad dead for the session.
        node = tempfile.mkdtemp()
        lines: list[str] = []
        bridge = padbridge.PadBridge(
            log=lines.append, poll=0.02, backoff_cap=0.05,
            discover=lambda root: [node],
        )
        bridge.BACKOFF = 0.05
        bridge.start()
        try:
            time.sleep(0.5)
            retries = [line for line in lines if "lost its reader" in line]
            self.assertGreaterEqual(len(retries), 2, lines)
            self.assertIn("controller(s) visible to the kernel", "\n".join(lines))
        finally:
            bridge.stop()
            os.rmdir(node)

    def test_a_dead_reader_is_replaced_and_the_retry_backs_off(self) -> None:
        node = tempfile.mkdtemp()
        clock = [1_000.0]
        lines: list[str] = []
        bridge = padbridge.PadBridge(
            log=lines.append,
            clock=lambda: clock[0],
            backoff_cap=60.0,
            discover=lambda root: [node],
        )
        bridge.pads = [node]

        bridge._supervise()                     # first reader, which dies at once
        time.sleep(0.15)
        bridge._supervise()
        retries = [line for line in lines if "lost its reader" in line]
        self.assertEqual(len(retries), 1, lines)
        self.assertIn("retrying in 2s", retries[0])
        # The backoff holds the next attempt: a node that fails every time must
        # not become a spin on a four-core cabinet.
        bridge._supervise()
        self.assertEqual(len([line for line in lines if "lost its reader" in line]), 1, lines)

        clock[0] += 3.0
        bridge._supervise()                     # now allowed, and it fails again
        time.sleep(0.15)
        bridge._supervise()
        retries = [line for line in lines if "lost its reader" in line]
        self.assertEqual(len(retries), 2, lines)
        self.assertIn("retrying in 4s", retries[1], "the delay did not double")
        self.assertEqual(bridge.status()["readers"], 0)
        os.rmdir(node)


class SynDroppedTests(unittest.TestCase):
    """The kernel's own overflow marker clears held state (#375)."""

    def test_syn_dropped_clears_held_state_and_the_next_press_fires(self) -> None:
        with tempfile.NamedTemporaryFile(delete=False) as handle:
            handle.write(event(1, padbridge.BTN_SOUTH, 1))
            handle.write(padbridge.EVENT.pack(0, 0, padbridge.EV_SYN, padbridge.SYN_DROPPED, 0))
            handle.write(event(1, padbridge.BTN_SOUTH, 1))
            path = handle.name
        fired: list[str] = []
        reader = padbridge.PadReader(path, lambda name, _at: fired.append(name))
        thread = threading.Thread(target=reader.run, daemon=True)
        thread.start()
        time.sleep(0.2)
        reader.stop()
        thread.join(timeout=1.0)
        os.unlink(path)
        # Without the clear, the second BTN_SOUTH press is suppressed because
        # the state still believes the button is held.
        self.assertEqual(fired, ["a", "a"])


class StatusTests(unittest.TestCase):
    """What the page is told, which decides whether it expects pushed edges."""

    def test_a_build_without_a_bridge_says_so(self) -> None:
        from rommarcade.server import App

        app = App.__new__(App)          # no server, no media bridge: the hook only
        self.assertEqual(app.pad_status(), {"bridge": False, "pads": 0})

    def test_a_hook_reports_what_it_anded(self) -> None:
        from rommarcade.server import App

        app = App.__new__(App)
        app.pad_hook = lambda: {"bridge": True, "pads": 2}
        self.assertEqual(app.pad_status(), {"bridge": True, "pads": 2})

    def test_a_hook_that_raises_is_not_a_500(self) -> None:
        from rommarcade.server import App

        app = App.__new__(App)

        def boom() -> dict[str, object]:
            raise RuntimeError("reader died")

        app.pad_hook = boom
        self.assertEqual(app.pad_status(), {"bridge": False, "pads": 0})


class PadEdgesRouteTests(unittest.TestCase):
    """`GET /api/pad/edges` is the wire the page pulls (#375)."""

    def setUp(self) -> None:
        import shutil
        from unittest import mock

        from rommarcade.config import ConfigStore
        from rommarcade.server import App

        self.home = tempfile.mkdtemp(prefix="rommarcade-pad-edges-")
        self.addCleanup(shutil.rmtree, self.home, True)
        patcher = mock.patch.dict(os.environ, {"ROMARCADE_HOME": self.home})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.app = App(ConfigStore())
        self.addCleanup(self.app.downloads.shutdown)
        self.addCleanup(self.app.updates.stop)

    def test_a_build_without_a_bridge_answers_an_empty_list(self) -> None:
        status, _, payload = self.app.dispatch("GET", "/api/pad/edges", {"since": ["0"]}, None)
        self.assertEqual(status, 200)
        self.assertEqual(payload["edges"], [])
        self.assertFalse(payload["bridge"])

    def test_the_route_polls_the_bridge_hook_and_passes_since_and_wait(self) -> None:
        seen: list[tuple[object, ...]] = []

        def fake(since=0, wait=0, client="", readonly=False, visible=True):
            seen.append((since, wait, client, readonly, visible))
            return {"edges": [{"seq": 3, "name": "a", "age_ms": 12}], "cursor": 3, "wait_ms": 250}

        self.app.pad_edges = fake
        status, _, payload = self.app.dispatch(
            "GET", "/api/pad/edges",
            {"since": ["2"], "wait": ["250"], "client": ["c1"], "readonly": ["1"], "visible": ["0"]},
            None,
        )
        self.assertEqual(status, 200)
        self.assertEqual(seen, [(2, 250, "c1", True, False)])
        self.assertEqual(payload["edges"][0]["name"], "a")
        self.assertTrue(payload["bridge"])

    def test_non_numeric_query_is_a_400_not_a_500(self) -> None:
        self.app.pad_edges = lambda *a, **k: {}
        status, _, payload = self.app.dispatch("GET", "/api/pad/edges", {"since": ["x"]}, None)
        self.assertEqual(status, 400)
        self.assertIn("error", payload)


if __name__ == "__main__":
    unittest.main()