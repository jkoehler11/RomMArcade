"""The mock's About-card fixtures have to be the app's own shape, not a sketch.

`dev/mock_stack.py --updates <state>` exists so the rebuild card can be
screenshotted without live GitHub.  A fixture that drifts from
`UpdateService.snapshot()` would photograph a card the app cannot render, which
is the failure mode a mock is supposed to remove — so the keys, the rebuild
sentence and the error text are all compared against the real service here.
"""
from __future__ import annotations

import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import rommarcade  # noqa: E402
from rommarcade.updates import UpdateService, clean_notes, release_build  # noqa: E402


def _mock_stack():
    path = os.path.join(ROOT, "dev", "mock_stack.py")
    spec = importlib.util.spec_from_file_location("mock_stack_under_test", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


MOCK = _mock_stack()


class as_release:
    """Stand the fixture on a real (version, build) pair, as `--build` does."""

    def __init__(self, version: str, build: str) -> None:
        self._want = (version, build)

    def __enter__(self):
        self._saved = (MOCK.SPOOF_VERSION, MOCK.SPOOF_BUILD)
        MOCK.SPOOF_VERSION, MOCK.SPOOF_BUILD = self._want
        return MOCK

    def __exit__(self, *exc) -> bool:
        MOCK.SPOOF_VERSION, MOCK.SPOOF_BUILD = self._saved
        return False


def _service(current: str, build: str) -> UpdateService:
    tmp = tempfile.mkdtemp(prefix="mock-updates-")
    return UpdateService(current=current, build=build, kind="appimage",
                         state_path=os.path.join(tmp, "state.json"),
                         download_dir=os.path.join(tmp, "updates"))


def _published(service: UpdateService, version: str, build: str) -> dict:
    """The snapshot the real service returns for that release."""
    service._state["checked_version"] = service._current
    service._state["checked_build"] = service._build
    service._state["release"] = {
        "version": version,
        "build": build,
        "name": f"RomMArcade {version}",
        "asset": {"name": MOCK.RELEASE_APPIMAGE, "size": MOCK.RELEASE_APPIMAGE_BYTES,
                  "url": "https://example.invalid/app"},
    }
    return service.snapshot()


class FixtureShape(unittest.TestCase):
    def test_every_state_carries_the_keys_the_app_returns(self) -> None:
        real = set(_published(_service("0.19.1", "261342c"), "0.19.1", "261342c").keys())
        for state in MOCK.UPDATE_STATES:
            with self.subTest(state=state):
                fixture = MOCK.update_fixture(state)
                self.assertEqual(set(fixture.keys()), real,
                                 f"{state} does not match UpdateService.snapshot()'s keys")

    def test_an_unknown_state_is_refused(self) -> None:
        with self.assertRaises(SystemExit):
            MOCK.update_fixture("nonsense")


class FixtureStates(unittest.TestCase):
    def test_rebuild_is_the_rc1_pair_against_the_final_build(self) -> None:
        with as_release("0.20.0", "aaae71d"):
            fixture = MOCK.update_fixture("rebuild")
        # Same version both sides — the state's whole point — and the version is
        # the running app's, so the fixture cannot describe a release this
        # process is not.
        # The rc1 -> final pair of 0.20.0; the app's own version (0.20.1) has a
        # single build and so cannot be a rebuild at all.
        self.assertEqual(fixture["current"], fixture["latest"])
        self.assertEqual(fixture["current"], "0.20.0")
        self.assertEqual((fixture["current_build"], fixture["build"]), ("aaae71d", "047cc79"))
        self.assertTrue(fixture["rebuild"] and fixture["available"] and fixture["can_install"])

    def test_the_rebuild_sentence_is_the_one_the_app_writes(self) -> None:
        # The mock repeats updates.py's rebuild branch; #105 changes both. This
        # is the test that fails when only one of them moves.
        with as_release("0.20.0", "aaae71d"):
            version = MOCK.update_fixture("rebuild")["latest"]
        real = _published(_service(version, "aaae71d"), version, "047cc79")
        self.assertTrue(real["rebuild"])
        with as_release("0.20.0", "aaae71d"):
            self.assertEqual(MOCK.update_fixture("rebuild")["state_note"], real["state_note"])
        # And the button's sentence is a different one, so the fixture cannot
        # put both jobs in one field the way it used to.
        with as_release("0.20.0", "aaae71d"):
            self.assertNotEqual(MOCK.update_fixture("rebuild")["install_note"], real["state_note"])

    def test_available_ahead_up_to_date_and_error_disagree_where_they_must(self) -> None:
        saved = (MOCK.SPOOF_VERSION, MOCK.SPOOF_BUILD)
        MOCK.SPOOF_VERSION, MOCK.SPOOF_BUILD = "0.20.0", "047cc79"
        try:
            self._states_disagree()
        finally:
            MOCK.SPOOF_VERSION, MOCK.SPOOF_BUILD = saved

    def _states_disagree(self) -> None:
        available = MOCK.update_fixture("available")
        self.assertTrue(available["available"])
        self.assertFalse(available["rebuild"])
        self.assertNotEqual(available["current"], available["latest"])

        ahead = MOCK.update_fixture("ahead")
        self.assertTrue(ahead["ahead"])
        self.assertFalse(ahead["available"])
        # The release it is ahead of still exists, so it has an asset; what it
        # must not do is offer to install anything.
        self.assertIsNotNone(ahead["asset"])
        self.assertFalse(ahead["can_install"])

        current = MOCK.update_fixture("up-to-date")
        self.assertFalse(current["available"] or current["rebuild"] or current["ahead"])
        self.assertEqual(current["build"], current["current_build"])

        unchecked = MOCK.update_fixture("unchecked")
        self.assertEqual((unchecked["latest"], unchecked["checked_at"], unchecked["error"]), ("", "", ""))

    def test_the_error_state_is_the_string_the_service_really_writes(self) -> None:
        service = _service("0.20.0", "047cc79")

        def refuse(request, timeout=None, context=None):  # noqa: ARG001
            raise urllib.error.URLError(ConnectionRefusedError(111, "Connection refused"))

        with mock.patch("rommarcade.updates.urllib.request.urlopen", refuse):
            real = service.check(force=True)
        self.assertEqual(MOCK.update_fixture("error")["error"], real["error"])
        self.assertEqual(MOCK.update_fixture("error")["error_detail"], real["error_detail"])

    def test_the_notes_are_what_the_service_serves_not_what_the_body_says(self) -> None:
        # Obtained from the app's own formatter over the committed fixture file
        # rather than copied: `UpdateService` stores `clean_notes(body)`, so a
        # fixture carrying the raw body photographs a card the app cannot
        # render.  The file is the input; the function is the expectation.
        state = MOCK.update_fixture("rebuild")
        body = MOCK.release_body(state["latest"])
        served = state["notes"]
        self.assertEqual(served, clean_notes(body))
        self.assertNotIn("##", served)
        self.assertNotIn("* ", served)
        self.assertNotIn("`", served)
        self.assertNotIn(" by @", served)
        self.assertNotEqual(served, body)

    def test_the_fixture_body_is_the_published_bytes_not_prose(self) -> None:
        # A hand-written body is how this fixture came to carry ten bullets and
        # zero attribution tails, which left the third rule uncovered and
        # unrenderable.  These are the facts the real page has.
        body = MOCK.release_body("0.20.0")
        self.assertEqual(len(body.rstrip()), 3812)
        self.assertEqual(body.count(" by @"), 27)
        self.assertEqual(
            [line for line in body.split("\n") if line.startswith("* ")].__len__(), 27,
        )
        # And it is long enough to truncate, which is the only state that
        # exercises MAX_NOTES.
        self.assertGreater(len(clean_notes(body)), 1500)

    def test_a_version_with_no_recorded_body_serves_the_newest_one(self) -> None:
        # A version bump used to fail here with FileNotFoundError, because the
        # file was named after the running version and a new version's body does
        # not exist until it is published. The mock is a render input, so the
        # newest recorded body stands in and says so on stderr.
        newest = max(MOCK._fixture_paths(), key=MOCK._fixture_version_key)
        with mock.patch("sys.stderr") as err:
            body = MOCK.release_body("9.9.9")
        with open(newest, encoding="utf-8") as handle:
            self.assertEqual(body, handle.read(), "the newest recorded body stands in")
        self.assertTrue(
            any("no recorded body for 9.9.9" in str(call) for call in err.write.call_args_list),
            "the substitution must be visible rather than silent",
        )

    def test_fixture_versions_sort_numerically_not_lexically(self) -> None:
        # release-0.20.10.md is newer than release-0.20.9.md; sorted() alone
        # puts 0.20.10 first, which would serve an older body as the newest.
        newer = os.path.join(MOCK.FIXTURE_DIR, "release-0.20.10.md")
        older = os.path.join(MOCK.FIXTURE_DIR, "release-0.20.9.md")
        self.assertGreater(MOCK._fixture_version_key(newer), MOCK._fixture_version_key(older))


class MachineItIsOn(unittest.TestCase):
    """The card describes the process it is in, in every state (qa's sweep).

    `available` and `no-build` used to hardcode `current: "0.19.1"`, so the card
    said the machine was on a version it was not, and lost the build stamp
    because `shownBuild` only prints it when the versions match.
    """

    def _as(self, version: str, build: str):
        class _Ctx:
            def __enter__(self_inner):
                self._saved = (MOCK.SPOOF_VERSION, MOCK.SPOOF_BUILD)
                MOCK.SPOOF_VERSION, MOCK.SPOOF_BUILD = version, build

            def __exit__(self_inner, *exc):
                MOCK.SPOOF_VERSION, MOCK.SPOOF_BUILD = self._saved

        return _Ctx()

    def test_current_is_the_running_version_and_build_in_every_state(self) -> None:
        # `rebuild` is exempt by design: it pins the release that was built
        # twice and stands on its older build, and its own row covers that.
        for state in MOCK.UPDATE_STATES:
            if state == "rebuild":
                continue
            with self.subTest(state=state), self._as("0.20.1", "6dbc698"):
                fixture = MOCK.update_fixture(state)
                self.assertEqual(fixture["current"], MOCK._app_version())
                self.assertEqual(fixture["current_build"], "6dbc698")

    def test_available_is_the_upgrade_that_is_actually_shipping(self) -> None:
        # One release behind, so the pair is 0.20.0 -> 0.20.1, not 0.19.1 ->
        # 0.20.0 two releases stale.
        with self._as("0.20.0", "047cc79"):
            fixture = MOCK.update_fixture("available")
        self.assertEqual((fixture["current"], fixture["current_build"]), ("0.20.0", "047cc79"))
        self.assertEqual((fixture["latest"], fixture["build"]), ("0.20.1", "6dbc698"))
        self.assertTrue(fixture["available"])

    def test_no_build_names_the_release_on_the_machine_and_withholds_the_plan_note(self) -> None:
        with self._as("0.20.0", "047cc79"):
            fixture = MOCK.update_fixture("no-build")
        self.assertEqual((fixture["current"], fixture["current_build"]), ("0.20.0", "047cc79"))
        self.assertEqual(fixture["latest"], "0.20.1")
        self.assertIsNone(fixture["asset"])
        self.assertEqual(fixture["install_note"], "", "no action, so nothing describes one")
        self.assertIn("0.20.1 release has no build", fixture["state_note"])

    def test_rebuild_is_the_older_build_of_the_release_built_twice(self) -> None:
        with self._as("0.20.0", "aaae71d"):
            fixture = MOCK.update_fixture("rebuild")
        self.assertEqual((fixture["current"], fixture["current_build"]), ("0.20.0", "aaae71d"))
        self.assertEqual((fixture["latest"], fixture["build"]), ("0.20.0", "047cc79"))


class RebuildNeedsTheFlag(unittest.TestCase):
    """`--updates rebuild` without `--build` renders a machine the process is not."""

    def test_a_bare_rebuild_refuses_and_names_the_flag(self) -> None:
        with self.assertRaises(SystemExit) as caught:
            MOCK.check_armed("rebuild", "")
        self.assertIn("--build aaae71d", str(caught.exception.code))

    def test_the_armed_form_passes(self) -> None:
        MOCK.check_armed("rebuild", "aaae71d")  # no raise

    def test_every_other_state_needs_no_build(self) -> None:
        for state in MOCK.UPDATE_STATES:
            if state == "rebuild":
                continue
            with self.subTest(state=state):
                MOCK.check_armed(state, "")

    def test_a_known_build_from_the_wrong_release_refuses(self) -> None:
        # qa's counterexample: 6dbc698 is 0.20.1's only build, and rebuild pins
        # 0.20.0 — a pair outside RELEASES, arriving through the CLI.
        with as_release("0.20.1", "6dbc698"), self.assertRaises(SystemExit) as caught:
            MOCK.check_armed("rebuild", "6dbc698")
        self.assertIn("no release ever had that pair", str(caught.exception.code))

    def test_the_newer_build_of_the_pair_refuses(self) -> None:
        # ux's counterexample: both sides are the same build and the card would
        # still offer to install it.  Membership passes; the flags do not.
        with as_release("0.20.0", "047cc79"), self.assertRaises(SystemExit) as caught:
            MOCK.check_armed("rebuild", "047cc79")
        message = str(caught.exception.code)
        self.assertIn("compare_release() makes that", message)
        self.assertIn("--build aaae71d", message, "the refusal names the build the state needs")

    def test_a_full_sha_is_the_same_build_as_its_stamp(self) -> None:
        # `git rev-parse HEAD` prints 40 characters and a recipe is exactly where
        # someone pastes it; build_key() is what the app compares by.
        full = "047cc793cf8ec7b6df5b8b1aa4a49e0a6f9d3ad2"
        self.assertEqual(MOCK.normalise_build(full), "047cc79")
        self.assertEqual(MOCK.version_of_build(MOCK.normalise_build(full)), "0.20.0")
        with as_release("0.20.0", "aaae71d"):
            MOCK.check_armed("available", full)  # no raise

    def test_an_uppercase_sha_is_the_same_build(self) -> None:
        with as_release("0.20.0", "aaae71d"):
            MOCK.check_armed("rebuild", "AAAE71D")  # no raise
        self.assertEqual(MOCK.normalise_build("AAAE71D"), "aaae71d")

    def test_an_unknown_build_refuses_by_name(self) -> None:
        with self.assertRaises(SystemExit) as caught:
            MOCK.check_armed("", "deadbee")
        self.assertIn("no release shipped 'deadbee'", str(caught.exception.code))

    def test_the_armed_pair_and_every_honest_state_pass(self) -> None:
        with as_release("0.20.0", "aaae71d"):
            MOCK.check_armed("rebuild", "aaae71d")
        with as_release("0.20.1", "6dbc698"):
            for state in MOCK.UPDATE_STATES:
                if state == "rebuild":
                    continue
                with self.subTest(state=state):
                    MOCK.check_armed(state, "6dbc698")


class AnUnpublishedVersion(unittest.TestCase):
    """The bump commit, before a tag: recorded, and not a release."""

    # A version that is always unpublished, so these rows keep testing the
    # semantics after every real release has a build.
    UNPUBLISHED = "9.9.9"

    def _table_with(self, version: str) -> dict:
        return {**MOCK.RELEASES, version: []}

    def test_it_is_not_newer_than_the_release_before_it(self) -> None:
        # If `_newer_than` counted a buildless version, `--updates available`
        # would reach `_builds(newer)[-1]` on an empty list and die.
        with mock.patch.object(MOCK, "RELEASES", self._table_with(self.UNPUBLISHED)):
            newest_published = MOCK._published()[-1]
            self.assertNotIn(self.UNPUBLISHED, MOCK._published())
            self.assertEqual(MOCK._newer_than(MOCK._older_than(self.UNPUBLISHED)), "")
            self.assertEqual(MOCK._older_than(self.UNPUBLISHED), newest_published)
            self.assertEqual(MOCK._builds(self.UNPUBLISHED), [])
            self.assertEqual(MOCK._app_build(self.UNPUBLISHED), "", "no published stamp to print")

    def test_up_to_date_degrades_rather_than_naming_a_release_that_does_not_exist(self) -> None:
        version = self.UNPUBLISHED
        out = io.StringIO()
        with mock.patch.object(MOCK, "RELEASES", self._table_with(version)), \
                mock.patch("sys.stderr", out), mock.patch.object(MOCK, "SPOOF_VERSION", version), \
                mock.patch.object(MOCK, "SPOOF_BUILD", ""):
            fixture = MOCK.update_fixture("up-to-date")
            self.assertIn("does not exist yet", out.getvalue())
            self.assertTrue(fixture["ahead"], "an unpublished build is ahead of the newest release")
            self.assertIn(fixture["latest"], MOCK._published(),
                          "the card must name a release that exists")


class TheNotesBound(unittest.TestCase):
    def test_the_marker_is_outside_the_cap_and_the_bound_is_both(self) -> None:
        # `MAX_NOTES` bounds the body; the marker is appended after the cut, so
        # the served string is up to MAX_NOTES + len(marker) and nothing may
        # claim otherwise.  The real 0.20.0 body is the case that truncates.
        from rommarcade.updates import MAX_NOTES, NOTES_MARKER, clean_notes

        body = clean_notes(MOCK.release_body("0.20.0"))
        self.assertGreater(len(body), MAX_NOTES - len(NOTES_MARKER))
        self.assertLessEqual(len(body), MAX_NOTES + len(NOTES_MARKER))
        if len(body) > MAX_NOTES:
            self.assertTrue(body.endswith(MOCK.NOTES_MARKER if hasattr(MOCK, "NOTES_MARKER") else NOTES_MARKER))
            self.assertLessEqual(len(body) - len(NOTES_MARKER), MAX_NOTES,
                                 "the body the marker is appended to must fit the cap")


class TheTableIsChecked(unittest.TestCase):
    """`RELEASES` is the last hand-written thing in this fixture; these rows see it.

    Both halves of "publishing is not recording": the running version has to be
    in the table, and the table's newest build has to be the one its own
    committed body names.  The second is the one membership cannot make — a
    wrong sha typed into `RELEASES` passes the boot guard, because membership in
    the table is exactly what the boot guard tests.
    """

    def test_the_running_version_is_recorded(self) -> None:
        self.assertIn(
            rommarcade.__version__, MOCK.RELEASES,
            f"the fixture does not know {rommarcade.__version__}, so every card that names a build "
            "degrades to none: add it to RELEASES and commit its published body",
        )

    def test_every_committed_body_has_an_entry_in_the_table(self) -> None:
        # The other direction: `test_every_recorded_release_…` walks table ->
        # file, so a body committed without a RELEASES entry is invisible there
        # — and row 8 names both halves in one sentence, which is exactly the
        # half a person completes.
        for name in sorted(os.listdir(MOCK.FIXTURE_DIR)):
            if not (name.startswith("release-") and name.endswith(".md")):
                continue
            version = name[len("release-"):-len(".md")]
            with self.subTest(version=version):
                self.assertIn(version, MOCK.RELEASES,
                              f"{version} has a committed body but no entry in RELEASES")

    def test_a_version_with_no_build_has_no_body_yet(self) -> None:
        # The bump commit: known, recorded, and not published.  A body would be a
        # release note for a release nobody has cut, so the absence is the claim.
        for version, builds in MOCK.RELEASES.items():
            if not builds:
                self.assertFalse(
                    os.path.exists(os.path.join(MOCK.FIXTURE_DIR, f"release-{version}.md")),
                    f"{version} has no published build, so it must not have a body")

    def test_every_recorded_release_has_a_body_that_names_its_newest_build(self) -> None:
        for version, builds in MOCK.RELEASES.items():
            if not builds:
                continue
            with self.subTest(version=version):
                path = os.path.join(MOCK.FIXTURE_DIR, f"release-{version}.md")
                self.assertTrue(os.path.exists(path), f"{version} is in RELEASES with no committed body")
                self.assertEqual(
                    release_build(MOCK.release_body(version)), builds[-1],
                    f"{version}'s body names a different commit than RELEASES[{version}][-1]: "
                    "publishing is not recording",
                )


class Coherence(unittest.TestCase):
    """Every state must be a release that shipped, with that release's notes."""

    def test_every_version_and_build_pair_exists_in_the_table(self) -> None:
        for state in MOCK.UPDATE_STATES:
            with self.subTest(state=state), as_release("0.20.0", "aaae71d"):
                fixture = MOCK.update_fixture(state)
                if not fixture["latest"]:
                    # `unchecked` and `error` carry no release by design.
                    self.assertFalse(fixture["available"])
                    continue
                known = MOCK.RELEASES.get(fixture["latest"], [])
                self.assertTrue(known, f"{state} names a release that never shipped: {fixture['latest']!r}")
                if fixture["build"]:
                    self.assertIn(fixture["build"], known, f"{state}'s latest build is not {fixture['latest']}'s")
                if fixture["current_build"]:
                    self.assertIn(fixture["current_build"], MOCK.RELEASES.get(fixture["current"], []),
                                  f"{state}'s running build does not belong to {fixture['current']}")

    def test_the_notes_are_the_body_of_the_version_named_in_latest(self) -> None:
        for state in MOCK.UPDATE_STATES:
            with as_release("0.20.0", "047cc79"):
                fixture = MOCK.update_fixture(state)
            with self.subTest(state=state):
                if not fixture["notes"]:
                    continue
                latest = fixture["latest"]
                body_file = os.path.join(MOCK.FIXTURE_DIR, f"release-{latest}.md")
                self.assertEqual(fixture["notes"], clean_notes(MOCK.release_body(latest)))
                # When the release's own body is recorded, the notes must come
                # from it and not from a newer/older stand-in: comparing against
                # `release_body()` alone is tautological, because the fallback
                # answers the same way for both sides.
                self.assertTrue(os.path.exists(body_file),
                                f"{state} names {latest}, whose body is not recorded")

    def test_the_rebuild_state_is_the_pair_that_really_shipped(self) -> None:
        with as_release("0.20.0", "aaae71d"):
            fixture = MOCK.update_fixture("rebuild")
        self.assertEqual(fixture["current"], fixture["latest"])
        self.assertEqual([fixture["current_build"], fixture["build"]],
                         MOCK.RELEASES[fixture["latest"]], "rc1 then final, in that order")
        self.assertNotEqual(fixture["current_build"], fixture["build"])

    def test_a_build_names_its_own_release(self) -> None:
        # `--build aaae71d` implies 0.20.0, so the fixture cannot be aimed at a
        # pair that never existed.
        self.assertEqual(MOCK.version_of_build("aaae71d"), "0.20.0")
        self.assertEqual(MOCK.version_of_build("6dbc698"), "0.20.1")
        self.assertEqual(MOCK.version_of_build("nope"), "")


class StubBehaviour(unittest.TestCase):
    def _stub(self, state: str):
        tmp = tempfile.mkdtemp(prefix="mock-updates-state-")
        path = os.path.join(tmp, "updates-state")
        return MOCK.MockUpdates(path, state), path

    def test_check_returns_the_fixture_instead_of_asking_github(self) -> None:
        stub, _ = self._stub("rebuild")
        with mock.patch("rommarcade.updates.urllib.request.urlopen") as fetch:
            info = stub.check(force=True)
            fetch.assert_not_called()
        self.assertTrue(info["rebuild"])
        self.assertEqual(info["error"], "")

    def test_dismiss_follows_the_versions_the_way_snapshot_reads_it(self) -> None:
        stub, _ = self._stub("rebuild")
        self.assertFalse(stub.snapshot()["dismissed"])
        self.assertTrue(stub.dismiss("0.20.0")["dismissed"])
        self.assertTrue(stub.snapshot()["dismissed"])
        self.assertFalse(stub.dismiss("")["dismissed"])

    def test_the_state_file_switches_without_a_restart(self) -> None:
        stub, path = self._stub("rebuild")
        self.assertTrue(stub.snapshot()["rebuild"])
        with open(path, "w") as handle:
            handle.write("error")
        self.assertEqual(stub.snapshot()["error"], "GitHub couldn't be reached. It tries again in about 15 minutes.")
        with open(path, "w") as handle:
            handle.write("not-a-state")
        self.assertEqual(stub.snapshot()["latest"], "", "an unreadable state falls back to unchecked")


if __name__ == "__main__":
    unittest.main()