"""Check GitHub for a newer RomMArcade release, and install it over this copy.

The service owns the check so the UI only draws JSON: one cached poll of GitHub's
latest release, a download job with progress, and one install path per way this
copy can run (AppImage, folder bundle, macOS pkg, Windows setup).  A copy running
from a source checkout never updates itself; it says how to update instead.

Nothing here imports outside the standard library, and nothing talks to GitHub
until `check()` runs, so constructing the service (which `App` does) is free.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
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

from . import PRODUCT, USER_AGENT, __version__
from ._build import COMMIT
from .config import data_dir

REPO = "jkoehler11/RomMArcade"
DEFAULT_API = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases"
CHECK_TTL = 6 * 60 * 60
MAX_NOTES = 1600
CHUNK = 256 * 1024
ASSET_SUFFIX = {"linux": ".appimage", "darwin": ".pkg", "win32": ".exe"}
ASSET_WORDS = {"linux": ("linux",), "darwin": ("macos", "darwin", "osx"), "win32": ("windows", "win")}

ACTIVE_JOB_STATES = ("downloading", "installing", "restarting")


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


def release_build(notes: str) -> str:
    """The commit a release's notes claim it was built from, or "" if silent."""
    match = BUILT_FROM.search(notes or "")
    return match.group(1).lower() if match else ""


