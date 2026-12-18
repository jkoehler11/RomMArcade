"""Local installs and play history, kept in one atomically written JSON file."""

from __future__ import annotations

import json
import os
import threading
import time
from typing import Any

from .config import data_dir, state_path


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


# A session shorter than this is not kept as a session row: an emulator that
# closes at once is a failed start or a hand-off, not something to count.
MIN_PLAYTIME_SESSION = 10
MAX_PLAYTIME_SESSIONS = 500


class StateStore:
    """Local installs, history and play time in `state.json`.

    While the Tauri rewrite is in flight, the Rust core writes this same file
    (the download runner records installs) and the Python sidecar still reads it
    for emulation.  `_sync` reloads when another writer replaced the file, and
    `_save` stamps what it wrote so our own write is not read back.  This bridge
    goes away with the sidecar in Phase 7 (#272).
    """

    def __init__(self, path: str | None = None):
        self._path = path or state_path()
        self._lock = threading.RLock()
        self._stamp: tuple[int, int, int] | None = None
        self._data: dict[str, Any] = {"installs": {}, "history": [], "playtime": {}}
        self._load()

    def _disk_stamp(self) -> tuple[int, int, int] | None:
        try:
            info = os.stat(self._path)
        except OSError:
            return None
        return (info.st_ino, info.st_mtime_ns, info.st_size)

    def _sync(self) -> None:
        with self._lock:
            if self._disk_stamp() != self._stamp:
                self._load()

    def _load(self) -> None:
        with self._lock:
            stamp = self._disk_stamp()
            self._stamp = stamp
            try:
                with open(self._path, "r", encoding="utf-8") as handle:
                    data = json.load(handle)
                if isinstance(data, dict):
                    self._data["installs"] = data.get("installs") or {}
                    self._data["history"] = data.get("history") or []
                    playtime = data.get("playtime")
                    self._data["playtime"] = playtime if isinstance(playtime, dict) else {}
            except (OSError, json.JSONDecodeError):
                pass

    def _save(self) -> None:
        os.makedirs(os.path.dirname(self._path) or ".", exist_ok=True)
        temp = self._path + ".tmp"
        with open(temp, "w", encoding="utf-8") as handle:
            json.dump(self._data, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(temp, self._path)
        self._stamp = self._disk_stamp()

    # -- installs ---------------------------------------------------------
    def record_install(self, rom: dict[str, Any], path: str, size: int, platform: str) -> dict[str, Any]:
        with self._lock:
            self._sync()
            entry = {
                "rom_id": int(rom.get("id")),
                "name": rom.get("name") or "",
                "platform": platform,
                "platform_slug": rom.get("platform_slug") or rom.get("platform_fs_slug") or "",
                "path": path,
                "size": int(size or 0),
                "has_multiple_files": bool(rom.get("has_multiple_files")),
                "cover": rom.get("path_cover_large") or rom.get("path_cover_small") or rom.get("cover") or "",
                "installed_at": _now(),
            }
            self._data["installs"][str(entry["rom_id"])] = entry
            self._save()
            return entry

    def install_for(self, rom_id: int) -> dict[str, Any] | None:
        with self._lock:
            self._sync()
            entry = self._data["installs"].get(str(rom_id))
            if not entry:
                return None
            if not os.path.exists(entry.get("path", "")):
                return None
            return dict(entry)

    def installs(self) -> list[dict[str, Any]]:
        with self._lock:
            self._sync()
            entries = [dict(e) for e in self._data["installs"].values()]
        live = [e for e in entries if os.path.exists(e.get("path", ""))]
        live.sort(key=lambda e: e.get("installed_at") or "", reverse=True)
        return live

    def forget(self, rom_id: int) -> None:
        with self._lock:
            self._sync()
            self._data["installs"].pop(str(rom_id), None)
            self._save()

    def repair(self) -> int:
        """Drop entries whose files were moved or deleted."""
        with self._lock:
            self._sync()
            before = len(self._data["installs"])
            self._data["installs"] = {
                key: value
                for key, value in self._data["installs"].items()
                if os.path.exists(value.get("path", ""))
            }
            removed = before - len(self._data["installs"])
            if removed:
                self._save()
            return removed

    # -- history ----------------------------------------------------------
    def mark_played(self, rom: dict[str, Any], platform: str) -> None:
        with self._lock:
            self._sync()
            entry = {
                "rom_id": int(rom.get("id")),
                "name": rom.get("name") or "",
                "platform": platform,
                "played_at": _now(),
            }
            history = [h for h in self._data["history"] if h.get("rom_id") != entry["rom_id"]]
            history.insert(0, entry)
            self._data["history"] = history[:100]
            self._save()

    def history(self, limit: int = 12) -> list[dict[str, Any]]:
        with self._lock:
            self._sync()
            return [dict(h) for h in self._data["history"][:limit]]

    # -- play time --------------------------------------------------------
    @staticmethod
    def _clean_sessions(values: Any) -> list[list[int]]:
        """Keep only [start, seconds] pairs this file can trust."""
        out: list[list[int]] = []
        if not isinstance(values, list):
            return out
        for item in values:
            if not isinstance(item, (list, tuple)) or len(item) != 2:
                continue
            try:
                started, secs = int(item[0]), int(item[1])
            except (TypeError, ValueError):
                continue
            if started <= 0 or secs <= 0:
                continue
            out.append([started, secs])
        out.sort(key=lambda pair: (pair[0], pair[1]))
        return out[-MAX_PLAYTIME_SESSIONS:]

    def record_playtime(self, rom: dict[str, Any], started_at: float, seconds: float,
                        ended_at: float | None = None) -> dict[str, Any]:
        """Add one finished session to a game's stored play time."""
        rom_id = int(rom.get("id") or 0)
        if rom_id <= 0:
            return self.playtime_summary(rom_id)
        secs = int(round(float(seconds or 0)))
        if secs <= 0:
            return self.playtime_summary(rom_id)
        with self._lock:
            self._sync()
            playtime = self._data.setdefault("playtime", {})
            raw = playtime.get(str(rom_id))
            entry = dict(raw) if isinstance(raw, dict) else {}
            try:
                total = max(0, int(entry.get("played_secs") or 0))
            except (TypeError, ValueError):
                total = 0
            sessions = self._clean_sessions(entry.get("sessions"))
            if secs >= MIN_PLAYTIME_SESSION:
                sessions.append([int(started_at), secs])
                sessions.sort(key=lambda pair: (pair[0], pair[1]))
                sessions = sessions[-MAX_PLAYTIME_SESSIONS:]
            ended = int(ended_at if ended_at is not None else time.time())
            try:
                last = max(0, int(entry.get("last_played") or 0))
            except (TypeError, ValueError):
                last = 0
            playtime[str(rom_id)] = {
                "played_secs": total + secs,
                "last_played": max(last, ended),
                "sessions": sessions,
            }
            self._save()
        return self.playtime_summary(rom_id)

    def playtime_summary(self, rom_id: int, now: float | None = None) -> dict[str, Any]:
        """What the game page's play-time card draws for one game."""
        rid = int(rom_id or 0)
        with self._lock:
            self._sync()
            raw = (self._data.get("playtime") or {}).get(str(rid))
        entry = dict(raw) if isinstance(raw, dict) else {}
        sessions = self._clean_sessions(entry.get("sessions"))
        try:
            played = max(0, int(entry.get("played_secs") or 0))
        except (TypeError, ValueError):
            played = 0
        try:
            last = max(0, int(entry.get("last_played") or 0))
        except (TypeError, ValueError):
            last = 0
        current = float(now if now is not None else time.time())
        week = sum(secs for start, secs in sessions if start >= current - 7 * 86400)
        month = sum(secs for start, secs in sessions if start >= current - 30 * 86400)
        recent = [list(pair) for pair in sessions if pair[0] >= current - 31 * 86400]
        return {
            "rom_id": rid,
            "played_secs": played,
            "last_played": last,
            "sessions": len(sessions),
            "longest": max((secs for _start, secs in sessions), default=0),
            "week_secs": week,
            "month_secs": month,
            "recent": recent,
        }

    def has_playtime(self, rom_id: int) -> bool:
        with self._lock:
            self._sync()
            raw = (self._data.get("playtime") or {}).get(str(int(rom_id or 0)))
        if not isinstance(raw, dict):
            return False
        try:
            return int(raw.get("played_secs") or 0) > 0
        except (TypeError, ValueError):
            return False

    def reset_playtime(self, rom_id: int) -> dict[str, Any]:
        """Forget a game's play time and last-played mark on this computer."""
        rid = int(rom_id or 0)
        with self._lock:
            self._sync()
            changed = False
            playtime = self._data.setdefault("playtime", {})
            if str(rid) in playtime:
                playtime.pop(str(rid), None)
                changed = True
            history = self._data.get("history") or []
            kept = [entry for entry in history if int(entry.get("rom_id") or 0) != rid]
            if len(kept) != len(history):
                self._data["history"] = kept
                changed = True
            if changed:
                self._save()
        return self.playtime_summary(rid)

    def snapshot(self) -> dict[str, Any]:
        return {"installs": self.installs(), "history": self.history()}


def ensure_dirs() -> None:
    for path in (data_dir(),):
        os.makedirs(path, exist_ok=True)
