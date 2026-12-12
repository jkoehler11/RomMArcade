"""The cross-type search: the ranking table, the field set, and the fan-out.

The ranking table is the contract the modal (#181) and the pane (#182) are built
against; the cold-build row is the one that decides whether the per-platform
fan-out for saves, states and BIOS is a design the cabinet can afford.
"""

from __future__ import annotations

import importlib
import os
import re
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rommarcade import search
from rommarcade.config import ConfigError
from rommarcade.romm import RomMClient, RomMError
from rommarcade.search import SearchIndex
from rommarcade.server import App, HttpError, _AppSearchSources, _state_files

# The call count below is the gate; this wall clock only has to catch an
# order-of-magnitude blow-up.  The stub builds in ~0.3 ms, so a literal 2x pin
# (0.6 ms) would redden on shared-runner jitter while telling us nothing: the
# exact per-platform fan-out is asserted, not inferred from milliseconds.
COLD_WALL_PIN_SECONDS = 0.05
# Warm rank: the number the modal actually feels, per #180.  It is printed, not
# asserted absolutely: a shared runner under contention blew past the 2x pin
# (qa: 273-465 ms), and a CPU-only calibration cannot normalise it either — it
# moved 6.6 -> 108.8 ms across idle/2x/4x/6x burners while the search moved
# 27.5 -> 520.5 ms, i.e. the ratio swung 4.2x -> 8.2x -> 7.5x -> 4.8x.  What is
# stable is scaling: the same query over 2k rows, timed in the same run, held
# p95(20k)/p95(2k) at 10.3x idle and 14.9-15.8x loaded (±3% loaded), and 6.6x /
# 12.7x / 5.6x at 2x/4x/6x burners.  So the assertion is growth against a
# 1/10-size pool, with a loose absolute tripwire.  It catches an
# order-of-magnitude regression (a per-keystroke fetch, an O(n^2) pass), not a
# 2x one; a 2x timing gate is not available on a shared box.
WARM_P95_BUDGET_MS = 200.0
SCALING_GATE = 25.0
ABSOLUTE_TRIPWIRE_MS = 1000.0


def _search_p95_ms(scale: int, queries: int = 20) -> float:
    """p95 of the same query shapes over a pool of `scale` games + tracks."""
    index = SearchIndex(StubSources(scale=scale))
    index.search("warm")  # build the pool outside the timed loop
    samples = []
    for number in range(queries):
        query = f"filler game {number:05d}" if number % 2 else f"filler track {number:05d}"
        started = time.perf_counter()
        result = index.search(query)
        samples.append((time.perf_counter() - started) * 1000)
        if not result["groups"]:  # pragma: no cover - the pool always answers this
            raise AssertionError(f"no hits for {query!r}")
    return sorted(samples)[max(0, int(queries * 0.95) - 1)]

SKIP_SLOW = os.environ.get("SKIP_SLOW", "") == "1"


def _load_note() -> str:
    """The box's own word for "the wall clock is not fair here", or "".

    At 20x nproc the tripwire reds (p95 1191-1748 ms) while the scaling gate
    stays green, and the cold pin red once at 55.7 ms against 50.  A wall clock
    on a starved box is measuring the neighbours, so only the *absolute*
    assertions stand down; the scaling assertion and the call counts run
    everywhere, because those are what catch a regression (#196).
    """
    try:
        load = os.getloadavg()[0]
        cpus = os.cpu_count() or 1
    except (AttributeError, OSError):  # pragma: no cover - Linux-only guard
        return ""
    if load > 2 * cpus:
        return f"load {load:.1f} on {cpus} cpus"
    return ""


def _skip_if_slow(test: unittest.TestCase) -> None:
    if SKIP_SLOW:
        print(f"skipped: SKIP_SLOW=1 ({test.id().split('.')[-1]})")
        test.skipTest("skipped: SKIP_SLOW=1")


ROM = {
    "id": 7, "name": "Chrono Trigger", "fs_name": "Chrono Trigger (USA).sfc",
    "platform_name": "Super Nintendo", "platform_fs_slug": "snes",
    "platform_slug": "snes", "size": 4 * 1024 * 1024,
}
TRACK = {
    "id": 404, "rom_id": 7, "title": "Chrono Trigger - Main Theme",
    "artist": "Yasunori Mitsuda", "album": "Chrono Trigger OST", "group": "Chrono Trigger OST",
    "duration": 95.0, "platform": "Super Nintendo", "platform_slug": "snes",
    "game": "Chrono Trigger",
}
SAVE = {
    "id": "save-1", "filename": "Chrono Trigger (USA).srm",
    "rom_key": "Chrono Trigger (USA)", "emulator": "retroarch", "size_bytes": 8192,
}
STATE = {"name": "Chrono Trigger (USA).state", "path": "/states/snes/Chrono Trigger (USA).state",
         "size": 2048}
