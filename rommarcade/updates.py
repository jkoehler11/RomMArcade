"""Check GitHub for a newer RomMArcade release, and install it over this copy.

The service owns the check so the UI only draws JSON: one cached poll of GitHub's
latest release, a download job with progress, and one install path per way this
copy can run (AppImage, folder bundle, macOS pkg, Windows setup).  A copy running
from a source checkout never updates itself; it says how to update instead.

Nothing here talks to GitHub until `check()` runs, so constructing the
service (which `App` does) is free.  TLS uses the certifi bundle (`tls.py`)
so the frozen runtime verifies GitHub like a checkout does (#505).
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Callable

from . import PRODUCT, USER_AGENT, __version__, tls
from ._build import COMMIT
from .config import data_dir

REPO = "jkoehler11/RomMArcade"
DEFAULT_API = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases"
CHECK_TTL = 6 * 60 * 60
#: How long a *failed* check waits before the next try.  Doubles per
#: consecutive failure, capped at CHECK_TTL: the background loop polls every
#: 30 minutes, so an offline boot retries on the very next tick instead of six
#: hours later, while a machine that stays offline settles at the normal pace.
RETRY_TTL = 15 * 60
MAX_NOTES = 1600
CHUNK = 256 * 1024
ASSET_SUFFIX = {"linux": ".appimage", "darwin": ".pkg", "win32": ".exe"}
ASSET_WORDS = {"linux": ("linux",), "darwin": ("macos", "darwin", "osx"), "win32": ("windows", "win")}

ACTIVE_JOB_STATES = ("downloading", "installing", "restarting")
#: Where the Windows update helper writes Setup's exit code and Inno's own
#: install log, both beside each other in the temp folder (#398).
UPDATE_RESULT_NAME = "rommarcade-update.result"
UPDATE_LOG_NAME = "rommarcade-update.log"


class UpdateError(Exception):
    """An update step worth showing to the user as-is."""


def platform_key() -> str:
    if sys.platform.startswith("win"):
        return "win32"
    if sys.platform == "darwin":
        return "darwin"
    return "linux"


def version_key(value: str) -> tuple[int, ...]:
    """`v0.2.10` sorts above `0.2.9`; a prerelease suffix compares as its numbers."""
    head = str(value or "").strip().lstrip("vV").split("-")[0]
    parts = re.findall(r"\d+", head)[:4]
    return tuple(int(part) for part in parts) or (0,)


def is_newer(candidate: str, current: str) -> bool:
    return version_key(candidate) > version_key(current)


#: The release notes carry the commit the asset was built from, in one sentence:
#: "This release was built from commit `261342c`."  That is the only published
#: identity a packaged app can compare itself against — the AppImage cannot be
#: asked for its stamp over HTTP, and the checksums in SHA256SUMS name files,
#: not builds.  Releases from before 0.19.1 have no sentence and stay
#: version-only.
BUILT_FROM = re.compile(r"built from commit\s+`?([0-9a-f]{7,40})`?", re.I)

#: The publish job also uploads a `BUILD` asset holding nothing but the short
#: commit.  The sentence above is for people and can be edited after the fact;
#: the asset cannot change without a re-upload, so it is the identity the code
#: prefers when both exist.
BUILD_ASSET_NAME = "BUILD"
BUILD_ASSET = re.compile(r"^[0-9a-f]{7,40}$")
STAMP_LEN = 7


def build_key(value: str) -> str:
    """The short form of a commit, the length the build stamp prints.

    A 40-character sha and the 7-character stamp of the same commit are the same
    build.  Comparing them raw makes every up-to-date copy look like a rebuild —
    the released sha is whatever `git rev-parse` gave the publisher, and the
    stamp in the binary is `--short`, so the two lengths meet in the middle and
    one of them has to be cut before the comparison, not after.
    """
    return str(value or "").strip().lower()[:STAMP_LEN]


def release_build(notes: str, build_asset: str = "") -> str:
    """The commit a release was built from, or "" when it names none.

    Two published identities, one answer: the `BUILD` asset the publish job
    uploads, and the sentence in the notes a person reads.  The asset wins when
    both exist, because a body can be edited (or appended to by hand) and the
    asset cannot.  An unrecognisable asset falls through to the sentence rather
    than silencing both.
    """
    asset = str(build_asset or "").strip().lower()
    if BUILD_ASSET.match(asset):
        return asset
    match = BUILT_FROM.search(notes or "")
    return match.group(1).lower() if match else ""


def compare_release(current: str, current_build: str, latest: str, latest_build: str) -> dict[str, bool]:
    """What this copy is, relative to the published release.

    A version comparison alone cannot see two builds of one version — the pair
    this project shipped twice by accident.  When both sides name a build, an
    equal version with a different build is an update (a reinstall), not "up to
    date".  When either side has no build, the answer falls back to the version,
    which is what every release before 0.19.1 requires.

    The comparison is on `build_key()`, so a 40-character sha and the
    7-character stamp of that same commit are one build, not a rebuild.
    """
    latest_version = str(latest or "").strip()
    newer = bool(latest_version) and is_newer(latest_version, current)
    same_version = bool(latest_version) and version_key(latest_version) == version_key(current)
    mine, theirs = build_key(current_build), build_key(latest_build)
    rebuild = bool(same_version and mine and theirs and mine != theirs)
    return {
        "newer": newer,
        "same_version": same_version,
        "rebuild": rebuild,
        "available": newer or rebuild,
        "ahead": bool(latest_version) and is_newer(current, latest_version),
    }


#: Asset names carry an architecture when a release has more than one build for
#: a platform, and installing the wrong one replaces a working AppImage with a
#: binary this CPU cannot exec.  Matched as whole tokens: `x64` is a Windows
#: name, `arm64` must not be read as `x64`, and `x86` inside `x86_64` must not
#: make a 64-bit build look 32-bit — hence 64-bit patterns before 32-bit ones.
_ARCH_TOKENS = (
    ("arm64", re.compile(r"(?:^|[^a-z0-9])(aarch64|arm64)(?:[^a-z0-9]|$)")),
    ("arm32", re.compile(r"(?:^|[^a-z0-9])(armv[5-8][a-z0-9]*|armhf|armel)(?:[^a-z0-9]|$)")),
    ("x86_64", re.compile(r"(?:^|[^a-z0-9])(x86_64|x64|amd64)(?:[^a-z0-9]|$)")),
    ("x86_32", re.compile(r"(?:^|[^a-z0-9])(i[36]86|x86)(?:[^a-z0-9]|$)")),
)

#: What an ARM Mac may additionally run.  Rosetta 2 is an OS feature, documented
#: as Apple Silicon's path to an Intel build (README), and unlike qemu it is
#: transparent to the exec.  Nothing ships as `macos-x86_64` yet; the README and
#: the updater agree from the day one does.
_CROSS_ARCH = {("darwin", "arm64"): {"x86_64"}}


def machine_arch(machine: str | None = None) -> str:
    """This machine's architecture, or "" when it is none of the four we name."""
    value = str(machine if machine is not None else platform.machine() or "").strip().lower()
    if value.startswith(("aarch64", "arm64")):
        return "arm64"
    if value.startswith(("armv", "armhf", "armel")):
        return "arm32"
    if value.startswith(("x86_64", "amd64", "x64")):
        return "x86_64"
    if value.startswith(("i386", "i686", "x86")):
        return "x86_32"
    return ""