def fetch_build_asset(url: str) -> str:
    """The one-line `BUILD` asset a release publishes, or "" if it cannot be read.

    The publish job generates it from the tag it is releasing, so this is the
    machine answer; the note sentence is the human one.  A failure here must
    never fail the update check — the caller falls back and logs.
    """
    if not url:
        return ""
    request = urllib.request.Request(
        url, headers={"Accept": "text/plain", "User-Agent": USER_AGENT}
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            body = response.read(4096).decode("utf-8", "replace").strip()
    except (urllib.error.URLError, OSError, ValueError):
        return ""
    return body.lower() if re.fullmatch(r"[0-9a-fA-F]{7,40}", body) else ""


def compare_release(current: str, current_build: str, latest: str, latest_build: str) -> dict[str, bool]:
    """What this copy is, relative to the published release.

    A version comparison alone cannot see two builds of one version — the pair
    this project shipped twice by accident.  When both sides name a build, an
    equal version with a different build is an update (a reinstall), not "up to
    date".  When either side has no build, the answer falls back to the version,
    which is what every release before 0.19.1 requires.
    """
    latest_version = str(latest or "").strip()
    newer = bool(latest_version) and is_newer(latest_version, current)
    same_version = bool(latest_version) and version_key(latest_version) == version_key(current)
    rebuild = bool(same_version and current_build and latest_build and current_build != latest_build)
    return {
        "newer": newer,
        "same_version": same_version,
        "rebuild": rebuild,
        "available": newer or rebuild,
        "ahead": bool(latest_version) and is_newer(current, latest_version),
    }


def pick_asset(assets: list[dict[str, Any]], platform: str | None = None, version: str = "") -> dict[str, Any] | None:
    """The one release asset this machine can install."""
    key = platform or platform_key()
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
    # An unknown platform has no suffix and no words, and the old fallthrough
    # returned whatever GitHub listed first — which now includes BUILD and
    # SHA256SUMS.  A platform we cannot name is not a platform we can install on.
    if not suffix and not words:
        return None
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
        lines.append(line.strip())
    text = "\n".join(lines).strip()
    if len(text) > MAX_NOTES:
        text = text[:MAX_NOTES].rstrip() + "\u2026"
    return text


def _iso(stamp: float | None) -> str:
    if not stamp:
        return ""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(float(stamp)))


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
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._job: dict[str, Any] | None = None
        self._checking = False
        self._state = self._load()

    # -- persisted state --------------------------------------------------
    def _blank(self) -> dict[str, Any]:
        return {
            "checked_at": 0.0,
            "checked_version": "",
            "checked_build": "",
            "release": None,
            "error": "",
            "dismissed": "",
        }

    def _load(self) -> dict[str, Any]:
        try:
            with open(self._state_path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, json.JSONDecodeError):
            return self._blank()
        if not isinstance(data, dict):
            return self._blank()
        for key, default in self._blank().items():
            data.setdefault(key, default)
        return data

    def _stale(self) -> bool:
        """True when the cached answer was computed for a different binary.

        The state used to record only when it was computed, never what it
        described, so the first launch after an in-place update compared the new
        binary against the old answer — "Ahead of GitHub" for an upgrade, or a
        cached "Up to date" for a replaced build of the same version.  A
        mismatch on either half means the answer is about something else (#68).
        """
        with self._lock:
            release = self._state.get("release") or {}
            if not release.get("version"):
                return False
            return (
                str(self._state.get("checked_version") or "") != self._current
                or str(self._state.get("checked_build") or "") != self._build
            )

    def _save(self) -> None:
        try:
            os.makedirs(os.path.dirname(self._state_path) or ".", exist_ok=True)
            temp = self._state_path + ".tmp"
            with open(temp, "w", encoding="utf-8") as handle:
                json.dump(self._state, handle, indent=2, sort_keys=True)
            os.replace(temp, self._state_path)
        except OSError as exc:
            self._log(f"could not save the update check: {exc}")

    # -- public view ------------------------------------------------------
    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            release = dict(self._state.get("release") or {})
            job = dict(self._job) if self._job else None
            dismissed = str(self._state.get("dismissed") or "")
            checked_at = float(self._state.get("checked_at") or 0.0)
            error = str(self._state.get("error") or "")
        latest = str(release.get("version") or "")
        latest_build = str(release.get("build") or "")
        plan = install_plan(kind=self._kind or None)
        asset = release.get("asset") or None
        state = compare_release(self._current, self._build, latest, latest_build)
        stale = self._stale()
        if stale:
            # Nothing below may be presented as a verdict about *this* binary:
            # the answer was computed for another one (#68).
            state = {"newer": False, "same_version": False, "rebuild": False, "available": False, "ahead": False}
        available = state["available"]
        can_install = bool(plan["can_install"] and available and asset)
        identity = f"{latest} ({latest_build})" if latest_build else latest
        note = plan["note"]
        if available and not asset:
            note = f"The {release.get('name') or latest} release has no build for this platform yet."
        elif state["rebuild"]:
            note = f"Same version, newer build — reinstall to get {latest_build}."
        return {
            "current": self._current,
            "current_build": self._build,
            "build": latest_build,
            "latest": latest,
            "identity": identity,
            # `stale` is the card's reason not to trust `available`/`ahead` yet:
            # the answer was computed for another binary (#68).  `checking` says
            # the answer is being replaced right now, so neither verdict belongs
            # on screen until it lands.
            "stale": stale,
            "checking": bool(self._checking),
            "available": available,
            "rebuild": state["rebuild"],
            "ahead": state["ahead"],
            "dismissed": bool(latest) and bool(identity) and dismissed == identity,
            "checked_at": _iso(checked_at),
            "error": error,
            "url": release.get("url") or RELEASES_PAGE,
            "published_at": release.get("published_at") or "",
            "notes": release.get("notes") or "",
            "asset": {"name": asset.get("name"), "size": int(asset.get("size") or 0)} if asset else None,
            "install_kind": plan["kind"],
            "can_install": can_install,
            "install_note": note,
            "job": job,
        }

    def dismiss(self, identity: str = "") -> dict[str, Any]:
        """Hide the notice for one build; empty brings it back.

        Keyed on `(version, build)` — the identity in the snapshot — so a
        dismissal of one build does not swallow the next rebuild of the same
        version.
        """
        with self._lock:
            self._state["dismissed"] = str(identity or "")
            self._save()
        return self.snapshot()

    # -- checking ---------------------------------------------------------
    def check(self, force: bool = False) -> dict[str, Any]:
        with self._lock:
            checked = float(self._state.get("checked_at") or 0.0)
        # A cached answer only stands while it describes this binary; otherwise
        # the TTL is irrelevant and the check runs now (#68).
        if not force and not self._stale() and time.time() - checked < CHECK_TTL:
            return self.snapshot()
        with self._lock:
            self._checking = True
        try:
            return self._fetch_release()
        finally:
            with self._lock:
                self._checking = False

    def _fetch_release(self) -> dict[str, Any]:
        request = urllib.request.Request(
            self._api,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": USER_AGENT,
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                payload = json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as exc:
            message = f"GitHub answered {exc.code} for the release check."
            if exc.code == 404:
                message = "GitHub has no published RomMArcade release to compare against."
            elif exc.code in (403, 429):
                message = "GitHub rate-limited the update check. RomMArcade will try again later."
            self._remember(error=message)
            return self.snapshot()
        except (urllib.error.URLError, OSError, ValueError) as exc:
            self._remember(error=f"Could not reach GitHub to check for updates: {exc}")
            return self.snapshot()
        if not isinstance(payload, dict) or not payload.get("tag_name"):
            self._remember(error="GitHub returned no release information.")
            return self.snapshot()
        version = str(payload.get("tag_name") or "").strip().lstrip("vV")
        assets = payload.get("assets") or []
        chosen = pick_asset(assets, version=version)
        build, source = self._resolve_build(version, payload.get("body") or "", assets)
        release = {
            "version": version,
            "build": build,
            "build_source": source,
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
        return self.snapshot()

    def _resolve_build(self, version: str, body: str, assets: list[dict[str, Any]]) -> tuple[str, str]:
        """The release's build identity, from the machine answer first.

        `BUILD` is generated by the publish job from the tag, so it cannot drift
        from the asset; the note sentence is prose a person edits, and is only a
        fallback.  A release with neither is compared by version and says so in
        the log — silently degrading is the failure this whole feature exists to
        prevent.
        """
        asset = next(
            (item for item in assets or [] if str(item.get("name") or "") == "BUILD"),
            None,
        )
        if asset is not None:
            build = fetch_build_asset(str(asset.get("browser_download_url") or ""))
            if build:
                return build, "asset"
            self._log(f"release {version}: BUILD asset is unreadable — falling back to the release notes")
        build = release_build(body)
        if build:
            return build, "notes"
        self._log(f"release {version} has no build identity — comparing versions only")
        return "", "none"

    def _remember(self, error: str) -> None:
        with self._lock:
            self._state["checked_at"] = time.time()
            self._state["error"] = error
            # A failed check cannot vouch for the old answer either: if that
            # answer was about another binary, drop it rather than keep showing
            # a verdict the failure just disproved.
            if self._stale():
                self._state["release"] = None
            self._save()
        self._log("update check failed: " + error)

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
            raise UpdateError(snapshot["install_note"] or "That release has no build for this platform.")
        if not snapshot["can_install"]:
            raise UpdateError(snapshot["install_note"] or "This copy cannot update itself.")
        if self._busy and self._busy():
            raise UpdateError("A game download is still running. Finish or cancel it, then install the update.")
        asset = dict(release.get("asset") or {})
        version = str(release.get("version") or "")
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
            }
        plan = install_plan(kind=self._kind or None)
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
            with urllib.request.urlopen(request, timeout=60) as response, open(partial, "wb") as handle:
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

    def _install_appimage(self, target: str, download: str) -> str:
        staged = f"{target}.new-{os.getpid()}"
        try:
            shutil.copyfile(download, staged)
            os.chmod(staged, 0o755)
            os.replace(staged, target)
        finally:
            if os.path.exists(staged):
                _unlink(staged)
        self._hand_over([target])
        return "The AppImage was replaced and RomMArcade is reopening."

    def _install_bundle(self, root: str, download: str) -> str:
        with tempfile.TemporaryDirectory(prefix="rommarcade-update-") as temp:
            tree = self._extract_bundle(download, temp)
            staged = f"{root}.new-{os.getpid()}"
            shutil.rmtree(staged, ignore_errors=True)
            shutil.copytree(tree, staged, symlinks=True)
            os.chmod(os.path.join(staged, "RomMArcade"), 0o755)
            backup = f"{root}.old-{time.strftime('%Y%m%d-%H%M%S')}"
            os.rename(root, backup)
            try:
                os.rename(staged, root)
            except OSError:
                os.rename(backup, root)
                raise
        self._prune_backups(root, keep=backup)
        self._hand_over([os.path.join(root, "RomMArcade")])
        return "The install folder was replaced and RomMArcade is reopening."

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
        argv = [download, "/SILENT", "/CLOSEAPPLICATIONS"]
        try:
            if platform_key() == "win32" and getattr(sys, "frozen", False):
                script = _windows_restart_script(download, sys.executable)
                subprocess.Popen(["cmd", "/c", script], close_fds=True,
                                 cwd=os.path.dirname(download) or None)
                self._log("the setup will reopen RomMArcade when it finishes")
            else:
                subprocess.Popen(argv, close_fds=True, cwd=os.path.dirname(download) or None)
        except OSError as exc:
            raise UpdateError(f"The setup program could not be started: {exc}") from exc
        self._job_update(status="restarting", message="RomMArcade is restarting\u2026")
        threading.Timer(2.5, self._on_exit).start()
        return "The setup is running; RomMArcade reopens when it finishes."

    def _hand_over(self, argv: list[str]) -> None:
        """Start the new copy once this process is gone, then ask the shell to quit."""
        if not getattr(sys, "frozen", False):
            self._log("update staged in place; a source checkout is not relaunched")
            return
        self._relaunch(argv)
        self._job_update(status="restarting", message="RomMArcade is restarting\u2026")
        threading.Timer(1.0, self._on_exit).start()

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


def _windows_restart_script(setup: str, exe: str) -> str:
    """Write the cmd helper that reinstalls silently and starts the app again.

    `start /wait` blocks until Setup exits, so the app is only started on the
    new build; `&`-free line order keeps the restart unconditional — an update
    that failed still leaves a working copy behind, and the person asked for the
    app back, not for the installer's exit code.  The script deletes itself and
    lives in the temp folder so a failed run leaves nothing behind.
    """
    folder = tempfile.gettempdir()
    path = os.path.join(folder, f"rommarcade-update-{os.getpid()}.cmd")
    lines = [
        "@echo off",
        "rem Written by RomMArcade: finish the silent update, then reopen the app.",
        f'start "" /wait {_cmd_quote(setup)} /SILENT /CLOSEAPPLICATIONS',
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
