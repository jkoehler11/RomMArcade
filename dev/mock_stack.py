"""A throwaway RomM + EmuLibrary stack for looking at the UI without a real server.

    python3 dev/mock_stack.py [--port 8791]

It serves a few dozen invented games with generated SVG covers, a temporary
EmuLibrary layout and fake emulator binaries, then prints the RomMArcade URL.
Nothing is written outside a temporary directory.
"""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

TOKEN = "rmm_mocktoken"

# Names the mock RomM already holds, so the upload pre-flight and the
# already-present answer can be exercised without sending a byte.
MOCK_EXISTING_NAMES = {"Sonic Adventure (USA).chd"}
MOCK_SCAN_TASK = "mock-scan"

PLATFORMS = [
    (13, "NES", "nes", "Nintendo Entertainment System", 20),
    (6, "SNES", "snes", "Super Nintendo Entertainment System", 18),
    (12, "GBA", "gba", "Game Boy Advance", 14),
    (14, "N64", "n64", "Nintendo 64", 9),
    (21, "PS2", "ps2", "PlayStation 2", 7),
    (4, "GameCube", "gc", "Nintendo GameCube", 8),
]

# A platform RomM knows before its first game arrives: it has a row in the
# platform list, but no ROMs.  It is what the Platforms page's "Without games"
# filter is for — open it and upload a first file.
EMPTY_PLATFORMS = [
    (11, "Dreamcast", "dreamcast", "Sega Dreamcast", 0),
]

# --- the About card's fixtures -------------------------------------------
#
# The About card's whole state rides `/api/status.update`, which is
# `UpdateService.snapshot()` (rommarcade/server.py:2881); `/api/update`, its
# check, install and dismiss routes all call the same object.  These fixtures are
# that method's return shape verbatim, so a screenshot shows what the app really
# renders rather than what a mock author imagined.
#
# The rebuild sentence is composed from the running version rather than written
# out, so a version bump cannot leave the fixture describing a release this
# process is not.  A test pins the composed sentence to the one the real service
# returns, which is what stops it drifting from rommarcade/updates.py.
UPDATE_STATES = ("unchecked", "up-to-date", "available", "rebuild", "no-build", "ahead", "error")

RELEASE_URL = "https://github.com/jkoehler11/RomMArcade/releases/tag/v0.20.0"
RELEASE_APPIMAGE = "RomMArcade-0.20.0-linux-x86_64.AppImage"
RELEASE_APPIMAGE_BYTES = 24635896
def _rebuild_note(version: str) -> str:
    """The sentence `updates.py` writes for a rebuild, composed for this version."""
    return f"The {version} release was built again after this copy."

#: The release page's own bytes, committed rather than retyped.  A hand-written
#: body is how this fixture came to carry ten bullets and zero ` by @user in
#: <url>` tails, so the rule that strips those tails had no fixture covering it
#: and could not appear in a screenshot.  `dev/fixtures/` is the input; the
#: card renders `clean_notes()` of it.
FIXTURE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def release_body(version: str) -> str:
    """A published release body, by version — the file is the fixture.

    A version with no recorded body serves the newest one on disk and says so.
    The body of a release does not exist until that release is published, so
    binding this to the version string made a version bump fail the suite with
    `FileNotFoundError: dev/fixtures/release-<new>.md` — a coupling with no
    meaning.  Every other fixture here is asserted against real output; this one
    is only input for a render.
    """
    path = os.path.join(FIXTURE_DIR, f"release-{version}.md")
    if not os.path.exists(path):
        recorded = sorted(
            (p for p in _fixture_paths()),
            key=_fixture_version_key,
        )
        if not recorded:
            raise FileNotFoundError(f"no recorded release body in {FIXTURE_DIR}")
        path = recorded[-1]
        print(
            f"mock: no recorded body for {version}; serving {os.path.basename(path)}",
            file=sys.stderr,
        )
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def _fixture_paths() -> list[str]:
    if not os.path.isdir(FIXTURE_DIR):
        return []
    return [
        os.path.join(FIXTURE_DIR, name)
        for name in os.listdir(FIXTURE_DIR)
        if name.startswith("release-") and name.endswith(".md")
    ]


def _fixture_version_key(path: str) -> tuple[int, ...]:
    """Order `release-0.20.10.md` after `release-0.20.9.md`, not before it."""
    match = re.search(r"release-(\d+(?:\.\d+)*)\.md$", os.path.basename(path))
    return tuple(int(part) for part in match.group(1).split(".")) if match else (0,)


