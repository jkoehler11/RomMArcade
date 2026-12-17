"""The titlebar's window controls are backend calls, and `serve` says so (#257).

A browser owns its own frame; only the desktop shell can move, resize or close
the window.  The page asks the same endpoint in both cases, so the one that
cannot is a 409 with a sentence rather than a button that does nothing.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from rommarcade.config import ConfigStore
from rommarcade.server import App


class WindowActionTests(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="rommarcade-window-")
        self.addCleanup(shutil.rmtree, self.home, True)
        patcher = mock.patch.dict(os.environ, {"ROMARCADE_HOME": self.home})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.app = App(ConfigStore())
        self.addCleanup(self.app.downloads.shutdown)
        self.addCleanup(self.app.updates.stop)

    def test_every_control_reaches_the_shell_hook(self):
        seen: list[tuple[str, object]] = []
        self.app.window_control = lambda action, value=None: seen.append((action, value)) or {"supported": True}
        for action in ("minimize", "maximize", "close"):
            status, _, payload = self.app.dispatch("POST", f"/api/window/{action}", {}, {})
            self.assertEqual(status, 200, payload)
            self.assertTrue(payload["supported"])
        self.assertEqual([action for action, _ in seen], ["minimize", "maximize", "close"])

    def test_fullscreen_still_toggles(self):
        seen: list[tuple[str, object]] = []
        self.app.window_control = lambda action, value=None: seen.append((action, value)) or {"supported": True}
        status, _, _ = self.app.dispatch("POST", "/api/window/fullscreen", {}, {"fullscreen": True})
        self.assertEqual(status, 200)
        self.assertEqual(seen, [("fullscreen", True)])

    def test_a_press_on_the_strip_asks_for_a_native_move(self):
        seen: list[tuple[str, object]] = []
        self.app.window_control = lambda action, value=None: seen.append((action, value)) or {"supported": True}
        status, _, payload = self.app.dispatch("POST", "/api/window/drag", {}, {"x": 120, "y": 14})
        self.assertEqual(status, 200, payload)
        self.assertEqual(seen, [("drag", {"x": 120, "y": 14})])

    def test_controls_is_a_fact_about_the_hook(self):
        _, _, payload = self.app.dispatch("GET", "/api/status", {}, None)
        self.assertFalse(payload["window"]["controls"], "serve has no window hook")
        self.app.window_control = lambda action, value=None: {"supported": True}
        _, _, payload = self.app.dispatch("GET", "/api/status", {}, None)
        self.assertTrue(payload["window"]["controls"])

    def test_the_browser_ui_says_there_is_no_window(self):
        status, _, payload = self.app.dispatch("POST", "/api/window/close", {}, {})
        self.assertEqual(status, 409)
        self.assertIn("browser UI", payload["error"])

    def test_status_says_whether_the_shell_draws_its_own_bar(self):
        # A browser has a frame, so `serve` says false even with the config on.
        self.app.config.update({"web": {"window": {"frameless": True}}})
        _, _, payload = self.app.dispatch("GET", "/api/status", {}, None)
        self.assertEqual(payload["window"], {"frameless": False, "movable": False, "controls": False, "maximized": False, "fullscreen": False})
        # The desktop shell sets what it actually created.
        self.app.window_frameless = True
        self.app.window_movable = True
        _, _, payload = self.app.dispatch("GET", "/api/status", {}, None)
        self.assertEqual(payload["window"], {"frameless": True, "movable": True, "controls": False, "maximized": False, "fullscreen": False})
        # A frame without a way to move it is a fact the UI has to see.
        self.app.window_movable = False
        _, _, payload = self.app.dispatch("GET", "/api/status", {}, None)
        self.assertEqual(payload["window"], {"frameless": True, "movable": False, "controls": False, "maximized": False, "fullscreen": False})
        # The launch seed: a window created maximized paints Restore first.
        self.app.window_maximized = {"maximized": True}
        _, _, payload = self.app.dispatch("GET", "/api/status", {}, None)
        self.assertTrue(payload["window"]["maximized"])
        self.app.window_maximized["maximized"] = False
        _, _, payload = self.app.dispatch("GET", "/api/status", {}, None)
        self.assertFalse(payload["window"]["maximized"])
        # Normal-mode fullscreen is a fact too, so the titlebar controls hide.
        self.app.window_fullscreen = {"fullscreen": True}
        _, _, payload = self.app.dispatch("GET", "/api/status", {}, None)
        self.assertTrue(payload["window"]["fullscreen"])
        self.app.window_fullscreen["fullscreen"] = False
        _, _, payload = self.app.dispatch("GET", "/api/status", {}, None)
        self.assertFalse(payload["window"]["fullscreen"])
