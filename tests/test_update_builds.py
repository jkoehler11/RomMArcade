"""#62: "Up to date" must mean the build, not just the version.

Two builds of `0.19.1` both said `RomMArcade 0.19.1` before the stamp existed, and
the updater called the older one current.  These tests pin both halves: the
release note sentence the published build is read from, and the comparison that
turns "same version, different build" into an update instead of a green badge.
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import unittest
import urllib.error
from collections.abc import Mapping
import urllib.request
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from rommarcade.updates import (  # noqa: E402
    BUILT_FROM,
    UpdateService,
    build_key,
    compare_release,
    release_build,
)

#: The sentence the v0.19.1 release body carries, copied verbatim.
NOTES_0191 = (
    "This release was built from commit `261342c`.\n\n"
    "sha256sum -c SHA256SUMS\n"
    "dab4fecb7512322102e2e74269270f91566f992d31f74e6c11587793fb48ccca  RomMArcade-0.19.0.AppImage\n"
)


class ReleaseBuild(unittest.TestCase):
    def test_reads_the_sentence_the_release_publishes(self) -> None:
        self.assertEqual(release_build(NOTES_0191), "261342c")

    def test_ignores_the_checksums_beside_it(self) -> None:
        self.assertNotEqual(release_build(NOTES_0191), "dab4fecb7512322102e2e74269270f91566f992d31f74e6c11587793fb48ccca")

    def test_a_release_without_the_sentence_names_no_build(self) -> None:
        self.assertEqual(release_build("Fixes and polish. sha256sum -c SHA256SUMS"), "")
        self.assertEqual(release_build(""), "")


class CompareRelease(unittest.TestCase):
    def test_same_version_and_same_build_is_up_to_date(self) -> None:
        state = compare_release("0.19.1", "abc1234", "0.19.1", "abc1234")
        self.assertFalse(state["available"])
        self.assertFalse(state["rebuild"])

    def test_same_version_with_a_different_build_is_a_reinstall(self) -> None:
        state = compare_release("0.19.1", "abc1234", "0.19.1", "def5678")
        self.assertTrue(state["available"], "a newer build of the same version must be offered")
        self.assertTrue(state["rebuild"])
        self.assertFalse(state["newer"])

    def test_a_newer_version_still_wins(self) -> None:
        state = compare_release("0.19.1", "abc1234", "0.19.2", "def5678")
        self.assertTrue(state["newer"])
        self.assertTrue(state["available"])
        self.assertFalse(state["rebuild"])

    def test_an_older_local_version_is_ahead_not_available(self) -> None:
        state = compare_release("0.19.2", "abc1234", "0.19.1", "abc1234")
        self.assertTrue(state["ahead"])
        self.assertFalse(state["available"])

    def test_no_build_on_either_side_falls_back_to_the_version(self) -> None:
        self.assertFalse(compare_release("0.19.0", "", "0.19.0", "")["available"])
        self.assertFalse(compare_release("0.19.0", "", "0.19.0", "abc1234")["available"],
                         "a checkout cannot claim a build it does not have")
        self.assertTrue(compare_release("0.19.0", "", "0.19.1", "")["available"])


#: The two builds of 0.20.0 that really shipped: rc1's, and the final tag's.
RC1_BUILD = "aaae71d"
FINAL_BUILD = "047cc79"
FINAL_SHA = "047cc793cf8ec7b6df5b8b1aa4a49e0a6f9d3ad2"


def _workflow() -> str:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, ".github", "workflows", "desktop.yml"), encoding="utf-8") as handle:
        return handle.read()


class PublishJobIdentity(unittest.TestCase):
    """The publish job and the binary have to name the same commit the same way."""

    def test_the_job_writes_both_identities_from_one_value(self) -> None:
        job = _workflow()
        self.assertIn('short="${GITHUB_SHA:0:7}"', job)
        self.assertIn("> BUILD", job)
        self.assertIn('files="$files SHA256SUMS BUILD"', job)
        self.assertIn("built from commit `%s`", job)

    def test_the_guard_matches_the_shape_the_parser_reads(self) -> None:
        """`--generate-notes` builds the body from PR titles.

        A plain text guard would skip the write on a body that merely mentions
        the phrase — a PR called `fix(docs): explain "built from commit" ...`
        lands in the notes — and the sentence would vanish silently. The guard
        has to match what `release_build()` parses, so the two are compared on
        both shapes rather than trusted to agree.
        """
        found = re.search(r"identity='([^']+)'", _workflow())
        self.assertIsNotNone(found, "the publish step no longer declares an identity guard")
        guard = found.group(1)
        sentence = f"This release was built from commit `{FINAL_BUILD}`.\n\nnotes"
        self.assertTrue(re.search(guard, sentence, re.I), "the guard must accept a real sentence")
        self.assertTrue(BUILT_FROM.search(sentence))
        prose = 'fix(docs): explain "built from commit" in the update notes'
        self.assertIsNone(re.search(guard, prose, re.I), "prose mentioning the phrase is not an identity")
        self.assertIsNone(BUILT_FROM.search(prose))
        for sample in (sentence, prose, "built from commit", FINAL_SHA,
                       f"built from commit {FINAL_SHA}", "no identity here"):
            self.assertEqual(
                bool(re.search(guard, sample, re.I)),
                bool(BUILT_FROM.search(sample)),
                f"guard and parser disagree on {sample!r}",
            )

    def test_every_tag_publishes_as_a_prerelease_until_it_is_promoted(self) -> None:
        """`Latest` is a decision, not a side effect of pushing a tag.

        0.20.6 and 0.20.7 were current the moment their assets landed, both
        with a window that drew nothing (#335). The gate (#336) is that a tag
        publishes a prerelease, the build is run on a desktop and in a Windows
        VM, and only then does someone run
        `gh release edit <tag> --prerelease=false --latest`. Asserted on the
        invocation rather than on the comment above it: the flag is the
        behaviour, and the conditional that used to be here is how a plain
        `vX.Y.Z` published itself.
        """
        job = _workflow()
        found = re.search(r"gh release create.*?\bfi\b", job, re.S)
        if found is None:
            self.fail("the publish step no longer creates a release")
        command = " ".join(found.group(0).split())
        self.assertIn("--prerelease", command, "the publish job must create a prerelease")
        self.assertNotIn("--latest", command, "the publish job must not make a build current")
        self.assertNotIn('case "$TAG" in', job,
                         "a tag-shape conditional is how a plain tag published itself")

    def test_the_skip_branch_says_so(self) -> None:
        job = _workflow()
        self.assertIn("already names a commit; leaving its notes alone", job)
        self.assertIn("notes now name commit", job)

    def test_both_identities_read_back_as_the_same_short_sha(self) -> None:
        short = FINAL_SHA[:7]
        asset = short + "\n"
        body = f"This release was built from commit `{short}`.\n\nsha256sum -c SHA256SUMS\n"
        self.assertEqual(release_build(body, asset), short)
        self.assertEqual(release_build(body), short)
        self.assertEqual(release_build("", asset), short)
        self.assertEqual(build_key(FINAL_SHA), short)


class TwoBuildsOfOneVersion(unittest.TestCase):
    def test_a_full_sha_and_its_short_stamp_are_one_build(self) -> None:
        state = compare_release("0.20.0", FINAL_BUILD, "0.20.0", FINAL_SHA)
        self.assertFalse(state["rebuild"], "40 vs 7 characters of one commit is not a rebuild")
        self.assertFalse(state["available"])
        self.assertEqual(build_key(FINAL_SHA), build_key(FINAL_BUILD))

    def test_two_builds_of_one_version_are_a_rebuild(self) -> None:
        state = compare_release("0.20.0", RC1_BUILD, "0.20.0", FINAL_BUILD)
        self.assertTrue(state["rebuild"])
        self.assertTrue(state["available"])
        self.assertFalse(state["newer"])

    def test_a_release_body_with_no_sentence_still_compares_by_version(self) -> None:
        self.assertFalse(compare_release("0.20.0", FINAL_BUILD, "0.20.0", release_build("Notes only."))["available"])
        self.assertTrue(compare_release("0.19.1", "261342c", "0.20.0", "")["available"])


class BuildAsset(unittest.TestCase):
    def test_the_asset_wins_when_the_notes_disagree(self) -> None:
        notes = "This release was built from commit `deadbee`."
        self.assertEqual(release_build(notes, FINAL_BUILD), FINAL_BUILD)

    def test_an_unreadable_asset_falls_back_to_the_sentence(self) -> None:
        notes = f"This release was built from commit `{FINAL_BUILD}`."
        self.assertEqual(release_build(notes, "not a sha"), FINAL_BUILD)
        self.assertEqual(release_build(notes, ""), FINAL_BUILD)

    def test_the_rebuild_sentence_is_a_state_note_and_prints_no_sha(self) -> None:
        # The version line carries both builds; the hint is the cause only.  A
        # 40-character sha must not be reachable from it, and neither must the
        # 7-character one be repeated a third time.
        service = _Service(current="0.20.0", build=RC1_BUILD)
        info = service.publish("0.20.0", FINAL_SHA)
        self.assertTrue(info["rebuild"])
        self.assertEqual(info["state_note"], "The 0.20.0 release was built again after this copy.")
        self.assertNotIn(FINAL_BUILD, info["state_note"])
        self.assertNotIn(FINAL_SHA, info["state_note"])
        # The button's own sentence is untouched, and it is not the explanation.
        self.assertNotEqual(info["install_note"], info["state_note"])


class _Response:
    def __init__(self, body: bytes) -> None:
        self._body = body

    def read(self, size: int = -1) -> bytes:
        return self._body if size is None or size < 0 else self._body[:size]

    def __enter__(self) -> "_Response":
        return self

    def __exit__(self, *exc: object) -> bool:
        return False


class _Service(UpdateService):
    def __init__(self, **kwargs) -> None:
        self.tmp = tempfile.mkdtemp(prefix="update-builds-")
        super().__init__(state_path=os.path.join(self.tmp, "state.json"),
                         download_dir=os.path.join(self.tmp, "updates"), kind="source", **kwargs)

    def publish(self, version: str, build: str) -> dict:
        # What check() would have written: the release, plus the build that asked.
        self._state["checked_version"] = self._current
        self._state["checked_build"] = self._build
        self._state["release"] = {
            "version": version,
            "build": build,
            "name": f"RomMArcade {version}",
            "asset": {"name": "RomMArcade-linux.AppImage", "size": 1, "url": "https://example.invalid/app"},
        }
        return self.snapshot()


class Snapshot(unittest.TestCase):
    def test_rebuild_state_note_names_the_cause_and_no_hash(self) -> None:
        # The chip already says "Newer build" and the version line carries both
        # builds, so the hint's only unique job is why the version did not move.
        # A hash here would be the same fact a third time, and 40 characters of
        # it could land in a 28 px field.
        service = _Service(current="0.19.1", build="abc1234")
        info = service.publish("0.19.1", "def5678")
        self.assertTrue(info["available"])
        self.assertTrue(info["rebuild"])
        self.assertEqual(info["build"], "def5678")
        self.assertEqual(info["current_build"], "abc1234")
        self.assertEqual(info["state_note"], "The 0.19.1 release was built again after this copy.")
        self.assertNotIn("def5678", info["state_note"])

    def test_equal_builds_stay_up_to_date(self) -> None:
        service = _Service(current="0.19.1", build="abc1234")
        info = service.publish("0.19.1", "abc1234")
        self.assertFalse(info["available"])
        self.assertFalse(info["rebuild"])

    def test_a_pre_stamp_release_is_compared_by_version_only(self) -> None:
        service = _Service(current="0.19.0", build="")
        info = service.publish("0.19.0", "")
        self.assertFalse(info["available"])


class IdentityFallbackLog(unittest.TestCase):
    """A release with no identity is a version-only answer, and it must say so."""

    def _check(self, payload: dict, **service_kwargs) -> list[str]:
        lines: list[str] = []
        service = _Service(log=lines.append, **service_kwargs)

        def fake_urlopen(request, timeout=None, context=None):  # noqa: ARG001
            return _Response(json.dumps(payload).encode())

        with mock.patch("rommarcade.updates.urllib.request.urlopen", fake_urlopen):
            service.check(force=True)
        return lines

    def test_a_release_and_a_copy_with_no_build_log_once_per_check(self) -> None:
        lines = self._check(
            {"tag_name": "v0.19.0", "body": "Notes with no sentence.", "assets": []},
            current="0.19.0",
            build="",
        )
        fallback = [line for line in lines if "compares versions only" in line]
        self.assertEqual(len(fallback), 1, lines)

    def test_the_identity_is_read_from_the_asset_when_the_body_has_none(self) -> None:
        lines: list[str] = []
        service = _Service(log=lines.append, current="0.20.0", build=RC1_BUILD)
        payload = {
            "tag_name": "v0.20.0",
            "body": "Notes with no sentence.",
            "assets": [{"name": "BUILD", "browser_download_url": "https://example.invalid/BUILD"}],
        }

        def fake_urlopen(request, timeout=None, context=None):  # noqa: ARG001
            url = getattr(request, "full_url", str(request))
            if url.endswith("/BUILD"):
                return _Response((FINAL_BUILD + "\n").encode())
            return _Response(json.dumps(payload).encode())

        with mock.patch("rommarcade.updates.urllib.request.urlopen", fake_urlopen):
            info = service.check(force=True)
        self.assertEqual(info["build"], FINAL_BUILD)
        self.assertTrue(info["rebuild"])
        self.assertFalse([line for line in lines if "compares versions only" in line], lines)

    def test_a_body_that_disagrees_with_the_asset_is_logged_and_the_asset_wins(self) -> None:
        lines: list[str] = []
        service = _Service(log=lines.append, current="0.20.0", build=RC1_BUILD)
        payload = {
            "tag_name": "v0.20.0",
            "body": "This release was built from commit `deadbee`.",
            "assets": [{"name": "BUILD", "browser_download_url": "https://example.invalid/BUILD"}],
        }

        def fake_urlopen(request, timeout=None, context=None):  # noqa: ARG001
            url = getattr(request, "full_url", str(request))
            if url.endswith("/BUILD"):
                return _Response((FINAL_BUILD + "\n").encode())
            return _Response(json.dumps(payload).encode())

        with mock.patch("rommarcade.updates.urllib.request.urlopen", fake_urlopen):
            info = service.check(force=True)
        self.assertEqual(info["build"], FINAL_BUILD)
        self.assertTrue([line for line in lines if "asset says" in line], lines)


#: The repository the live row reads, so the row can be pointed at a fork.
LIVE_REPO = os.environ.get("ROMARCADE_LIVE_REPO") or "jkoehler11/RomMArcade"

#: The tag the live row asserts.  A tag, not a version constant: this row checks
#: a release page against the commit its tag points at, so gating a new release
#: is a new value of this variable, never an edit inside a patch release.
LIVE_TAG = os.environ.get("ROMARCADE_LIVE_TAG") or "v0.20.0"


def _api(path: str) -> dict:
    request = urllib.request.Request(
        f"https://api.github.com/repos/{LIVE_REPO}{path}",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "RomMArcade-tests"},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as exc:
        # A tag that has not been published yet is the likeliest cause, and the
        # person running this before a tag needs to read that rather than a
        # traceback: the row is meant to gate a release, not to be the failure.
        raise AssertionError(
            f"GET {path} answered {exc.code}: is {LIVE_TAG} published yet?"
        ) from exc


def tag_commit(tag: str) -> str:
    """The commit `tag` points at, peeling the annotated tag object.

    `refs/tags/v0.20.0` names a *tag object* — `a1ba4c3`, whose sha is not a
    commit — and the build stamp is the commit (`047cc79`).  A page that named
    the tag object would be naming something that never existed as a build, so
    the peel is part of the assertion rather than a detail of the fetch.
    """
    ref = _api(f"/git/ref/tags/{tag}")
    target = ref.get("object") or {}
    if target.get("type") == "tag":
        peeled = _api(f"/git/tags/{target.get('sha')}")
        target = peeled.get("object") or {}
    return str(target.get("sha") or "")


def page_identity(body: str, asset: str = "") -> str:
    """What a release page claims, resolved the way the app resolves it.

    `release_build()` prefers the `BUILD` asset and falls back to the sentence,
    and every consumer compares `build_key()` of the result.  Reading the page
    through the same path is the point: a row that re-implemented the order
    would certify a rule nobody ships.
    """
    return build_key(release_build(body, asset))


class LiveRowLogic(unittest.TestCase):
    """The live row's logic, without the network.

    The row itself is env-gated, so CI never runs it.  These pin the two things
    it depends on, which is what makes the gated run worth trusting when some-
    one finally does run it: an annotated tag peels to its commit, and a page
    with a `BUILD` asset is read through the asset rather than the sentence.
    """

    def test_an_annotated_tag_is_peeled_to_its_commit(self) -> None:
        tag_object = "a" * 40

        def fake_urlopen(request, timeout=None, context=None):  # noqa: ARG001
            url = getattr(request, "full_url", str(request))
            if url.endswith(f"/git/tags/{tag_object}"):
                return _Response(json.dumps({"object": {"type": "commit", "sha": FINAL_SHA}}).encode())
            return _Response(json.dumps({"object": {"type": "tag", "sha": tag_object}}).encode())

        with mock.patch("urllib.request.urlopen", fake_urlopen):
            self.assertEqual(tag_commit("v0.20.0"), FINAL_SHA)

    def test_a_lightweight_tag_is_already_a_commit(self) -> None:
        def fake_urlopen(request, timeout=None, context=None):  # noqa: ARG001
            return _Response(json.dumps({"object": {"type": "commit", "sha": FINAL_SHA}}).encode())

        with mock.patch("urllib.request.urlopen", fake_urlopen):
            self.assertEqual(tag_commit("v0.20.0"), FINAL_SHA)

    def test_the_asset_wins_over_a_disagreeing_sentence(self) -> None:
        self.assertEqual(
            page_identity("This release was built from commit `deadbee`.", FINAL_BUILD + "\n"),
            FINAL_BUILD,
        )

    def test_a_half_armed_row_fails_instead_of_skipping(self) -> None:
        # Two variables do two jobs, and setting only the selector used to print
        # `OK (skipped=1)` — a pass in every state, including a tag that does not
        # exist. Someone pasting the tag half of the command must be told.
        with self.assertRaises(AssertionError) as caught:
            live_gate({"ROMARCADE_LIVE_TAG": "v0.20.0"})
        self.assertIn("ROMARCADE_LIVE_RELEASE is not 1", str(caught.exception))
        with self.assertRaises(AssertionError):
            live_gate({"ROMARCADE_LIVE_REPO": "someone/fork"})

    def test_an_unarmed_row_with_no_selector_still_skips(self) -> None:
        with self.assertRaises(unittest.SkipTest):
            live_gate({})

    def test_an_armed_row_arms(self) -> None:
        self.assertIsNone(live_gate({"ROMARCADE_LIVE_RELEASE": "1"}))
        self.assertIsNone(live_gate({"ROMARCADE_LIVE_RELEASE": "1", "ROMARCADE_LIVE_TAG": "v0.20.1"}))

    def test_a_page_that_names_the_wrong_commit_is_not_the_tag_commit(self) -> None:
        # The negative control for the row: a page naming any other commit must
        # not compare equal to the tag's, or the row is decorative.
        self.assertNotEqual(page_identity("This release was built from commit `deadbee`."), FINAL_BUILD)
        self.assertNotEqual(page_identity("No identity at all."), FINAL_BUILD)


def live_gate(env: Mapping[str, str] | None = None) -> None:
    """Arm the live row, or refuse a half-armed one.

    Two variables do two jobs: `ROMARCADE_LIVE_RELEASE=1` arms the row, and
    `ROMARCADE_LIVE_TAG` selects the release. Setting only the selector used to
    skip — `OK (skipped=1)` — which reads as a pass in every state, the
    unpublished tag included. A half-set command is a mistake rather than an
    absence of intent, so it fails with the missing half named.
    """
    source: Mapping[str, str] = os.environ if env is None else env
    selector = source.get("ROMARCADE_LIVE_TAG") or source.get("ROMARCADE_LIVE_REPO")
    if source.get("ROMARCADE_LIVE_RELEASE") == "1":
        return
    if selector:
        raise AssertionError(
            "ROMARCADE_LIVE_TAG is set but ROMARCADE_LIVE_RELEASE is not 1: a half-armed "
            "row would skip and read as a pass. Set both, on one line."
        )
    raise unittest.SkipTest("set ROMARCADE_LIVE_RELEASE=1 to check the published release page")


class LiveReleaseIdentity(unittest.TestCase):
    """One release page, against the commit its own tag points at.

    `ROMARCADE_LIVE_TAG` chooses the release (`v0.20.0` by default), so gating
    the next one is `ROMARCADE_LIVE_TAG=v0.20.1 ...` and not an edit here.  No
    assertion in this class is a constant.

    A release that ships a `BUILD` asset must have that asset *readable*: the
    app's `_published_build()` falls back to the sentence when the fetch fails,
    so without the explicit check a broken asset would leave this row green over
    the identity every client reads first.
    """

    @classmethod
    def setUpClass(cls) -> None:
        live_gate()

    def test_the_page_names_the_commit_its_tag_points_at(self) -> None:
        commit = tag_commit(LIVE_TAG)
        self.assertRegex(commit, r"^[0-9a-f]{40}$", f"{LIVE_TAG}: the tag names no commit")
        release = _api(f"/releases/tags/{LIVE_TAG}")
        assets = release.get("assets") or []
        body = str(release.get("body") or "")
        ships_asset = any(
            str(asset.get("name") or "").strip().upper() == "BUILD" for asset in assets
        )
        service = UpdateService(log=lambda _line: None)
        asset = service._published_build(assets).strip()
        if ships_asset:
            self.assertTrue(asset, f"{LIVE_TAG} ships a BUILD asset the app could not read")
        identity = page_identity(body, asset)
        self.assertEqual(
            identity,
            commit[:7],
            f"{LIVE_TAG}: the page names {identity or '(no build)'}, its tag is {commit[:7]}",
        )
        if ships_asset:
            self.assertEqual(
                page_identity(body),
                commit[:7],
                "the notes sentence disagrees with the BUILD asset",
            )


if __name__ == "__main__":
    unittest.main()