#: The builds that actually shipped, by version — keyed by version and not by
#: tag, because `v0.20.0-rc1`'s `--version` prints `0.20.0`, which is exactly how
#: a fixture came to render `0.20.1 (aaae71d)` beside `0.20.1 (047cc79)`: three
#: labels that cannot coexist.  Every state below is derived from this table, so
#: the fixture cannot describe a pair no release ever had.
#: Every version this harness knows about, with the builds that actually shipped.
#: An empty list means **known and not published yet** — the bump commit, before
#: a tag exists.  That is a real state on `main` for a day or so, and writing it
#: down is what keeps the bump from failing its own gate: a version with no
#: published build cannot have a body or a sha to record.
RELEASES: dict[str, list[str]] = {
    "0.19.1": ["261342c"],
    "0.20.0": ["aaae71d", "047cc79"],
    "0.20.1": ["6dbc698"],
    "0.20.2": ["e1e82c0"],
    "0.20.3": ["f10818d"],
    # Published 2026-12-11T20:37Z: the tag is `v0.20.4`, its `BUILD` asset reads
    # this sha, and `dev/fixtures/release-0.20.4.md` is the body off the page.
    "0.20.4": ["0b95bb1"],
    # Published 2026-12-12T07:07Z: the tag is `v0.20.5`, its `BUILD` asset reads
    # this sha, and `dev/fixtures/release-0.20.5.md` is the body off the page.
    "0.20.5": ["1b11faf"],
    # Published 2026-12-13T02:47Z: the tag is `v0.20.6`, its `BUILD` asset reads
    # this sha, and `dev/fixtures/release-0.20.6.md` is the body off the page
    # (#312 — until this entry existed the mock described 0.20.6 as
    # known-with-no-build while the page carried an AppImage and a body).
    "0.20.6": ["5328d42"],
    # Published 2026-12-13T04:41Z as a pre-release: the tag is `v0.20.7`, its
    # `BUILD` asset reads this sha, and `dev/fixtures/release-0.20.7.md` is the
    # body off the page.  The body opens with the blank-window warning, so this
    # build exists and was never current.
    "0.20.7": ["80ac515"],
    # Published 2026-12-13T08:44Z: the tag is `v0.20.8`, its `BUILD` asset reads
    # this sha, and `dev/fixtures/release-0.20.8.md` is the body off the page.
    "0.20.8": ["4188761"],
    # Published 2026-12-13T23:40Z: the tag is `v0.21.0`, its `BUILD` asset reads
    # this sha, and `dev/fixtures/release-0.21.0.md` is the body off the page.
    "0.21.0": ["02c60db"],
    # Published 2026-12-14T03:12Z as a pre-release: the tag is `v0.21.1`, its
    # `BUILD` asset reads this sha, and `dev/fixtures/release-0.21.1.md` is the
    # body off the page.  Never promoted; 0.21.2 superseded it.
    "0.21.1": ["7e19dfd"],
    # Published 2026-12-14T06:29Z as a pre-release: the tag is `v0.21.2`, its
    # `BUILD` asset reads this sha, and `dev/fixtures/release-0.21.2.md` is the
    # body off the page.  Never promoted; 0.21.3 carried its content plus the
    # close-path fixes.
    "0.21.2": ["bd4aac0"],
    # Published 2026-12-14T16:16Z as a pre-release: the tag is `v0.21.3`, its
    # `BUILD` asset reads this sha, and `dev/fixtures/release-0.21.3.md` is the
    # body off the page.  Never promoted; the close parked in the fallback and
    # 0.21.4 restored the guard.
    "0.21.3": ["364deeb"],
    # Published 2026-12-14T17:58Z: the tag is `v0.21.4`, its `BUILD` asset reads
    # this sha, and `dev/fixtures/release-0.21.4.md` is the body off the page.
    # Promoted to latest after the four artifact rows on #373.
    "0.21.4": ["af60a40"],
    # Bumped, not yet published: the bump commit lands before the tag, and a
    # version with no published build cannot have a body or a sha to record.
    "0.21.5": [],
    # Bumped, not yet published: same window again.
    "0.21.6": [],
    # Bumped, not yet published: same window again.
    "0.21.7": [],
    # Published 2026-12-15T23:02Z as a pre-release: the tag is `v0.21.8`, its
    # `BUILD` asset reads this sha, and `dev/fixtures/release-0.21.8.md` is the
    # body off the page.
    "0.21.8": ["18d9f44"],
    # Published 2026-12-16T01:01Z as a pre-release: the tag is `v0.21.9`, its
    # `BUILD` asset reads this sha, and `dev/fixtures/release-0.21.9.md` is the
    # body off the page.
    "0.21.9": ["72fc3f7"],
    # Published 2026-12-16T01:38Z as a pre-release: the tag is `v0.21.10`, its
    # `BUILD` asset reads this sha, and `dev/fixtures/release-0.21.10.md` is
    # the body off the page.
    "0.21.10": ["3b70b54"],
    # Published 2026-12-16T02:42Z as a pre-release: the tag is `v0.21.11`, its
    # `BUILD` asset reads this sha, and `dev/fixtures/release-0.21.11.md` is
    # the body off the page.
    "0.21.11": ["2754711"],
    # Published 2026-12-16T04:21Z as a pre-release: the tag is `v0.21.12`, its
    # `BUILD` asset reads this sha, and `dev/fixtures/release-0.21.12.md` is
    # the body off the page.
    "0.21.12": ["274151c"],
    # Bumped, not yet published: the bump commit lands before the tag, and a
    # version with no published build cannot have a body or a sha to record.
    "0.21.13": [],
    # Bumped, not yet published: the bump commit lands before the tag, and a
    # version with no published build cannot have a body or a sha to record.
    "0.21.14": [],
    # Bumped, not yet published: the bump commit lands before the tag, and a
    # version with no published build cannot have a body or a sha to record.
    "0.21.15": [],
    # Bumped, not yet published: the bump commit lands before the tag, and a
    # version with no published build cannot have a body or a sha to record.
    # Published 2026-12-17T05:14Z as the latest release: the tag is
    # `v0.21.16`, its `BUILD` asset reads this sha, and
    # `dev/fixtures/release-0.21.16.md` is the body off the page.
    "0.21.16": ["f569026"],
    # Bumped, not yet published: the bump commit lands before the tag, and a
    # version with no published build cannot have a body or a sha to record.
    # Published 2026-12-17T08:26Z as the latest release: the tag is
    # `v0.21.17`, its `BUILD` asset reads this sha, and
    # `dev/fixtures/release-0.21.17.md` is the body off the page.
    "0.21.17": ["47361d9"],
    # Published 2026-12-17T15:15Z as a never-promoted pre-release: the tag is
    # `v0.21.18`, its `BUILD` asset reads this sha, and
    # `dev/fixtures/release-0.21.18.md` is the superseded body off the page.
    "0.21.18": ["d85fbfa"],
    # Published 2026-12-17T16:44Z as a never-promoted pre-release: the tag is
    # `v0.21.19`, its `BUILD` asset reads this sha, and
    # `dev/fixtures/release-0.21.19.md` is the superseded body off the page.
    "0.21.19": ["ed9da45"],
    # Published 2026-12-17T18:31Z as the latest release: the tag is
    # `v0.21.20`, its `BUILD` asset reads this sha, and
    # `dev/fixtures/release-0.21.20.md` is the body off the page.
    "0.21.20": ["e317ceb"],
    # Bumped, not yet published: the bump commit lands before the tag, and a
    # version with no published build cannot have a body or a sha to record.
    "0.21.21": [],
    # Bumped, not yet published: the bump commit lands before the tag, and a
    # version with no published build cannot have a body or a sha to record.
    "0.21.22": [],
    # Published 2026-12-18T04:38Z as a never-promoted pre-release: the tag is
    # `v0.21.23`, its `BUILD` asset reads this sha, and
    # `dev/fixtures/release-0.21.23.md` is the superseded body off the page.
    "0.21.23": ["ec36c5b"],
    # Published 2026-12-18T05:33Z as the latest release: the tag is
    # `v0.21.24`, its `BUILD` asset reads this sha, and
    # `dev/fixtures/release-0.21.24.md` is the body off the page.
    "0.21.24": ["ce8e57d"],
    # Published 2026-12-18T07:49Z as a never-promoted pre-release: the tag is
    # `v0.21.25`, its `BUILD` asset reads this sha, and
    # `dev/fixtures/release-0.21.25.md` is the superseded body off the page.
    "0.21.25": ["ae0e81c"],
    # Published 2026-12-18T09:12Z as the latest release: the tag is
    # `v0.21.26`, its `BUILD` asset reads this sha, and
    # `dev/fixtures/release-0.21.26.md` is the body off the page.
    "0.21.26": ["430805a"],
    # Published 2026-12-18T22:36Z as the latest release: the tag is
    # `v0.21.27`, its `BUILD` asset reads this sha, and
    # `dev/fixtures/release-0.21.27.md` is the body off the page.
    "0.21.27": ["48741cc"],
}

#: Set by `--build`/`--version` in `main()`; empty means "this checkout's own".
SPOOF_VERSION = ""
SPOOF_BUILD = ""


def normalise_build(value: str) -> str:
    """The short lowercase form `build_key()` compares by.

    `git rev-parse HEAD` prints 40 characters and a person may paste it in caps;
    both are the same build to every real reader, so both have to be the same
    build to the fixture too.  Asking the app's own function rather than slicing
    here keeps the two from disagreeing about what "the same build" means.
    """
    from rommarcade.updates import build_key

    return build_key(value)


def version_of_build(sha: str) -> str:
    """The release a commit belongs to, or "" when no release shipped it."""
    wanted = str(sha or "").strip().lower()
    for version, builds in RELEASES.items():
        if wanted in builds:
            return version
    return ""


def _app_version() -> str:
    """The version this process presents as, so the card and the stamp agree."""
    if SPOOF_VERSION:
        return SPOOF_VERSION
    from rommarcade import __version__

    return str(__version__)


def _builds(version: str) -> list[str]:
    return list(RELEASES.get(version, []))


def _app_build(version: str) -> str:
    """The build this process presents as: the spoof, or that version's newest."""
    if SPOOF_BUILD:
        return SPOOF_BUILD
    builds = _builds(version)
    return builds[-1] if builds else ""


def _rebuild_release() -> str:
    """The release the rebuild state uses: the last one built more than once.

    A version with a single build cannot be in that state at all, so pinning it
    to the app's own version would silently render an impossible card — which is
    exactly what happened when 0.20.1 was bumped.
    """
    for version in reversed(list(RELEASES)):
        if len(RELEASES[version]) > 1:
            return version
    return _app_version()


def _served_notes(version: str) -> str:
    """What `/api/status` returns, which is `clean_notes()` of the body."""
    from rommarcade.updates import clean_notes

    return clean_notes(release_body(version))



def check_armed(state: str, build: str) -> None:
    """Refuse an invocation that would render a machine the process is not.

    Three refusals, in order of how obvious the mistake is:

    1. `rebuild` without `--build` — the state is "this copy is the older build
       of a release built twice", and a process with no stamp cannot be that.
    2. a `--build` no release shipped.
    3. the payload itself, once built: every state has to name a release and a
       build that both exist, *and* the flags in it have to be the ones
       `compare_release()` would produce from its own numbers.

    (3) is the one that ends the family.  The per-state guards decide for the
    states somebody thought of; this one decides for the next state, and it
    asks the app's own function rather than restating what it computes.
    """
    build = normalise_build(build)
    if not state and not build:
        return
    if state == "rebuild" and not build:
        first = (_builds(_rebuild_release()) or ["SHA7"])[0]
        raise SystemExit(
            f"--updates rebuild needs --build {first}: rebuild describes the machine on {_rebuild_release()}'s "
            "older build, and this process has no stamp"
        )
    if build and not version_of_build(build):
        raise SystemExit(
            f"no release shipped {build!r}; known builds: "
            + ", ".join(f"{v}={'/'.join(b)}" for v, b in RELEASES.items())
        )
    if not state:
        return
    payload = update_fixture(state)
    current, current_build = payload["current"], payload["current_build"]
    if current_build and current_build not in _builds(current):
        raise SystemExit(
            f"--updates {state} --build {build} would render {current} ({current_build}), "
            f"and no release ever had that pair: {current} shipped {_builds(current) or 'nothing'}"
        )
    from rommarcade.updates import compare_release

    truth = compare_release(current, current_build, payload["latest"], payload["build"])
    if (payload["available"], payload["rebuild"], payload["ahead"]) != (
            truth["available"], truth["rebuild"], truth["ahead"]):
        raise SystemExit(
            f"--updates {state} --build {build} would claim available={payload['available']} "
            f"rebuild={payload['rebuild']} ahead={payload['ahead']} for "
            f"{current} ({current_build}) against {payload['latest']} ({payload['build']}); "
            f"compare_release() makes that {truth['available']}/{truth['rebuild']}/{truth['ahead']}"
            + (f" — rebuild needs --build {_builds(current)[0]}" if state == "rebuild" else "")
        )


