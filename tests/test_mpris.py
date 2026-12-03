"""The MPRIS side of the jukebox: what the OS widget is told and what it sends.

The bridge only runs with PyGObject and a session bus, which CI does not have,
so the testable seam is the plain data: the metadata map, the command a widget
method means, and the queue the page later collects.  The GVariant assembly is a
one-line wrapper over `metadata_variant()`.
"""

from __future__ import annotations

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rommarcade import mpris
from rommarcade.mpris import PlayerState, command_for, track_path


def state_with(**values):
    state = PlayerState()
    payload = {
        "title": "All I Want", "artist": "Crazy Taxi", "album": "Crazy Taxi",
        "art": "http://127.0.0.1:8790/api/music/cover/42",
        "playing": True, "position": 67.0, "duration": 105.0,
        "shuffle": False, "loop": "None", "volume": 0.85,
        "track_id": "42", "can_next": True, "can_prev": True,
    }
    payload.update(values)
    state.update(payload)
    return state


class MetadataTest(unittest.TestCase):
    def test_track_id_is_an_object_path(self):
        self.assertEqual(track_path("42"), "/org/rommarcade/track/42")
        self.assertEqual(track_path(""), "/org/rommarcade/track/rommarcade")
        # Anything that is not path-safe cannot leak into the path.
        self.assertEqual(track_path("a/b c"), "/org/rommarcade/track/a_b_c")

    def test_metadata_carries_title_artist_length_and_art(self):
        metadata = state_with().mpris_metadata()
        self.assertEqual(metadata["mpris:trackid"], "/org/rommarcade/track/42")
        self.assertEqual(metadata["xesam:title"], "All I Want")
        self.assertEqual(metadata["xesam:artist"], ["Crazy Taxi"])
        self.assertEqual(metadata["xesam:album"], "Crazy Taxi")
        self.assertEqual(metadata["mpris:length"], 105_000_000)
        self.assertEqual(metadata["xesam:artUrl"], "http://127.0.0.1:8790/api/music/cover/42")

    def test_a_relative_art_path_is_not_a_url_and_is_dropped(self):
        # Sending the page's own `/api/...` route made the widget show no cover:
        # artUrl has to be loadable by a process that is not the page.
        metadata = state_with(art="/api/music/cover/42").mpris_metadata()
        self.assertNotIn("xesam:artUrl", metadata)

    def test_file_urls_are_accepted(self):
        metadata = state_with(art="file:///tmp/cover.png").mpris_metadata()
        self.assertEqual(metadata["xesam:artUrl"], "file:///tmp/cover.png")


class CommandTest(unittest.TestCase):
    def test_play_pause_is_the_page_toggle(self):
        # Media keyboards send PlayPause; the page had no case for it, so the
        # key did nothing while every button worked.
        self.assertEqual(command_for("PlayPause", ()), {"command": "toggle"})
        self.assertEqual(command_for("Play", ()), {"command": "play"})
        self.assertEqual(command_for("Pause", ()), {"command": "pause"})

    def test_next_and_previous(self):
        self.assertEqual(command_for("Next", ()), {"command": "next"})
        self.assertEqual(command_for("Previous", ()), {"command": "previous"})

    def test_seek_is_relative_and_set_position_is_absolute(self):
        self.assertEqual(command_for("Seek", (10_000_000,)), {"command": "seek", "offset": 10.0})
        self.assertEqual(
            command_for("SetPosition", ("/org/rommarcade/track/42", 30_000_000)),
            {"command": "seek", "position": 30.0},
        )

    def test_unknown_methods_are_ignored(self):
        self.assertIsNone(command_for("Whatever", ()))

    def test_property_writes_are_page_commands(self):
        self.assertEqual(command_for("Volume", ()), None)  # properties are not methods
        self.assertEqual(mpris._unpack(0.5), 0.5)

    def test_commands_queue_in_order(self):
        state = PlayerState()
        state.push("toggle")
        state.push("seek", offset=5)
        self.assertEqual(state.take_command(), {"command": "toggle"})
        self.assertEqual(state.take_command(), {"command": "seek", "offset": 5})
        self.assertIsNone(state.take_command())

    def test_the_queue_is_bounded(self):
        state = PlayerState()
        for _ in range(100):
            state.push("next")
        taken = 0
        while state.take_command() is not None:
            taken += 1
        self.assertEqual(taken, 32)


class PlayerRouteTest(unittest.TestCase):
    """The page's half of the contract: what `/api/player/command` returns.

    The bridge and the page were each internally consistent and still never
    worked together: the route wrapped the command in another `command` key, so
    the page's `switch` received an object where it expected an action name.
    """

    def setUp(self):
        import tempfile
        from unittest import mock

        self.tmp = tempfile.TemporaryDirectory()
        home = self.tmp.name
        self.env = mock.patch.dict(os.environ, {
            "HOME": home,
            "XDG_CONFIG_HOME": os.path.join(home, ".config"),
            "XDG_DATA_HOME": os.path.join(home, ".local", "share"),
            "XDG_CACHE_HOME": os.path.join(home, ".cache"),
            "XDG_RUNTIME_DIR": os.path.join(home, "run"),
        })
        self.env.start()
        os.makedirs(os.path.join(home, "run"), exist_ok=True)
        from rommarcade.server import App

        self.app = App()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def route(self):
        status, _headers, payload = self.app._api("GET", "/api/player/command", {}, None)
        self.assertEqual(status, 200)
        return payload

    def test_an_idle_page_is_told_there_is_nothing(self):
        self.assertEqual(self.route(), {"command": None})

    def test_the_command_and_its_argument_are_flat(self):
        self.app.player.push("toggle")
        self.assertEqual(self.route(), {"command": "toggle"})

    def test_a_seek_carries_its_offset_at_the_top_level(self):
        self.app.player.push("seek", offset=5)
        self.assertEqual(self.route(), {"command": "seek", "offset": 5})

    def test_one_command_per_poll(self):
        self.app.player.push("toggle")
        self.app.player.push("next")
        self.assertEqual(self.route()["command"], "toggle")
        self.assertEqual(self.route()["command"], "next")
        self.assertEqual(self.route()["command"], None)


if __name__ == "__main__":
    unittest.main()