BIOS = {"name": "chrono.bin", "status": "valid", "found": {"path": "/bios/snes/chrono.bin"},
        "required": True}
INSTALL = {"rom_id": 7, "path": "/games/snes/Chrono Trigger (USA).sfc", "size_bytes": 4 * 1024 * 1024}


class StubSources:
    """A source object whose calls are what the cold-build row counts."""

    def __init__(self, platforms=("snes", "gba"), fail=None, scale=0, setup_cause="", empty=()):
        self.calls: Counter[str] = Counter()
        self._platforms = [{"slug": key, "name": key.upper()} for key in platforms]
        self.fail = set(fail or ())
        self.scale = int(scale)
        self.setup_cause = setup_cause
        self.empty = set(empty)

    def local_setup_cause(self) -> str:
        self._count("setup")
        return self.setup_cause

    def _count(self, name: str) -> None:
        self.calls[name] += 1
        if name in self.fail or name.split(":")[0] in self.fail:
            raise ConnectionError("RomM did not answer")

    def games(self):
        self._count("games")
        rows = [dict(ROM)]
        for index in range(self.scale):
            rows.append({**ROM, "id": 10000 + index, "name": f"Filler Game {index:05d}"})
        return rows

    def tracks(self):
        self._count("tracks")
        rows = [dict(TRACK)]
        for index in range(self.scale):
            rows.append({**TRACK, "id": 500000 + index, "title": f"Filler Track {index:05d}"})
        return rows

    def installs(self):
        self._count("installs")
        return [(dict(INSTALL), dict(ROM))]

    def platforms(self):
        return list(self._platforms)

    def bios(self, platform):
        self._count(f"bios:{platform}")
        return [] if "bios" in self.empty else [dict(BIOS)]

    def saves(self, platform):
        self._count(f"saves:{platform}")
        return [] if "save" in self.empty else [(dict(SAVE), dict(ROM))]

    def states(self, platform):
        self._count(f"states:{platform}")
        return [] if "state" in self.empty else [(dict(STATE), dict(ROM))]


def _tier(ranked):
    if ranked is None:
        raise AssertionError("expected a rank, got None")
    return ranked


class RankingTests(unittest.TestCase):
    """One case per tier of the table in #180, highest first."""

    def test_prefix_on_title_outranks_everything(self):
        self.assertEqual(_tier(search.rank("chrono", "Chrono Trigger", "Squaresoft", "Sony")),
                         (search.TIER_TITLE_PREFIX, "title"))

    def test_word_start_on_title(self):
        self.assertEqual(_tier(search.rank("trigger", "Chrono Trigger", "", "")),
                         (search.TIER_TITLE_WORD, "title"))

    def test_substring_on_title(self):
        self.assertEqual(_tier(search.rank("rono", "Chrono Trigger", "", "")),
                         (search.TIER_TITLE_SUBSTRING, "title"))

    def test_subtitle_match(self):
        self.assertEqual(_tier(search.rank("mitsuda", "Main Theme", "Yasunori Mitsuda", "SNES")),
                         (search.TIER_SUBTITLE, "subtitle"))

    def test_platform_match_is_last(self):
        self.assertEqual(_tier(search.rank("super nintendo", "Chrono Trigger", "", "Super Nintendo")),
                         (search.TIER_PLATFORM, "platform"))

    def test_no_match_is_none(self):
        self.assertIsNone(search.rank("zelda", "Chrono Trigger", "Squaresoft", "SNES"))

    def test_prefix_beats_word_start_on_the_same_title(self):
        # "chrono" is both a prefix and a word start; the higher tier wins.
        prefix = _tier(search.rank("chrono", "Chrono Trigger"))
        word = _tier(search.rank("trigger", "Chrono Trigger"))
        self.assertGreater(prefix[0], word[0])

    def test_a_title_hit_beats_the_same_term_in_a_subtitle(self):
        title = search.rank("chrono", "Chrono Trigger", "chrono", "chrono")
        self.assertEqual(title, (search.TIER_TITLE_PREFIX, "title"))

    def test_case_and_whitespace_do_not_matter(self):
        self.assertEqual(_tier(search.rank("  chrono  ", "  CHRONO   TRIGGER ", "", "")),
                         (search.TIER_TITLE_PREFIX, "title"))


class TieBreakTests(unittest.TestCase):
    def test_ties_break_by_type_then_name(self):
        sources = StubSources()
        sources.games = lambda: [
            {"id": 2, "name": "Zelda II", "platform_fs_slug": "nes"},
            {"id": 1, "name": "Zelda", "platform_fs_slug": "nes"},
        ]
        index = SearchIndex(sources)
        result = index.search("zelda", types=["game"])
        self.assertEqual([hit["title"] for hit in result["groups"][0]["items"]],
                         ["Zelda", "Zelda II"])

    def test_the_same_query_twice_returns_the_same_order(self):
        index = SearchIndex(StubSources())
        first = index.search("chrono")
        second = index.search("chrono")
        self.assertEqual(
            [(group["type"], [hit["id"] for hit in group["items"]]) for group in first["groups"]],
            [(group["type"], [hit["id"] for hit in group["items"]]) for group in second["groups"]],
        )