def asset_arch(name: str) -> str:
    """The architecture an asset's name claims, or "" if it claims none."""
    low = str(name or "").lower()
    for family, pattern in _ARCH_TOKENS:
        if pattern.search(low):
            return family
    return ""


#: How an architecture is spelled on the release page, which is the spelling a
#: refusal has to use: the asset says `linux-aarch64`, `machine_arch()` says
#: `arm64`, and a user told "this machine is arm64" beside that filename has to
#: translate one into the other to see that nothing is wrong.
_ARCH_LABELS = {"x86_64": "x86_64", "arm64": "aarch64", "x86_32": "i386", "arm32": "armhf"}

#: ELF `e_machine` values for those four, which is the CPU claim the downloaded
#: file makes about itself.  The field sits at offset 18 in every ELF regardless
#: of class, so one reader covers 32- and 64-bit.
_ELF_MACHINES = {0x03: "x86_32", 0x28: "arm32", 0x3E: "x86_64", 0xB7: "arm64"}


def elf_machine(path: str) -> tuple[str, str, str]:
    """The architecture an ELF file claims, its raw field, and its header bytes.

    A download is never executed to find this out — which matters because
    executing it is the thing that has to be avoided.  The first value is a key
    from ``_ELF_MACHINES``, ``"truncated"`` for a file whose ELF magic is there
    but whose header is not, ``""`` for a file that is not an ELF at all, or
    ``"unknown:<raw>"`` for a machine this build does not name.  The bytes ride
    along because a refusal nobody can check against the file it refused is a
    refusal nobody can diagnose.
    """
    try:
        with open(path, "rb") as handle:
            header = handle.read(20)
    except OSError as exc:
        return "unreadable", "", f"{exc.__class__.__name__}: {exc}"
    if not header.startswith(b"\x7fELF"):
        return "", "", header.hex()
    if len(header) < 20:
        return "truncated", "", header.hex()
    field = int.from_bytes(header[18:20], "big" if header[5] == 2 else "little")
    raw = f"0x{field:04x}"
    return _ELF_MACHINES.get(field, f"unknown:{raw}"), raw, header.hex()


def pick_asset(assets: list[dict[str, Any]], platform: str | None = None, version: str = "",
               machine: str | None = None) -> dict[str, Any] | None:
    """The one release asset this machine can install.

    A name that claims another architecture is rejected rather than ranked below
    this one: preferring still installs the wrong binary when the right one did
    not ship, and the card has an honest state for "nothing for this machine"
    (see `state_note`).  The same holds for a machine we cannot name at all — a
    riscv or ppc box gets `None` rather than whatever came first in the list.
    """
    key = platform or platform_key()
    mine = machine_arch(machine)
    allowed = {mine} | _CROSS_ARCH.get((key, mine), set())
    if mine:
        assets = [asset for asset in assets or []
                  if asset_arch(asset.get("name")) in allowed | {""}]
    else:
        # Its own binary does not exist and cannot: only a name that claims no
        # architecture at all is still installable, which keeps the single
        # `…-linux.AppImage` era working on machines we cannot name.
        assets = [asset for asset in assets or [] if not asset_arch(asset.get("name"))]
    suffix = ASSET_SUFFIX.get(key, "")
    words = ASSET_WORDS.get(key, ())
    matches = []
    for asset in assets or []:
        name = str(asset.get("name") or "")
        low = name.lower()
        if suffix and not low.endswith(suffix):
            continue
        if words and not any(word in low for word in words):
            continue
        if not asset.get("browser_download_url") and not asset.get("url"):
            continue
        matches.append(asset)
    if mine and len(matches) > 1:
        exact = [asset for asset in matches if asset_arch(asset.get("name")) == mine]
        if exact:
            matches = exact
    if len(matches) > 1 and version:
        named = [asset for asset in matches if str(version).lstrip("vV") in str(asset.get("name") or "")]
        if named:
            matches = named
    return matches[0] if matches else None


def detect_kind() -> str:
    """How this copy runs, which decides how an update is installed."""
    forced = os.environ.get("ROMMARCADE_UPDATE_KIND", "").strip()
    if forced:
        return forced
    if os.environ.get("APPIMAGE"):
        return "appimage"
    if not getattr(sys, "frozen", False):
        return "source"
    if sys.platform == "darwin":
        return "macos"
    if sys.platform.startswith("win"):
        return "windows"
    return "bundle"


def install_plan(kind: str | None = None, exe: str | None = None) -> dict[str, Any]:
    """Where an update would go, and whether this copy may write there."""
    kind = (kind or detect_kind()).strip() or "source"
    target = os.environ.get("ROMMARCADE_UPDATE_TARGET", "").strip()
    executable = os.path.realpath(exe or sys.executable)

    if kind == "appimage":
        path = os.path.realpath(target or os.environ.get("APPIMAGE", ""))
        if not path or not os.path.isfile(path) or not path.lower().endswith(".appimage"):
            return {"kind": kind, "target": path, "can_install": False,
                    "note": "This copy does not run from an AppImage, so it has no file to replace."}
        if not os.access(os.path.dirname(path), os.W_OK):
            return {"kind": kind, "target": path, "can_install": False,
                    "note": "The AppImage's folder is not writable; move it to somewhere you own."}
        return {"kind": kind, "target": path, "can_install": True,
                "note": "Replaces this AppImage and reopens RomMArcade."}

    if kind == "bundle":
        root = os.path.realpath(target or os.path.dirname(executable))
        bundled = os.path.join(root, "RomMArcade")
        if not (os.path.isdir(root) and os.path.isdir(os.path.join(root, "_internal")) and os.path.isfile(bundled)):
            return {"kind": kind, "target": root, "can_install": False,
                    "note": "This copy does not look like an installed RomMArcade folder."}
        if not os.access(os.path.dirname(root), os.W_OK) or not os.access(root, os.W_OK):
            return {"kind": kind, "target": root, "can_install": False,
                    "note": "The install folder is not writable; update it with the installer instead."}
        return {"kind": kind, "target": root, "can_install": True,
                "note": "Replaces this install folder and reopens RomMArcade."}

    if kind == "macos":
        return {"kind": kind, "target": "", "can_install": True,
                "note": "Downloads the installer and opens it; finish there, then reopen RomMArcade."}

    if kind == "windows":
        return {"kind": kind, "target": "", "can_install": True,
                "note": "Runs the setup, which closes and reopens RomMArcade."}

    return {"kind": "source", "target": "", "can_install": False,
            "note": "This copy runs from a source checkout. Update it with git pull, or install a release build."}


#: The release page's furniture, which the About card does not need.  Each rule
#: is anchored to its shape: a body that merely *mentions* "built from commit"
#: — a PR titled `fix(docs): explain "built from commit" in the update notes`
#: lands in the notes exactly like that — must keep its line, so a substring
#: search here would delete real release notes.
IDENT_SENTENCE = re.compile(r"^This release was built from commit\s+`?[0-9a-f]{7,40}`?\.?$", re.I)
#: The compare link: the card already has a `Release notes` button to the same
#: page.  Matched after the emphasis strip *and* able to take the bold form, so
#: the rule works wherever in this function it is placed.
CHANGELOG_LINE = re.compile(r"^\**Full Changelog\**\s*:", re.I)
#: ` by @user in https://…/pull/123`, which `--generate-notes` appends to every
#: bullet: 55 characters of URL for a number the title already carries.  The
#: `[bot]` class is not decoration — `@dependabot[bot]` stops a bare `[\w-]+` at
#: the bracket, the pattern never reaches ` in `, and the tail survives whole.
ATTRIBUTION = re.compile(r"\s+by @[\w-]+(?:\[bot\])? in https?://\S+$")


