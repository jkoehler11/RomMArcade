"""Whether the emulators on this machine are behind their upstream release.

EmuLibrary owns the inventory: which emulator is installed, by which method and
at which version.  This module asks the channel that can answer "is there a
newer one?" for each install:

* a Flatpak app is compared against the remote's own summary
  (`flatpak remote-ls --updates`), which is the same answer `flatpak update`
  would act on — no guessed versions, and no pretending an AppImage has a
  release feed that EmuLibrary knows about;
* an AppImage or a system package is reported as update-by-hand, because
  EmuLibrary tracks no version for those installs and inventing one from a
  filename would be a lie the prompt then acts on.

The check is cached: a launch asks once, the modal asks with `force`, and the
status snapshot reads the cache without ever shelling out.
"""

from __future__ import annotations

import shutil
import subprocess
import threading
import time
from typing import Any, Callable

CHECK_TTL = 300.0          # A launch reuses an answer this fresh.
FLATPAK_TIMEOUT = 90       # `remote-ls` fetches the remote summary.

# The columns are positional; asking for them in this order keeps the parse
# trivial and independent of flatpak's own column headings.
UPDATE_COLUMNS = "application,branch,version,origin"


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


class EmulatorUpdates:
    """The update state of the EmuLibrary inventory, cached for a few minutes."""

    def __init__(self, service, log: Callable[[str], None]):
        self.service = service
        self.log = log
        self._lock = threading.RLock()
        self._at = 0.0
        self._data: dict[str, Any] = {}

    # -- check ------------------------------------------------------------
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

    def _collect(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "updates": [],
            "manual": [],      # installed, but the channel has no version to compare
            "system": [],      # a package manager owns it; the app will not touch it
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
        pending, pending_error = {}, ""
        if any(
            str(install.get("kind")) == "flatpak"
            for row in rows if row.get("installed")
            for install in row.get("installs") or []
        ):
            pending, pending_error = _pending_flatpaks()
            if pending_error:
                data["error"] = pending_error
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
                    data["manual"].append({
                        "emulator": emulator, "name": name, "kind": "appimage",
                        "path": str(install.get("path") or ""),
                        "can_update": False,
                        "reason": "This is an AppImage; download its latest release and replace the file.",
                    })
                elif kind == "native":
                    data["system"].append({
                        "emulator": emulator, "name": name, "kind": "native",
                        "path": str(install.get("path") or ""),
                        "can_update": False,
                        "reason": "Installed by the system package manager or built here; RomMArcade will not replace it.",
                    })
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
        """Start a Flatpak update job for one installed emulator."""
        name = str(emulator or "").strip()
        if not name:
            raise ValueError("An emulator is required.")
        wanted = str(app_id or "").strip()
        data = self.check(force=True)
        row = next((item for item in data.get("updates") or []
                    if str(item.get("emulator")) == name
                    and (not wanted or str(item.get("app_id")) == wanted)), None)
        if row is None:
            raise LookupError(f"{name} has no pending update.")
        if not row.get("can_update"):
            raise PermissionError(row.get("reason") or f"{name} cannot be updated from here.")
        job = self.service.update_flatpak(name, str(row.get("app_id") or wanted), dry_run=dry_run)
        self.log(f"emulator update started for {name} ({row.get('app_id')}) job={job.get('id')}")
        return job