class FieldSetTests(unittest.TestCase):
    def test_a_hit_for_each_of_the_six_types(self):
        result = SearchIndex(StubSources()).search("chrono")
        groups = {group["type"]: group for group in result["groups"]}
        self.assertEqual(set(groups), set(search.TYPES))
        for kind, group in groups.items():
            hit = group["items"][0]
            self.assertEqual(hit["type"], kind)
            for key in ("id", "title", "subtitle", "platform", "thumb", "route",
                        "score", "matched_field", "unavailable", "fields"):
                self.assertIn(key, hit, f"{kind} hit is missing {key}")
            self.assertIsNone(hit["unavailable"])
            self.assertIn(hit["matched_field"], ("title", "subtitle", "platform"))

    def test_routes_are_the_deeplinks_the_modal_opens(self):
        result = SearchIndex(StubSources()).search("chrono")
        routes = {group["type"]: group["items"][0]["route"] for group in result["groups"]}
        self.assertEqual(routes["game"], "/game/7")
        self.assertEqual(routes["soundtrack"], "/game/7/soundtrack")
        self.assertEqual(routes["save"], "/game/7/saves")
        self.assertEqual(routes["state"], "/game/7/states")
        self.assertEqual(routes["install"], "/installed")
        self.assertEqual(routes["bios"], "/platform/snes")

    def test_every_field_has_two_states(self):
        # A hit exists because its read returned it, so a field was read: absent
        # is `none`.  There is no per-row "unread"; failure is type-level.
        self.assertEqual(search.field("Size", ""), {"label": "Size", "value": "", "state": "none"})
        self.assertEqual(search.field("Size", "2.0 MB")["state"], "value")
        self.assertFalse(hasattr(search, "unread"))


class QueryTests(unittest.TestCase):
    def test_types_filter_narrows_the_pool(self):
        result = SearchIndex(StubSources()).search("chrono", types=["game", "bios"])
        self.assertEqual({group["type"] for group in result["groups"]}, {"game", "bios"})
        self.assertEqual(set(result["counts"]), {"game", "bios"})

    def test_an_unknown_type_names_the_allowed_values(self):
        with self.assertRaises(ValueError) as caught:
            SearchIndex(StubSources()).search("chrono", types=["game", "dlc"])
        self.assertIn("dlc", str(caught.exception))
        self.assertIn("soundtrack", str(caught.exception))

    def test_a_short_query_is_empty_and_says_why(self):
        result = SearchIndex(StubSources()).search(" c ")
        self.assertEqual(result["groups"], [])
        self.assertEqual(result["reason"], "query too short")
        self.assertEqual(result["total"], 0)

    def test_a_short_query_does_not_build_the_pool(self):
        sources = StubSources()
        SearchIndex(sources).search("a")
        self.assertEqual(sources.calls, Counter(), "no keystroke under 2 chars may read the library")

    def test_a_count_is_sent_for_every_requested_type(self):
        result = SearchIndex(StubSources()).search("chrono")
        self.assertEqual(set(result["counts"]), set(search.TYPES))
        self.assertTrue(all(count >= 1 for count in result["counts"].values()))