def _vkey(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in str(version).split(".") if part.isdigit())


def _published() -> list[str]:
    """Versions that have a build.  An empty list in `RELEASES` is not a release."""
    return [version for version in RELEASES if RELEASES[version]]


def _newer_than(version: str) -> str:
    return next((v for v in _published() if _vkey(v) > _vkey(version)), "")


def _older_than(version: str) -> str:
    return next((v for v in reversed(_published()) if _vkey(v) < _vkey(version)), "")


def update_fixture(state: str) -> dict:
    """One About-card state, in `UpdateService.snapshot()` shape.

    Two rules, both tested: the card describes **the machine it is on** —
    `current` is the version this process presents as and `current_build` is its
    build, in every state — and every version/build pair comes from `RELEASES`,
    with `notes` taken from the body of the version named in `latest`.  A state
    whose scenario does not exist for this process (a newer release when this
    copy is the newest, say) says so on stderr and degrades to `up-to-date`
    rather than rendering something no release ever had.
    """
    if state not in UPDATE_STATES:
        raise SystemExit(f"unknown updates state {state!r}; pick one of {', '.join(UPDATE_STATES)}")
    # `rebuild` is the one state that pins its own version: it needs a release
    # built twice, and the running process is on the older of the two.
    version = _rebuild_release() if state == "rebuild" else _app_version()
    running = _app_build(version)
    newer = _newer_than(version)
    older = _older_than(version)

    fixture: dict = {
        "current": version,
        "current_build": running,
        "build": "",
        "latest": "",
        "available": False,
        "rebuild": False,
        "ahead": False,
        "dismissed": False,
        "checked_at": "",
        "error": "",
        "error_detail": "",
        "url": RELEASE_URL,
        "published_at": "",
        "notes": "",
        "asset": None,
        "install_kind": "appimage",
        "can_install": False,
        # What `install_plan()` says for a published AppImage: there is a file to
        # replace, whatever the release says.
        "install_note": "Replaces this AppImage and reopens RomMArcade.",
        # The chip's explanation, not the button's: `install_note` is populated
        # in every state and describes the action, so it cannot also explain
        # the chip (#114).
        "state_note": "",
        "job": None,
        # The Windows helper's last result, read once on boot (#398); the mock
        # describes a Linux copy, so there is never one to show.
        "failed_update": None,
    }

    def release(release_version: str, build: str) -> dict:
        return {
            "latest": release_version,
            "build": build,
            "checked_at": "2026-12-10T20:17:00Z",
            "published_at": "2026-12-10T20:16:00Z",
            "notes": _served_notes(release_version),
            "asset": {"name": f"RomMArcade-{release_version}-linux-x86_64.AppImage",
                      "size": RELEASE_APPIMAGE_BYTES},
        }

    def missing(what: str) -> None:
        print(f"mock: {state} needs {what}, which does not exist for {version}; "
              "rendering up-to-date instead", file=sys.stderr)

    if state == "up-to-date" and not _builds(version):
        # Nothing to be current with: the newest *release* is the previous one,
        # which is exactly what `ahead` says.  Degrading here rather than
        # rendering `latest 0.20.3` would name a release that does not exist.
        print(f"mock: up-to-date needs a published build for {version}, which does not exist yet; "
              "rendering ahead instead", file=sys.stderr)
        state = "ahead"
    if state == "up-to-date":
        fixture.update(release(version, running))
    elif state in ("available", "no-build"):
        if not newer:
            missing("a newer release")
            fixture.update(release(version, running))
        elif state == "available":
            fixture.update(release(newer, _builds(newer)[-1]), available=True, can_install=True)
        else:
            # A release out, with nothing for this platform to install: the chip
            # says "Update available" and there is no button to press, so the
            # note is the only sentence that explains it — and the plan's own
            # sentence is withheld, because it describes an action that cannot
            # happen.
            fixture.update(release(newer, _builds(newer)[-1]), available=True,
                           can_install=False, asset=None, notes="", install_note="",
                           state_note=f"The RomMArcade {newer} release has no build for this platform.")
    elif state == "rebuild":
        builds = _builds(version)
        # The payload stands on the release's older build; whether the *process*
        # may claim that is `check_armed()`'s business, at the CLI, because a
        # bare `--updates rebuild` would otherwise render a 0.20.0 card inside a
        # 0.20.1 app and say nothing.
        running = SPOOF_BUILD or (builds[0] if builds else "")
        fixture.update(release(version, builds[-1] if builds else ""), current_build=running,
                       available=True, rebuild=True, can_install=True,
                       state_note=_rebuild_note(version))
    elif state == "ahead":
        if not older:
            missing("an older release")
            fixture.update(release(version, running))
        else:
            fixture.update(release(older, _builds(older)[-1]), latest=older, ahead=True)
    elif state == "error":
        # The two strings `UpdateService._remember()` really writes, not a
        # paraphrase: the card prints `error` and shows `error_detail` behind
        # Details.  The retry clause is appended where the wait is decided, so it
        # is part of the sentence rather than something the card adds.
        fixture.update(error="GitHub couldn't be reached. It tries again in about 15 minutes.",
                       error_detail="URLError(ConnectionRefusedError(111, 'Connection refused'))")
    return fixture


class MockUpdates:
    """Stands in for `UpdateService` so the four update routes answer locally.

    A real `UpdateService` in this harness would ask GitHub and render the
    offline error card, which is why the rebuild state has never been
    screenshot-able.  `check()` returns the fixture instead of checking, and
    `dismiss()` flips the flag in memory the way `snapshot()` reads it, so
    "Remind me later" is a live button here.

    The state is read from a file on every call, so a render pass can change it
    without restarting the mock: `echo available > "$MOCK_UPDATES"` and reload.
    """

    def __init__(self, state_path: str, state: str = "unchecked") -> None:
        self._path = state_path
        self._dismissed = ""
        if not os.path.exists(self._path):
            with open(self._path, "w") as handle:
                handle.write(state)

    def _state_name(self) -> str:
        try:
            with open(self._path) as handle:
                name = handle.read().strip()
        except OSError:
            return "unchecked"
        return name if name in UPDATE_STATES else "unchecked"

    def snapshot(self) -> dict:
        fixture = update_fixture(self._state_name())
        latest = str(fixture.get("latest") or "")
        # `dismissed` is `bool(latest) and dismissed == latest` (updates.py), so
        # a dismissal belongs to one version and cannot leak to the next.
        fixture["dismissed"] = bool(latest) and self._dismissed == latest
        return fixture

    def check(self, force: bool = False) -> dict:  # noqa: ARG002 - the card sends force
        return self.snapshot()

    def install(self) -> dict:
        return self.snapshot()

    def dismiss(self, version: str = "") -> dict:
        latest = str(self.snapshot().get("latest") or "")
        self._dismissed = latest if version and latest else ""
        return self.snapshot()


# RomM's supported catalogue, including platforms this mock library does not
# have. The picker removes the ones in PLATFORMS + EMPTY_PLATFORMS, so these
# stay selectable and the sheet can be exercised without a real server.
SUPPORTED_PLATFORMS = [
    (4, "GameCube", "gc", "Nintendo GameCube", "Nintendo", 8),
    (13, "NES", "nes", "Nintendo Entertainment System", "Nintendo", 20),
    (6, "SNES", "snes", "Super Nintendo Entertainment System", "Nintendo", 18),
    (12, "GBA", "gba", "Game Boy Advance", "Nintendo", 14),
    (14, "N64", "n64", "Nintendo 64", "Nintendo", 9),
    (21, "PS2", "ps2", "PlayStation 2", "Sony", 7),
    (11, "Dreamcast", "dreamcast", "Sega Dreamcast", "Sega", 0),
    (31, "PlayStation", "psx", "Sony PlayStation", "Sony", 0),
    (33, "Genesis", "genesis", "Sega Genesis", "Sega", 0),
    (34, "Game Boy", "gb", "Nintendo Game Boy", "Nintendo", 0),
    (35, "TurboGrafx-16", "tg16", "TurboGrafx-16", "NEC", 0),
    (36, "WonderSwan", "wonderswan", "WonderSwan", "Bandai", 0),
]
ADDED_PLATFORMS = []

# Chunked uploads, modelled on the deployed server rather than on the client's
# hopes. ROMulus v0.1.5 (byte-identical to upstream on this path) refuses a name
# only when the file is already in the platform folder, stages chunks per
# session, and claims the destination at /complete with O_CREAT|O_EXCL. So of
# two sessions racing for one name, exactly one writes; the loser gets 409 and
# creates no row. A platform upload never creates a ROM row - the scan does.
LIBRARY = ""

# RomM reports whether it could confirm the patch it wrote; the app's warn state
# only appears when this is false, so a render pass needs a way to ask for it.
PATCH_VALIDATED = True
UPLOAD_SESSIONS: dict[str, dict] = {}
UPLOAD_LOCK = threading.Lock()
_UPLOAD_SEQ = itertools.count(1)
PLATFORM_SLUGS = {pid: slug for pid, _n, slug, _d, _c in PLATFORMS + EMPTY_PLATFORMS}

GAMES = {
    "nes": ["1942", "Super Mario Bros. 3", "Mega Man 2", "Contra", "Castlevania III", "Kirby's Adventure", "Metroid", "Punch-Out!!", "DuckTales", "Ninja Gaiden"],
    "snes": ["Super Metroid", "Chrono Trigger", "EarthBound", "Super Mario World", "Donkey Kong Country 2", "Final Fantasy VI", "ActRaiser", "Kirby Super Star"],
    "gba": ["Metroid Fusion", "Golden Sun", "Advance Wars", "Fire Emblem", "Castlevania: Aria of Sorrow", "Mother 3"],
    "n64": ["Super Mario 64", "The Legend of Zelda: Ocarina of Time", "Banjo-Kazooie", "Perfect Dark", "F-Zero X"],
    "ps2": ["Shadow of the Colossus", "Metal Gear Solid 3", "Katamari Damacy", "Okami", "Persona 3 FES"],
    "gc": ["Metroid Prime", "Luigi's Mansion", "F-Zero GX", "Paper Mario: The Thousand-Year Door"],
}

# Genres per game, so the genre shelves and the filter pills have something
# real to group: a mock where every game is "Action" cannot show a row.
GENRES = {
    "nes": {
        "1942": "Shooter", "Super Mario Bros. 3": "Platform", "Mega Man 2": "Platform",
        "Contra": "Shooter", "Castlevania III": "Platform", "Kirby's Adventure": "Platform",
        "Metroid": "Action", "Punch-Out!!": "Sports", "DuckTales": "Platform",
        "Ninja Gaiden": "Action",
    },
    "snes": {
        "Super Metroid": "Action", "Chrono Trigger": "Role-playing (RPG)",
        "EarthBound": "Role-playing (RPG)", "Super Mario World": "Platform",
        "Donkey Kong Country 2": "Platform", "Final Fantasy VI": "Role-playing (RPG)",
        "ActRaiser": "Strategy", "Kirby Super Star": "Platform",
    },
    "gba": {
        "Metroid Fusion": "Action", "Golden Sun": "Role-playing (RPG)",
        "Advance Wars": "Strategy", "Fire Emblem": "Role-playing (RPG)",
        "Castlevania: Aria of Sorrow": "Action", "Mother 3": "Role-playing (RPG)",
    },
    "n64": {
        "Super Mario 64": "Platform", "The Legend of Zelda: Ocarina of Time": "Action",
        "Banjo-Kazooie": "Platform", "Perfect Dark": "Shooter", "F-Zero X": "Racing",
    },
    "ps2": {
        "Shadow of the Colossus": "Adventure", "Metal Gear Solid 3": "Adventure",
        "Katamari Damacy": "Puzzle", "Okami": "Adventure", "Persona 3 FES": "Role-playing (RPG)",
    },
    "gc": {
        "Metroid Prime": "Shooter", "Luigi's Mansion": "Adventure",
        "F-Zero GX": "Racing", "Paper Mario: The Thousand-Year Door": "Role-playing (RPG)",
    },
}

COLORS = [
    ("#39e6ff", "#0b1a2a"), ("#ff4fd8", "#1c0a18"), ("#ffc857", "#241c08"),
    ("#55f2a4", "#082018"), ("#8e9bff", "#11132b"), ("#ff7a59", "#24100a"),
]


def build_library():
    roms = []
    next_id = 100
    for platform_id, _name, slug, display, _count in PLATFORMS:
        for index, title in enumerate(GAMES[slug]):
            rid = next_id
            next_id += 1
            extension = ".iso" if slug in ("ps2", "gc") else ".zip"
            # A digest per game, on the rom and on its file, so the Files tab's
            # per-file database check has something real to attribute. Every
            # seventh game is left unmatched, like a dump no DAT knows.
            digest = hashlib.sha1(f"mock-{rid}".encode()).hexdigest()
            md5 = hashlib.md5(f"mock-{rid}".encode(), usedforsecurity=False).hexdigest()
            matched = rid % 7 != 0
            game_files = [{
                "id": rid * 10 + 1, "file_name": title.replace("/", "-") + extension,
                "file_size_bytes": 1024 * 1024, "is_top_level": True, "category": "game",
                "sha1_hash": digest, "md5_hash": md5,
            }]
            if rid == 100:
                game_files.append({"id": 99001, "file_name": "Mock Patch.ips",
                                   "file_size_bytes": 32, "is_top_level": True,
                                   "category": "patch"})
            if rid == 101:
                # Two ROMs, so removing one at a time (and no "the game goes
                # with it" warning) can be looked at without a real server.
                game_files.append({
                    "id": 99101, "file_name": f"{title} (Rev 1){extension}",
                    "file_size_bytes": 1000 * 1024, "is_top_level": True,
                    "category": "hack",
                    "sha1_hash": hashlib.sha1(b"mock-rev-1").hexdigest(),
                })
            if rid == 102:
                # Side material: no database badge and no trash button.
                game_files.append({"id": 99102, "file_name": "Mock Manual.pdf",
                                   "file_size_bytes": 4096, "is_top_level": False,
                                   "category": "manual"})
            roms.append({
                "id": rid,
                "name": title,
                "platform_id": platform_id,
                "platform_slug": slug,
                "platform_fs_slug": slug,
                "platform_display_name": display,
                "fs_size_bytes": (index + 1) * 37 * 1024 * 1024 + rid * 1024,
                "has_multiple_files": rid == 101,
                "sha1_hash": digest,
                "md5_hash": md5,
                "hasheous_metadata": (
                    {"nointro_match": True}
                    if slug in ("nes", "snes", "gba", "n64")
                    else {"redump_match": True}
                ) if matched else {},
                "path_cover_large": f"/assets/roms/{rid}/cover.svg",
                "path_cover_small": f"/assets/roms/{rid}/cover.svg",
                "summary": "A mock entry so RomMArcade's library can be designed without touching a real server.",
                "igdb_id": 9000 + rid,
                "metadatum": {
                    "genres": [GENRES.get(slug, {}).get(title, "Action")],
                    "player_count": "1",
                    "companies": ["Mock Studio"], "developers": ["Mock Studio"],
                    "publishers": [], "franchises": ["Mock Series"],
                    "collections": ["Mock Collection"], "game_modes": ["Single player"],
                    "age_ratings": ["T"],
                    "first_release_date": (
                        0 if rid == 104 else
                        time.mktime((1988 + (rid % 12), 1 + (rid * 3) % 12,
                                     1 + (rid * 7) % 27, 0, 0, 0, 0, 0, 0)) * 1000
                    ),
                    "average_rating": 0 if rid == 104 else round(6.2 + (rid % 37) / 10, 1),
                },
                "igdb_metadata": {
                    "age_ratings": [{"rating": "T", "category": "ESRB"}],
                    "similar_games": [
                        {"id": 9000 + rid + 1, "name": "Mock Neighbour",
                         "slug": "mock-neighbour", "type": "similar",
                         "cover_url": f"/assets/roms/{rid + 1}/cover.svg"},
                    ] if index == 0 else [],
                },
                "hltb_metadata": ({"main_story": 3600 * (4 + (rid % 18)),
                                   "main_story_count": 12}
                                  if rid % 4 != 0 else {}),
                "created_at": f"2026-{(rid % 12) + 1:02d}-{(rid % 27) + 1:02d}T12:00:00Z",
                "languages": (
                    [] if rid % 6 == 0 else
                    ["English"] + (["Japanese"] if rid % 4 == 0 else []) +
                    (["French"] if rid % 9 == 0 else [])
                ),
                "regions": (
                    [] if rid % 7 == 0 else
                    ["USA"] + (["Europe"] if rid % 3 == 0 else []) +
                    (["Japan"] if rid % 5 == 0 else [])
                ),
                "files": game_files,
                "merged_screenshots": (
                    [] if rid == 102 else [
                        f"/assets/romm/resources/roms/{platform_id}/{rid}/screenshots/0.svg"
                    ]
                ),
                "_color": COLORS[rid % len(COLORS)],
            })
    return roms


