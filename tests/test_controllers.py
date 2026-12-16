"""Controller hardware profiles, Settings data and the Start-to-exit watcher."""

from __future__ import annotations

import os
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from rommarcade import controllers, padbridge
from rommarcade import controllers as controller_profiles
from rommarcade.config import ConfigStore
from rommarcade.server import App


def event(kind: int, code: int, value: int) -> bytes:
    return padbridge.EVENT.pack(0, 0, kind, code, value)


def bitmap(codes: list[int], min_words: int = 0) -> str:
    """A sysfs capability bitmap line, printed most-significant word first."""
    if not codes:
        return "0"
    width = max(max(codes) // 64 + 1, min_words)
    mask = 0
    for code in codes:
        mask |= 1 << int(code)
    words = [(mask >> (64 * (width - 1 - index))) & ((1 << 64) - 1) for index in range(width)]
    return " ".join(f"{word:x}" for word in words)


def write_event(root: Path, name: str, label: str, *, keys: list[int] | None = None,
                abs_codes: list[int] | None = None, vendor: int = 0,
                product: int = 0) -> None:
    device = root / name / "device"
    caps = device / "capabilities"
    caps.mkdir(parents=True)
    (device / "name").write_text(label + "\n", encoding="utf-8")
    (device / "id").mkdir()
    if vendor:
        (device / "id" / "vendor").write_text(f"{vendor:04x}\n", encoding="utf-8")
    if product:
        (device / "id" / "product").write_text(f"{product:04x}\n", encoding="utf-8")
    if keys is not None:
        (caps / "key").write_text(bitmap(keys), encoding="utf-8")
    if abs_codes is not None:
        (caps / "abs").write_text(bitmap(abs_codes), encoding="utf-8")


class ClassificationTests(unittest.TestCase):
    def test_the_name_tells_the_family(self) -> None:
        self.assertEqual(controllers.classify("Microsoft X-Box 360 pad", "030079f6de280000ff11000001000000"), "xbox")
        self.assertEqual(controllers.classify("Sony Interactive Entertainment Wireless Controller"), "playstation")
        self.assertEqual(controllers.classify("Pro Controller", "057e000000000000"), "nintendo")
        self.assertEqual(controllers.classify("Zero Delay Arcade USB Encoder"), "arcade")
        self.assertEqual(controllers.classify("Ultimarc I-PAC 2"), "arcade")
        self.assertEqual(controllers.classify("Generic USB Gamepad"), "generic")

    def test_auto_resolves_the_attached_hardware_and_keyboard_with_none(self) -> None:
        self.assertEqual(controllers.resolve_profile("auto", []), "keyboard")
        self.assertEqual(controllers.resolve_profile("auto", [{"kind": "xbox"}]), "xbox")
        self.assertEqual(controllers.resolve_profile("auto", [{"kind": "arcade"}]), "arcade")
        self.assertEqual(controllers.resolve_profile("playstation", [{"kind": "xbox"}]), "playstation")
        self.assertEqual(controllers.resolve_profile("nonsense", [{"kind": "xbox"}]), "xbox")

    def test_each_hardware_profile_gets_its_own_labels(self) -> None:
        self.assertEqual(controllers.labels_for("xbox")["accept"], "A")
        self.assertEqual(controllers.labels_for("playstation")["accept"], "Cross")
        self.assertEqual(controllers.labels_for("nintendo")["accept"], "A")
        self.assertEqual(controllers.labels_for("nintendo")["back"], "B")
        arcade = controllers.labels_for("arcade")
        self.assertEqual(arcade["move"], "Stick")
        self.assertEqual(arcade["accept"], "Button 1")
        self.assertEqual(arcade["back"], "Button 2")
        self.assertEqual(arcade["start"], "Start")
        keyboard = controllers.labels_for("keyboard")
        self.assertEqual(keyboard["accept"], "Enter")
        self.assertEqual(keyboard["start"], "1")

    def test_mapping_rows_name_every_action_once(self) -> None:
        rows = controllers.mapping_rows("arcade")
        actions = [row["action"] for row in rows]
        self.assertIn("Play or select", actions)
        self.assertIn("Exit game or leave", actions)
        self.assertEqual(len(actions), len(set(actions)))
        self.assertTrue(all(row["input"] for row in rows))

    def test_status_reports_the_effective_profile_and_override(self) -> None:
        payload = controllers.status("auto", controllers=[{"kind": "xbox", "name": "Pad"}])
        self.assertEqual(payload["profile"], "xbox")
        self.assertEqual(payload["profile_label"], "Xbox controller")
        self.assertEqual(payload["override"], "auto")
        self.assertEqual(payload["labels"]["accept"], "A")
        overridden = controllers.status("arcade", start_exits_game=False,
                                        controllers=[{"kind": "xbox", "name": "Pad"}])
        self.assertEqual(overridden["profile"], "arcade")
        self.assertEqual(overridden["override"], "arcade")
        self.assertFalse(overridden["start_exits_game"])


class DiscoveryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        # Xbox pad, arcade stick with axes and joystick buttons, keyboard encoder,
        # a d-pad-only pad (#370) and a plain keyboard that must be excluded.
        write_event(self.root, "event11", "Microsoft X-Box 360 pad",
                    keys=[padbridge.BTN_SOUTH, padbridge.BTN_EAST, 0x136, 0x137,
                          padbridge.BTN_SELECT, padbridge.BTN_START],
                    abs_codes=[padbridge.ABS_HAT0X, padbridge.ABS_HAT0Y],
                    vendor=0x045e, product=0x028e)
        write_event(self.root, "event12", "USB Arcade Joystick",
                    keys=[padbridge.BTN_TRIGGER, padbridge.BTN_THUMB],
                    abs_codes=[padbridge.ABS_X, padbridge.ABS_Y])
        write_event(self.root, "event13", "Ultimarc I-PAC 2",
                    keys=[1, 2, 30], abs_codes=[])
        write_event(self.root, "event14", "D-pad Pad",
                    keys=[padbridge.BTN_DPAD_UP, padbridge.BTN_DPAD_DOWN,
                          padbridge.BTN_DPAD_LEFT, padbridge.BTN_DPAD_RIGHT],
                    abs_codes=[padbridge.ABS_X, padbridge.ABS_Y])
        write_event(self.root, "event15", "AT Translated Set 2 keyboard",
                    keys=[1, 2, 30, 57, 105, padbridge.BTN_SOUTH], abs_codes=[])

    def test_finds_pads_and_encoders_and_skips_a_plain_keyboard(self) -> None:
        rows = controllers.detect_controllers(root=str(self.root), sdl=lambda: [])
        by_name = {row["name"]: row for row in rows}
        self.assertNotIn("AT Translated Set 2 keyboard", by_name)
        self.assertEqual(by_name["Microsoft X-Box 360 pad"]["kind"], "xbox")
        arcade = by_name["USB Arcade Joystick"]
        self.assertEqual(arcade["kind"], "arcade")
        self.assertIn("analog stick", arcade["capabilities"])
        self.assertEqual(arcade["vendor"], "")
        encoder = by_name["Ultimarc I-PAC 2"]
        self.assertEqual(encoder["kind"], "arcade")
        self.assertIn("keyboard encoder", encoder["capabilities"])
        dpad = by_name["D-pad Pad"]
        self.assertEqual(dpad["kind"], "generic")
        self.assertIn("d-pad buttons", dpad["capabilities"])
        self.assertEqual(by_name["Microsoft X-Box 360 pad"]["vendor"], "045e")
        self.assertEqual(by_name["Microsoft X-Box 360 pad"]["product"], "028e")

    def test_a_dpad_button_pad_with_no_hat_is_still_a_pad(self) -> None:
        root = self.root
        self.assertTrue(padbridge.is_pad(str(root), "event14"))
        self.assertTrue(padbridge.is_pad(str(root), "event12"))
        self.assertFalse(padbridge.is_pad(str(root), "event13"))
        self.assertFalse(padbridge.is_pad(str(root), "event15"))

    def test_start_paths_covers_pads_and_encoders_but_not_a_keyboard(self) -> None:
        paths = controllers.start_paths(str(self.root))
        self.assertIn("/dev/input/event11", paths)
        self.assertIn("/dev/input/event12", paths)
        self.assertIn("/dev/input/event13", paths)
        self.assertIn("/dev/input/event14", paths)
        self.assertNotIn("/dev/input/event15", paths)

    def test_the_same_controller_seen_by_sdl_is_not_listed_twice(self) -> None:
        sdl = [{"name": "Microsoft X-Box 360 pad", "guid": "030079f6de280000ff11000001000000"},
               {"name": "PlayStation Controller", "guid": "030000004c050000c405"}]
        rows = controllers.detect_controllers(root=str(self.root), sdl=lambda: sdl)
        names = [row["name"] for row in rows]
        self.assertEqual(names.count("Microsoft X-Box 360 pad"), 1)
        play = next(row for row in rows if row["name"] == "PlayStation Controller")
        self.assertEqual(play["kind"], "playstation")
        self.assertEqual(play["source"], "sdl")


class StartGestureTests(unittest.TestCase):
    def test_pad_start_is_a_single_press_edge(self) -> None:
        detector = controllers.StartDetector("xbox")
        self.assertTrue(detector.feed(padbridge.EV_KEY, padbridge.BTN_START, 1))
        self.assertFalse(detector.feed(padbridge.EV_KEY, padbridge.BTN_START, 2))
        self.assertFalse(detector.feed(padbridge.EV_KEY, padbridge.BTN_START, 0))
        self.assertTrue(detector.feed(padbridge.EV_KEY, padbridge.BTN_START, 1))
        self.assertFalse(detector.feed(padbridge.EV_KEY, padbridge.BTN_SELECT, 1))
        self.assertFalse(detector.feed(padbridge.EV_ABS, padbridge.ABS_HAT0X, 1))

    def test_an_arcade_encoder_start_key_is_the_one_key(self) -> None:
        arcade = controllers.StartDetector("arcade")
        keyboard = controllers.StartDetector("keyboard")
        xbox = controllers.StartDetector("xbox")
        self.assertTrue(arcade.feed(padbridge.EV_KEY, controllers.KEY_1, 1))
        self.assertFalse(arcade.feed(padbridge.EV_KEY, controllers.KEY_1, 2))
        self.assertFalse(arcade.feed(padbridge.EV_KEY, controllers.KEY_1, 0))
        self.assertTrue(keyboard.feed(padbridge.EV_KEY, controllers.KEY_1, 1))
        self.assertFalse(xbox.feed(padbridge.EV_KEY, controllers.KEY_1, 1))

    def test_watcher_fires_once_for_a_start_event_on_a_device(self) -> None:
        with tempfile.NamedTemporaryFile(delete=False) as handle:
            path = handle.name
            handle.write(event(padbridge.EV_KEY, padbridge.BTN_START, 1))
            handle.write(event(padbridge.EV_KEY, padbridge.BTN_START, 0))
        self.addCleanup(lambda: os.path.exists(path) and os.unlink(path))
        fired = threading.Event()
        watcher = controllers.StartWatcher([path], fired.set, profile="xbox")
        self.assertTrue(watcher.start())
        self.assertTrue(fired.wait(1.5), "Start did not reach the watcher")
        watcher.stop()

    def test_terminate_process_ends_a_session_leader(self) -> None:
        process = subprocess.Popen(["sleep", "30"], start_new_session=True)
        controllers.terminate_process(process, grace=1.0)
        self.assertIsNotNone(process.wait(timeout=3), "the emulator process was not ended")
        self.assertNotEqual(process.poll(), 0)


class ControllerSettingsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = self.tmp.name
        self.env = mock.patch.dict(os.environ, {"ROMARCADE_HOME": self.home, "HOME": self.home})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.store = ConfigStore()
        self.rows = [
            {"name": "Microsoft X-Box 360 pad", "kind": "xbox", "kind_label": "Xbox controller",
             "path": "/dev/input/event11", "source": "linux", "capabilities": ["hat"]},
        ]
        self.probe = mock.patch("rommarcade.controllers.detect_controllers", return_value=self.rows)
        self.probe.start()
        self.addCleanup(self.probe.stop)
        self.app = App(self.store)
        self.addCleanup(self.app.downloads.shutdown)

    def call(self, method: str, path: str, body=None):
        return self.app.dispatch(method, path, {}, body, {})

    def test_controllers_endpoint_and_settings_round_trip(self) -> None:
        status, _, payload = self.call("GET", "/api/controllers")
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["profile"], "xbox")
        self.assertEqual(payload["controllers"][0]["name"], "Microsoft X-Box 360 pad")
        self.assertTrue(payload["start_exits_game"])
        self.assertIn("Play or select", [row["action"] for row in payload["mappings"]])

        # An operator can tell Big Picture an unrecognised stick is arcade and
        # turn off the Start-to-exit shortcut.
        status, _, saved = self.call(
            "PUT", "/api/config",
            {"controller": {"profile": "arcade", "start_exits_game": False}},
        )
        self.assertEqual(status, 200, saved)
        self.assertEqual(self.store.get()["controller"]["profile"], "arcade")

        status, _, payload = self.call("GET", "/api/controllers")
        self.assertEqual(status, 200)
        self.assertEqual(payload["profile"], "arcade")
        self.assertEqual(payload["override"], "arcade")
        self.assertEqual(payload["labels"]["accept"], "Button 1")
        self.assertFalse(payload["start_exits_game"])

        status, _, status_payload = self.call("GET", "/api/status")
        self.assertEqual(status, 200)
        self.assertEqual(status_payload["controller"]["profile"], "arcade")
        self.assertNotIn("controllers", status_payload["controller"], "status carries the summary only")
        self.assertFalse(status_payload["game_session"]["active"])

    def test_an_unknown_profile_falls_back_to_auto(self) -> None:
        status, _, payload = self.call("PUT", "/api/config", {"controller": {"profile": "banana"}})
        self.assertEqual(status, 200, payload)
        self.assertEqual(self.store.get()["controller"]["profile"], "auto")

    def test_the_game_session_is_reported_and_ended_by_stop(self) -> None:
        events: list[tuple[str, dict]] = []
        self.app.game_hook = lambda kind, session: events.append((kind, session))

        class FakeProcess:
            pid = None

            def __init__(self) -> None:
                self.terminated = False

            def poll(self):
                return None if not self.terminated else 0

            def terminate(self) -> None:
                self.terminated = True

            def kill(self) -> None:
                self.terminated = True

        process = FakeProcess()
        rom = {"id": 7, "name": "Chrono Trigger", "platform_fs_slug": "snes"}
        self.app._begin_game_session(process, rom, {"platform": "snes"}, "retroarch", time.time(), True)
        status, _, session = self.call("GET", "/api/game-session")
        self.assertEqual(status, 200)
        self.assertTrue(session["active"])
        self.assertEqual(session["name"], "Chrono Trigger")
        self.assertTrue(session["game_mode"])
        self.assertEqual([kind for kind, _ in events], ["started"])

        status, _, stopped = self.call("POST", "/api/play/stop")
        self.assertEqual(status, 200, stopped)
        self.assertTrue(stopped["stopped"])
        self.assertTrue(process.terminated)

        self.app._end_game_session(process)
        self.assertEqual([kind for kind, _ in events], ["started", "ended"])
        self.assertFalse(self.call("GET", "/api/game-session")[2]["active"])

    def test_start_exits_switch_skips_the_input_watcher(self) -> None:
        self.store.update({"controller": {"start_exits_game": False}})
        with mock.patch.object(controllers, "start_paths") as paths:
            self.app._start_start_watcher()
        paths.assert_not_called()


class GameWindowHookTests(unittest.TestCase):
    def test_big_picture_launch_minimizes_and_restores_but_a_library_launch_does_not(self) -> None:
        from rommarcade import desktop

        class FakeWindow:
            def __init__(self) -> None:
                self.calls: list[str] = []

            def minimize(self) -> None:
                self.calls.append("minimize")

            def show(self) -> None:
                self.calls.append("show")

            def restore(self) -> None:
                self.calls.append("restore")

            @property
            def on_top(self) -> bool:
                return False

            @on_top.setter
            def on_top(self, value: bool) -> None:
                if value:
                    self.calls.append("on_top")

        window = FakeWindow()
        with mock.patch.object(desktop, "_on_gui_loop", side_effect=lambda callback: callback()):
            desktop._game_window_event(window, "started", {"game_mode": False})
            self.assertEqual(window.calls, [])
            desktop._game_window_event(window, "started", {"game_mode": True})
            self.assertEqual(window.calls, ["minimize"])
            desktop._game_window_event(window, "ended", {"game_mode": True})
            self.assertEqual(window.calls, ["minimize", "show", "restore", "on_top"])


if __name__ == "__main__":
    unittest.main()
