"""Whether the emulators on this machine are behind their upstream release.

EmuLibrary owns the inventory: which emulator is installed, by which method and
at which version.  This module asks the channel that can answer "is there a
newer one?" for each install:

* a Flatpak app is compared against the remote's own summary
  (`flatpak remote-ls --updates`), which is the same answer `flatpak update`
  would act on;
* an AppImage is compared against the release the emulator publishes.  The
  installed version is read from where that emulator records it (Azahar and
  Cemu write it into their logs, xemu answers `--version`), and when a build
  cannot name its version the file's SHA-256 is compared with the published
  asset's — the same bytes are the same build, whatever it calls itself.  A
  build whose bytes differ from the latest asset is offered as an update with
  its version left blank rather than guessed;
* a winget package (the Windows install path) is compared with the packages
  `winget upgrade` reports as having a newer version, and updating it runs
  `winget upgrade` through the same job runner;
* a system package is reported as update-by-hand, because the package manager
  owns it.

AppImage rows are updates this app can install: the release asset carries a
published SHA-256, so the download is verified before the file is replaced.
A release without a checksum is never downloaded.

The check is cached: a launch asks once, the modal asks with `force`, and the
status snapshot reads the cache without ever shelling out.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

from . import tls

CHECK_TTL = 300.0          # A launch reuses an answer this fresh.
FLATPAK_TIMEOUT = 90       # `remote-ls` fetches the remote summary.
FEED_TIMEOUT = 20          # GitHub answers in well under a second.
PROBE_TIMEOUT = 12         # `--version` on an AppImage that opens no window.

# The columns are positional; asking for them in this order keeps the parse
# trivial and independent of flatpak's own column headings.
UPDATE_COLUMNS = "application,branch,version,origin"

# Per-emulator release channels for AppImage installs.  `asset` selects the
# Linux x86_64 AppImage and, when it has a named group, carries the version.
# `version` says where the release's version lives; `logs` and `probe` say where
# the installed build records its own.  Every entry here was read off the real
# repository and a real download, not inferred from a URL shape.
APPIMAGE_CHANNELS: dict[str, dict[str, Any]] = {
    "azahar": {
        "repo": "azahar-emu/azahar",
        "asset": r"^azahar\.AppImage$",
        "version": "tag",
        # Azahar writes the running build into its log at startup and rotates
        # the previous file.  Reading both means a build that has not been run
        # since the last update still has a truthful version.
        "logs": [(r"~/.local/share/azahar-emu/log/azahar_log.txt",
                  r"Azahar Version:\s*([0-9][0-9.]*)"),
                 (r"~/.local/share/azahar-emu/log/azahar_log.old.txt",
                  r"Azahar Version:\s*([0-9][0-9.]*)")],
    },
    "cemu": {
        "repo": "cemu-project/Cemu",
        "asset": r"^Cemu-(?P<version>[^-]+)-x86_64\.AppImage$",
        "version": "asset",
        # The released line is stable; Cemu's experimental builds are a
        # separate download the catalogue does not track.
        "logs": [(r"~/.local/share/Cemu/log.txt", r"Init Cemu ([0-9][0-9.]*)")],
        "probe": (["--version"], r"^\s*([0-9]+\.[0-9]+(?:\.[0-9]+)?)\s*$"),
    },
    "xemu": {
        "repo": "xemu-project/xemu",
        "asset": r"^xemu-(?P<version>[0-9.]+)-x86_64\.AppImage$",
        "version": "asset",
        "probe": (["--version"], r"xemu_version:\s*([0-9][0-9.]*)"),
    },
    "pcsx2": {
        "repo": "PCSX2/pcsx2",
        "asset": r"^pcsx2-v(?P<version>[^-]+)-linux-appimage-x64-Qt\.AppImage$",
        "version": "asset",
        # PCSX2 publishes nightlies as prereleases in the same repository, and
        # EmuDeck installs those; the stable tag alone would be a downgrade.
        "prerelease": True,
    },
    "rpcs3": {
        "repo": "RPCS3/rpcs3-binaries-linux",
        "asset": r"^rpcs3-(?P<version>v[0-9.]+-[0-9]+-[0-9a-f]+)_linux64\.AppImage$",
        "version": "asset",
    },
    "duckstation": {
        "repo": "stenzek/duckstation",
        # Rolling stable release: the tag is literally `latest`, so the release
        # has no version and the asset's bytes are the only identity it has.
        "asset": r"^DuckStation-x64\.AppImage$",
        "version": "none",
    },
}

_FEED_CACHE: dict[str, tuple[float, dict[str, Any] | None, str, str]] = {}
_FEED_LOCK = threading.Lock()

TERMINAL_JOB_STATES = ("succeeded", "failed", "canceled", "cancelled")


class AlreadyCurrent(LookupError):
    """The emulator has nothing pending: the row the click came from is stale."""



def _parse_winget_table(text: str) -> list[dict[str, str]]:
    r"""Rows of a `winget` table, aligned by the header's own column offsets.

    winget lays its tables out fixed-width from the header, so slicing on the
    header's column starts survives names that contain a single space (where a
    `\s{2,}` split does not) and the header's translated wording.
    """
    lines = [line.rstrip() for line in (text or "").splitlines()]
    header_index = -1
    for index, line in enumerate(lines):
        if re.search(r"\bId\b", line) and re.search(r"\bName\b", line):
            header_index = index
            break
    if header_index < 0:
        return []
    header = lines[header_index]
    columns = [(m.group(0).strip(), m.start()) for m in re.finditer(r"\S+(?:\s\S+)*", header)]
    # A column starts where its heading starts; the last one runs to the end.
    starts = [start for _, start in columns]
    names = [name for name, _ in columns]
    rows: list[dict[str, str]] = []
    for line in lines[header_index + 1:]:
        if not line.strip() or set(line.strip()) <= set("-"):
            continue
        if "█" in line or "▒" in line or "%" in line:
            continue
        cells: dict[str, str] = {}
        for position, (name, start) in enumerate(zip(names, starts)):
            end = starts[position + 1] if position + 1 < len(starts) else len(line)
            cells[name.lower()] = line[start:end].strip()
        if cells.get("id"):
            rows.append(cells)
    return rows


def _pending_winget() -> tuple[dict[str, dict[str, str]], str]:
    """package id -> {version, available} for every winget upgrade on offer."""
    if not shutil.which("winget"):
        return {}, ""
    code, out, err = _run(
        ["winget", "upgrade", "--include-unknown", "--accept-source-agreements",
         "--disable-interactivity"],
        timeout=240,
    )
    if code != 0 and not (out or "").strip():
        return {}, (err or out or f"winget exited {code}").strip()[-400:]
    pending: dict[str, dict[str, str]] = {}
    for row in _parse_winget_table(out):
        package = row.get("id", "")
        if not package:
            continue
        pending[package] = {
            "version": row.get("version", ""),
            "available": row.get("available", ""),
            "name": row.get("name", ""),
        }
    return pending, ""


def _run(argv: list[str], timeout: int = FLATPAK_TIMEOUT) -> tuple[int, str, str]:
    try:
        done = subprocess.run(
            argv, capture_output=True, text=True, timeout=timeout, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return 127, "", f"{type(exc).__name__}: {exc}"
    return done.returncode, done.stdout or "", done.stderr or ""


def _pending_flatpaks() -> tuple[dict[str, dict[str, str]], str]:
    """app_id -> {version, branch, origin} for refs with a newer commit.

    `flatpak remote-ls --updates` is the list `flatpak update` would install.
    It needs the remote summary, so it can take a few seconds; a failure is
    reported, never treated as "everything is current".
    """
    if not shutil.which("flatpak"):
        return {}, "flatpak is not installed on this machine."
    code, out, err = _run(["flatpak", "remote-ls", "--updates", f"--columns={UPDATE_COLUMNS}"])
    if code != 0:
        return {}, (err or out or f"flatpak exited {code}").strip()[-400:]
    pending: dict[str, dict[str, str]] = {}
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) < 2 or not parts[0].strip():
            continue
        app_id = parts[0].strip()
        pending[app_id] = {
            "branch": parts[1].strip() if len(parts) > 1 else "",
            "version": parts[2].strip() if len(parts) > 2 else "",
            "origin": parts[3].strip() if len(parts) > 3 else "",
        }
    return pending, ""


# -- release feeds -----------------------------------------------------------

def _github(url: str) -> Any:
    headers = {"User-Agent": "RomMArcade", "Accept": "application/vnd.github+json"}
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=FEED_TIMEOUT, context=tls.verified_context()) as response:
        return json.loads(response.read().decode("utf-8"))


def latest_release(repo: str, *, prerelease: bool = False) -> tuple[dict[str, Any] | None, str, str]:
    """The newest release of `repo`, or `(None, reason_code, detail)`.

    The second value is a cause code, not a sentence: the page owns the copy
    (`rate_limited`, `feed_unreadable`, `no_release`), and the exception text
    rides only in `detail`, for the Details disclosure (#505).

    Cached for the module's own check window: several emulators, one answer per
    repository, and a forced check does not spend the whole anonymous rate
    limit on repeat asks.
    """
    key = f"{repo}:{int(bool(prerelease))}"
    with _FEED_LOCK:
        cached = _FEED_CACHE.get(key)
        if cached and time.time() - cached[0] < CHECK_TTL:
            return cached[1], cached[2], cached[3]
    try:
        if prerelease:
            releases = _github(f"https://api.github.com/repos/{repo}/releases?per_page=10")
            release = next((row for row in releases if row.get("assets")), None)
        else:
            release = _github(f"https://api.github.com/repos/{repo}/releases/latest")
    except urllib.error.HTTPError as exc:
        code = "rate_limited" if exc.code in (403, 429) else "feed_unreadable"
        detail = f"HTTP {exc.code}: {exc.reason}"[:300]
        with _FEED_LOCK:
            _FEED_CACHE[key] = (time.time(), None, code, detail)
        return None, code, detail
    except Exception as exc:  # noqa: BLE001 - a feed failure is a message
        detail = f"{type(exc).__name__}: {exc}"[:300]
        with _FEED_LOCK:
            _FEED_CACHE[key] = (time.time(), None, "feed_unreadable", detail)
        return None, "feed_unreadable", detail
    if not isinstance(release, dict) or not release.get("tag_name"):
        with _FEED_LOCK:
            _FEED_CACHE[key] = (time.time(), None, "no_release", "")
        return None, "no_release", ""
    with _FEED_LOCK:
        _FEED_CACHE[key] = (time.time(), release, "", "")
    return release, "", ""


def _feed_asset(feed: dict[str, Any], release: dict[str, Any]) -> dict[str, Any] | None:
    pattern = re.compile(feed.get("asset") or "")
    for asset in release.get("assets") or []:
        name = str(asset.get("name") or "")
        match = pattern.match(name)
        if match:
            digest = str(asset.get("digest") or "")
            return {
                "name": name,
                "url": str(asset.get("browser_download_url") or ""),
                "size": int(asset.get("size") or 0),
                "version": (match.groupdict().get("version") or "") if "version" in (match.groupdict() or {}) else "",
                "sha256": digest.split(":", 1)[1].lower() if digest.lower().startswith("sha256:") else "",
                "digest": digest.lower(),
            }
    return None


def _release_version(feed: dict[str, Any], release: dict[str, Any],
                     asset: dict[str, Any] | None) -> str:
    mode = feed.get("version") or "tag"
    if mode == "asset" and asset and asset.get("version"):
        return str(asset["version"])
    if mode == "none":
        return ""
    tag = str(release.get("tag_name") or "")
    match = re.fullmatch(r"v?([0-9][0-9.]*)", tag)
    return match.group(1) if match else ""


def _version_key(value: str) -> tuple[int, ...] | None:
    parts = re.findall(r"\d+", str(value or ""))
    if not parts:
        return None
    return tuple(int(part) for part in parts[:4])


def _is_newer(latest: str, current: str) -> bool | None:
    """True when `latest` is a later version; None when either side is unreadable."""
    left, right = _version_key(latest), _version_key(current)
    if not left or not right:
        return None
    left = left + (0,) * (4 - len(left))
    right = right + (0,) * (4 - len(right))
    return left > right


def _read_text(path: Path, limit: int = 40000) -> str:
    """Head and tail of a log file: a version banner sits at the top, the last
    error at the bottom, and neither is in the other's window on a long log."""
    half = max(2000, limit // 2)
    try:
        with path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            if size <= limit:
                handle.seek(0)
                return handle.read().decode("utf-8", "replace")
            handle.seek(0)
            head = handle.read(half)
            handle.seek(size - half)
            tail = handle.read(half)
            return head.decode("utf-8", "replace") + "\n…\n" + tail.decode("utf-8", "replace")
    except OSError:
        return ""


def _probe_version(path: Path, probe: tuple[list[str], str]) -> str:
    argv, pattern = probe
    env = dict(os.environ)
    for name in ("LD_LIBRARY_PATH", "PYTHONHOME", "PYTHONPATH"):
        env.pop(name, None)
    env.setdefault("HOME", os.path.expanduser("~"))
    try:
        done = subprocess.run(
            [str(path), *argv], capture_output=True, text=True, timeout=PROBE_TIMEOUT,
            check=False, env=env, stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    match = re.search(pattern, (done.stdout or "") + "\n" + (done.stderr or ""), re.MULTILINE)
    return match.group(1) if match else ""


def installed_appimage_version(path: Path, feed: dict[str, Any],
                               state: dict[str, Any]) -> tuple[str, str]:
    """The version this file reports, and where the answer came from."""
    record = (state.get("files") or {}).get(str(path)) or {}
    try:
        stat = path.stat()
    except OSError:
        stat = None
    if (stat is not None and record.get("version")
            and record.get("size") == stat.st_size and record.get("mtime") == int(stat.st_mtime)):
        return str(record["version"]), "recorded"
    for pattern, regex in feed.get("logs") or []:
        text = _read_text(Path(str(pattern)).expanduser())
        if not text:
            continue
        match = re.search(str(regex), text, re.MULTILINE)
        if match:
            return match.group(1), "log"
    if feed.get("probe"):
        version = _probe_version(path, tuple(feed["probe"]))
        if version:
            return version, "probe"
    return "", ""


def _sha256(path: Path, state: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """The file's digest, reused while its size and mtime are unchanged."""
    record = dict((state.get("files") or {}).get(str(path)) or {})
    try:
        stat = path.stat()
    except OSError:
        return "", record
    unchanged = record.get("size") == stat.st_size and record.get("mtime") == int(stat.st_mtime)
    if record.get("sha256") and unchanged:
        return str(record["sha256"]), record
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(4 * 1024 * 1024), b""):
                digest.update(chunk)
    except OSError:
        return "", record
    if not unchanged:
        # The file is not the one this version was read from: an update replaced
        # it.  Carrying the old version string onto the new size and mtime makes
        # the next check report the emulator as that old build forever (and the
        # same update is then offered again after it has been installed).
        record.pop("version", None)
    record.update({"size": stat.st_size, "mtime": int(stat.st_mtime), "sha256": digest.hexdigest()})
    return digest.hexdigest(), record



class EmulatorUpdates:
    """The update state of the EmuLibrary inventory, cached for a few minutes."""

    def __init__(self, service, log: Callable[[str], None], data_dir: str | None = None):
        self.service = service
        self.log = log
        self._lock = threading.RLock()
        self._at = 0.0
        self._data: dict[str, Any] = {}
        self._data_dir = data_dir
        # emulator -> job id this check started, so a second click cannot start a
        # second download of the same build over the first one.
        self._jobs: dict[str, str] = {}

    # -- state ------------------------------------------------------------
    def _state_path(self) -> Path | None:
        if not self._data_dir:
            return None
        return Path(self._data_dir) / "emulator-appimages.json"

    def _state(self) -> dict[str, Any]:
        path = self._state_path()
        if not path:
            return {"files": {}}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("files", {})
                return data
        except (OSError, ValueError):
            pass
        return {"files": {}}

    def _save_state(self, state: dict[str, Any]) -> None:
        path = self._state_path()
        if not path:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(path.name + ".part")
            tmp.write_text(json.dumps(state, indent=1, sort_keys=True), encoding="utf-8")
            os.replace(tmp, path)
        except OSError:
            pass

    # -- check ------------------------------------------------------------
    def invalidate(self) -> None:
        """Forget the cached answer so the next read re-inspects the disk.

        An install replaces the file under the check's feet; until it is
        re-collected the row would still claim the build that is gone.
        """
        with self._lock:
            self._at = 0.0

    def _adopt(self) -> None:
        """Take over a newer check the desktop shell wrote.

        The Tauri build checks for updates in Rust; this service still runs Play
        there, and Play only ever reads the last answer.
        """
        if self._data_dir is None:
            return
        path = Path(self._data_dir) / "emulator-updates.json"
        try:
            at = path.stat().st_mtime
            if at <= self._at:
                return
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(data, dict):
            with self._lock:
                self._at, self._data = at, data

    def running(self, emulator: str) -> str:
        """The id of an update job this check started that has not finished."""
        with self._lock:
            return self._jobs.get(str(emulator or "").strip(), "")

    def _watch(self, emulator: str, job_id: str) -> None:
        """Wait for a started job, then drop the cached check."""
        lookup = getattr(self.service, "job", None)
        if not callable(lookup) or not job_id:
            return

        def run() -> None:
            deadline = time.time() + 3600
            while time.time() < deadline:
                try:
                    job = lookup(job_id) or {}
                    if isinstance(job, dict) and "job" in job:
                        job = job.get("job") or {}
                    state = str((job or {}).get("state") or "")
                except Exception:  # noqa: BLE001 - a lookup failure is not the job
                    state = ""
                if state in TERMINAL_JOB_STATES:
                    break
                time.sleep(2.0)
            with self._lock:
                if self._jobs.get(emulator) == job_id:
                    self._jobs.pop(emulator, None)
            self.invalidate()
            self.log(f"emulator update finished for {emulator} ({job_id}); the check cache is stale now")

        threading.Thread(target=run, daemon=True, name=f"emulator-update-{emulator}").start()

    def check(self, force: bool = False) -> dict[str, Any]:
        with self._lock:
            if not force and self._data and time.time() - self._at < CHECK_TTL:
                return dict(self._data)
        data = self._collect()
        with self._lock:
            self._at = time.time()
            self._data = data
        return dict(data)

    def summary(self) -> dict[str, Any]:
        """What the status snapshot may say without running a command."""
        self._adopt()
        with self._lock:
            if not self._data:
                return {"checked": False, "count": 0, "checked_at": ""}
            return {
                "checked": True,
                "count": int(self._data.get("count") or 0),
                "checked_at": self._data.get("checked_at") or "",
                "error": self._data.get("error") or "",
            }

    def for_emulator(self, emulator: str, max_age: float = CHECK_TTL,
                     allow_check: bool = True) -> dict[str, Any] | None:
        """The pending update for one emulator.

        The Play button passes ``allow_check=False``: a launch must not wait on
        flatpak, so it answers from the last check and lets the background check
        (which the window starts at boot) catch up.
        """
        name = str(emulator or "").strip().lower()
        if not name:
            return None
        self._adopt()
        with self._lock:
            fresh = self._data and time.time() - self._at < max_age
            cached = dict(self._data) if fresh else {}
        if not cached and not allow_check:
            return None
        data = cached or self.check(force=not cached)
        for row in data.get("updates") or []:
            if str(row.get("emulator") or "").lower() == name:
                return row
        return None

    def _appimage_row(self, emulator: str, name: str, install: dict[str, Any],
                      state: dict[str, Any]) -> tuple[dict[str, Any] | None, str, dict[str, str] | None]:
        """One AppImage install: its update row, why it has none, or the feed failure.

        `(finding, reason, failure)` — at most one is set.  A release feed that
        cannot be read is a check failure (`failure` carries the cause code and
        the machine detail), not a row in the "another updater owns it" banners
        (#505).
        """
        feed = APPIMAGE_CHANNELS.get(emulator)
        path = Path(str(install.get("path") or "")).expanduser()
        if not feed:
            return None, "EmuLibrary knows no release channel for this build.", None
        if not path.is_file():
            return None, f"{path} is not on disk any more.", None
        release, code, detail = latest_release(str(feed["repo"]), prerelease=bool(feed.get("prerelease")))
        if release is None:
            return None, "", {"reason_code": code, "detail": detail}
        asset = _feed_asset(feed, release)
        if asset is None or not asset.get("url"):
            return None, f"The latest release ({release.get('tag_name')}) publishes no Linux AppImage.", None
        current, source = installed_appimage_version(path, feed, state)
        latest = _release_version(feed, release, asset)
        digest, record = _sha256(path, state)
        if digest:
            record["checked_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            if source == "probe" and current:
                # `--version` read the file itself, so the answer belongs to this
                # exact size and mtime and can be reused until the file changes.
                record["version"] = current
            state.setdefault("files", {})[str(path)] = record
        same_bytes = bool(digest and asset.get("sha256") and digest == asset["sha256"])
        if same_bytes:
            # The installed file is the latest asset, so the asset's version is
            # this build's version even where the emulator never wrote it down.
            if latest and digest:
                record["version"] = latest
                state.setdefault("files", {})[str(path)] = record
            return None, "", None
        newer = _is_newer(latest, current) if (latest and current) else None
        if newer is False:
            return None, "", None
        if not asset.get("sha256"):
            return None, (f"{release.get('tag_name')} publishes no SHA-256, so RomMArcade will not "
                          "download it. Update this build by hand."), None
        return {
            "emulator": emulator,
            "name": name,
            "kind": "appimage",
            "app_id": "",
            "path": str(path),
            "current_version": current,
            "current_source": source,
            "latest_version": latest,
            "version_unknown": not (current and latest),
            "asset": asset["name"],
            "asset_url": asset["url"],
            "asset_sha256": asset["sha256"],
            "asset_size": asset.get("size") or 0,
            "published_at": str(release.get("published_at") or ""),
            "branch": "",
            "scope": "user",
            "source": str(feed["repo"]),
            "can_update": True,
        }, "", None

    def _collect(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "updates": [],
            "manual": [],      # installed, but the channel has no version to compare
            "system": [],      # a package manager owns it; the app will not touch it
            "failed": [],      # a release feed could not be read: a check failure, not an owner
            "count": 0,
            "supported": True,
            "error": "",
            "host_os": "",
        }
        try:
            inventory = self.service.emulators(None)
        except Exception as exc:  # noqa: BLE001 - a check failure is a message, not a 500
            data["supported"] = False
            data["error"] = f"{type(exc).__name__}: {exc}"
            return data
        rows = inventory.get("emulators") or []
        data["host_os"] = str(inventory.get("host_os") or "")
        state = self._state()
        pending, pending_error = {}, ""
        if any(
            str(install.get("kind")) == "flatpak"
            for row in rows if row.get("installed")
            for install in row.get("installs") or []
        ):
            pending, pending_error = _pending_flatpaks()
            if pending_error:
                data["error"] = pending_error
        pending_winget: dict[str, dict[str, str]] = {}
        if any(
            str(method.get("type")) == "winget" and method.get("package")
            for row in rows for method in row.get("install_methods") or []
        ):
            pending_winget, winget_error = _pending_winget()
            if winget_error:
                data["error"] = winget_error
        for row in rows:
            if not row.get("installed"):
                continue
            emulator = str(row.get("id") or "")
            name = str(row.get("name") or emulator)
            for install in row.get("installs") or []:
                kind = str(install.get("kind") or "")
                if kind == "flatpak":
                    app_id = str(install.get("app_id") or "")
                    scope = str(install.get("scope") or "").lower()
                    hit = pending.get(app_id) if app_id else None
                    base = {
                        "emulator": emulator,
                        "name": name,
                        "kind": "flatpak",
                        "app_id": app_id,
                        "branch": str(install.get("branch") or ""),
                        "current_version": str(install.get("version") or ""),
                        "latest_version": str((hit or {}).get("version") or ""),
                        "scope": scope or "user",
                        "source": str((hit or {}).get("origin") or ""),
                    }
                    if hit is None:
                        continue
                    if scope == "system":
                        data["system"].append({**base, "can_update": False,
                                               "reason": "This Flatpak is installed system-wide; update it from your package manager."})
                        continue
                    data["updates"].append({**base, "can_update": True})
                elif kind == "appimage":
                    finding, reason, failure = self._appimage_row(emulator, name, install, state)
                    if finding:
                        data["updates"].append(finding)
                    elif failure:
                        data["failed"].append({
                            "emulator": emulator, "name": name, "kind": "appimage",
                            "path": str(install.get("path") or ""),
                            "can_update": False,
                            **failure,
                        })
                    elif reason:
                        data["manual"].append({
                            "emulator": emulator, "name": name, "kind": "appimage",
                            "path": str(install.get("path") or ""),
                            "can_update": False,
                            "reason": reason,
                        })
                elif kind == "native":
                    windows = str(data.get("host_os") or "").lower().startswith("windows")
                    data["system"].append({
                        "emulator": emulator, "name": name, "kind": "native",
                        "path": str(install.get("path") or ""),
                        "can_update": False,
                        "reason": (
                            "No winget update is pending for this install; RomMArcade will not replace an installer's files."
                            if windows else
                            "Installed by the system package manager or built here — those files are not RomMArcade's to replace."
                        ),
                    })
            # winget owns a Windows install: `winget upgrade` only lists packages
            # winget manages, so a hit is both proof of the install and the
            # version on offer.
            for method in row.get("install_methods") or []:
                if str(method.get("type")) != "winget":
                    continue
                package = str(method.get("package") or "")
                hit = pending_winget.get(package) if package else None
                if not package or hit is None:
                    continue
                data["updates"].append({
                    "emulator": emulator,
                    "name": name,
                    "kind": "winget",
                    "app_id": package,
                    "path": "",
                    "current_version": str(hit.get("version") or ""),
                    "latest_version": str(hit.get("available") or ""),
                    "version_unknown": not (hit.get("version") and hit.get("available")),
                    "asset": "",
                    "asset_url": "",
                    "asset_sha256": "",
                    "asset_size": 0,
                    "published_at": "",
                    "branch": "",
                    "scope": "user",
                    "source": "winget",
                    "can_update": True,
                })
        self._save_state(state)
        # One row per emulator: the first updatable install is the one an update
        # would touch, and a second variant of the same app is not another update.
        seen: set[str] = set()
        unique: list[dict[str, Any]] = []
        for row in data["updates"]:
            if row["emulator"] in seen:
                continue
            seen.add(row["emulator"])
            unique.append(row)
        data["updates"] = unique
        data["count"] = len(unique)
        # A machine can have two builds of one emulator (a Flatpak and a system
        # binary).  The Flatpak is the build in play and its state is already in
        # the list above, so the other build is not a second finding.
        listed = {row["emulator"] for row in unique}
        listed.update(row["emulator"] for row in data["manual"])
        listed.update(
            str(row.get("id") or "") for row in rows
            if any(str(i.get("kind")) == "flatpak"
                   and str(i.get("scope") or "").lower() != "system"
                   for i in row.get("installs") or [])
        )
        data["system"] = [row for row in data["system"] if row["emulator"] not in listed]
        if not any(str(row.get("id")) for row in rows):
            data["supported"] = False
        return data

    # -- apply ------------------------------------------------------------
    def update(self, emulator: str, app_id: str = "", *, dry_run: bool = False) -> dict[str, Any]:
        """Start the update job for one installed emulator."""
        name = str(emulator or "").strip()
        if not name:
            raise ValueError("An emulator is required.")
        wanted = str(app_id or "").strip()
        running = self.running(name)
        if running:
            raise PermissionError(f"An update for {name} is already running.")
        data = self.check(force=True)
        row = next((item for item in data.get("updates") or []
                    if str(item.get("emulator")) == name
                    and (not wanted or str(item.get("app_id") or "") == wanted
                         or str(item.get("path") or "") == wanted)), None)
        if row is None:
            # The click came from a list that is older than this machine: the
            # build was installed (or the feed moved) since the row was drawn.
            raise AlreadyCurrent(f"{name} is already on its latest release.")
        if not row.get("can_update"):
            raise PermissionError(row.get("reason") or f"{name} cannot be updated from here.")
        if str(row.get("kind")) == "winget":
            job = self.service.update_winget(
                name, str(row.get("app_id") or wanted), dry_run=dry_run,
            )
        elif str(row.get("kind")) == "appimage":
            job = self.service.update_appimage(
                name,
                path=str(row.get("path") or ""),
                url=str(row.get("asset_url") or ""),
                sha256=str(row.get("asset_sha256") or ""),
                version=str(row.get("latest_version") or ""),
                dry_run=dry_run,
            )
        else:
            job = self.service.update_flatpak(name, str(row.get("app_id") or wanted), dry_run=dry_run)
        job_id = str(job.get("id") or "")
        with self._lock:
            self._jobs[name] = job_id
        self._watch(name, job_id)
        self.log(f"emulator update started for {name} ({row.get('kind')} {row.get('app_id') or row.get('path')}) job={job_id}")
        return job