def clean_notes(body: str) -> str:
    """GitHub release markdown, flattened to something a <pre> can show."""
    lines: list[str] = []
    for raw in str(body or "").replace("\r\n", "\n").split("\n"):
        line = raw.rstrip()
        if not line.strip():
            if lines and lines[-1] != "":
                lines.append("")
            continue
        if re.match(r"^\s*(<!--|<img|!\[)", line):
            continue
        line = re.sub(r"^#+\s*", "", line)
        line = re.sub(r"^[-*]\s+", "\u2022 ", line)
        line = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", line)
        line = line.replace("**", "").replace("__", "").replace("`", "")
        # After the transforms above, so `**Full Changelog**` is already plain.
        if IDENT_SENTENCE.match(line.strip()) or CHANGELOG_LINE.match(line.strip()):
            continue
        line = ATTRIBUTION.sub("", line)
        lines.append(line.strip())
    text = "\n".join(lines).strip()
    if len(text) > MAX_NOTES:
        text = _truncate_notes(text)
    return text


#: Appended after the cut, so the served string is up to `MAX_NOTES` plus this.
#: The constant bounds the body, not the block: anything asserting a bound has
#: to add it rather than compare against `MAX_NOTES` alone.
NOTES_MARKER = "\n\u2026 more in the release notes"


def _truncate_notes(text: str) -> str:
    """Cut to the last whole line that fits, and never end on a bullet marker.

    A byte cut lands mid-bullet: the real `v0.20.0` body is 3813 characters, and
    cutting at `MAX_NOTES` left the block ending on `\u2022\u2026` — a marker
    and an ellipsis with no text.  The ellipsis is its own line so it reads as
    "there is more", and a cut that would strand a `\u2022` drops it instead.
    """
    cut = text.rfind("\n", 0, MAX_NOTES)
    head = text[:cut].rstrip() if cut > 0 else text[:MAX_NOTES].rstrip()
    if head.endswith("\u2022"):
        head = head[:-1].rstrip()
    # A bare ellipsis at the bottom of a scroller reads as truncation, loading
    # or a stray character, and spends a line saying nothing.  The button beside
    # the block already says where the rest is, so the marker names it.  No
    # count: the visible line count is viewport-derived, so a number would be
    # wrong on most screens.
    return f"{head}{NOTES_MARKER}"


def _iso(stamp: float | None) -> str:
    if not stamp:
        return ""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(float(stamp)))


def retry_text(seconds: float) -> str:
    """How long the updater will wait, in words a person reads.

    The sentence and the clock have to agree: the log and the card both promise
    the wait `_retry_wait()` actually scheduled, so neither can drift into
    "later" or a made-up number.
    """
    seconds = max(0.0, float(seconds))
    if seconds < 90:
        return "in less than two minutes"
    minutes = int(round(seconds / 60))
    if minutes < 60:
        return f"in about {minutes} minutes"
    if minutes < 120:
        return "in about 1 hour"
    hours = int(round(seconds / 3600))
    return f"in about {hours} hour" + ("" if hours == 1 else "s")


def _empty_state() -> dict[str, Any]:
    return {
        "checked_at": 0.0,
        "release": None,
        "error": "",
        "dismissed": "",
        "checked_version": "",
        "checked_build": "",
        "failed_at": 0.0,
        "failures": 0,
        "error_detail": "",
    }