ROMS = build_library()


def seed_achievements(roms):
    """Give every third game a RetroAchievements set and vary the progress.

    Four flavours come round in order so the trophy case shows every state:
    no progress, a completed set, a set in progress, and a set barely started.
    """
    progress = []
    for index, rom in enumerate(roms):
        if index % 3 != 0:
            continue
        ra_id = 30000 + int(rom["id"])
        rows = []
        for step in range(5):
            ident = ra_id * 10 + step
            rows.append({
                "ra_id": ident,
                "title": f"Mock Feat {step + 1}",
                "description": "A sample RetroAchievements entry for the mock library.",
                "points": 5 * (step + 1),
                "num_awarded": 4200 - step * 600,
                "num_awarded_hardcore": 900 - step * 120,
                "badge_path": f"/assets/badge/{ident}.png",
            })
        rom["ra_id"] = ra_id
        rom["merged_ra_metadata"] = {"achievements": rows}
        flavour = (index // 3) % 4
        earned_count = [0, 5, 2, 1][flavour]
        if not earned_count:
            continue
        earned = [
            {
                "ra_id": rows[step]["ra_id"],
                "date": f"2026-12-{3 + step:02d}T19:0{step}:00+00:00",
                "date_hardcore": f"2026-12-{4 + step:02d}T20:0{step}:00+00:00" if step == 0 and flavour == 1 else "",
            }
            for step in range(earned_count)
        ]
        progress.append({
            "rom_ra_id": ra_id,
            "max_possible": len(rows),
            "num_awarded": earned_count,
            "num_awarded_hardcore": 1 if flavour == 1 else 0,
            "most_recent_awarded_date": earned[-1]["date"],
            "earned_achievements": earned,
        })
    return progress


RA_PROGRESS = seed_achievements(ROMS)

# RomM keeps Favorites and the Play Next queue as collections, so the mock needs
# them for the star and the game page's Play Next button to answer at all.
COLLECTIONS = [
    {
        "id": 1, "name": "Favorites", "description": "Starred games",
        "rom_ids": [100], "is_favorite": True, "is_public": False,
        "is_smart": False, "is_virtual": False,
        "owner_username": "james", "user_id": 1,
        "created_at": "2026-01-01T10:00:00Z", "updated_at": "2026-01-01T10:00:00Z",
    },
    {
        "id": 2, "name": "Co-op night", "description": "Two pads, one couch",
        "rom_ids": [101, 104], "is_favorite": False, "is_public": True,
        "is_smart": False, "is_virtual": False,
        "owner_username": "james", "user_id": 1,
        "created_at": "2026-01-02T10:00:00Z", "updated_at": "2026-01-02T10:00:00Z",
    },
]


def collection_row(row):
    """A collection as RomM lists it, with the count the app reads."""
    out = {key: value for key, value in row.items() if key != "rom_ids"}
    out["rom_ids"] = list(row["rom_ids"])
    out["rom_count"] = len(row["rom_ids"])
    return out


def multipart_fields(raw, content_type):
    """The text fields of a multipart/form-data body, which is what RomM uses."""
    match = re.search(r"boundary=([^;]+)", content_type or "")
    if not match:
        return {}
    boundary = match.group(1).strip().strip('"')
    fields = {}
    for part in raw.split(f"--{boundary}".encode()):
        if b"\r\n\r\n" not in part:
            continue
        head, body = part.split(b"\r\n\r\n", 1)
        name = re.search(rb'name="([^"]+)"', head)
        if not name:
            continue
        fields[name.group(1).decode()] = body.rstrip(b"\r\n").decode("utf-8", "replace")
    return fields


def platform_logo_svg(slug, label):
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="240" height="90" viewBox="0 0 240 90">
<rect width="240" height="90" rx="14" fill="#f4f7ff"/>
<text x="120" y="58" text-anchor="middle" fill="#0b0e1a" font-family="system-ui,sans-serif" font-size="34" font-weight="800">{label}</text>
<text x="120" y="76" text-anchor="middle" fill="#5a6480" font-family="system-ui,sans-serif" font-size="11" letter-spacing="2">{slug.upper()}</text>
</svg>'''


def cover_svg(rom):
    a, b = rom["_color"]
    title = rom["name"]
    words = title.split()
    lines = []
    current = ""
    for word in words:
        if len(current) + len(word) > 14:
            lines.append(current)
            current = word
        else:
            current = (current + " " + word).strip()
    if current:
        lines.append(current)
    tspans = "".join(
        f'<tspan x="200" y="{300 + i * 44}">{line.replace("&", "&amp;").replace("<", "&lt;")}</tspan>'
        for i, line in enumerate(lines[:4])
    )
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="400" height="533" viewBox="0 0 400 533">
<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{a}"/><stop offset="1" stop-color="{b}"/></linearGradient></defs>
<rect width="400" height="533" fill="url(#g)"/>
<rect x="18" y="18" width="364" height="497" rx="12" fill="none" stroke="rgba(255,255,255,.35)" stroke-width="2"/>
<text x="200" y="240" text-anchor="middle" fill="rgba(5,8,14,.85)" font-family="system-ui,sans-serif" font-size="46" font-weight="800">{rom["platform_slug"].upper()}</text>
<text x="200" text-anchor="middle" fill="#f4f7ff" font-family="system-ui,sans-serif" font-size="34" font-weight="750">{tspans}</text>
</svg>'''


def screenshot_svg(rom):
    """A wide placeholder shot so the game page can show its banner art."""
    a, b = rom["_color"]
    title = rom["name"].replace("&", "&amp;").replace("<", "&lt;")
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="620" viewBox="0 0 1920 620">
<defs>
<linearGradient id="sky" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{a}"/><stop offset=".55" stop-color="{b}"/><stop offset="1" stop-color="#0b1220"/></linearGradient>
<radialGradient id="glow" cx=".72" cy=".3" r=".55"><stop offset="0" stop-color="rgba(255,255,255,.38)"/><stop offset="1" stop-color="rgba(255,255,255,0)"/></radialGradient>
</defs>
<rect width="1920" height="620" fill="url(#sky)"/>
<rect width="1920" height="620" fill="url(#glow)"/>
<path d="M0 470 L360 330 L640 445 L980 280 L1320 430 L1600 310 L1920 430 L1920 620 L0 620 Z" fill="rgba(7,11,20,.55)"/>
<path d="M0 520 L280 420 L560 505 L900 360 L1250 500 L1540 390 L1920 520 L1920 620 L0 620 Z" fill="rgba(7,11,20,.75)"/>
<text x="64" y="104" fill="rgba(244,248,252,.72)" font-family="system-ui,sans-serif" font-size="30" letter-spacing="10" font-weight="700">{rom["platform_slug"].upper()}</text>
<text x="64" y="190" fill="#f4f8fc" font-family="system-ui,sans-serif" font-size="74" font-weight="800">{title}</text>
</svg>'''


class MockRomM(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _json(self, payload, status=200):
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _bytes(self, data, content_type, status=200):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = urllib.parse.urlsplit(self.path).path
        if path == f"/api/tasks/{MOCK_SCAN_TASK}":
            return self._json({"task_id": MOCK_SCAN_TASK, "status": "finished"})
        parsed = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(parsed.path)
        query = urllib.parse.parse_qs(parsed.query)
        if path == "/api/heartbeat":
            return self._json({
                "SYSTEM": {"VERSION": "5.4.1-mock"},
                "ROM_PATCHER": {"SUPPORTED_EXTENSIONS": [".ips", ".bps", ".ups", ".xdelta"]},
            })
        if path.startswith("/assets/platforms/"):
            slug = path.split("/")[-1].removesuffix(".svg")
            match = next((p for p in PLATFORMS if p[2] == slug), None)
            if not match:
                return self._bytes(b"not found", "text/plain", 404)
            return self._bytes(platform_logo_svg(slug, match[1]).encode(), "image/svg+xml")
        if path.startswith("/assets/romm/resources/"):
            try:
                rid = int(path.split("/")[6])
                rom = next(r for r in ROMS if r["id"] == rid)
            except Exception:
                return self._bytes(b"not found", "image/svg+xml", 404)
            return self._bytes(screenshot_svg(rom).encode(), "image/svg+xml")
        if path.startswith("/assets/"):
            try:
                rid = int(path.split("/")[3])
                rom = next(r for r in ROMS if r["id"] == rid)
            except Exception:
                return self._bytes(b"not found", "text/plain", 404)
            return self._bytes(cover_svg(rom).encode(), "image/svg+xml")
        if self.headers.get("Authorization") != f"Bearer {TOKEN}":
            return self._json({"detail": "Not authenticated"}, 401)
        if path == "/api/users/me":
            return self._json({
                "id": 1, "username": "james", "role": "admin",
                "ra_username": "mockplayer",
                "ra_progression": {"total": len(RA_PROGRESS), "results": RA_PROGRESS},
            })
        if path == "/api/platforms":
            return self._json([
                {"id": pid, "name": name, "slug": slug, "fs_slug": slug, "display_name": display,
                 "rom_count": len(GAMES.get(slug, [])), "firmware_count": 4 if slug == "ps2" else 0,
                 "url_logo": f"/assets/platforms/{slug}.svg"}
                for pid, name, slug, display, _count in PLATFORMS + EMPTY_PLATFORMS
            ] + list(ADDED_PLATFORMS))
        if path == "/api/platforms/supported":
            used = {slug for _pid, _name, slug, _display, _count in PLATFORMS + EMPTY_PLATFORMS}
            used.update(row["fs_slug"] for row in ADDED_PLATFORMS)
            return self._json([
                {"id": -1, "name": name, "slug": slug, "fs_slug": slug,
                 "display_name": display, "family_name": family, "category": "Console",
                 "rom_count": len(GAMES.get(slug, [])),
                 "url_logo": f"/assets/platforms/{slug}.svg" if pid in {13, 6, 12, 14, 21, 4} else ""}
                for pid, name, slug, display, family, _count in SUPPORTED_PLATFORMS
                if slug not in used
            ])
        if path == "/api/collections":
            return self._json([collection_row(row) for row in COLLECTIONS])
        if path in ("/api/collections/smart", "/api/collections/virtual"):
            return self._json([])
        if path == "/api/firmware":
            if (query.get("platform_id") or [""])[0] == "21":
                return self._json([
                    {"id": 1, "platform_id": 21, "file_name": "SCPH-70012_BIOS_V12_USA_200.BIN", "file_path": "bios/ps2", "file_size_bytes": 4 * 1024 * 1024},
                ])
            return self._json([])
        if path == "/api/roms":
            items = list(ROMS)
            platform = (query.get("platform_ids") or [""])[0]
            if platform:
                items = [r for r in items if str(r["platform_id"]) == platform]
            search = (query.get("search_term") or [""])[0].lower()
            if search:
                items = [r for r in items if search in r["name"].lower()]
            if (query.get("with_files") or ["false"])[0] != "true":
                items = [{k: v for k, v in r.items() if k not in ("files", "_color")} for r in items]
            limit = int((query.get("limit") or ["50"])[0])
            offset = int((query.get("offset") or ["0"])[0])
            return self._json({"items": items[offset:offset + limit], "total": len(items), "limit": limit, "offset": offset})
        if path == "/api/roms/by-metadata-provider":
            wanted = (query.get("igdb_id") or [""])[0]
            rom = next((r for r in ROMS if str(r.get("igdb_id")) == str(wanted)), None)
            if not rom:
                return self._json({"detail": "not found"}, 404)
            return self._json({k: v for k, v in rom.items() if k != "_color"})
        if path.startswith("/api/roms/") and path.endswith("/similar"):
            parts = path.strip("/").split("/")
            try:
                rid = int(parts[2])
            except (IndexError, ValueError):
                return self._json({"detail": "bad id"}, 400)
            neighbours = [r for r in ROMS if r["id"] != rid][:3]
            return self._json([
                {
                    "rom": {k: v for k, v in row.items() if k != "_color"},
                    "score": round(0.9 - index * 0.2, 3),
                    "reasons": [
                        {"facet": "genre", "value": "Action"},
                        {"facet": "company", "value": "Mock Studio"},
                    ],
                }
                for index, row in enumerate(neighbours)
            ])
        if path.startswith("/api/roms/"):
            parts = path.strip("/").split("/")
            try:
                rid = int(parts[2])
            except (IndexError, ValueError):
                return self._json({"detail": "bad id"}, 400)
            rom = next((r for r in ROMS if r["id"] == rid), None)
            if not rom:
                return self._json({"detail": "not found"}, 404)
            if len(parts) == 3:
                return self._json({k: v for k, v in rom.items() if k != "_color"})
            return self._bytes(b"MOCK-ROM-DATA", "application/octet-stream")
        if path == "/api/installs/repair":
            return self._json({"removed": 0})
        return self._json({"detail": "not found"}, 404)

    def do_POST(self):
        path = urllib.parse.urlsplit(self.path).path
        length = int(self.headers.get("Content-Length") or 0)
        if path == "/api/roms/upload/start":
            # A name is refused only when the file is already in the platform
            # folder, in upstream's exact words - the client's already-present
            # probe string-matches on "already exists", so a paraphrase here
            # would test the app against our wording instead of the server's.
            platform_id = int(self.headers.get("x-upload-platform") or 0)
            name = str(self.headers.get("x-upload-filename") or "")
            size = int(self.headers.get("x-upload-total-size") or 0)
            total_chunks = int(self.headers.get("x-upload-total-chunks") or 0)
            slug = PLATFORM_SLUGS.get(platform_id, "gc")
            dest = os.path.join(LIBRARY, slug, os.path.basename(name))
            # MOCK_EXISTING_NAMES stands in for a file already in every platform
            # folder without materialising one (a real file would be picked up
            # by the scan and change every fixture total).
            if name in MOCK_EXISTING_NAMES or os.path.exists(dest):
                return self._json({"detail": f"File {name} already exists"}, 400)
            with UPLOAD_LOCK:
                upload_id = f"mock-upload-{next(_UPLOAD_SEQ)}"
                UPLOAD_SESSIONS[upload_id] = {
                    "platform": platform_id, "slug": slug, "name": name,
                    "size": size, "chunks": total_chunks, "data": {},
                }
            return self._json({"upload_id": upload_id, "file_name": name})
        complete = re.fullmatch(r"/api/roms/upload/([^/]+)/complete", path)
        if complete:
            return self._upload_complete(complete.group(1))
        if re.fullmatch(r"/api/roms/upload/[^/]+/cancel", path):
            with UPLOAD_LOCK:
                UPLOAD_SESSIONS.pop(path.split("/")[4], None)
            return self._json({})
        if path == "/api/tasks/scan":
            self._scan_library()
            return self._json({"task_id": MOCK_SCAN_TASK})
        if re.fullmatch(r"/api/roms/\d+/patch", path):
            # Consume the multipart body so the connection stays usable, then
            # stream a synthetic patched file with RomM's validation header.
            self.rfile.read(length)
            data = b"MOCK-PATCHED-ROM"
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Disposition", 'attachment; filename="Mock (patched).ips"')
            self.send_header("X-Patch-Validated", "true" if PATCH_VALIDATED else "false")
            self.end_headers()
            self.wfile.write(data)
            return
        raw = self.rfile.read(length) or b"{}"
        content_type = self.headers.get("Content-Type") or ""
        if content_type.startswith("multipart/form-data"):
            body = multipart_fields(raw, content_type)
        else:
            try:
                body = json.loads(raw)
            except ValueError:
                body = {}
        if path == "/api/collections":
            name = str(body.get("name") or "").strip()
            if not name:
                return self._json({"detail": "A collection needs a name."}, 422)
            if any(row["name"].casefold() == name.casefold() for row in COLLECTIONS):
                return self._json({"detail": "A collection with this name already exists."}, 409)
            flags = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            row = {
                "id": max((item["id"] for item in COLLECTIONS), default=0) + 1,
                "name": name, "description": str(body.get("description") or ""),
                "rom_ids": [],
                "is_favorite": (flags.get("is_favorite") or ["false"])[0] == "true",
                "is_public": (flags.get("is_public") or ["false"])[0] == "true",
                "is_smart": False, "is_virtual": False,
                "owner_username": "james", "user_id": 1,
                "created_at": "2026-12-08T10:00:00Z", "updated_at": "2026-12-08T10:00:00Z",
            }
            COLLECTIONS.append(row)
            return self._json(collection_row(row), 201)
        match = re.fullmatch(r"/api/collections/(\d+)/roms", path)
        if match:
            row = next((item for item in COLLECTIONS if item["id"] == int(match.group(1))), None)
            if row is None:
                return self._json({"detail": "No such collection."}, 404)
            for value in body.get("rom_ids") or []:
                if int(value) not in row["rom_ids"]:
                    row["rom_ids"].append(int(value))
            return self._json(collection_row(row))
        if path == "/api/roms/delete":
            # The whole-game route the Files tab uses for a game's last ROM.
            ids = [int(value) for value in body.get("roms") or []]
            failed = [rid for rid in ids if not any(r["id"] == rid for r in ROMS)]
            ROMS[:] = [r for r in ROMS if r["id"] not in ids]
            return self._json({
                "successful_items": len(ids) - len(failed),
                "failed_ids": failed,
                "errors": [f"ROM with ID {rid} not found" for rid in failed],
            })
        if path == "/api/auth/device/init":
            return self._json({
                "device_code": "mock-device", "user_code": "MOCK-1234",
                "verification_path": "/pair/device",
                "verification_path_complete": "/pair/device?user_code=MOCK-1234",
                "expires_in": 600, "interval": 5,
            })
        if path == "/api/auth/device/token":
            return self._json({"id": 1, "access_token": TOKEN, "device_id": "mock", "scopes": ["roms.read"], "expires_at": None})
        if path == "/api/platforms":
            fs_slug = str(body.get("fs_slug") or "")
            known = next(((name, display) for _pid, name, slug, display, _family, _count
                          in SUPPORTED_PLATFORMS if slug == fs_slug), None)
            title = known[1] if known else fs_slug.replace("-", " ").title()
            row = {
                "id": 90 + len(ADDED_PLATFORMS),
                "name": known[0] if known else title,
                "slug": fs_slug, "fs_slug": fs_slug,
                "display_name": title,
                "rom_count": 0, "firmware_count": 0, "url_logo": "",
            }
            ADDED_PLATFORMS.append(row)
            return self._json(row, 201)
        return self._json({"detail": "not found"}, 404)

    def do_DELETE(self):
        path = urllib.parse.unquote(urllib.parse.urlsplit(self.path).path)
        if self.headers.get("Authorization") != f"Bearer {TOKEN}":
            return self._json({"detail": "Not authenticated"}, 401)
        match = re.fullmatch(r"/api/collections/(\d+)/roms", path)
        if match:
            length = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
            except ValueError:
                body = {}
            row = next((item for item in COLLECTIONS if item["id"] == int(match.group(1))), None)
            if row is None:
                return self._json({"detail": "No such collection."}, 404)
            drop = {int(value) for value in body.get("rom_ids") or []}
            row["rom_ids"] = [value for value in row["rom_ids"] if value not in drop]
            return self._json(collection_row(row))
        match = re.fullmatch(r"/api/roms/(\d+)/files/(\d+)", path)
        if not match:
            return self._json({"detail": "not found"}, 404)
        rid, fid = int(match.group(1)), int(match.group(2))
        rom = next((r for r in ROMS if r["id"] == rid), None)
        if not rom:
            return self._json({"detail": "ROM not found"}, 404)
        before = len(rom["files"])
        rom["files"] = [f for f in rom["files"] if int(f["id"]) != fid]
        if len(rom["files"]) == before:
            return self._json({"detail": "File not found"}, 404)
        # RomM answers a file delete with an empty 200.
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _upload_complete(self, upload_id: str) -> None:
        """Assemble the staged chunks, then claim the destination exactly once.

        `claim_destination()` upstream is `os.open(..., O_CREAT|O_EXCL)`: the
        first session to get there writes the file, every other session gets a
        conflict and leaves no bytes behind. The ROM row is not created here -
        only the scan after it.
        """
        with UPLOAD_LOCK:
            session = UPLOAD_SESSIONS.pop(upload_id, None)
        if session is None:
            return self._json({"detail": "no such upload"}, 404)
        folder = os.path.join(LIBRARY, session["slug"])
        dest = os.path.join(folder, os.path.basename(session["name"]))
        os.makedirs(folder, exist_ok=True)
        try:
            handle = os.open(dest, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            return self._json({"detail": f"File {session['name']} already exists"}, 409)
        with os.fdopen(handle, "wb") as out:
            for index in sorted(session["data"]):
                out.write(session["data"][index])
        return self._json({"status": "completed", "file_name": session["name"]})

    def _scan_library(self) -> int:
        """Walk the platform folders and give every unknown file a ROM row.

        This is the only path that creates a row for an upload, which is why the
        concurrent case can never produce two games: the loser never writes a
        file, so there is nothing for the scan to find.
        """
        added = 0
        for platform_id, slug in PLATFORM_SLUGS.items():
            folder = os.path.join(LIBRARY, slug)
            if not os.path.isdir(folder):
                continue
            for file_name in sorted(os.listdir(folder)):
                known = any(
                    int(row.get("platform_id") or 0) == platform_id
                    and any(f.get("file_name") == file_name for f in row.get("files") or ())
                    for row in ROMS
                )
                if known:
                    continue
                rid = 500 + len(ROMS)
                size = os.path.getsize(os.path.join(folder, file_name))
                display = next((d for pid, _n, s, d, _c in PLATFORMS + EMPTY_PLATFORMS
                                if pid == platform_id), slug)
                ROMS.append({
                    "id": rid, "name": os.path.splitext(file_name)[0],
                    "platform_id": platform_id, "platform_slug": slug,
                    "platform_fs_slug": slug, "platform_display_name": display,
                    "fs_size_bytes": size, "has_multiple_files": False,
                    "hasheous_metadata": {}, "summary": "",
                    "path_cover_large": "", "path_cover_small": "",
                    "metadatum": {"genres": [], "player_count": "1", "companies": [],
                                  "developers": [], "publishers": [], "franchises": [],
                                  "collections": [], "game_modes": [], "age_ratings": []},
                    "igdb_metadata": {}, "hltb_metadata": {},
                    "files": [{"id": rid * 10 + 1, "file_name": file_name,
                               "file_size_bytes": size, "is_top_level": True,
                               "category": "game"}],
                    "_color": COLORS[rid % len(COLORS)],
                })
                added += 1
        return added

    def do_PUT(self):
        path = urllib.parse.urlsplit(self.path).path
        length = int(self.headers.get("Content-Length") or 0)
        chunk = re.fullmatch(r"/api/roms/upload/([^/]+)", path)
        if chunk:
            index = int(self.headers.get("x-chunk-index") or 0)
            data = self.rfile.read(length) if length else b""
            with UPLOAD_LOCK:
                session = UPLOAD_SESSIONS.get(chunk.group(1))
                if session is not None:
                    session["data"][index] = data
            if session is None:
                return self._json({"detail": "no such upload"}, 404)
            return self._json({})
        # Only the platform-rename route speaks JSON. Parsing every PUT body
        # eagerly is what killed binary uploads: a chunk is not JSON, and the
        # handler died before looking at the path.
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            body = {}
        prefix = "/api/platforms/"
        if path.startswith(prefix):
            try:
                platform_id = int(path[len(prefix):])
            except ValueError:
                return self._json({"detail": "bad id"}, 400)
            for row in ADDED_PLATFORMS:
                if int(row["id"]) == platform_id:
                    row["custom_name"] = body.get("custom_name")
                    row["display_name"] = body.get("custom_name") or row["display_name"]
                    return self._json(row)
            return self._json({"detail": "not found"}, 404)
        return self._json({"detail": "not found"}, 404)


MOCK_PIN = "1234"


def seed_installed_roms(app, emu_root: str, big_picture: bool = False) -> list[dict]:
    """Put a couple of games on disk, as an install, so the cabinet has a shelf.

    The cabinet's shelves need `rom.installed` and `platform.local.installed_count`,
    and neither is a fixture field: `enrich_rom` reads `state.install_for(rom_id)`,
    which only answers for an install that was *recorded* and still exists on
    disk.  Writing `"installed": true` into the mock's rom dict is overwritten by
    the app, and the cabinet then renders its empty state while the row measures
    nothing (#318).

    One game on two platforms, so a shelf cycle has somewhere to go.
    """
    from rommarcade import kiosk as kiosk_policy

    seeded = []
    for slug in ("snes", "gba"):
        rom = next((row for row in ROMS if row.get("platform_slug") == slug), None)
        if rom is None:
            continue
        folder = os.path.join(emu_root, "roms", slug)
        os.makedirs(folder, exist_ok=True)
        name = f"{rom['name']} (Mock).zip"
        path = os.path.join(folder, name)
        with open(path, "wb") as handle:
            # A zip magic number and a few bytes: the scan asks whether the file
            # is there, not whether it launches.
            handle.write(b"PK\x03\x04mock-rom-payload")
        app.state.record_install(rom, path, os.path.getsize(path), slug)
        if not seeded:
            # One finished session pair so the game page's play-time card has a
            # chart to draw in screenshots and manual checks.
            now = time.time()
            app.state.record_playtime(rom, now - 2 * 86400, 90, now - 2 * 86400 + 90)
            app.state.record_playtime(rom, now - 86400, 45, now - 86400 + 45)
        seeded.append(rom)
    if seeded:
        # `installed_count` is only counted while the emulation provider is on:
        # the mapping is EmuLibrary's, and with it off every count is zero (the
        # cabinet then shows "no games installed" no matter what is on disk).
        app.config.update({"emulation": {"enabled": True}})
        if big_picture:
            # Off by default: enabling the lock turns every mutating route into a
            # 403 for any harness that shares this stack (the upload race does),
            # and a fixture that silently gates writes is a fixture that breaks
            # other people's rows.  `--bigpicture` turns it on for a cabinet run.
            secret = kiosk_policy.hash_pin(MOCK_PIN)
            app.config.set_kiosk_secret(secret["pin_salt"], secret["pin_hash"])
            app.config.update({"lock": {"enabled": True}})
        # The platform list carries `installed_count` from the install state and
        # is cached for 90 s, and the warm thread may already have built it.  Drop
        # the caches and rebuild once, synchronously, so the first request cannot
        # serve a list that predates the seed.
        # `_cache_clear()` is what the config route calls after a change: it
        # drops the platform list and warms it, so the first request cannot be
        # answered from a list built before the seed.
        try:
            # The config route does both after an emulation change: refresh the
            # EmuLibrary catalogue, then drop and warm the platform list.  The
            # provider's availability settles on a background probe, so read it
            # once before the rebuild or the first list is built as "off".
            app.emulation_status()
            time.sleep(0.3)
            app.emulibrary.refresh()
            app._cache_clear()
            app.platforms()
        except Exception as exc:  # noqa: BLE001 - a fixture must not fail the stack
            print(f"mock: platform warm after seed failed: {exc}", flush=True)
    return seeded


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8791)
    # Seed an installed shelf (and, with --bigpicture, the lock a cabinet needs).
    parser.add_argument("--bigpicture", action="store_true", default=False,
                        help="turn Big Picture on so /kiosk renders (operator PIN 1234)")
    # The fake RomM normally takes an ephemeral port; pinning it lets a test
    # drive the fake directly instead of guessing which port is which.
    parser.add_argument("--fake-port", type=int, default=0)
    parser.add_argument("--keep", action="store_true")
    # The patcher's warn state (amber card: "Patched, but the checksum didn't
    # match") is only reachable through this header, so a render pass that has
    # to see it would otherwise have to edit this file.
    parser.add_argument("--patch-unvalidated", action="store_true")
    # The About card only ever rendered its error state here, because a real
    # UpdateService asks GitHub.  This swaps in a stub of the four update routes
    # (state file so a render pass can change it without a restart).
    parser.add_argument("--updates", choices=UPDATE_STATES, default="",
                        help="serve /api/status.update from a fixture instead of asking GitHub")
    # The About card's "on this machine" line reads the build stamp, and a
    # checkout has none — so the rebuild card would render without the
    # duplicate the fix removes.  This stands in for a published build.
    parser.add_argument("--build", default="", metavar="SHA7",
                        help="pretend this checkout was built from SHA7; its release version follows from RELEASES")
    parser.add_argument("--version", default="", metavar="X.Y.Z",
                        help="pretend this checkout is version X.Y.Z (for a build no release shipped)")
    args = parser.parse_args()

    global LIBRARY, PATCH_VALIDATED, SPOOF_VERSION, SPOOF_BUILD
    PATCH_VALIDATED = not args.patch_unvalidated
    # `--build` names a commit, and the version follows from it: aiming the
    # fixture at a build its version never had is how `0.20.1 (aaae71d)` got
    # rendered.  `--version` stays for a checkout with no build at all.
    if args.build and version_of_build(normalise_build(args.build)):
        SPOOF_VERSION = version_of_build(normalise_build(args.build))
        SPOOF_BUILD = normalise_build(args.build)
    elif args.version:
        SPOOF_VERSION = args.version
    # After the spoofs, because the check builds the payload the server will
    # serve and compares it with the app's own comparison.
    check_armed(args.updates, args.build)
    tmp = tempfile.mkdtemp(prefix="rommarcade-mock-")
    # RomM's own library, where an upload lands and what the scan walks. Kept
    # apart from EmuLibrary, which is the client's machine.
    LIBRARY = os.path.join(tmp, "romm-library")
    for _pid, _name, _slug, _display, _count in PLATFORMS + EMPTY_PLATFORMS:
        os.makedirs(os.path.join(LIBRARY, _slug), exist_ok=True)
    home = os.path.join(tmp, "user")
    emu = os.path.join(tmp, "EmuLibrary")
    for sub in ("roms", "bios", "saves", "states", "tools", "bin"):
        os.makedirs(os.path.join(emu, sub), exist_ok=True)
    for _pid, _name, slug, _display, _count in PLATFORMS:
        os.makedirs(os.path.join(emu, "roms", slug), exist_ok=True)
    for cores in (".var/app/org.libretro.RetroArch/config/retroarch/cores",
                  ".config/retroarch/cores"):
        folder = os.path.join(home, *cores.split("/"))
        os.makedirs(folder, exist_ok=True)
        for core in ("mesen", "snes9x", "mgba", "mupen64plus_next", "fbneo", "swanstation"):
            open(os.path.join(folder, core + "_libretro.so"), "w").close()
    # EmuLibrary finds an emulator through its binary on PATH.
    for launcher in ("retroarch", "dolphin-emu", "duckstation", "pcsx2-qt"):
        path = os.path.join(emu, "bin", launcher)
        with open(path, "w") as handle:
            handle.write("#!/bin/sh\n# fake emulator launcher\nexit 0\n")
        os.chmod(path, 0o755)
    os.environ["PATH"] = os.path.join(emu, "bin") + os.pathsep + os.environ.get("PATH", "")

    os.environ["ROMARCADE_HOME"] = os.path.join(tmp, "state")
    os.environ["HOME"] = home

    fake = ThreadingHTTPServer(("127.0.0.1", args.fake_port), MockRomM)
    fake_port = fake.server_address[1]
    threading.Thread(target=fake.serve_forever, daemon=True).start()

    if args.build or SPOOF_VERSION:
        # server.py reads COMMIT and __version__ when it answers /api/status,
        # updates.py reads COMMIT when the service is constructed; both are
        # module globals, so both are set here.
        import rommarcade.server as server_module
        import rommarcade.updates as updates_module

        if args.build:
            server_module.COMMIT = normalise_build(args.build)
            updates_module.COMMIT = normalise_build(args.build)
        if SPOOF_VERSION:
            server_module.__version__ = SPOOF_VERSION

    from rommarcade.config import ConfigStore
    from rommarcade.server import App, Server, Handler

    store = ConfigStore()
    store.add_server(f"http://127.0.0.1:{fake_port}", {"mode": "token", "token": TOKEN}, "Mock RomM")
    store.update({"web": {"port": args.port}})
    app = App(store)
    updates_state = ""
    if args.updates:
        updates_state = os.path.join(tmp, "updates-state")
        app.updates = MockUpdates(updates_state, args.updates)
    app.emulibrary.set_layout({
        "preset": "custom", "root": emu,
        "roms_root": os.path.join(emu, "roms"),
        "bios_root": os.path.join(emu, "bios"),
        "saves_root": os.path.join(emu, "saves"),
        "states_root": os.path.join(emu, "states"),
        "tools_root": os.path.join(emu, "tools"),
    }, create=True)
    # A cabinet with no shelf cannot be measured: the pad, the legend and the
    # focus ring all need one tile to act on.
    seeded = seed_installed_roms(app, emu, big_picture=args.bigpicture)
    httpd = Server(("127.0.0.1", args.port), Handler, app)
    print(f"RomMArcade mock stack on http://127.0.0.1:{args.port}  (RomM {fake_port}, EmuLibrary {emu})")
    # The fixture lives in this process, on this port: a separate `rommarcade
    # serve` against the same config would show the real service and none of it.
    print(f"open http://127.0.0.1:{args.port}/#/settings/about for the About card")
    if seeded:
        print("seeded installs: " + ", ".join(row["name"] for row in seeded), flush=True)
        if args.bigpicture:
            print(f"Big Picture is on; the operator PIN is {MOCK_PIN}", flush=True)
    print(f"MOCK_ROMM_PORT={fake_port}", flush=True)
    if updates_state:
        print(f"MOCK_UPDATES={updates_state}", flush=True)
    print("Ctrl-C to stop.")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.shutdown()
        app.downloads.shutdown()
        httpd.server_close()
        fake.shutdown()
        if not args.keep:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()