class FailureTests(unittest.TestCase):
    def test_one_source_failing_marks_only_that_type(self):
        index = SearchIndex(StubSources(fail=["tracks"]))
        result = index.search("chrono")
        self.assertEqual(result["unavailable"], {"soundtrack": "offline"})
        self.assertEqual(result["partial"], {})
        self.assertNotIn("soundtrack", {group["type"] for group in result["groups"]})
        self.assertIn("game", {group["type"] for group in result["groups"]})

    def test_every_platform_failing_takes_the_rows_with_it(self):
        # No platform answered, so there is no row to stand behind: the type is
        # unavailable, not partial.
        index = SearchIndex(StubSources(fail=["saves"]))
        result = index.search("chrono")
        self.assertEqual(result["unavailable"].get("save"), "offline")
        self.assertNotIn("save", result["partial"])
        self.assertNotIn("save", {group["type"] for group in result["groups"]})
        self.assertIsNone(result["counts"]["save"])

    def test_one_platform_failing_keeps_the_rows_and_says_partial(self):
        # The other platform's saves are real; dropping them would be a second
        # lie.  The count goes null because it is a floor, not a total.
        index = SearchIndex(StubSources(platforms=("snes", "gba"), fail=["saves:gba"]))
        result = index.search("chrono")
        self.assertEqual(result["partial"], {"save": "offline"})
        self.assertEqual(result["unavailable"], {})
        save = next(group for group in result["groups"] if group["type"] == "save")
        self.assertTrue(save["items"], "the rows that answered must still be there")
        self.assertIsNone(save["count"], "the group header must not print a floor (#195)")
        self.assertIsNone(result["counts"]["save"], "a partial count must not read as a total")
        self.assertEqual(result["counts"]["game"], 1)
        self.assertIsNone(result["total"], "a sum of floors is a floor; #181 renders this")

    def test_a_complete_result_still_sums(self):
        result = SearchIndex(StubSources()).search("chrono")
        self.assertEqual(result["total"], sum(result["counts"].values()))
        self.assertIsInstance(result["total"], int)

    def test_a_complete_group_carries_the_same_count_as_counts(self):
        result = SearchIndex(StubSources()).search("chrono")
        self.assertTrue(result["groups"])
        for group in result["groups"]:
            self.assertEqual(group["count"], result["counts"][group["type"]])

    def test_auth_and_server_failures_get_their_own_causes(self):
        class Auth(Exception):
            status = 403

        class Broken(Exception):
            status = 502

        self.assertEqual(search.cause_of(Auth()), "auth")
        self.assertEqual(search.cause_of(Broken()), "server_error")
        self.assertEqual(search.cause_of(ConnectionError()), "offline")

        class Missing(Exception):
            status = 404

        self.assertEqual(search.cause_of(Missing()), "unavailable",
                         "a server without the music API is not a server that did not answer")
        self.assertEqual(search.cause_of(RuntimeError()), "server_error")