class UpdateService:
    """Cached GitHub release poll plus one install job at a time."""

    def __init__(
        self,
        log: Callable[[str], None] | None = None,
        api_url: str | None = None,
        current: str | None = None,
        build: str | None = None,
        state_path: str | None = None,
        download_dir: str | None = None,
        kind: str | None = None,
        busy: Callable[[], bool] | None = None,
        on_exit: Callable[[], None] | None = None,
        can_exit: Callable[[], bool] | None = None,
        result_path: str | None = None,
    ) -> None:
        self._log = log or (lambda message: None)
        self._api = api_url or os.environ.get("ROMMARCADE_UPDATE_API") or DEFAULT_API
        self._current = str(current or __version__)
        #: The commit this copy was built from; "" in a source checkout or a
        #: pre-0.19.1 bundle, which makes every comparison fall back to version.
        self._build = str(build if build is not None else COMMIT)
        self._state_path = state_path or os.path.join(data_dir(), "update-state.json")
        self._download_dir = download_dir or os.path.join(data_dir(), "updates")
        self._kind = kind or ""
        self._busy = busy
        self._on_exit = on_exit or (lambda: None)
        # Whether this process can hand over to the new copy at all.  A desktop
        # window can close itself; a headless `serve` has no shell to quit and
        # nothing to start the replacement, so it must not pretend it restarted.
        self._can_exit = can_exit or (lambda: True)
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._job: dict[str, Any] | None = None
        self._state = self._load()
        #: The Windows update helper leaves these two files in the temp folder.
        #: The result is read and unlinked once on boot; the log stays for the
        #: Details line and for anyone opening it by hand.
        self._result_path = result_path or os.path.join(tempfile.gettempdir(), UPDATE_RESULT_NAME)
        self._log_path = os.path.join(os.path.dirname(self._result_path), UPDATE_LOG_NAME)
        self._failed_update = self._read_update_result()
        self._prune_windows_setups()

    def _read_update_result(self) -> dict[str, Any] | None:
        """The previous Windows update's outcome, read and removed once (#398).

        The helper writes `{from, to, exit}` before relaunching.  The banner
        belongs only when this process is still the version that ran the
        update — a nonzero exit on an upgrade that did land is not a failure,
        and a zero exit on a silent no-op still is.  The file is unlinked in
        every case, so the banner appears once.
        """
        path = self._result_path
        try:
            with open(path, "r", encoding="utf-8") as handle:
                raw = handle.read(4096)
        except OSError:
            return None
        finally:
            _unlink(path)
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            return None
        if not isinstance(data, dict):
            return None
        frm = str(data.get("from") or "")
        to = str(data.get("to") or "")
        try:
            code: int | None = int(data.get("exit"))
        except (TypeError, ValueError):
            code = None
        if not frm or self._current != frm or self._current == to:
            return None
        return {
            "from": frm,
            "to": to,
            "exit": code,
            "log": self._log_path,
            "log_exists": os.path.isfile(self._log_path),
        }

    def _prune_windows_setups(self, keep: str = "") -> None:
        """Old downloaded setup executables are not removed by `_run` (#398).

        The current update's setup has to survive the relaunch, so cleanup
        happens on the next service start and on the next download: every
        `*-setup.exe` in the updates folder except the one being kept (the
        newest, or `keep`) is removed.
        """
        folder = self._download_dir
        try:
            names = os.listdir(folder)
        except OSError:
            return
        candidates = []
        for name in names:
            if name.endswith(".part") and name.startswith("RomMArcade-"):
                _unlink(os.path.join(folder, name))
                continue
            if name.lower().endswith(".exe"):
                candidates.append(name)
        if not candidates:
            return
        if not keep:
            def mtime(name: str) -> float:
                try:
                    return os.path.getmtime(os.path.join(folder, name))
                except OSError:
                    return 0.0
            keep = os.path.join(folder, max(candidates, key=mtime))
        for name in candidates:
            path = os.path.join(folder, name)
            if os.path.realpath(path) == os.path.realpath(keep):
                continue
            _unlink(path)

    # -- persisted state --------------------------------------------------
    def _load(self) -> dict[str, Any]:
        try:
            with open(self._state_path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, json.JSONDecodeError):
            return _empty_state()
        if not isinstance(data, dict):
            return _empty_state()
        data.setdefault("checked_at", 0.0)
        data.setdefault("release", None)
        data.setdefault("error", "")
        data.setdefault("dismissed", "")
        data.setdefault("checked_version", "")
        data.setdefault("checked_build", "")
        data.setdefault("failed_at", 0.0)
        data.setdefault("failures", 0)
        data.setdefault("error_detail", "")
        return data

    def _save(self) -> None:
        try:
            os.makedirs(os.path.dirname(self._state_path) or ".", exist_ok=True)
            temp = self._state_path + ".tmp"
            with open(temp, "w", encoding="utf-8") as handle:
                json.dump(self._state, handle, indent=2, sort_keys=True)
            os.replace(temp, self._state_path)
        except OSError as exc:
            self._log(f"could not save the update check: {exc}")

    def _answer_matches(self) -> bool:
        """Whether the saved answer came from this exact build.

        Replaying an answer against a different binary is what called a
        just-updated copy "Ahead of GitHub": the answer belonged to the build it
        replaced.  A second build of the same version is the same mistake one
        level down, so the commit counts too.
        """
        return (
            str(self._state.get("checked_version") or "") == self._current
            and str(self._state.get("checked_build") or "") == self._build
        )

    def _retry_wait(self) -> float:
        """Seconds before asking GitHub again after a failed check.

        `checked_at` means "when we last got an answer".  A failure is not an
        answer, so it cannot start the six-hour clock; stamping it there made
        one offline boot silence every later poll until the TTL expired.
        """
        try:
            base = float(os.environ.get("ROMMARCADE_UPDATE_RETRY_DELAY") or RETRY_TTL)
        except ValueError:
            base = float(RETRY_TTL)
        failures = max(1, int(self._state.get("failures") or 0))
        return min(base * (2 ** (failures - 1)), float(CHECK_TTL))

    # -- public view ------------------------------------------------------
    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            release = dict(self._state.get("release") or {})
            job = dict(self._job) if self._job else None
            dismissed = str(self._state.get("dismissed") or "")
            checked_at = float(self._state.get("checked_at") or 0.0)
            error = str(self._state.get("error") or "")
            error_detail = str(self._state.get("error_detail") or "")
            matches = self._answer_matches()
        # An answer only describes the build that asked for it.  After an
        # in-place update the saved release is the previous build's answer, and
        # comparing it to this build would call a just-updated copy "Ahead of
        # GitHub" until the TTL expired.  A mismatch means the question is
        # unanswered, not that this build is ahead.
        if not matches:
            release = {}
            checked_at = 0.0
            error = ""
            error_detail = ""
        latest = str(release.get("version") or "")
        latest_build = str(release.get("build") or "")
        plan = install_plan(kind=self._kind or None)
        asset = release.get("asset") or None
        state = compare_release(self._current, self._build, latest, latest_build)
        available = state["available"]
        can_install = bool(plan["can_install"] and available and asset)
        note = plan["note"]
        # Two sentences, two jobs.  `install_note` describes what the button
        # does, in every state, including the states with nothing to install —
        # so it cannot also be the explanation of the chip.  `state_note` is
        # only the sentences that answer the chip: why the version did not
        # change (a rebuild), or why there is nothing to install (no build for
        # this platform).  The card puts it under the version line, where the
        # question is; `install_note` stays under the button.
        state_note = ""
        if available and not asset:
            # No "yet": with more than one Linux build in a release, a platform
            # this fires on is a decision rather than an oversight, and the card
            # must not promise an artefact nobody has planned.
            state_note = f"The {release.get('name') or latest} release has no build for this platform."
            # There is nothing to install, so the plan's sentence describes an
            # action that cannot happen: "this replaces the AppImage" beside "no
            # build for this platform" is one card making two opposite claims.
            note = ""
        elif state["rebuild"]:
            state_note = f"The {latest} release was built again after this copy."
        return {
            "current": self._current,
            "current_build": self._build,
            "build": latest_build,
            "latest": latest,
            "available": available,
            "rebuild": state["rebuild"],
            "ahead": state["ahead"],
            "dismissed": bool(latest) and dismissed == latest,
            "checked_at": _iso(checked_at),
            "error": error,
            "error_detail": error_detail,
            "url": release.get("url") or RELEASES_PAGE,
            "published_at": release.get("published_at") or "",
            "notes": release.get("notes") or "",
            "asset": {
                "name": asset.get("name"),
                "size": int(asset.get("size") or 0),
                # The direct installer URL, so the failure banner's
                # "Download installer" can point at the `-setup.exe` itself.
                "url": str(asset.get("url") or ""),
            } if asset else None,
            "install_kind": plan["kind"],
            "can_install": can_install,
            "install_note": note,
            "state_note": state_note,
            "job": job,
            "failed_update": self._failed_update,
        }

    def dismiss(self, version: str = "") -> dict[str, Any]:
        """Hide the notice for one version; an empty version brings it back."""
        with self._lock:
            self._state["dismissed"] = str(version or "")
            self._save()
        return self.snapshot()

    # -- checking ---------------------------------------------------------
    def _published_build(self, assets: list[dict[str, Any]]) -> str:
        """The `BUILD` asset's contents, or "" when the release has no such file.

        One extra request, and only when the release ships the file: a release
        cut before the asset existed answers from its notes, exactly as it did.
        """
        entry = next(
            (asset for asset in assets or []
             if str(asset.get("name") or "").strip().upper() == BUILD_ASSET_NAME),
            None,
        )
        url = str((entry or {}).get("browser_download_url") or (entry or {}).get("url") or "")
        if not url:
            return ""
        request = urllib.request.Request(
            url,
            headers={"Accept": "text/plain", "User-Agent": USER_AGENT},
        )
        try:
            with urllib.request.urlopen(request, timeout=10, context=tls.verified_context()) as response:
                return (response.read(64) or b"").decode("utf-8", "replace")
        except (urllib.error.HTTPError, urllib.error.URLError, OSError, ValueError):
            # The notes still carry the sentence, so a missing asset is a fall
            # back to the older identity, not a failed check.
            return ""

    def check(self, force: bool = False) -> dict[str, Any]:
        with self._lock:
            now = time.time()
            # A usable answer is one we have, that this exact build asked for,
            # and that is inside the TTL.  `release is None` means the failure
            # path dropped a previous build's answer, so an old `checked_at`
            # cannot make it look answered.
            answered = (
                self._state.get("release") is not None
                and self._answer_matches()
                and now - float(self._state.get("checked_at") or 0.0) < CHECK_TTL
            )
            failed_at = float(self._state.get("failed_at") or 0.0)
            retry_wait = self._retry_wait()
        if not force:
            if answered:
                return self.snapshot()
            # The failure's own short clock, not the answer's six hours.  An
            # offline boot retries on the next 30-minute tick; repeated
            # failures back off to the normal cadence.
            if failed_at and now - failed_at < retry_wait:
                return self.snapshot()
        request = urllib.request.Request(
            self._api,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": USER_AGENT,
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=20, context=tls.verified_context()) as response:
                payload = json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                message = "GitHub says RomMArcade has no published releases."
            elif exc.code in (403, 429):
                message = "GitHub is limiting how often RomMArcade can check for releases."
            else:
                message = f"GitHub answered the update check with an error (HTTP {exc.code})."
            self._remember(error=message, detail=repr(exc))
            return self.snapshot()
        except (urllib.error.URLError, OSError, ValueError) as exc:
            self._remember(
                error="GitHub couldn't be reached.",
                detail=repr(exc),
            )
            return self.snapshot()
        if not isinstance(payload, dict) or not payload.get("tag_name"):
            self._remember(
                error="GitHub answered, but not with a release RomMArcade could read.",
                detail="",
            )
            return self.snapshot()
        version = str(payload.get("tag_name") or "").strip().lstrip("vV")
        assets = payload.get("assets") or []
        chosen = pick_asset(assets, version=version)
        body = payload.get("body") or ""
        build_asset = self._published_build(assets)
        from_sentence = release_build(body)
        release = {
            "version": version,
            "build": release_build(body, build_asset),
            "tag": payload.get("tag_name") or "",
            "name": payload.get("name") or payload.get("tag_name") or version,
            "notes": clean_notes(payload.get("body") or ""),
            "url": payload.get("html_url") or RELEASES_PAGE,
            "published_at": payload.get("published_at") or "",
            "asset": None,
        }
        if chosen:
            release["asset"] = {
                "name": chosen.get("name"),
                "size": int(chosen.get("size") or 0),
                "url": chosen.get("browser_download_url") or chosen.get("url"),
                "digest": chosen.get("digest") or "",
            }
        with self._lock:
            self._state.update({
                "checked_at": time.time(),
                "checked_version": self._current,
                "checked_build": self._build,
                "release": release,
                "error": "",
                "error_detail": "",
                "failed_at": 0.0,
                "failures": 0,
            })
            self._save()
        self._log(
            f"update check: this copy is {self._current}"
            + (f" ({self._build})" if self._build else "")
            + f", latest release is {version}"
            + (f" ({release['build']})" if release.get("build") else "")
            + ("" if not compare_release(self._current, self._build, version, release["build"])["available"]
               else " (an update is available)")
        )
        # The version-only fallback is correct for every release cut before the
        # identity existed, and it is also what a broken publish job looks like.
        # One line per check, so the two can be told apart from app.log instead
        # of from a report that a rebuild "never seems to arrive".
        if not self._build or not release.get("build"):
            missing = "this copy" if not self._build else f"the {payload.get('tag_name')} release"
            self._log(
                f"update check: {missing} names no build, so this answer compares versions only "
                "and a rebuild of this version cannot be detected"
            )
        elif from_sentence and build_asset and build_key(from_sentence) != build_key(build_asset):
            # The asset wins, but a body that disagrees is how a hand-edited
            # release page starts lying about the binary on it.
            self._log(
                f"update check: the {payload.get('tag_name')} notes say {from_sentence} but its "
                f"{BUILD_ASSET_NAME} asset says {build_asset.strip()}; using the asset"
            )
        return self.snapshot()

    def _remember(self, error: str, detail: str = "") -> None:
        """Keep one sentence for the person, and the raw text for Details.

        `error` is what the About card and the pill show, so it never carries a
        traceback, an errno or a URL; `error_detail` is the machine's own words,
        shown only behind Details.  The retry clause is appended here because
        this is where the wait is decided — a sentence that says "later" while
        the clock says fifteen minutes is the kind of copy that goes stale.
        """
        with self._lock:
            if not self._answer_matches():
                # The saved release belongs to the build this one replaced.  A
                # failed check knows nothing about *this* build, so it must not
                # adopt that answer by stamping this build's name on it — that
                # would bring the old answer back as "Ahead of GitHub" through
                # the one path a fresh install is most likely to take.
                self._state["release"] = None
                self._state["checked_at"] = 0.0
            # `checked_at` stays "the last answer".  A failure gets its own
            # clock so one offline boot cannot postpone the next try for six
            # hours; the count drives the backoff and nothing else.
            self._state["failed_at"] = time.time()
            self._state["failures"] = int(self._state.get("failures") or 0) + 1
            self._state["checked_version"] = self._current
            self._state["checked_build"] = self._build
            self._state["error_detail"] = detail
            attempt = int(self._state["failures"])
            wait = self._retry_wait()
            lead = error.strip()
            if not lead.endswith((".", "!", "?")):
                lead += "."
            sentence = f"{lead} It tries again {retry_text(wait)}."
            self._state["error"] = sentence
            self._save()
        self._log(f"update check failed (attempt {attempt}, {retry_text(wait)}): " + (detail or error))

    def start(self) -> None:
        """Check shortly after boot, then once in a while, in the background."""
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._loop, name="rommarcade-updates", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        try:
            delay = float(os.environ.get("ROMMARCADE_UPDATE_DELAY", "12") or 12)
        except ValueError:
            delay = 12.0
        if self._stop.wait(max(0.0, delay)):
            return
        while not self._stop.is_set():
            try:
                self.check()
            except Exception as exc:  # noqa: BLE001 - a background poll must never kill the service
                self._log(f"update check crashed: {exc}")
            if self._stop.wait(1800):
                break

    # -- installing -------------------------------------------------------
    def install(self) -> dict[str, Any]:
        with self._lock:
            job = self._job or {}
            if job.get("status") in ACTIVE_JOB_STATES:
                raise UpdateError("An update is already running.")
            snapshot = self.snapshot()
            release = dict(self._state.get("release") or {})
        if not snapshot["available"]:
            raise UpdateError("This copy is already on the latest release.")
        if not snapshot["asset"]:
            # `snapshot()` sets `state_note` whenever a release is available with
            # no asset, so this is never empty and needs no second wording: one
            # fact, one sentence, the same one the card shows.
            raise UpdateError(snapshot["state_note"])
        if not snapshot["can_install"]:
            raise UpdateError(snapshot["install_note"] or "This copy cannot update itself.")
        if self._busy and self._busy():
            raise UpdateError("A game download is still running. Finish or cancel it, then install the update.")
        asset = dict(release.get("asset") or {})
        version = str(release.get("version") or "")
        plan = install_plan(kind=self._kind or None)
        with self._lock:
            self._job = {
                "status": "downloading",
                "version": version,
                "progress": 0.0,
                "received": 0,
                "total": int(asset.get("size") or 0),
                "message": f"Downloading {asset.get('name') or 'the update'}",
                "error": "",
                "started_at": time.time(),
                "finished_at": 0.0,
                # The same decision `_hand_over` reads, not a second copy of it:
                # the card must not offer a Reload on a launch path where this
                # process stays in front of the person (source checkout,
                # macOS's separate installer, serve, the browser fallback).
                "restart_required": self._handover(plan["kind"]) != self.REOPEN,
            }
        thread = threading.Thread(target=self._run, args=(release, plan), name="rommarcade-update", daemon=True)
        thread.start()
        self._log(f"downloading RomMArcade {version} from {asset.get('url')}")
        return self.snapshot()

    def _job_update(self, **fields: Any) -> None:
        with self._lock:
            if not self._job:
                return
            self._job.update(fields)

    def _progress(self, received: int, total: int) -> None:
        progress = (received / total) if total else 0.0
        self._job_update(received=received, total=total, progress=max(0.0, min(0.99, progress)))

    def _finish(self, message: str) -> None:
        """Close the job, keeping `restarting` when a relaunch is already under way."""
        with self._lock:
            if not self._job:
                return
            status = "restarting" if self._job.get("status") == "restarting" else "done"
            self._job.update(status=status, message=message, finished_at=time.time())

    def _run(self, release: dict[str, Any], plan: dict[str, Any]) -> None:
        download = ""
        version = str(release.get("version") or "")
        try:
            download = self._download(dict(release.get("asset") or {}))
            self._job_update(status="installing", progress=1.0, message=f"Installing {version}")
            message = self._apply(plan, download)
            self._finish(message or f"RomMArcade {version} is installed.")
            self._log(f"update to {version} finished: {message or 'installed'}")
        except Exception as exc:  # noqa: BLE001 - surfaced to the UI as the job error
            message = str(exc) or exc.__class__.__name__
            self._job_update(status="error", error=message, message=message, finished_at=time.time())
            self._log(f"update to {version} failed: {message}")
        finally:
            if plan["kind"] in ("appimage", "bundle") and download and os.path.isfile(download):
                try:
                    os.unlink(download)
                except OSError:
                    pass

    def _download(self, asset: dict[str, Any]) -> str:
        url = str(asset.get("url") or "")
        name = os.path.basename(str(asset.get("name") or "rommarcade-update"))
        if not url:
            raise UpdateError("That release has no download link for this platform.")
        os.makedirs(self._download_dir, exist_ok=True)
        target = os.path.join(self._download_dir, name)
        partial = target + ".part"
        digest = str(asset.get("digest") or "")
        request = urllib.request.Request(
            url, headers={"User-Agent": USER_AGENT, "Accept": "application/octet-stream"}
        )
        hasher = hashlib.sha256()
        received = 0
        total = int(asset.get("size") or 0)
        try:
            with urllib.request.urlopen(request, timeout=60, context=tls.verified_context()) as response, open(partial, "wb") as handle:
                total = int(response.headers.get("Content-Length") or total or 0)
                while True:
                    if self._stop.is_set():
                        raise UpdateError("The update was interrupted.")
                    chunk = response.read(CHUNK)
                    if not chunk:
                        break
                    handle.write(chunk)
                    hasher.update(chunk)
                    received += len(chunk)
                    self._progress(received, total)
        except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as exc:
            _unlink(partial)
            raise UpdateError(f"The update download failed: {exc}") from exc
        except UpdateError:
            _unlink(partial)
            raise
        if total and received != total:
            _unlink(partial)
            raise UpdateError(
                f"The download stopped after {received} of {total} bytes. Try again when the network settles."
            )
        if not received:
            _unlink(partial)
            raise UpdateError("GitHub sent an empty file for that release.")
        if digest.startswith("sha256:"):
            if hasher.hexdigest().lower() != digest.split(":", 1)[1].strip().lower():
                _unlink(partial)
                raise UpdateError("The downloaded file did not match GitHub's checksum, so it was thrown away.")
            self._log(f"verified {name} against GitHub's sha256 checksum")
        else:
            self._log("GitHub published no checksum for this asset; sizes were verified instead")
        os.replace(partial, target)
        if target.lower().endswith(".exe"):
            # The helper launches this one; older setups in the folder are dead
            # weight and are not removed anywhere else (#398).
            self._prune_windows_setups(keep=target)
        return target

    def _apply(self, plan: dict[str, Any], download: str) -> str:
        kind = plan["kind"]
        if kind == "appimage":
            return self._install_appimage(plan["target"], download)
        if kind == "bundle":
            return self._install_bundle(plan["target"], download)
        if kind == "macos":
            return self._install_macos(download)
        if kind == "windows":
            return self._install_windows(download)
        raise UpdateError("This copy cannot update itself.")

    def _require_payload_arch(self, path: str, payload: str) -> None:
        """Refuse a downloaded binary that names a CPU this machine is not.

        The exec test below already refuses a foreign ELF — the kernel will not
        run it — but that answer arrives as `Exec format error` after the whole
        AppImage has been staged and unpacked, and it names neither CPU.  The
        header is 20 bytes and decides the same question with a sentence a user
        can act on, before anything is written.

        This is a named refusal, not the gate: a file whose first bytes are not
        an ELF is left to the exec test, because a truncated download that is
        not an ELF cannot run either, and the exec test is the reader that
        knows it.
        """
        claimed, raw, header = elf_machine(path)
        if not claimed:
            return
        if claimed == "truncated":
            raise UpdateError(
                f"The downloaded {payload} stopped inside its own header "
                f"({len(header) // 2} bytes: {header}), so RomMArcade was left unchanged."
            )
        if claimed == "unreadable":
            raise UpdateError(
                f"The downloaded {payload} could not be read to check its architecture "
                f"({header}), so RomMArcade was left unchanged."
            )
        expected = machine_arch()
        allowed = {expected} | _CROSS_ARCH.get((platform_key(), expected), set()) if expected else set()
        if expected and claimed in allowed:
            return
        mine = _ARCH_LABELS.get(expected, "") or "a machine this build cannot name"
        theirs = _ARCH_LABELS.get(claimed, claimed)
        raise UpdateError(
            f"The downloaded {payload} is built for {theirs} (ELF machine {raw}) and this "
            f"machine is {mine}, so RomMArcade was left unchanged. Download the build for "
            f"this machine from the release page."
        )

    def _install_appimage(self, target: str, download: str) -> str:
        staged = f"{target}.new-{os.getpid()}"
        backup = f"{target}.old-{time.strftime('%Y%m%d-%H%M%S')}"
        try:
            shutil.copyfile(download, staged)
            os.chmod(staged, 0o755)
            # The CPU first: it is a header read, and the alternative is that a
            # release cut for another machine replaces this one and fails to
            # exec afterwards, which is a dead install with no way back.
            self._require_payload_arch(staged, "AppImage")
            # Run it before it replaces anything.  This is the one install path
            # that overwrites the file the user is running, and its first
            # execution of the new binary used to happen after the old one was
            # gone — so a download that copies cleanly and cannot exec left
            # nothing to fall back to.  The bundle path already unpacks before
            # touching the install; this is the same test, one step earlier.
            self._verify_appimage(staged)
            had_target = os.path.exists(target)
            if had_target:
                self._drop_old_appimages(target)
                os.rename(target, backup)
            try:
                os.replace(staged, target)
            except OSError:
                if had_target:
                    os.rename(backup, target)
                raise
        finally:
            if os.path.exists(staged):
                _unlink(staged)
        return self._hand_over("appimage", [target])

    def _drop_old_appimages(self, target: str) -> None:
        """Keep one rollback copy, not one per update: each is a whole AppImage."""
        parent = os.path.dirname(target) or "."
        prefix = os.path.basename(target) + ".old-"
        try:
            names = os.listdir(parent)
        except OSError:
            return
        for name in names:
            if name.startswith(prefix):
                _unlink(os.path.join(parent, name))

    def _verify_appimage(self, staged: str) -> None:
        """Run the staged AppImage and require it to name a version.

        `APPIMAGE_EXTRACT_AND_RUN` is what makes this work on a host without
        FUSE — the same recipe `arm64-run.yml` uses to execute a release on a
        runner, so a machine that cannot mount cannot fail this for a reason
        that has nothing to do with the download.  A non-zero exit is not enough
        on its own: a wrapper can exit 0 and print nothing, so the version line
        is the assertion.
        """
        env = {
            "PATH": os.environ.get("PATH") or "/usr/local/bin:/usr/bin:/bin",
            "HOME": os.path.expanduser("~"),
            "LANG": os.environ.get("LANG") or "C.UTF-8",
            "APPIMAGE_EXTRACT_AND_RUN": "1",
        }
        # A private TMPDIR: the runtime unpacks ~24 MB beside whatever TMPDIR
        # names, and the default would leave that debris next to the install —
        # which is the directory the user actually looks at.
        with tempfile.TemporaryDirectory(prefix="rommarcade-verify-") as temp:
            env["TMPDIR"] = temp
            try:
                completed = subprocess.run(
                    [staged, "--version"], env=env, capture_output=True, text=True, timeout=120
                )
            except (OSError, subprocess.SubprocessError) as exc:
                raise UpdateError(
                    "The downloaded AppImage would not start on this machine, so RomMArcade "
                    f"was left unchanged: {exc}"
                ) from exc
        first = (completed.stdout or "").strip().splitlines()[0] if (completed.stdout or "").strip() else ""
        if completed.returncode != 0 or not first.startswith("RomMArcade "):
            detail = first or (completed.stderr or "").strip().splitlines()[-1:] or [""]
            self._log(
                f"staged AppImage refused: rc={completed.returncode} "
                f"stdout={(completed.stdout or '')[-200:]!r} stderr={(completed.stderr or '')[-200:]!r}"
            )
            raise UpdateError(
                "The downloaded AppImage would not start on this machine, so RomMArcade was "
                f"left unchanged (exit {completed.returncode}: {detail[0][:120] or 'no output'})."
            )
        self._log(f"staged AppImage runs: {first}")

    def _install_bundle(self, root: str, download: str) -> str:
        with tempfile.TemporaryDirectory(prefix="rommarcade-update-") as temp:
            tree = self._extract_bundle(download, temp)
            staged = f"{root}.new-{os.getpid()}"
            shutil.rmtree(staged, ignore_errors=True)
            shutil.copytree(tree, staged, symlinks=True)
            os.chmod(os.path.join(staged, "RomMArcade"), 0o755)
            # Same header read as the AppImage path: the folder the update would
            # rename over the install must at least be cut for this CPU.  The
            # staged copy is dropped on a refusal, so a rejected update leaves
            # neither a half-install beside the real one nor a backup of it.
            try:
                self._require_payload_arch(os.path.join(staged, "RomMArcade"), "bundle")
            except UpdateError:
                shutil.rmtree(staged, ignore_errors=True)
                raise
            backup = f"{root}.old-{time.strftime('%Y%m%d-%H%M%S')}"
            os.rename(root, backup)
            try:
                os.rename(staged, root)
            except OSError:
                os.rename(backup, root)
                raise
        self._prune_backups(root, keep=backup)
        return self._hand_over("bundle", [os.path.join(root, "RomMArcade")])

    def _extract_bundle(self, download: str, temp: str) -> str:
        """Unpack the release AppImage into a plain folder without FUSE."""
        if not download.lower().endswith(".appimage"):
            raise UpdateError("The Linux release is not an AppImage, so RomMArcade cannot unpack it.")
        staged = os.path.join(temp, "installer")
        shutil.copyfile(download, staged)
        os.chmod(staged, 0o755)
        # A minimal environment: APPIMAGE_EXTRACT_AND_RUN would run the payload
        # instead of unpacking it, a desktop's DISPLAY can send a binfmt_misc
        # AppImage handler down its "launch it" path, and the bundle's own
        # library paths must not leak into the AppImage runtime.
        env = {
            "PATH": os.environ.get("PATH") or "/usr/local/bin:/usr/bin:/bin",
            "HOME": os.path.expanduser("~"),
            "LANG": os.environ.get("LANG") or "C.UTF-8",
            "TMPDIR": temp,
        }
        try:
            completed = subprocess.run(
                [staged, "--appimage-extract"],
                cwd=temp,
                env=env,
                capture_output=True,
                text=True,
                timeout=300,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise UpdateError(f"The downloaded AppImage would not unpack: {exc}") from exc
        tree = os.path.join(temp, "squashfs-root", "usr", "lib", "rommarcade")
        if completed.returncode != 0 or not os.path.isfile(os.path.join(tree, "RomMArcade")):
            detail = (completed.stderr or completed.stdout or "").strip().splitlines()
            self._log(
                f"unpacking {os.path.basename(download)} failed: rc={completed.returncode} "
                f"tree={os.path.isdir(tree)} stdout={(completed.stdout or '')[-200:]!r} "
                f"stderr={(completed.stderr or '')[-200:]!r}"
            )
            raise UpdateError(
                "The downloaded AppImage did not contain a RomMArcade bundle"
                + (f": {detail[-1]}" if detail else ".")
            )
        self._log(f"unpacked {os.path.basename(download)}")
        return tree

    def _prune_backups(self, root: str, keep: str = "") -> None:
        """Old install folders are large; drop the ones nobody needs any more."""
        parent = os.path.dirname(root)
        prefix = os.path.basename(root) + ".old-"
        cutoff = time.time() - 24 * 3600
        try:
            names = os.listdir(parent)
        except OSError:
            return
        for name in names:
            if not name.startswith(prefix):
                continue
            path = os.path.join(parent, name)
            if os.path.realpath(path) == os.path.realpath(keep):
                continue
            try:
                if os.path.getmtime(path) < cutoff:
                    shutil.rmtree(path, ignore_errors=True)
                    self._log(f"removed an old install folder: {path}")
            except OSError:
                continue

    def _install_macos(self, download: str) -> str:
        try:
            subprocess.Popen(["open", download], close_fds=True)
        except OSError as exc:
            raise UpdateError(f"The installer could not be opened: {exc}") from exc
        return "The installer is open. Finish it there, then reopen RomMArcade."

    def _install_windows(self, download: str) -> str:
        """Run the silent per-user setup, then bring RomMArcade back.

        Nothing else reopens the app after an update.  The installer's own
        "Launch RomMArcade" entry is post-install and skipped in silent mode,
        and `/RESTARTAPPLICATIONS` only restarts an application the setup
        closed itself — this process quits first so the files unlock, so by the
        time Setup reaches the executable there is nothing to restart.  A small
        cmd helper therefore waits for Setup to exit (whatever it answered) and
        starts the freshly installed executable.
        """
        to_version = str((self._job or {}).get("version") or "")
        argv = [download, *_windows_setup_flags(self._log_path)]
        try:
            if platform_key() == "win32" and getattr(sys, "frozen", False):
                script = _windows_restart_script(
                    download, sys.executable,
                    from_version=self._current,
                    to_version=to_version,
                    result_path=self._result_path,
                    log_path=self._log_path,
                )
                subprocess.Popen(["cmd", "/c", script], close_fds=True,
                                 cwd=os.path.dirname(download) or None)
                self._log("the setup will reopen RomMArcade when it finishes")
            else:
                subprocess.Popen(argv, close_fds=True, cwd=os.path.dirname(download) or None)
        except OSError as exc:
            raise UpdateError(f"The setup program could not be started: {exc}") from exc
        if self._handover("windows") != self.REOPEN:
            # `serve` on Windows has no window to close, and nothing reopens it:
            # claiming "restarting" parked the job there for ever.
            return ("The setup is running. This process is still running the old build. "
                    "Restart RomMArcade to run the new one.")
        sentence = _windows_updating_message(to_version)
        self._job_update(status="restarting", message=sentence)
        threading.Timer(2.5, self._on_exit).start()
        return sentence

    #: How an installed update reaches the person.  One decision, two readers:
    #: `_hand_over` words it and `install()` records it on the job, so the card
    #: cannot offer a Reload that reloads the old process.
    RELAUNCH = "relaunch"  # an unfrozen checkout: the files are new, this process is not
    RESTART = "restart"    # no window to close and nothing to start the new copy
    REOPEN = "reopen"      # a window quits and comes back on the new build

    def _handover(self, kind: str) -> str:
        """Whether this process can put the new build in front of the person.

        Only a window that can quit and be restarted comes back by itself.
        Everything else leaves the running process on the old build: a source
        checkout (the file is replaced, nothing is relaunched), macOS (the
        installer finishes outside this process), and `serve` or the browser
        fallback (no shell to quit).  Asking in one place is the point - the
        job's `restart_required` and the sentence it ends on have to agree.
        """
        if not getattr(sys, "frozen", False):
            return self.RELAUNCH
        if kind == "macos":
            return self.RESTART
        if not self._can_exit():
            return self.RESTART
        return self.REOPEN

    def _hand_over(self, kind: str, argv: list[str]) -> str:
        """Start the new copy once this process is gone, then ask the shell to quit.

        Returns the sentence the job ends on.  The three outcomes are different
        results, not one result with a caveat: a source checkout is not
        replaced by a relaunch, a headless service keeps running the old code
        until someone restarts it, and only a window can close itself and come
        back.  Saying "reopening" in either of the first two left the job at
        `restarting` for ever, because the waiter script blocks on a pid that
        never exits.
        """
        outcome = self._handover(kind)
        if outcome == self.RELAUNCH:
            self._log("update staged in place; a source checkout is not relaunched")
            return "The update is installed. Relaunch RomMArcade to run it."
        if outcome == self.RESTART:
            self._log(
                "update installed; this copy keeps serving until the service is "
                "restarted, so nothing was relaunched"
            )
            return ("The update is installed. This process is still running the old build. "
                    "Restart the RomMArcade service to run the new one.")
        self._relaunch(argv)
        self._job_update(status="restarting", message="RomMArcade is restarting\u2026")
        threading.Timer(1.0, self._on_exit).start()
        return "RomMArcade is reopening."

    def _relaunch(self, argv: list[str]) -> None:
        env = {
            key: value
            for key, value in os.environ.items()
            if key not in ("LD_LIBRARY_PATH", "PYTHONHOME", "PYTHONPATH")
        }
        pid = str(os.getpid())
        try:
            if platform_key() == "win32":
                quoted = subprocess.list2cmdline(argv)
                subprocess.Popen(
                    ["cmd", "/c", f'ping -n 3 127.0.0.1 >nul & start "" {quoted}'],
                    close_fds=True,
                    env=env,
                )
            else:
                script = 'while kill -0 "$1" 2>/dev/null; do sleep 0.2; done; shift; exec "$@"'
                subprocess.Popen(
                    ["/bin/sh", "-c", script, "rommarcade-update", pid, *argv],
                    start_new_session=True,
                    close_fds=True,
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    cwd=os.path.dirname(argv[0]) or None,
                )
            self._log("restarting into " + " ".join(argv))
        except OSError as exc:
            self._log(f"could not schedule the restart: {exc}")


#: Setup flags for an in-place update.  `/SILENT` hides the wizard but not a
#: message box: a file-in-use or failed-replace box would sit over a closed app
#: for ever, so `/SUPPRESSMSGBOXES` and `/NORESTART` are required — the helper
#: blocks on Setup and relaunches only after it exits, whatever it answered.
#: `/SP-` skips the "This will install…" prompt.  Same set as the CI install row
#: (`packaging/ci/verify_windows_install.ps1`).
_WINDOWS_SETUP_FLAGS = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-"]


def _windows_setup_flags(log_path: str = "") -> list[str]:
    """The flag list for a Setup run, with Inno's own log when given a path."""
    flags = list(_WINDOWS_SETUP_FLAGS)
    if log_path:
        flags.append(f"/LOG={log_path}")
    return flags


def _windows_updating_message(to_version: str) -> str:
    """The job sentence while Setup installs on Windows (ux copy, #398)."""
    if to_version:
        return (f"Updating to {to_version}. The window closes while Setup installs it, "
                "and RomMArcade reopens by itself when Setup finishes.")
    return ("Updating RomMArcade. The window closes while Setup installs it, "
            "and RomMArcade reopens by itself when Setup finishes.")


def _windows_restart_script(setup: str, exe: str, from_version: str = "",
                            to_version: str = "", result_path: str = "",
                            log_path: str = "") -> str:
    """Write the cmd helper that reinstalls silently and starts the app again.

    The setup is invoked directly rather than through `start /wait`: a `.cmd`
    run via `cmd /c` already blocks on a GUI exe, and the direct call makes
    `%ERRORLEVEL%` reliable (a nonzero code is what the failure banner reads
    after the relaunch, #398).  Setup's own log and that exit code are written
    beside each other in the temp folder; the script then relaunches
    unconditionally, because a failed update still leaves a working copy
    behind, and deletes itself.  The relaunch uses `start ""` so cmd returns
    and the script deletes itself while the app is up — a `.cmd` blocks on a GUI
    exe, which is right for Setup and wrong for the app.  The helper's exit
    code is never acted on here.
    """
    folder = tempfile.gettempdir()
    path = os.path.join(folder, f"rommarcade-update-{os.getpid()}.cmd")
    result_path = result_path or os.path.join(folder, UPDATE_RESULT_NAME)
    log_path = log_path or os.path.join(folder, UPDATE_LOG_NAME)
    payload = json.dumps({"from": from_version, "to": to_version})[:-1] + ',"exit":%rc%}'
    lines = [
        "@echo off",
        "rem Written by RomMArcade: finish the silent update, then reopen the app.",
        f'{_cmd_quote(setup)} {" ".join(_WINDOWS_SETUP_FLAGS)} /LOG={_cmd_quote(log_path)}',
        'set "rc=%ERRORLEVEL%"',
        f'>{_cmd_quote(result_path)} echo {payload}',
        # Non-blocking: a .cmd blocks on a GUI exe, so invoking the app directly
        # would keep cmd alive (and this script on disk) until the app closes.
        f'start "" {_cmd_quote(exe)}',
        'del "%~f0" >nul 2>&1',
        "",
    ]
    with open(path, "w", encoding="utf-8", newline="\r\n") as handle:
        handle.write("\n".join(lines))
    return path


def _cmd_quote(value: str) -> str:
    """Quote one path for a cmd.exe command line, doubling any quote inside."""
    return '"' + str(value).replace('"', '""') + '"'


def _unlink(path: str) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass