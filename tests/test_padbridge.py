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
        self.assertEqual(self.fire(1, padbridge.BTN_START, 1), [])
        self.assertEqual(self.fire(1, padbridge.BTN_SELECT, 1), ["exit"])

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
        reader = padbridge.PadReader(path, fired.append)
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
    """The wire, which is the half the packaged app failed without a trace."""

    def bridge(self, emit) -> padbridge.PadBridge:  # noqa: ANN001
        return padbridge.PadBridge(emit, log=lambda _m: None)

    def test_a_delivered_edge_is_counted_and_a_missing_hook_is_not(self) -> None:
        bridge = self.bridge(lambda name: True)
        self.assertTrue(bridge.send("a"))
        self.assertEqual(bridge.status()["delivered"], 1)
        self.assertEqual(bridge.status()["dropped"], 0)

        # `False` is the page saying "no hook yet": the edge did not arrive,
        # whatever the caller believes.
        bridge = self.bridge(lambda name: False)
        self.assertFalse(bridge.send("a"))
        self.assertEqual(bridge.status()["delivered"], 0)
        self.assertEqual(bridge.status()["dropped"], 1)

    def test_a_delivery_that_raises_is_recorded_rather_than_swallowed(self) -> None:
        def boom(name: str) -> bool:
            raise RuntimeError("evaluate_js: window is closing")

        bridge = self.bridge(boom)
        self.assertFalse(bridge.send("b-press"))
        status = bridge.status()
        self.assertEqual(status["dropped"], 1)
        self.assertIn("window is closing", str(status["last_error"]))

    def test_the_failure_is_logged_once_not_per_edge(self) -> None:
        lines: list[str] = []

        def boom(name: str) -> bool:
            raise RuntimeError("nope")

        bridge = padbridge.PadBridge(boom, log=lines.append)
        for _ in range(5):
            bridge.send("a")
        self.assertEqual(len([line for line in lines if "delivery failed" in line]), 1)
        self.assertEqual(bridge.status()["dropped"], 5)

    def test_readers_counts_open_devices_not_visible_nodes(self) -> None:
        bridge = self.bridge(lambda name: True)
        reader = padbridge.PadReader("/dev/input/event99", bridge.send)
        bridge._readers = [reader]
        bridge.pads = ["/dev/input/event11", "/dev/input/event12"]
        # Two nodes, one reader, and the reader never opened: the status has to
        # say that rather than repeat the kernel's view.
        self.assertEqual(bridge.status()["pads"], 2)
        self.assertEqual(bridge.status()["readers"], 0)
        reader.opened = True
        self.assertEqual(bridge.status()["readers"], 1)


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


if __name__ == "__main__":
    unittest.main()