class SingleFlightTests(unittest.TestCase):
    """#208: one cold build however many requests arrive while it runs."""

    class SlowSources(StubSources):
        def games(self):
            time.sleep(0.15)  # hold the build open long enough to pile up
            return super().games()

    def test_six_concurrent_cold_searches_share_one_build(self):
        sources = self.SlowSources(platforms=("snes", "gba"))
        index = SearchIndex(sources)
        results = []
        errors = []

        def ask(index):
            try:
                results.append(index.search("chrono"))
            except Exception as exc:  # noqa: BLE001 - a thread's failure must surface
                errors.append(exc)

        threads = [threading.Thread(target=ask, args=(index,)) for _ in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(5)

        self.assertEqual(errors, [])
        self.assertEqual(len(results), 6)
        expected = Counter({
            "games": 1, "tracks": 1, "installs": 1, "setup": 1,
            "bios:snes": 1, "bios:gba": 1, "saves:snes": 1, "saves:gba": 1,
            "states:snes": 1, "states:gba": 1,
        })
        self.assertEqual(sources.calls, expected, "six callers must not multiply the fan-out")
        self.assertTrue(all(result["counts"]["game"] == 1 for result in results))

    def test_a_failed_build_does_not_poison_the_next_search(self):
        # The event-shaped design's trap: a build that raises and leaves its
        # event set makes every later search join a finished build and return an
        # empty pool, which reads as a complete zero-hit answer.
        sources = StubSources()
        index = SearchIndex(sources)
        with mock.patch.object(search, "_build_pool", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                index.search("chrono")
        result = index.search("chrono")
        self.assertEqual(result["counts"]["game"], 1, "the next search must rebuild, not read empty")
        self.assertTrue(sources.calls["games"], "and it must actually reach the sources")


class ColdBuildTests(unittest.TestCase):
    def test_the_fan_out_is_exactly_one_read_per_source_plus_one_per_platform(self):
        sources = StubSources(platforms=("snes", "gba", "psx"))
        index = SearchIndex(sources)
        index.search("chrono")
        expected = Counter({
            "games": 1, "tracks": 1, "installs": 1, "setup": 1,
            "bios:snes": 1, "bios:gba": 1, "bios:psx": 1,
            "saves:snes": 1, "saves:gba": 1, "saves:psx": 1,
            "states:snes": 1, "states:gba": 1, "states:psx": 1,
        })
        self.assertEqual(sources.calls, expected)
        # 3 one-shot reads + the local-setup probe + 3 per-platform reads x N
        self.assertEqual(sum(sources.calls.values()), 4 + 3 * 3)

    def test_a_second_keystroke_reads_nothing(self):
        sources = StubSources()
        index = SearchIndex(sources)
        index.search("chrono")
        first = sum(sources.calls.values())
        index.search("chrono t")
        self.assertEqual(sum(sources.calls.values()), first, "the pool must be reused")

    def test_the_pool_expires_and_rebuilds_once(self):
        now = [100.0]
        sources = StubSources()
        index = SearchIndex(sources, ttl=10.0, clock=lambda: now[0])
        index.search("chrono")
        index.search("chrono t")
        now[0] += 11
        index.search("chrono")
        self.assertEqual(sources.calls["games"], 2)

    def test_wall_time_is_under_the_pin(self):
        _skip_if_slow(self)
        sources = StubSources(platforms=tuple(f"p{index}" for index in range(10)))
        index = SearchIndex(sources)
        started = time.perf_counter()
        index.search("chrono")
        elapsed = time.perf_counter() - started
        note = _load_note()
        print(f"cold pool build: {elapsed * 1000:.1f} ms for 3 + 3x10 source reads "
              f"(pin {COLD_WALL_PIN_SECONDS * 1000:.0f} ms"
              f"{'; pin not asserted: ' + note if note else ''})")
        if not note:
            self.assertLess(elapsed, COLD_WALL_PIN_SECONDS)


class WarmRankTests(unittest.TestCase):
    def test_p95_on_10k_games_plus_10k_tracks(self):
        _skip_if_slow(self)
        p95 = _search_p95_ms(10_000)
        # 40 queries on the small pool: 20 samples made the gate a ratio of two
        # near-maxima, and one lucky denominator was all that separated 14.6x
        # from the 25x gate.
        small = _search_p95_ms(1_000, queries=40)
        growth = p95 / small if small else float("inf")
        note = _load_note()
        print(f"warm rank over 20k rows: p95 {p95:.1f} ms; 2k-row p95 {small:.1f} ms; "
              f"growth {growth:.1f}x (gate {SCALING_GATE:.0f}x, tripwire "
              f"{ABSOLUTE_TRIPWIRE_MS:.0f} ms, what a person feels {WARM_P95_BUDGET_MS:.0f} ms"
              f"{'; tripwire not asserted: ' + note if note else ''})")
        self.assertLess(growth, SCALING_GATE,
                        f"10x the rows costs {growth:.1f}x the time: that is not linear")
        if not note:
            self.assertLess(p95, ABSOLUTE_TRIPWIRE_MS,
                            "an order of magnitude past the user budget is a regression, "
                            "not contention")


class OfflineProducerTests(unittest.TestCase):
    """#194: the absence cases, driven through the real client and `cause_of`."""

    def _failure(self, client):
        with self.assertRaises(RomMError) as caught:
            client.json("GET", "/api/status")
        return caught.exception

    def test_a_closed_port_is_offline(self):
        client = RomMClient("http://127.0.0.1:1", timeout=1.0)
        self.assertEqual(search.cause_of(self._failure(client)), "offline")

    def test_a_blackholed_address_is_offline(self):
        # TEST-NET-1 never routes; the connect times out rather than refusing.
        client = RomMClient("http://192.0.2.1", timeout=0.3)
        self.assertEqual(search.cause_of(self._failure(client)), "offline")

    def test_a_server_that_accepts_and_never_answers_is_offline(self):
        import socket
        import threading

        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]
        stop = threading.Event()

        def hang():
            try:
                conn, _address = listener.accept()
                stop.wait(3.0)
                conn.close()
            except OSError:
                pass

        thread = threading.Thread(target=hang, daemon=True)
        thread.start()
        try:
            client = RomMClient(f"http://127.0.0.1:{port}", timeout=0.3)
            self.assertEqual(search.cause_of(self._failure(client)), "offline")
        finally:
            stop.set()
            listener.close()
            thread.join(1.0)

    def test_the_kind_survives_the_client_wrapper(self):
        client = RomMClient("http://127.0.0.1:1", timeout=1.0)
        failure = self._failure(client)
        self.assertEqual(failure.status, 0)
        self.assertEqual(failure.kind, "offline", "the wrapper must record what it erased")


class NotConfiguredTests(unittest.TestCase):
    """#200: the malformed address is the honest producer for `not_configured`."""

    def test_an_empty_label_is_refused_before_a_request_exists(self):
        with self.assertRaises(ConfigError) as caught:
            RomMClient("http://romm..local:7676")
        self.assertEqual(search.cause_of(caught.exception), "not_configured")
        self.assertIn("empty part", str(caught.exception))

    def test_a_stored_bad_url_marks_the_type_not_configured(self):
        class Sources(StubSources):
            def games(self):
                raise ConfigError("The server URL has an empty part in its host name.")

        result = SearchIndex(Sources()).search("chrono")
        self.assertEqual(result["unavailable"], {"game": "not_configured"})

    def test_an_app_local_409_keeps_its_own_cause(self):
        # require_emulation's refusal is our switch, not RomM's missing API.
        self.assertEqual(
            search.cause_of(HttpError(409, "Emulator management is turned off.", code="emulation_off")),
            "emulation_off",
        )
        # A 409 without that code is still the server-not-offering answer.
        self.assertEqual(search.cause_of(HttpError(409, "EmuLibrary is unavailable.")), "unavailable")

    def test_the_response_names_its_source(self):
        # The copy keys on (cause, source): `not_configured` means "fix the
        # RomM address" locally and "add your keys" for the hosted index.
        self.assertEqual(SearchIndex(StubSources()).search("chrono")["source"], "local")
        hosted = SearchIndex(StubSources(), source="hosted")
        self.assertEqual(hosted.search("chrono")["source"], "hosted")
        self.assertEqual(hosted.search("z")["source"], "hosted",
                         "a short query must still say who would have answered")


class VocabularyTests(unittest.TestCase):
    """The two closed sets the copy table is keyed on (#183, #185)."""

    def test_every_cause_is_a_member_of_causes(self):
        class Auth(Exception):
            status = 401

        class Missing(Exception):
            status = 404

        class Broken(Exception):
            status = 503

        for exc in (Auth(), Missing(), Broken(), ConnectionError(), RuntimeError()):
            self.assertIn(search.cause_of(exc), search.CAUSES)

    def test_reasons_are_codes_from_the_closed_set(self):
        short = SearchIndex(StubSources()).search("z")
        self.assertIn(short["reason"], search.REASONS)
        self.assertEqual(SearchIndex(StubSources()).search("chrono")["reason"], "",
                         "a successful search carries no reason at all")

    def test_budget_spent_is_a_notice_not_a_cause(self):
        # A spent allowance still means the source answered; the modal shows an
        # amber notice, not the failure frame (#183/#185).
        self.assertIn("budget_spent", search.REASONS)
        self.assertNotIn("budget_spent", search.CAUSES)
        self.assertIn("not_configured", search.CAUSES)


class _FakeSearchApp:
    """The App search surface with its endpoints replaced by canned rows."""

    _lock = threading.RLock()
    search_index = App.search_index
    search = App.search

    def __init__(self, platforms=None, states_root=""):
        self._search_index = None
        self._platforms = platforms if platforms is not None else [
            {"id": 1, "name": "Super Nintendo", "fs_slug": "snes", "slug": "snes",
             "is_game_platform": True, "game_count": 1},
            {"id": 2, "name": "PlayStation", "fs_slug": "psx", "slug": "psx",
             "is_game_platform": True, "game_count": 0},
        ]
        self._states_root = states_root
        self.scanned: list[str] = []
        self.emulibrary = _FakeEmulibrary(self)

    def _shelf_roms(self, platform_key=None):
        return [dict(ROM)]

    def client(self, server=None):
        return _FakeClient()

    def game_installs(self):
        return [dict(INSTALL)]

    def platforms(self):
        return [dict(row) for row in self._platforms]

    def visibility_sets(self):
        return set(), set()

    def require_emulation(self):
        return {"enabled": True, "provider": "emulibrary"}

    def emulibrary_bios(self, platform):
        self.scanned.append(f"bios:{platform}")
        return {"groups": [{"files": [dict(BIOS)]}]}

    def emulibrary_saves(self, platform):
        self.scanned.append(f"saves:{platform}")
        return {"saves": [dict(SAVE)]}


class _FakeClient:
    def music_tracks(self, **params):
        self.params = params
        return {"items": [dict(TRACK)], "total": 1, "limit": params.get("limit", 1), "offset": 0}


class _FakeEmulibrary:
    def __init__(self, app):
        self.app = app

    def state_dir(self, platform):
        self.app.scanned.append(f"states:{platform}")
        return self.app._states_root


class UnconfiguredDeckTests(unittest.TestCase):
    """No EmuDeck folder is not an empty shelf (#222).

    `emulibrary.saves()` answers `[]` for a shelf it was never told about, so
    without this the panel prints a complete `Saves 0` for a read that never
    happened.
    """

    def test_no_deck_makes_the_local_types_null_and_skips_their_reads(self):
        sources = StubSources(setup_cause="emulation_not_configured")
        index = search.SearchIndex(sources)
        body = index.search("chrono")
        for kind in ("save", "state", "bios"):
            self.assertIsNone(body["counts"][kind], kind)
            self.assertEqual(body["unavailable"][kind], "emulation_not_configured", kind)
        self.assertEqual(sources.calls["save"], 0)
        self.assertEqual(sources.calls["state"], 0)
        self.assertEqual(sources.calls["bios"], 0)
        # The three that do not need a deck still answered.
        self.assertEqual(sources.calls["games"], 1)
        self.assertEqual(body["counts"]["game"], 1)

    def test_a_configured_deck_with_no_files_is_a_zero(self):
        sources = StubSources(empty=("bios", "save", "state"))  # configured, nothing in it
        body = search.SearchIndex(sources).search("chrono")
        for kind in ("save", "state", "bios"):
            self.assertEqual(body["counts"][kind], 0, kind)
            self.assertNotIn(kind, body["unavailable"])

    def test_the_fan_out_runs_when_the_deck_is_configured(self):
        sources = StubSources()
        search.SearchIndex(sources).search("chrono")
        self.assertEqual(sources.calls["saves:snes"], 1)
        self.assertEqual(sources.calls["saves:gba"], 1)
        self.assertEqual(sources.calls["states:snes"], 1)


PRODUCERS = {
    "offline": "tests.test_search.ProducerTests.test_an_unreachable_source_is_offline",
    "auth": "tests.test_search.ProducerTests.test_a_rejected_token_is_auth",
    "server_error": "tests.test_search.ProducerTests.test_a_500_is_server_error",
    "unavailable": "tests.test_search.ProducerTests.test_a_missing_api_is_unavailable",
    "not_configured": "tests.test_search.ProducerTests.test_an_unparseable_address_is_not_configured",
    "emulation_off": "tests.test_search.ProducerTests.test_the_switch_raises_emulation_off",
    "emulation_not_configured": "tests.test_search.ProducerTests.test_no_deck_answers_emulation_not_configured",
}


class _CodeServer(BaseHTTPRequestHandler):
    """Answers every request with the status in its path: the wire, not a mock."""

    def do_GET(self):  # noqa: N802 - the handler's contract
        try:
            code = int(self.path.strip("/").split("/")[0])
        except ValueError:
            code = 500
        body = b'{"detail": "stub"}'
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # silence the test output
        return


class ProducerTests(unittest.TestCase):
    """One test per cause, driving the code that actually produces it.

    Every row sets `CAUSE`, and the gate asserts it equals the table key, so a
    swapped row fails instead of passing under the wrong name.  The HTTP rows go
    through `RomMClient` against a local socket: constructing `HttpError` here
    would prove the `.status` branch against the wrong wrapper (#244).
    """

    server: ClassVar[ThreadingHTTPServer]
    base: ClassVar[str]

    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _CodeServer)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def _cause(self, code: int) -> str:
        client = RomMClient(self.base)
        with self.assertRaises(RomMError) as caught:
            client.json("GET", f"/{code}/api/status")
        return search.cause_of(caught.exception)

    def test_an_unreachable_source_is_offline(self):
        client = RomMClient("http://127.0.0.1:9")   # nothing listens on the discard port
        with self.assertRaises(RomMError) as caught:
            client.json("GET", "/api/status")
        self.assertEqual(search.cause_of(caught.exception), "offline")

    def test_a_rejected_token_is_auth(self):
        self.assertEqual(self._cause(401), "auth")

    def test_a_500_is_server_error(self):
        self.assertEqual(self._cause(500), "server_error")

    def test_a_missing_api_is_unavailable(self):
        self.assertEqual(self._cause(404), "unavailable")

    def test_an_unparseable_address_is_not_configured(self):
        # The constructor is the producer: `normalize_url` refuses before any
        # request exists, which is the point of the cause.
        with self.assertRaises(ConfigError) as caught:
            RomMClient("http://romm..local:7676")
        self.assertEqual(search.cause_of(caught.exception), "not_configured")

    def _app(self, tmp):
        from rommarcade.config import ConfigStore
        from rommarcade.server import App

        store = ConfigStore(os.path.join(tmp, "config.json"))
        app = App(store)
        self.addCleanup(app.downloads.shutdown)
        self.addCleanup(app.updates.stop)
        return app

    def test_the_switch_raises_emulation_off(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = self._app(tmp)
            app.config.update({"emulation": {"enabled": False}})
            with self.assertRaises(HttpError) as caught:
                app.require_emulation()
            self.assertEqual(search.cause_of(caught.exception), "emulation_off")

    def test_no_deck_answers_emulation_not_configured(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = self._app(tmp)
            app.emulibrary.status = lambda: {"available": True, "version": "test"}
            app.emulibrary.layout = lambda: {"configured": False}
            self.assertEqual(
                _AppSearchSources(app).local_setup_cause(),
                "emulation_not_configured",
            )
            app.emulibrary.layout = lambda: {"configured": True}
            self.assertEqual(_AppSearchSources(app).local_setup_cause(), "")


ProducerTests.test_an_unreachable_source_is_offline.CAUSE = "offline"
ProducerTests.test_a_rejected_token_is_auth.CAUSE = "auth"
ProducerTests.test_a_500_is_server_error.CAUSE = "server_error"
ProducerTests.test_a_missing_api_is_unavailable.CAUSE = "unavailable"
ProducerTests.test_an_unparseable_address_is_not_configured.CAUSE = "not_configured"
ProducerTests.test_the_switch_raises_emulation_off.CAUSE = "emulation_off"
ProducerTests.test_no_deck_answers_emulation_not_configured.CAUSE = "emulation_not_configured"


class ProducerGateTests(unittest.TestCase):
    """A cause with copy, a label and a route but no producer is dead copy.

    `test_every_cause_is_a_member_of_causes` checks the other direction — that
    whatever `cause_of` returns is a member — so a cause nobody raises passes
    every gate in the repo.  That is how `unread()` shipped green.
    """

    def test_every_cause_names_a_producer_that_runs(self):
        self.assertEqual(set(PRODUCERS), set(search.CAUSES),
                         "a cause with no producer, or a producer for a cause nobody sends")
        for cause, dotted in PRODUCERS.items():
            module_name, class_name, method = dotted.rsplit(".", 2)
            module = importlib.import_module(module_name)
            cls = getattr(module, class_name)
            # The row names the cause it proves, and the gate reads that claim:
            # two rows swapped is a copy-paste error this catches (#244).
            self.assertEqual(getattr(getattr(cls, method), "CAUSE", None), cause,
                             f"{dotted} does not claim {cause}")
            result = unittest.TestResult()
            unittest.TestSuite([cls(method)]).run(result)
            # A skipped or expected-failure test is a disabled producer, and it
            # lands in neither bucket, so a decorator could neuter the gate.
            self.assertFalse(
                result.failures or result.errors or result.skipped or result.expectedFailures,
                f"{cause}: {dotted} does not run to a pass",
            )
            self.assertEqual(result.testsRun, 1, f"{cause}: {dotted} did not run")


class VocabularyParityTests(unittest.TestCase):
    """The browser's cause list and the backend's are one set.

    The copy table's keys need no parse here: `Record<SearchCause, CauseCopy>`
    in `searchCopy.ts` makes a missing row — or an extra one — a type error,
    which is a stronger gate than a regex over indentation.
    """

    def test_the_frontend_vocabulary_is_the_backend_vocabulary(self):
        root = Path(__file__).resolve().parents[1] / "frontend" / "src" / "lib" / "search.ts"
        source = root.read_text()
        block = source.split("export const SEARCH_CAUSES = [", 1)[1].split("] as const", 1)[0]
        self.assertEqual(set(re.findall(r"'([a-z_]+)'", block)), set(search.CAUSES))


class AdapterTests(unittest.TestCase):
    def _states_root(self):
        import shutil
        import tempfile

        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        with open(os.path.join(root, "Chrono Trigger (USA).state"), "w", encoding="utf-8") as handle:
            handle.write("x")
        return root

    def test_the_route_reads_the_apps_own_rows(self):
        result = _FakeSearchApp(states_root=self._states_root()).search("chrono")
        groups = {group["type"]: group for group in result["groups"]}
        self.assertEqual(set(groups), set(search.TYPES))
        save = groups["save"]["items"][0]
        self.assertEqual(save["title"], "Chrono Trigger", "the save joins its game by stem")
        self.assertEqual(save["route"], "/game/7/saves")
        self.assertEqual(save["platform"], "Super Nintendo")
        state = groups["state"]["items"][0]
        self.assertEqual(state["route"], "/game/7/states")

    def test_platforms_without_games_are_not_scanned(self):
        app = _FakeSearchApp()
        app.search("chrono")
        self.assertEqual(app.scanned, ["bios:snes", "saves:snes", "states:snes"],
                         "a platform with no visible game has nothing to join to")

    def test_an_unknown_type_is_a_400_naming_the_allowed_set(self):
        with self.assertRaises(HttpError) as caught:
            _FakeSearchApp().search("chrono", types=["game", "dlc"])
        self.assertEqual(caught.exception.status, 400)
        self.assertIn("bios", str(caught.exception))

    def test_a_manual_is_a_field_with_a_url_not_a_seventh_type(self):
        # The scraped manual needs no file row and no file id (#191's retraction).
        rom = dict(ROM, has_manual=True)
        hit = search.game_candidate(rom)
        manual = next(item for item in hit["fields"] if item["label"] == "Manual")
        self.assertEqual(manual["value"], "PDF")
        self.assertEqual(manual["href"], "/api/media/7/manual")
        self.assertNotIn("route", manual, "a field's URL is not the hit's route")

    def test_a_game_without_a_manual_says_nothing(self):
        hit = search.game_candidate(dict(ROM, has_manual=False))
        self.assertNotIn("Manual", [item["label"] for item in hit["fields"]])

    def test_a_field_without_a_url_carries_no_href(self):
        plain = search.field("Platform", "SNES")
        self.assertNotIn("href", plain, "absence of an action is not a broken action")

    def test_state_files_skip_covers_temp_files_and_deep_trees(self):
        import tempfile

        with tempfile.TemporaryDirectory() as root:
            nested = os.path.join(root, "Mesen")
            os.makedirs(nested)
            for name in ("Game.state", "Game.state.png", "Game.state.tmp", ".hidden.state"):
                with open(os.path.join(nested, name), "w", encoding="utf-8") as handle:
                    handle.write("x")
            deep = os.path.join(root, "a", "b", "c")
            os.makedirs(deep)
            with open(os.path.join(deep, "Deep.state"), "w", encoding="utf-8") as handle:
                handle.write("x")
            names = sorted(name for name, _path, _size in _state_files(root))
        self.assertEqual(names, ["Game.state"], "only a real state, and only this shallow")


if __name__ == "__main__":
    unittest.main()
