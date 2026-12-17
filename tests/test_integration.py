"""Unit and integration tests for RomMArcade (stdlib unittest)."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import shutil
import socketserver
import stat
import tempfile
import threading
import time
import unittest
from unittest import mock
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
import sys

sys.path.insert(0, ROOT)


def pin_xdg_config_home(home: str) -> str | None:
    """Point XDG_CONFIG_HOME at the fixture's home, returning the old value.

    EmuLibrary resolves RetroArch's config-derived directories (cores, saves,
    states) from XDG_CONFIG_HOME when it is set and only falls back to
    ``$HOME/.config`` when it is not. GitHub's runner exports it, so a fixture
    that overrides HOME alone still resolves the runner's real config directory:
    the files are present under the fixture HOME and ``cores()['installed']`` is
    empty. Pin it to the fixture and restore it in tearDownClass.
    """
    previous = os.environ.get("XDG_CONFIG_HOME")
    os.environ["XDG_CONFIG_HOME"] = os.path.join(home, ".config")
    return previous


def restore_xdg_config_home(previous: str | None) -> None:
    if previous is None:
        os.environ.pop("XDG_CONFIG_HOME", None)
    else:
        os.environ["XDG_CONFIG_HOME"] = previous


from rommarcade import config as config_mod
from rommarcade.cheevos import AccountStore
from rommarcade.config import ConfigStore, normalize_url
from rommarcade.deeplink import DeepLinkError, DeepLinkQueue, parse_deeplink
from rommarcade.emulibrary import EmuLibraryUnavailable
from rommarcade.downloads import _free_bytes
from rommarcade.launching import (
    apply_display,
    _parse_kscreen,
    _parse_wlr,
    _parse_windows,
    _parse_xrandr,
)
from rommarcade.naming import install_path, is_multi_file, matches_rom_stem, rom_target_name, sanitize_name
from rommarcade.romm import RomMClient
from rommarcade.saves import SyncState, folder_hash, SaveSyncService
from rommarcade.server import App, Server, Handler, _is_game_rom, collapse_sibling_roms

TOKEN = "rmm_testtoken"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
PLATFORM_SVG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="10" height="10" fill="#39e6ff"/></svg>'
PDF_BYTES = b"%PDF-1.6\n" + b"manual pages" * 40
WALK_BYTES = b"1942 WALKTHROUGH\n\nStage 1: keep firing.\n" * 20


class FakeRomM(BaseHTTPRequestHandler):
    server_version = "FakeRomM/5.4"
    approved = False
    # Save-sync simulation: absent (no API), download, upload, conflict, noop.
    save_mode = "absent"
    save_bytes = b"SAVE-FROM-SERVER"
    state_bytes = b"STATE-FROM-SERVER"
    state_shot_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
    uploaded = []
    upload_queries = []
    state_uploaded = []
    state_upload_queries = []
    confirmed = []
    deleted = []
    state_deleted = []
    flags = []
    firmware_uploads = []
    firmware_deleted = []
    platform_added = []
    platform_add_requests = []
    platform_named = []
    platform_forbidden = False
    platform_missing = False
    platform_name_forbidden = False
    # RomM 5.5 save channels; reset in the save-panel tests.
    channel_id = "0d3a2d1c-1b3e-4f2a-9c8e-27a8e1f4b111"
    channel_rows = []
    snapshot_rows = []
    snapshot_pushes = []
    snapshot_pins = []
    snapshot_mode = ""
    save_content_queries: list = []
    # Fields one test needs on the game detail (Steam id, a release type, …).
    rom_extra: dict = {}
    # Media state shared by the media tests; reset in MediaTests.setUp.
    manual_deleted = False
    media_files = []
    media_content = {}
    user_shots = []
    doc_uploads = []
    doc_deletes = []
    manual_redownloads = 0
    gamefaqs_urls = []
    shot_uploads = []
    shot_deletes = []
    write_forbidden = False

    @classmethod
    def reset_media(cls):
        cls.manual_deleted = False
        cls.doc_uploads = []
        cls.doc_deletes = []
        cls.manual_redownloads = 0
        cls.gamefaqs_urls = []
        cls.shot_uploads = []
        cls.shot_deletes = []
        cls.write_forbidden = False
        cls.media_files = [
            {
                "id": 2001, "rom_id": 180, "file_name": "1942-manual.pdf", "file_path": "roms/nes/180/manual",
                "file_size_bytes": len(PDF_BYTES), "full_path": "roms/nes/180/manual/1942-manual.pdf",
                "is_top_level": False, "missing_from_fs": False, "category": "manual",
                "doc_meta": {"source": "upload", "title": "Printed manual", "author": "Capcom", "source_url": None},
            },
            {
                "id": 2002, "rom_id": 180, "file_name": "1942-walkthrough.txt", "file_path": "roms/nes/180/walkthrough",
                "file_size_bytes": len(WALK_BYTES), "full_path": "roms/nes/180/walkthrough/1942-walkthrough.txt",
                "is_top_level": False, "missing_from_fs": False, "category": "walkthrough",
                "doc_meta": {"source": "gamefaqs", "title": "1942 FAQ", "author": "pilot", "source_url": "https://gamefaqs.gamespot.com/nes/1/faqs/2"},
            },
            {
                "id": 2003, "rom_id": 180, "file_name": "1942-shot.png", "file_path": "roms/nes/180/screenshots",
                "file_size_bytes": len(PNG), "full_path": "roms/nes/180/screenshots/1942-shot.png",
                "is_top_level": False, "missing_from_fs": False, "category": "screenshot",
                "doc_meta": None,
            },
        ]
        cls.media_content = {2001: PDF_BYTES, 2002: WALK_BYTES, 2003: PNG}
        cls.user_shots = [{
            "id": 52, "rom_id": 180, "user_id": 1, "file_name": "my-shot.png",
            "file_size_bytes": len(PNG), "is_public": False, "is_gallery": True,
            "username": "james", "updated_at": "2026-11-26T15:52:50+00:00",
        }]

    @classmethod
    def media_fields(cls):
        files = list(cls.media_files)
        return {
            "files": ROM_NES["files"] + files,
            "has_manual": not cls.manual_deleted,
            "path_manual": "" if cls.manual_deleted else "roms/13/180/manual/1942.pdf",
            "url_manual": "https://example.test/manual",
            "manual_metadata": {"source": "scraper", "title": "1942 (scraped)"} if not cls.manual_deleted else {},
            "merged_screenshots": [
                "/assets/romm/resources/roms/13/180/screenshots/0.jpg",
                "/assets/romm/resources/roms/13/180/screenshots/1.jpg",
            ],
            "all_user_screenshots": list(cls.user_shots),
        }

    @classmethod
    def reset_saves(cls, mode="download"):
        cls.save_mode = mode
        cls.save_bytes = b"SAVE-FROM-SERVER"
        cls.state_bytes = b"STATE-FROM-SERVER"
        cls.uploaded = []
        cls.upload_queries = []
        cls.state_uploaded = []
        cls.state_upload_queries = []
        cls.confirmed = []
        cls.deleted = []
        cls.state_deleted = []
        cls.flags = []
        cls.snapshot_pushes = []
        cls.snapshot_pins = []
        cls.snapshot_mode = ""

    @classmethod
    def reset_channels(cls, count=2, mode=""):
        """Two snapshots on one channel, as a RomM 5.5 server reports them."""
        cls.channel_rows = [{
            "id": cls.channel_id,
            "label": "default",
            "is_public": False,
            "is_hardcore": False,
            "is_own": True,
            "owner_username": "james",
            "current_snapshot_id": 702,
            "rom_id": 180,
            "rom_file_id": 469,
            "created_at": "2026-11-20T10:00:00+00:00",
            "updated_at": "2026-12-01T18:30:00+00:00",
            "snapshot_count": count,
            "current": cls.snapshot_row(702, current=True),
        }]
        cls.snapshot_rows = [cls.snapshot_row(702, current=True), cls.snapshot_row(701)]
        cls.snapshot_mode = mode

    @classmethod
    def snapshot_row(cls, snapshot_id, current=False, **overrides):
        row = {
            "id": snapshot_id,
            "digest": "sha256:" + "a" * 64,
            "kind": "current" if current else "archival",
            "parent_snapshot_id": None if snapshot_id == 701 else 701,
            "channel_id": cls.channel_id,
            "author_user_id": 1,
            "device": {"id": "dev-test", "name": "living-room", "client": "RomMArcade", "is_own": True},
            "emulator": "retroarch",
            "rom_id": 180,
            "rom_sha1": "",
            "save_target": "",
            "is_hardcore": False,
            "is_pinned": False,
            "pin_count": 0,
            "is_public": False,
            "created_at": "2026-12-01T18:30:00+00:00" if current else "2026-11-28T09:15:00+00:00",
            "held_by": [],
            "save": {
                "id": 900 if current else 905,
                "file_name": "1942 (Japan, USA).srm",
                "file_size_bytes": len(cls.save_bytes),
                "content_hash": hashlib.md5(cls.save_bytes, usedforsecurity=False).hexdigest(),
                "identity_hash": None,
                "shape": "single",
                "format": "srm",
                "emulator": "mesen",
                "emulator_version": "2.0",
                "core": "mesen",
                "core_version": "1.0",
                "download_path": "/api/saves/900/content",
                "screenshot": None,
            },
            "states": {},
            "thumbnail": None,
        }
        row.update(overrides)
        return row

    @classmethod
    def save_row(cls, **overrides):
        row = {
            "id": 900,
            "rom_id": 180,
            "file_name": "1942 (Japan, USA) [2026-11-26_12-00-00-000].srm",
            "slot": "autosave",
            "emulator": "mesen",
            "file_size_bytes": len(cls.save_bytes),
            "content_hash": hashlib.md5(cls.save_bytes, usedforsecurity=False).hexdigest(),
            "updated_at": "2026-11-26T12:00:00+00:00",
            "created_at": "2026-11-26T11:00:00+00:00",
            "is_favorite": False,
            "labels": [],
            "is_public": False,
            "missing_from_fs": False,
        }
        row.update(overrides)
        return row

    @classmethod
    def state_row(cls, **overrides):
        row = {
            "id": 950,
            "rom_id": 180,
            "file_name": "1942 (Japan, USA) [2026-11-26 12-00-00-000].state",
            "emulator": "mesen",
            "core": "mesen",
            "file_size_bytes": len(cls.state_bytes),
            "created_at": "2026-11-26T11:00:00+00:00",
            "updated_at": "2026-11-26T12:00:00+00:00",
            "is_favorite": False,
            "labels": [],
            "is_public": False,
            "missing_from_fs": False,
            "screenshot": {
                "id": 700,
                "rom_id": 180,
                "file_name": "1942 (Japan, USA) [2026-11-26 12-00-00-000].png",
                "file_size_bytes": len(cls.state_shot_bytes),
                "updated_at": "2026-11-26T12:00:01+00:00",
                "missing_from_fs": False,
            },
        }
        row.update(overrides)
        return row

    def log_message(self, *args):  # quiet
        pass

    def _auth(self) -> bool:
        return self.headers.get("Authorization", "") == f"Bearer {TOKEN}"

    def _json(self, status, payload):
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _bytes(self, status, data, content_type="application/octet-stream", filename=None, headers=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(data)

    def platform_rows(self):
        return [
            {"id": 13, "name": "NES", "slug": "nes", "fs_slug": "nes", "display_name": "Nintendo Entertainment System", "rom_count": 2, "firmware_count": 1, "url_logo": "/assets/nes.png"},
            {"id": 22, "name": "Switch", "slug": "switch", "fs_slug": "switch", "display_name": "Nintendo Switch", "rom_count": 1, "firmware_count": 0, "url_logo": ""},
            {"id": 28, "name": "Dreamcast", "slug": "dreamcast", "fs_slug": "dreamcast", "display_name": "Sega Dreamcast", "rom_count": 0, "firmware_count": 0, "url_logo": ""},
        ] + list(type(self).platform_added)

    def supported_platform_rows(self):
        return [
            {"id": 13, "name": "NES", "slug": "nes", "fs_slug": "nes", "display_name": "Nintendo Entertainment System", "family_name": "Nintendo", "rom_count": 2, "url_logo": "/assets/nes.png"},
            {"id": -1, "name": "Super Nintendo Entertainment System", "slug": "snes", "fs_slug": "snes", "display_name": "Super Nintendo Entertainment System", "family_name": "Nintendo", "rom_count": 0, "url_logo": ""},
            {"id": -1, "name": "Nintendo 64", "slug": "n64", "fs_slug": "n64", "display_name": "Nintendo 64", "family_name": "Nintendo", "rom_count": 0, "url_logo": ""},
            {"id": -1, "name": "Sony PlayStation", "slug": "psx", "fs_slug": "psx", "display_name": "Sony PlayStation", "family_name": "Sony", "rom_count": 0, "url_logo": ""},
        ]

    def do_GET(self):
        parsed = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(parsed.path)
        query = urllib.parse.parse_qs(parsed.query)
        if path == "/api/heartbeat":
            return self._json(200, {"SYSTEM": {"VERSION": "5.5.1-test"},
                                    "SAVE_SYNC": {"SNAPSHOT_RETENTION": 10,
                                                  "SNAPSHOT_BRANCH_LIFETIME_DAYS": 30}})
        if path == "/assets/romm/resources/roms/13/180/manual/1942.pdf":
            return self._bytes(200, PDF_BYTES, "application/pdf", "1942.pdf")
        if path == "/assets/romm/resources/roms/13/180/screenshots/0.jpg":
            return self._bytes(200, PNG, "image/png", "0.jpg")
        if path.startswith("/assets/platforms/"):
            name = path.rsplit("/", 1)[-1]
            if name in {"nes.svg", "switch.svg", "default.svg", "snes.svg"}:
                return self._bytes(200, PLATFORM_SVG, "image/svg+xml")
            return self._json(404, {"detail": "no icon"})
        if path.startswith("/assets/"):
            return self._bytes(200, PNG, "image/png")
        if not path.startswith("/api/"):
            return self._json(404, {"detail": "not found"})
        if not self._auth():
            return self._json(401, {"detail": "Not authenticated"})
        if path.startswith("/api/roms/") and "/files/content/" in path:
            try:
                file_id = int(path.split("/api/roms/", 1)[1].split("/", 1)[0])
            except ValueError:
                file_id = 0
            data = self.media_content.get(file_id)
            if data is None:
                return self._json(404, {"detail": "File not found"})
            content_type = "application/pdf" if data.startswith(b"%PDF") else "image/png" if data.startswith(b"\x89PNG") else "text/plain; charset=utf-8"
            return self._bytes(200, data, content_type)
        if path == "/api/users/me":
            return self._json(200, {"id": 1, "username": "james", "role": "admin"})
        if path == "/api/platforms":
            return self._json(200, self.platform_rows())
        if path == "/api/platforms/supported":
            if self.platform_missing:
                return self._json(404, {"detail": "no such endpoint " + path})
            return self._json(200, self.supported_platform_rows())
        if path == "/api/firmware":
            return self._json(200, [{"id": 1, "platform_id": 13, "file_name": "bios.bin", "file_path": "bios/nes", "file_size_bytes": 4, "full_path": "bios/nes/bios.bin"}])
        if path.startswith("/api/firmware/1/content/"):
            return self._bytes(200, b"BIOS", "application/octet-stream", "bios.bin")
        if path == "/api/roms":
            items = [ROM_NES, ROM_SWITCH]
            platform = query.get("platform_ids") or []
            if platform:
                items = [r for r in items if str(r["platform_id"]) in platform]
            wanted = query.get("rom_ids") or []
            if wanted:
                items = [r for r in items if str(r["id"]) in wanted]
            search = (query.get("search_term") or [""])[0].lower()
            if search:
                items = [r for r in items if search in r["name"].lower()]
            limit = int((query.get("limit") or ["50"])[0])
            offset = int((query.get("offset") or ["0"])[0])
            page = items[offset:offset + limit]
            if query.get("with_files") != ["true"]:
                page = [{k: v for k, v in r.items() if k != "files"} for r in page]
            return self._json(200, {"items": page, "total": len(items), "limit": limit, "offset": offset})
        if path == "/api/roms/180":
            return self._json(200, {**ROM_NES, **self.media_fields(),
                                    **(getattr(type(self), "rom_extra", None) or {})})
        if path == "/api/roms/181":
            return self._json(200, ROM_SWITCH)
        if path == "/api/roms/180/content/1942%20(Japan%2C%20USA).zip" or path == "/api/roms/180/content/1942 (Japan, USA).zip":
            return self._bytes(200, b"NES-ROM-DATA", "application/octet-stream", "1942 (Japan, USA).zip")
        if path.startswith("/api/roms/181/content/"):
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w") as bundle:
                bundle.writestr("Game [0100].nsp", b"first")
                bundle.writestr("Game [0101].nsp", b"second")
            return self._bytes(200, buffer.getvalue(), "application/zip", "Game.nsp.zip")
        if path == "/api/saves":
            if query.get("rom_id") and query["rom_id"][0] != "180":
                return self._json(200, [])
            rows = [self.save_row()] if self.save_mode != "absent" else []
            for entry in reversed(self.uploaded):
                rows.insert(0, entry["row"])
            return self._json(200, rows)
        if path == "/api/saves/900":
            return self._json(200, self.save_row())
        if path == "/api/channels":
            rows = list(type(self).channel_rows)
            if not rows:
                return self._json(404, {"detail": "no such endpoint " + path})
            wanted = (query.get("channel_id") or [""])[0]
            if wanted:
                rows = [row for row in rows if str(row.get("id")) == wanted]
            elif (query.get("rom_file_id") or [""])[0]:
                wanted_file = (query.get("rom_file_id") or [""])[0]
                rows = [row for row in rows if str(row.get("rom_file_id")) == wanted_file]
            return self._json(200, rows)
        if path == "/api/snapshots":
            rows = list(type(self).snapshot_rows)
            cursor = (query.get("cursor") or [""])[0]
            if cursor:
                rows = [row for row in rows if int(row.get("id") or 0) < int(cursor)]
            limit = int((query.get("limit") or ["50"])[0])
            return self._json(200, rows[:limit])
        if path.startswith("/api/snapshots/"):
            wanted = path.rsplit("/", 1)[-1]
            row = next((item for item in type(self).snapshot_rows
                        if str(item.get("id")) == wanted), None)
            if row is None:
                return self._json(404, {"detail": "Snapshot not found"})
            return self._json(200, row)
        if path.startswith("/api/saves/900/content"):
            core = (query.get("core") or [""])[0]
            type(self).save_content_queries.append(core)
            if core == "unsupported-core":
                return self._json(422, {"detail": "sigil cannot convert this save"})
            if core:
                return self._bytes(200, b"CONVERTED-FOR-" + core.encode(),
                                   "application/octet-stream",
                                   "1942 (Japan, USA).dsv",
                                   {"X-Save-Path": "saves/retroarch/saves/1942%20(Japan%2C%20USA).dsv"})
            return self._bytes(200, self.save_bytes, "application/octet-stream",
                               "1942 (Japan, USA) [tagged].srm")
        if path.startswith("/api/saves/901/content"):
            entry = next((e for e in self.uploaded if e["row"]["id"] == 901), None)
            if not entry:
                return self._json(404, {"detail": "no such save"})
            return self._bytes(200, entry["data"], "application/octet-stream", entry["name"])
        if path == "/api/states":
            if query.get("rom_id") and query["rom_id"][0] != "180":
                return self._json(200, [])
            rows = [self.state_row()]
            for entry in reversed(self.state_uploaded):
                rows.insert(0, entry["row"])
            return self._json(200, rows)
        if path == "/api/states/950":
            return self._json(200, self.state_row())
        if path.startswith("/api/states/950/content"):
            return self._bytes(200, self.state_bytes, "application/octet-stream",
                               "1942 (Japan, USA) [2026-11-26 12-00-00-000].state")
        if path.startswith("/api/screenshots/700/content"):
            return self._bytes(200, self.state_shot_bytes, "image/png",
                               "1942 (Japan, USA) [2026-11-26 12-00-00-000].png")
        if path.startswith("/api/screenshots/52/content"):
            return self._bytes(200, PNG, "image/png", "my-shot.png")
        return self._json(404, {"detail": "no such endpoint " + path})

    def do_POST(self):
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        original_raw = raw
        content_type = self.headers.get("Content-Type") or ""
        if "multipart/form-data" in content_type:
            body = {}
            boundary = content_type.split("boundary=", 1)[-1].encode()
            marker = b"\r\n\r\n"
            head, _, rest = raw.partition(marker)
            data = rest.split(b"\r\n--" + boundary, 1)[0] if rest else b""
            name = ""
            for part in head.split(b";"):
                if b"filename=" in part:
                    name = part.split(b"filename=", 1)[1].decode("utf-8", "replace").strip().strip('"')
            raw = (name, data)
        else:
            body = json.loads(raw or b"{}")
        if path == "/api/firmware" and "multipart/form-data" in content_type:
            self.firmware_uploads.append({"raw": original_raw, "query": query})
            return self._json(200, {"uploaded": [{"file_name": "bios.bin"}]})
        if path == "/api/platforms":
            if self.platform_forbidden:
                return self._json(403, {"detail": "The token lacks a scope this route needs."})
            type(self).platform_add_requests.append(body)
            row = {
                "id": 90 + len(type(self).platform_added),
                "name": str(body.get("fs_slug") or "").replace("-", " ").title(),
                "slug": str(body.get("fs_slug") or ""),
                "fs_slug": str(body.get("fs_slug") or ""),
                "display_name": str(body.get("fs_slug") or "").replace("-", " ").title(),
                "rom_count": 0, "firmware_count": 0, "url_logo": "",
            }
            type(self).platform_added.append(row)
            return self._json(201, row)
        if path == "/api/firmware/delete":
            self.firmware_deleted.append(body)
            return self._json(200, {"success": True})
        if path == "/api/states":
            name, data = raw if isinstance(raw, tuple) else ("state.state", b"")
            self.state_upload_queries.append({"query": query, "name": name, "data": data})
            row = self.state_row(
                id=951 + len(self.state_uploaded),
                file_name=name or "state.state",
                file_size_bytes=len(data),
            )
            self.state_uploaded.append({"row": row, "data": data, "name": name or "state.state"})
            return self._json(200, row)
        if path == "/api/snapshots" and "multipart/form-data" in content_type:
            manifest: dict = {}
            chunk = raw[1] if isinstance(raw, tuple) else b""
            try:
                manifest = json.loads(chunk or b"{}")
            except (UnicodeDecodeError, json.JSONDecodeError):
                manifest = {}
            type(self).snapshot_pushes.append({"manifest": manifest, "query": query})
            if type(self).snapshot_mode == "branch":
                return self._json(409, {
                    "detail": "the channel moved on",
                    "reason": "moved",
                    "current": self.snapshot_row(702, current=True),
                    "branch": self.snapshot_row(704, kind="branch"),
                })
            if manifest.get("channel_id"):
                snapshot = self.snapshot_row(
                    703, current=True,
                    parent_snapshot_id=manifest.get("parent_snapshot_id"),
                    channel_id=manifest.get("channel_id"),
                    kind="current",
                )
                type(self).snapshot_rows.insert(0, snapshot)
                for row in type(self).channel_rows:
                    row["current_snapshot_id"] = 703
                    row["snapshot_count"] = int(row.get("snapshot_count") or 0) + 1
                    row["current"] = snapshot
                return self._json(201, snapshot)
            forked = {
                "id": "5c1f2f6a-2a4b-4c9d-9e11-6f7a8b9c0d22",
                "label": str(manifest.get("label") or "fork"),
                "is_public": False,
                "is_hardcore": bool(manifest.get("is_hardcore")),
                "is_own": True,
                "owner_username": "james",
                "current_snapshot_id": 705,
                "rom_id": 180,
                "rom_file_id": int(manifest.get("rom_file_id") or 469),
                "created_at": "2026-12-07T10:00:00+00:00",
                "updated_at": "2026-12-07T10:00:00+00:00",
                "snapshot_count": 1,
                "current": self.snapshot_row(705, current=True, kind="current"),
            }
            type(self).channel_rows.append(forked)
            return self._json(201, self.snapshot_row(705, current=True, kind="current"))
        if path == "/api/sync/negotiate":
            if self.save_mode == "absent":
                return self._json(404, {"detail": "no such endpoint " + path})
            saves = body.get("saves") or []
            match = next((s for s in saves if s.get("slot") == "autosave"), None)
            server_hash = hashlib.md5(self.save_bytes, usedforsecurity=False).hexdigest()
            if self.save_mode == "download":
                operations = [{
                    "action": "no_op", "rom_id": 180, "save_id": 900,
                    "slot": "autosave", "server_content_hash": server_hash,
                }] if match and match.get("content_hash") == server_hash else [{
                    "action": "download", "rom_id": 180, "save_id": 900,
                    "file_name": "1942 (Japan, USA) [tagged].srm", "slot": "autosave",
                    "emulator": "mesen", "reason": "Server has a newer save",
                    "server_updated_at": "2026-11-26T12:00:00+00:00",
                    "server_content_hash": server_hash,
                }]
            elif self.save_mode == "conflict":
                operations = [{
                    "action": "conflict", "rom_id": 180, "save_id": 900,
                    "file_name": "1942 (Japan, USA) [tagged].srm", "slot": "autosave",
                    "emulator": "mesen", "reason": "Changed on both sides",
                    "server_updated_at": "2026-11-26T12:00:00+00:00",
                    "server_content_hash": server_hash,
                }]
            elif self.save_mode == "upload":
                operations = [{
                    "action": "upload", "rom_id": 180, "slot": "autosave",
                    "file_name": (match or {}).get("file_name") or "1942.srm",
                    "emulator": "mesen", "reason": "Local save changed",
                }]
            else:
                # RomM still answers for a slot it already agrees with; a
                # silent slot would read as "the server has no copy" and push
                # an identical save back up.
                operations = [{
                    "action": "no_op", "rom_id": 180, "save_id": 900,
                    "slot": "autosave", "server_content_hash": server_hash,
                }] if match else []
            return self._json(200, {
                "session_id": 1, "operations": operations,
                "total_upload": 0, "total_download": 0, "total_conflict": 0,
                "total_no_op": 0, "total_delete": 0,
            })
        if path == "/api/devices":
            return self._json(201, {"device_id": "dev-test", "name": "test", "created_at": "now"})
        if path == "/api/saves":
            name, data = raw if isinstance(raw, tuple) else ("save.srm", b"")
            digest = hashlib.md5(data, usedforsecurity=False).hexdigest()
            slot = (query.get("slot") or ["autosave"])[0]
            overwrite = (query.get("overwrite") or ["false"])[0] == "true"
            self.upload_queries.append({"slot": slot, "overwrite": overwrite,
                                        "content_hash": digest, "name": name})
            if not overwrite:
                # RomM promotes a version that already holds these bytes instead
                # of storing an identical copy again.
                rows = [self.save_row()] + [entry["row"] for entry in self.uploaded]
                existing = next((r for r in rows if r["slot"] == slot
                                 and r["content_hash"] == digest), None)
                if existing:
                    return self._json(200, existing)
            row = self.save_row(
                id=901 + len(self.uploaded), file_name=name or "save.srm", slot=slot,
                file_size_bytes=len(data), content_hash=digest,
                is_favorite=False, labels=[], is_public=False,
            )
            self.uploaded.append({"row": row, "data": data, "name": name or "save.srm"})
            return self._json(200, row)
        if path == "/api/saves/900/downloaded":
            self.confirmed.append(body)
            return self._json(200, self.save_row())
        if path == "/api/saves/delete":
            self.deleted.extend(body.get("saves") or [])
            return self._json(200, body.get("saves") or [])
        if path == "/api/states/delete":
            self.state_deleted.extend(body.get("states") or [])
            return self._json(200, body.get("states") or [])
        if path in ("/api/roms/180/manuals/files", "/api/roms/180/walkthroughs/files"):
            if self.write_forbidden:
                return self._json(403, {"detail": "The token lacks a scope this route needs."})
            name, data = raw if isinstance(raw, tuple) else ("", b"")
            part_name = ""
            for line in original_raw.split(b"\r\n"):
                if line.lower().startswith(b"content-disposition:"):
                    for piece in line.split(b";"):
                        piece = piece.strip()
                        if piece.startswith(b'name="'):
                            part_name = piece[len(b'name="'):-1].decode("utf-8", "replace")
                    break
            category = "manual" if "/manuals/" in path else "walkthrough"
            file_id = 3000 + len(self.media_files)
            row = {
                "id": file_id, "rom_id": 180, "file_name": name or "upload.bin",
                "file_path": f"roms/nes/180/{category}", "file_size_bytes": len(data),
                "full_path": f"roms/nes/180/{category}/{name or 'upload.bin'}",
                "is_top_level": False, "missing_from_fs": False, "category": category,
                "doc_meta": {"source": "upload", "title": name or "upload", "author": None, "source_url": None},
            }
            type(self).media_files.append(row)
            self.media_content[file_id] = data
            type(self).doc_uploads.append({
                "path": path, "category": category, "part_name": part_name,
                "filename": name, "header": self.headers.get("X-Upload-Filename"), "data": data,
            })
            return self._json(201, row)
        if path == "/api/roms/180/walkthroughs/gamefaqs":
            if self.write_forbidden:
                return self._json(403, {"detail": "The token lacks a scope this route needs."})
            url = body.get("url") if isinstance(body, dict) else ""
            if not isinstance(url, str) or not url.startswith("https://gamefaqs.gamespot.com/"):
                return self._json(400, {"detail": "The URL is not an https GameFAQs URL"})
            type(self).gamefaqs_urls.append(url)
            file_id = 3000 + len(self.media_files)
            data = f"GUIDE FOR {url}".encode()
            row = {
                "id": file_id, "rom_id": 180, "file_name": "gamefaqs-guide.txt",
                "file_path": "roms/nes/180/walkthrough", "file_size_bytes": len(data),
                "full_path": "roms/nes/180/walkthrough/gamefaqs-guide.txt",
                "is_top_level": False, "missing_from_fs": False, "category": "walkthrough",
                "doc_meta": {"source": "gamefaqs", "title": "Fetched guide", "author": None, "source_url": url},
            }
            type(self).media_files.append(row)
            self.media_content[file_id] = data
            return self._json(201, row)
        if path == "/api/roms/180/manuals/redownload":
            if self.write_forbidden:
                return self._json(403, {"detail": "The token lacks a scope this route needs."})
            type(self).manual_redownloads += 1
            return self._json(200, {"ok": True})
        if path == "/api/screenshots" and (query.get("rom_id") or [""])[0] == "180":
            if self.write_forbidden:
                return self._json(403, {"detail": "The token lacks a scope this route needs."})
            name, data = raw if isinstance(raw, tuple) else ("", b"")
            part_name = ""
            for line in original_raw.split(b"\r\n"):
                if line.lower().startswith(b"content-disposition:"):
                    for piece in line.split(b";"):
                        piece = piece.strip()
                        if piece.startswith(b'name="'):
                            part_name = piece[len(b'name="'):-1].decode("utf-8", "replace")
                    break
            shot_id = 60 + len(self.user_shots)
            row = {
                "id": shot_id, "rom_id": 180, "user_id": 1, "file_name": name or "upload.png",
                "file_size_bytes": len(data), "is_public": False, "is_gallery": True,
                "username": "james", "updated_at": "2026-11-29T10:00:00+00:00",
            }
            type(self).user_shots.append(row)
            type(self).shot_uploads.append({"part_name": part_name, "filename": name, "data": data})
            return self._json(200, row)
        if path == "/api/auth/device/init":
            return self._json(200, {
                "device_code": "dev-1",
                "user_code": "ABCD-1234",
                "verification_path": "/pair/device",
                "verification_path_complete": "/pair/device?user_code=ABCD-1234",
                "expires_in": 600,
                "interval": 5,
            })
        if path == "/api/auth/device/token":
            if body.get("device_code") != "dev-1":
                return self._json(400, {"detail": "expired_token"})
            if not FakeRomM.approved:
                return self._json(400, {"detail": "authorization_pending"})
            return self._json(200, {"id": 1, "access_token": TOKEN, "device_id": "dev", "scopes": ["roms.read"], "expires_at": None})
        return self._json(404, {"detail": "no such endpoint"})

    def do_PUT(self):
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        self.flags.append((path, body))
        match = re.fullmatch(r"/api/platforms/(\d+)", path)
        if match:
            platform_id = int(match.group(1))
            type(self).platform_named.append({"id": platform_id, "body": body})
            if self.platform_name_forbidden:
                return self._json(403, {"detail": "The token lacks a scope this route needs."})
            for row in type(self).platform_added:
                if int(row["id"]) == platform_id:
                    row["custom_name"] = body.get("custom_name")
                    row["display_name"] = body.get("custom_name") or row["display_name"]
                    return self._json(200, row)
            return self._json(404, {"detail": "no such platform"})
        overrides = {}
        if path.endswith("/favorite"):
            overrides["is_favorite"] = bool(body.get("is_favorite"))
        elif path.endswith("/visibility"):
            overrides["is_public"] = bool(body.get("is_public"))
        elif path.endswith("/file-name"):
            overrides["file_name"] = body.get("file_name")
        elif path.endswith("/labels"):
            overrides["labels"] = body.get("labels") or []
        return self._json(200, self.save_row(**overrides))

    def do_PATCH(self):
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        match = re.fullmatch(r"/api/snapshots/(\d+)", path)
        if match:
            snapshot_id = int(match.group(1))
            type(self).snapshot_pins.append({"id": snapshot_id, "body": body})
            row = next((item for item in type(self).snapshot_rows
                        if int(item.get("id") or 0) == snapshot_id), None)
            if row is None:
                return self._json(404, {"detail": "Snapshot not found"})
            if "is_pinned" in body:
                row["is_pinned"] = bool(body.get("is_pinned"))
                row["pin_count"] = 1 if row["is_pinned"] else 0
            return self._json(200, row)
        return self._json(404, {"detail": "no such endpoint"})

    def do_DELETE(self):
        parsed = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(parsed.path)
        if not self._auth():
            return self._json(401, {"detail": "Not authenticated"})
        if self.write_forbidden:
            return self._json(403, {"detail": "The token lacks a scope this route needs."})
        for prefix, category in (
            ("/api/roms/180/manuals/files/", "manual"),
            ("/api/roms/180/walkthroughs/files/", "walkthrough"),
        ):
            if path.startswith(prefix):
                try:
                    file_id = int(path[len(prefix):])
                except ValueError:
                    return self._json(400, {"detail": "bad file id"})
                type(self).media_files[:] = [row for row in type(self).media_files if row["id"] != file_id]
                self.media_content.pop(file_id, None)
                type(self).doc_deletes.append({"category": category, "file_id": file_id})
                return self._json(200, {"ok": True})
        if path == "/api/roms/180/manuals":
            type(self).manual_deleted = True
            return self._json(200, {"ok": True})
        if path.startswith("/api/screenshots/"):
            try:
                shot_id = int(path.split("/api/screenshots/", 1)[1])
            except ValueError:
                return self._json(400, {"detail": "bad screenshot id"})
            type(self).user_shots[:] = [row for row in type(self).user_shots if row["id"] != shot_id]
            type(self).shot_deletes.append(shot_id)
            return self._json(200, {"ok": True})
        return self._json(404, {"detail": "no such endpoint " + path})


ROM_NES = {
    "id": 180,
    "name": "1942",
    "platform_id": 13,
    "platform_slug": "nes",
    "platform_fs_slug": "nes",
    "platform_display_name": "Nintendo Entertainment System",
    "fs_size_bytes": 12,
    "has_multiple_files": False,
    "path_cover_large": "/assets/roms/13/180/cover/big.png",
    "path_cover_small": "/assets/roms/13/180/cover/small.png",
    "summary": "A vertical shooter.",
    "files": [{"id": 469, "file_name": "1942 (Japan, USA).zip", "file_size_bytes": 12, "is_top_level": True,
               "file_path": "roms/nes", "category": "game"}],
    "metadatum": {"genres": ["Shooter"], "player_count": "2"},
}

ROM_SWITCH = {
    "id": 181,
    "name": "Astral Chain",
    "platform_id": 22,
    "platform_slug": "switch",
    "platform_fs_slug": "switch",
    "platform_display_name": "Nintendo Switch",
    "fs_size_bytes": 20,
    "fs_name_no_ext": "Astral Chain",
    "has_multiple_files": True,
    "path_cover_large": "",
    "path_cover_small": "",
    "files": [{"file_name": "Game [0100].nsp", "file_size_bytes": 5, "is_top_level": True, "file_path": "roms/switch/Astral Chain"}],
}


class EmulationProviderTests(unittest.TestCase):
    def _app(self, tmp):
        with patch.dict(os.environ, {"ROMARCADE_HOME": tmp, "HOME": tmp}):
            return App(ConfigStore(os.path.join(tmp, "config.json")))

    def _close(self, app):
        app.emulibrary.close()
        app.downloads.shutdown()
        app.updates.stop()

    def test_config_has_one_provider_and_no_provider_choice(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ConfigStore(os.path.join(tmp, "config.json"))
            emulation = store.get()["emulation"]
            self.assertTrue(emulation["enabled"])
            self.assertEqual(emulation["platform_emulators"], {})
            self.assertNotIn("provider", emulation)
            self.assertNotIn("emudeck", store.get())

    def test_legacy_config_is_migrated(self):
        """A config written by the EmuDeck-era app must not keep dead settings."""
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "config.json")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump({
                    "emudeck": {"enabled": False, "root": "/old"},
                    "emulation": {"enabled": True, "provider": "emudeck",
                                  "fallback_to_emudeck": False},
                }, handle)
            store = ConfigStore(path)
            cfg = store.get()
            self.assertNotIn("emudeck", cfg)
            emulation = cfg["emulation"]
            self.assertTrue(emulation["enabled"])
            self.assertNotIn("provider", emulation)
            self.assertNotIn("fallback_to_emudeck", emulation)
            self.assertEqual(emulation["platform_emulators"], {})

    def test_manager_switch_turns_emulation_off(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = self._app(tmp)
            app.emulibrary.status = lambda: {"available": True, "version": "test"}
            status = app.emulation_status()
            self.assertTrue(status["enabled"])
            self.assertEqual(status["provider"], "emulibrary")
            app.config.update({"emulation": {"enabled": False}})
            status = app.emulation_status()
            self.assertFalse(status["enabled"])
            self.assertEqual(status["provider"], "off")
            self._close(app)

    def test_missing_emulibrary_reports_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = self._app(tmp)
            app.emulibrary.status = lambda: {"available": False, "error": "package missing"}
            status = app.emulation_status()
            self.assertEqual(status["provider"], "unavailable")
            self.assertEqual(status["reason"], "package missing")
            with self.assertRaises(Exception) as caught:
                app.require_provider()
            self.assertIn("package missing", str(caught.exception))
            self._close(app)

    def test_installing_requires_the_library(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = self._app(tmp)
            app.emulibrary.status = lambda: {"available": True, "version": "test"}
            try:
                app.require_provider()
            except Exception as exc:  # noqa: BLE001 - the gate must let it through
                self.fail(f"installing was refused while EmuLibrary is available: {exc}")
            app.config.update({"emulation": {"enabled": False}})
            with self.assertRaises(Exception) as caught:
                app.require_provider()
            self.assertIn("turned off", str(caught.exception))
            self._close(app)

    def test_provider_key_is_not_stored(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = self._app(tmp)
            app._apply_config({"emulation": {"provider": "not-a-provider"}})
            self.assertNotIn("provider", app.config.get()["emulation"])
            self._close(app)

    def test_platform_emulator_choice_is_remembered_and_cleared(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "config.json")
            store = ConfigStore(path)
            store.set_platform_emulator("psx", "retroarch")
            self.assertEqual(ConfigStore(path).get()["emulation"]["platform_emulators"],
                             {"psx": "retroarch"})
            store.set_platform_emulator("psx", "")
            self.assertEqual(ConfigStore(path).get()["emulation"]["platform_emulators"], {})
            self.assertEqual(store.get()["emulation"]["platform_emulators"], {},
                             "clearing the last choice removes the key, not just the value")

    def test_other_emulation_writes_keep_the_choices(self):
        """The enable switch is saved from Settings; it must not forget a platform."""
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "config.json")
            store = ConfigStore(path)
            store.set_platform_emulator("gc", "dolphin")
            store.update({"emulation": {"enabled": False}})
            cfg = ConfigStore(path).get()
            self.assertFalse(cfg["emulation"]["enabled"])
            self.assertEqual(cfg["emulation"]["platform_emulators"], {"gc": "dolphin"})

            store.update({"emulation": {"platform_emulators": {
                "gc": "dolphin", "../escape": "dolphin", "psx": "DuckStation",
            }}})
            self.assertEqual(store.get()["emulation"]["platform_emulators"],
                             {"gc": "dolphin", "psx": "DuckStation"})
            store.update({"emulation": {"platform_emulators": {"psx": "retroarch"}}})
            self.assertEqual(store.get()["emulation"]["platform_emulators"],
                             {"gc": "dolphin", "psx": "retroarch"})
            store.update({"emulation": {"platform_emulators": {"gc": "", "psx": ""}}})
            self.assertEqual(store.get()["emulation"]["platform_emulators"],
                             {"gc": "dolphin", "psx": "retroarch"},
                             "a generic merge cannot remove a key; the dedicated setter does")


class EmuLibraryPlayTests(unittest.TestCase):
    def test_play_uses_emulibrary_launch_plan(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = os.path.join(tmp, "home")
            bin_dir = os.path.join(tmp, "bin")
            os.makedirs(home)
            os.makedirs(bin_dir)
            emulator = os.path.join(bin_dir, "dolphin-emu")
            with open(emulator, "w", encoding="utf-8") as handle:
                handle.write("#!/bin/sh\nexit 0\n")
            os.chmod(emulator, 0o755)
            rom = os.path.join(tmp, "game.gcm")
            with open(rom, "wb") as handle:
                handle.write(b"game")
            env = {
                "ROMARCADE_HOME": os.path.join(tmp, "app"),
                "HOME": home,
                "EMULIBRARY_PATH": "/home/james/Projects/emulibrary",
                "PATH": bin_dir + os.pathsep + os.environ.get("PATH", ""),
            }
            with patch.dict(os.environ, env):
                store = ConfigStore(os.path.join(tmp, "config.json"))
                store.update({"emulation": {"enabled": True}})
                app = App(store)
                app.rom_detail = lambda rom_id, use_cache=True: {
                    "id": rom_id,
                    "name": "Game",
                    "platform_fs_slug": "gc",
                    "mapping": {
                        "platform": "gc", "launcher": "dolphin",
                        "launcher_name": "Dolphin", "launcher_ready": True, "core": "",
                    },
                    "installed": {"path": rom},
                }
                app.emulator_updates.for_emulator = lambda *_args, **_kwargs: None
                result = app._play(1, True)
                self.assertEqual(result["provider"], "emulibrary")
                self.assertEqual(result["command"][0], emulator)
                self.assertEqual(result["command"][-1], rom)
                live = app._play(1, False)
                self.assertTrue(live["launched"])
                self.assertEqual(live["provider"], "emulibrary")
                app.emulibrary.close()
                app.downloads.shutdown()
                app.updates.stop()

class EmuLibraryPlayGateTests(unittest.TestCase):
    """A launch stops at an emulator update once, and only once."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        tmp = self.tmp.name
        home = os.path.join(tmp, "home")
        bin_dir = os.path.join(tmp, "bin")
        os.makedirs(home)
        os.makedirs(bin_dir)
        self.emulator = os.path.join(bin_dir, "dolphin-emu")
        with open(self.emulator, "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\nexit 0\n")
        os.chmod(self.emulator, 0o755)
        self.rom = os.path.join(tmp, "game.gcm")
        with open(self.rom, "wb") as handle:
            handle.write(b"game")
        env = {
            "ROMARCADE_HOME": os.path.join(tmp, "app"),
            "HOME": home,
            "EMULIBRARY_PATH": "/home/james/Projects/emulibrary",
            "PATH": bin_dir + os.pathsep + os.environ.get("PATH", ""),
        }
        patcher = patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.app = App(ConfigStore(os.path.join(tmp, "config.json")))
        self.addCleanup(self.app.downloads.shutdown)
        self.addCleanup(self.app.updates.stop)
        self.addCleanup(self.app.emulibrary.close)
        self.app.rom_detail = lambda rom_id, use_cache=True: {
            "id": rom_id,
            "name": "Game",
            "platform_fs_slug": "gc",
            "mapping": {
                "platform": "gc", "launcher": "dolphin",
                "launcher_name": "Dolphin", "launcher_ready": True, "core": "",
            },
            "installed": {"path": self.rom},
        }
        self.pending = {
            "emulator": "dolphin", "name": "Dolphin", "kind": "flatpak",
            "app_id": "org.DolphinEmu.dolphin-emu", "current_version": "2609b",
            "latest_version": "2610", "can_update": True, "scope": "user",
        }

    def test_a_pending_update_stops_the_launch_with_the_offer(self):
        self.app.emulator_updates.for_emulator = lambda *_args, **_kwargs: dict(self.pending)
        with self.assertRaises(Exception) as caught:
            self.app._play(1, False)
        payload = caught.exception.payload()
        self.assertEqual(caught.exception.status, 409)
        self.assertEqual(payload["needs_emulator_update"]["emulator"], "dolphin")
        self.assertIn("2610", payload["error"])

    def test_play_anyway_launches_the_installed_build(self):
        self.app.emulator_updates.for_emulator = lambda *_args, **_kwargs: dict(self.pending)
        result = self.app._play(1, False, allow_outdated=True)
        self.assertTrue(result["launched"])
        self.assertEqual(result["launcher"], "dolphin")

    def test_a_dry_run_does_not_ask_about_updates(self):
        def refuse(*_args, **_kwargs):
            raise AssertionError("a dry run must not run the update check")

        self.app.emulator_updates.for_emulator = refuse
        result = self.app._play(1, True)
        self.assertTrue(result["dry_run"])


class EmuLibraryIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="rommarcade-emulib-")
        cls._old_path = os.environ.get("EMULIBRARY_PATH")
        candidates = [
            cls._old_path,
            os.path.join(os.path.dirname(ROOT), "emulibrary"),
            "/home/james/Projects/emulibrary",
        ]
        chosen = next((path for path in candidates if path and os.path.isfile(os.path.join(path, "emulibrary", "__init__.py"))), None)
        if not chosen:
            shutil.rmtree(cls.tmp, ignore_errors=True)
            raise unittest.SkipTest("emulibrary checkout is not available for the integration test")
        os.environ["ROMARCADE_HOME"] = os.path.join(cls.tmp, "home")
        os.environ["HOME"] = os.path.join(cls.tmp, "user")
        os.makedirs(os.environ["HOME"], exist_ok=True)
        cls._old_xdg_config_home = pin_xdg_config_home(os.environ["HOME"])
        cls.bindir = os.path.join(cls.tmp, "bin")
        os.makedirs(cls.bindir, exist_ok=True)
        emulator = os.path.join(cls.bindir, "dolphin-emu")
        with open(emulator, "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\nexit 0\n")
        os.chmod(emulator, 0o755)
        cls._old_path_env = os.environ.get("PATH", "")
        os.environ["PATH"] = cls.bindir + os.pathsep + cls._old_path_env
        os.environ["EMULIBRARY_PATH"] = chosen
        cls.store = ConfigStore()
        cls.store.update({"emulation": {"enabled": True}})
        cls.app = App(cls.store)
        cls.httpd = Server(("127.0.0.1", 0), Handler, cls.app)
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.app.emulibrary.close()
        cls.app.downloads.shutdown()
        cls.app.updates.stop()
        if cls._old_path is None:
            os.environ.pop("EMULIBRARY_PATH", None)
        else:
            os.environ["EMULIBRARY_PATH"] = cls._old_path
        os.environ["PATH"] = getattr(cls, "_old_path_env", "")
        restore_xdg_config_home(getattr(cls, "_old_xdg_config_home", None))
        os.environ.pop("ROMARCADE_HOME", None)
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def call(self, path, method="GET", body=None):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.base + path, data=data, method=method,
                                         headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.status, json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read() or b"{}")

    def test_01_status_and_provider(self):
        status, payload = self.call("/api/status")
        self.assertEqual(status, 200)
        emulation = payload["emulation"]
        self.assertEqual(emulation["provider"], "emulibrary")
        self.assertTrue(emulation["emulibrary"]["available"])

    def test_02_emulators_per_platform(self):
        status, payload = self.call("/api/emulation/emulators?platform=nes")
        self.assertEqual(status, 200)
        self.assertGreaterEqual(payload["count"], 1)
        ids = [item["id"] for item in payload["emulators"]]
        self.assertIn("retroarch", ids)
        self.assertTrue(any(item["install_methods"] for item in payload["emulators"]))

    def test_03_bios_saves_configs(self):
        status, bios = self.call("/api/emulation/bios?platform=psx")
        self.assertEqual(status, 200)
        self.assertIn("groups", bios)
        self.assertIn("ready", bios)
        status, saves = self.call("/api/emulation/saves?platform=psx")
        self.assertEqual(status, 200)
        self.assertIn("saves", saves)
        status, configs = self.call("/api/emulation/configs?emulator=dolphin")
        self.assertEqual(status, 200)
        self.assertGreaterEqual(len(configs["items"]), 1)
        self.assertTrue(any(item["name"] for item in configs["items"]))

    def test_04_install_dry_run(self):
        status, payload = self.call("/api/emulation/install", "POST", {
            "emulator": "dolphin", "method": "flatpak", "dry_run": True,
        })
        self.assertIn(status, (200, 202))
        job = payload["job"]
        self.assertIn(job["state"], ("planned", "failed", "succeeded"))
        if job["state"] == "planned":
            self.assertEqual(job["plan"]["method"], "flatpak")

    def test_05_emudeck_routes_are_gone(self):
        status, _ = self.call("/api/emudeck", "GET")
        self.assertEqual(status, 404)
        status, _ = self.call("/api/emudeck/rescan", "POST", {})
        self.assertEqual(status, 404)
        status, _ = self.call("/api/config", "PUT", {"emudeck": {"enabled": True}})
        self.assertEqual(status, 200)
        _, payload = self.call("/api/config")
        self.assertNotIn("emudeck", payload["config"])

    def test_06_layout(self):
        status, payload = self.call("/api/emulation/layout")
        self.assertEqual(status, 200)
        self.assertIn(payload["preset"], ("portable", "romm", "auto", "custom"))
        self.assertIn("roms_root", payload)
        status, updated = self.call("/api/emulation/layout", "PUT", {
            "preset": "romm",
            "root": os.path.join(self.tmp, "RomM"),
            "create": True,
        })
        self.assertEqual(status, 200, updated)
        self.assertEqual(updated["preset"], "romm")
        self.assertEqual(updated["roms_root"], os.path.join(self.tmp, "RomM", "roms"))
        self.assertTrue(os.path.isdir(updated["bios_root"]))

    def test_07_launch_plan(self):
        rom = os.path.join(self.tmp, "game.gcm")
        with open(rom, "wb") as handle:
            handle.write(b"game")
        status, payload = self.call(
            "/api/emulation/launch-plan?platform=gc&emulator=dolphin&rom_path="
            + urllib.parse.quote(rom)
        )
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["available"], payload)
        self.assertEqual(payload["command"][0], os.path.join(self.bindir, "dolphin-emu"))
        self.assertIn("-e", payload["command"])
        self.assertEqual(payload["command"][-1], rom)

    def test_08_retroarch_cores(self):
        status, payload = self.call("/api/emulation/cores?platform=snes&emulator=retroarch")
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["supported"])
        self.assertIn("snes9x", payload["preferred"])
        self.assertIn("installed", payload)
        self.assertIn("core_dirs", payload)

    def test_09_uninstall_refuses_system_managed(self):
        status, payload = self.call("/api/emulation/uninstall", "POST", {
            "emulator": "dolphin", "kind": "native",
        })
        self.assertEqual(status, 409, payload)
        self.assertEqual(payload["code"], "UNINSTALL_SYSTEM_MANAGED")

    def test_10_uninstall_appimage(self):
        applications = os.path.join(os.environ["HOME"], "Applications")
        os.makedirs(applications, exist_ok=True)
        image = os.path.join(applications, "DuckStation.AppImage")
        with open(image, "wb") as handle:
            handle.write(b"fake appimage")
        os.chmod(image, 0o755)
        status, payload = self.call("/api/emulation/emulators?platform=psx")
        self.assertEqual(status, 200, payload)
        self.assertTrue(any(item["id"] == "duckstation" and item["installed"]
                            for item in payload["emulators"]), payload)
        status, result = self.call("/api/emulation/uninstall", "POST", {
            "emulator": "duckstation", "kind": "appimage",
        })
        self.assertEqual(status, 200, result)
        self.assertEqual(result["uninstall"]["kind"], "appimage")
        self.assertFalse(os.path.exists(image))


    def test_11_emulator_update_routes(self):
        payload = {
            "checked_at": "2026-12-02T00:00:00Z",
            "updates": [{"emulator": "retroarch", "name": "RetroArch",
                         "kind": "flatpak", "app_id": "org.libretro.RetroArch",
                         "current_version": "1.22.2", "latest_version": "1.23.0",
                         "can_update": True}],
            "manual": [], "system": [], "count": 1, "supported": True, "error": "",
        }
        self.app.emulator_updates.check = lambda force=False: dict(payload)
        status, data = self.call("/api/emulation/updates?force=1")
        self.assertEqual(status, 200, data)
        self.assertEqual(data["updates"]["count"], 1)
        status, data = self.call("/api/emulation/updates/check", "POST", {})
        self.assertEqual(status, 200, data)
        self.assertIn("updates", data)
        status, data = self.call("/api/emulation/update", "POST", {})
        self.assertEqual(status, 400, data)
        self.app.emulator_updates.update = lambda emulator, app_id="", dry_run=False: {
            "id": "job_1", "state": "queued", "emulator": emulator,
        }
        status, data = self.call("/api/emulation/update", "POST",
                                 {"emulator": "retroarch", "app_id": "org.libretro.RetroArch"})
        self.assertEqual(status, 202, data)
        self.assertEqual(data["job"]["state"], "queued")

    def test_12_platform_emulator_choice(self):
        status, before = self.call("/api/emulation/platform/psx")
        self.assertEqual(status, 200, before)
        self.assertEqual(before["emulator"]["id"], "duckstation")
        ids = [row["id"] for row in before["emulators"]]
        self.assertIn("duckstation", ids)
        self.assertIn("retroarch", ids)

        status, chosen = self.call("/api/emulation/platform/psx/emulator", "POST",
                                   {"emulator": "retroarch"})
        self.assertEqual(status, 200, chosen)
        self.assertEqual(chosen["emulator"], "retroarch")
        self.assertEqual(chosen["emulator_name"], "RetroArch")
        self.assertEqual(chosen["mapping"]["launcher"], "retroarch")
        self.assertEqual(chosen["mapping"]["emulator_choice"], "retroarch")
        self.assertIn("retroarch", [row["id"] for row in chosen["mapping"]["emulators"]])
        self.assertEqual(self.store.get()["emulation"]["platform_emulators"],
                         {"psx": "retroarch"})

        # A later read (the game page resolves its platform the same way) keeps
        # the choice, and the BIOS answer belongs to the chosen emulator.
        status, after = self.call("/api/emulation/platform/psx")
        self.assertEqual(after["emulator"]["id"], "retroarch")
        self.assertEqual(after["emulator_choice"], "retroarch")
        status, bios = self.call("/api/emulation/bios?platform=psx")
        self.assertEqual(status, 200, bios)
        self.assertEqual(bios.get("emulator"), "retroarch")

        status, bad = self.call("/api/emulation/platform/psx/emulator", "POST",
                                {"emulator": "dolphin"})
        self.assertEqual(status, 400, bad)
        self.assertIn("not an emulator", bad["error"])
        status, missing = self.call("/api/emulation/platform/not-a-system/emulator", "POST",
                                    {"emulator": "retroarch"})
        self.assertEqual(status, 404, missing)

        status, cleared = self.call("/api/emulation/platform/psx/emulator", "POST",
                                    {"emulator": ""})
        self.assertEqual(status, 200, cleared)
        self.assertEqual(cleared["emulator"], "duckstation",
                         "clearing the choice returns the library's default")
        self.assertEqual(self.store.get()["emulation"]["platform_emulators"], {})

    def test_13_arcade_families_map_to_their_own_emulator_and_folder(self):
        """RomM 5.5 splits arcade per emulator family; each one must still resolve."""
        mapping = self.app.emulibrary.platform_mapping("mame")
        assert mapping is not None
        self.assertEqual(mapping["platform"], "arcade")
        self.assertEqual(mapping["launcher"], "mame")
        self.assertEqual(mapping["dir"], "mame")
        self.assertTrue(mapping["path"].endswith("/mame"))

        mapping = self.app.emulibrary.platform_mapping("fbneo")
        assert mapping is not None
        self.assertEqual(mapping["platform"], "arcade")
        self.assertEqual(mapping["launcher"], "retroarch",
                         "FBNeo sets need the fbneo core, not MAME")
        self.assertEqual(mapping["dir"], "fbneo")

        mapping = self.app.emulibrary.platform_mapping("naomi")
        assert mapping is not None
        self.assertEqual(mapping["platform"], "naomi")
        self.assertEqual(mapping["launcher"], "flycast")

        self.assertIsNone(self.app.emulibrary.platform_mapping("teknoparrot"),
                          "no Linux emulator owns TeknoParrot sets")

    def test_14_a_remembered_emulator_beats_the_family_default(self):
        mapping = self.app.emulibrary.platform_mapping("fbneo", emulator="mame")
        assert mapping is not None
        self.assertEqual(mapping["launcher"], "mame")

class UnitTests(unittest.TestCase):
    def test_device_pairing_requests_platform_write(self):
        from rommarcade import REQUESTED_SCOPES
        self.assertIn("platforms.write", REQUESTED_SCOPES,
                      "a new pairing has to be able to add a platform")

    def test_normalize_url(self):
        self.assertEqual(normalize_url("192.168.86.30:7676/"), "http://192.168.86.30:7676")
        self.assertEqual(normalize_url("http://x:1/api/"), "http://x:1")
        self.assertEqual(normalize_url("https://romm.example.com/romm/"), "https://romm.example.com/romm")
        with self.assertRaises(config_mod.ConfigError):
            normalize_url("ftp://nope")

    def test_save_name_belongs_to_exactly_one_rom(self):
        self.assertTrue(matches_rom_stem("1942 (Japan, USA).srm", "1942 (Japan, USA)"))
        self.assertTrue(matches_rom_stem("1942 (Japan, USA)", "1942 (Japan, USA)"))
        self.assertTrue(matches_rom_stem("1942 (Japan, USA).state.auto", "1942 (Japan, USA)"))
        self.assertFalse(matches_rom_stem("1942 (Japan, USA) (En,Fr).srm", "1942 (Japan, USA)"),
                         "a differently tagged dump is another ROM's save")
        self.assertFalse(matches_rom_stem("1942 (Japan, USA) 2.srm", "1942 (Japan, USA)"))

    def test_a_patch_beside_a_game_is_not_the_game(self):
        from rommarcade.naming import rom_file, rom_target_name

        rom = {"id": 1, "files": [
            {"id": 1, "file_name": "Game (USA) [Update].zip", "is_top_level": True,
             "category": "update"},
            {"id": 2, "file_name": "Game (USA).zip", "is_top_level": True, "category": "game"},
        ]}
        game = rom_file(rom)
        assert game is not None
        self.assertEqual(game["id"], 2)
        self.assertEqual(rom_target_name(rom), "Game (USA).zip")

    def test_a_hack_or_translation_is_the_game(self):
        from rommarcade.naming import rom_file

        rom = {"id": 2, "files": [
            {"id": 3, "file_name": "Game (USA) [Hack].nes", "is_top_level": True,
             "category": "hack"},
        ]}
        game = rom_file(rom)
        assert game is not None
        self.assertEqual(game["id"], 3,
                         "a hack-only game still has a file to install and play")

    def test_display_lists_from_each_platform(self):
        kscreen = json.dumps({"outputs": [
            {"id": 1, "name": "HDMI-A-1", "connected": True, "enabled": True, "priority": 2,
             "currentModeId": "2", "modes": [{"id": "2", "size": {"width": 1920, "height": 1080}}]},
            {"id": 2, "name": "DP-3", "connected": True, "enabled": True, "priority": 1,
             "currentModeId": "7", "modes": [{"id": "7", "size": {"width": 2560, "height": 1440}}]},
            {"id": 3, "name": "HDMI-A-2", "connected": False, "enabled": False, "priority": 3},
        ]})
        displays = _parse_kscreen(kscreen)
        self.assertEqual([row["name"] for row in displays], ["HDMI-A-1", "DP-3"],
                         "disabled and unplugged outputs are not displays")
        self.assertEqual([row["index"] for row in displays], [0, 1])
        self.assertTrue(displays[1]["primary"], "priority 1 is the primary output")
        self.assertEqual((displays[1]["width"], displays[1]["height"]), (2560, 1440))

        xrandr = ("Monitors: 2\n"
                  " 0: +*DP-3 2560/597x1440/336+1920+0  DP-3\n"
                  " 1: +HDMI-A-1 1920/509x1080/286+0+0  HDMI-A-1\n")
        rows = _parse_xrandr(xrandr)
        self.assertEqual([row["name"] for row in rows], ["DP-3", "HDMI-A-1"])
        self.assertTrue(rows[0]["primary"])
        self.assertEqual(rows[1]["width"], 1920)
        self.assertEqual((rows[0]["x"], rows[0]["y"]), (1920, 0))
        self.assertEqual((rows[1]["x"], rows[1]["y"]), (0, 0))

        windows = "\\\\.\\DISPLAY1|True|0|0|2560|1440\n\\\\.\\DISPLAY2|False|2560|0|1920|1080\n"
        rows = _parse_windows(windows)
        self.assertEqual([row["label"] for row in rows], ["DISPLAY1", "DISPLAY2"])
        self.assertTrue(rows[0]["primary"])
        self.assertEqual(rows[1]["index"], 1)
        self.assertEqual((rows[1]["x"], rows[1]["y"]), (2560, 0))

        wlr = json.dumps([{"name": "eDP-1", "enabled": True, "position": {"x": 40, "y": 12},
                           "modes": [{"width": 1280, "height": 800, "current": True}]}])
        rows = _parse_wlr(wlr)
        self.assertEqual((rows[0]["name"], rows[0]["width"], rows[0]["height"]), ("eDP-1", 1280, 800))
        self.assertEqual((rows[0]["x"], rows[0]["y"]), (40, 12))

    def test_apply_display_asks_the_emulator(self):
        displays = [{"name": "HDMI-A-1", "index": 0, "x": 0, "y": 0, "width": 1920, "height": 1080},
                    {"name": "HDMI-A-2", "index": 1, "x": 1920, "y": 0, "width": 1920, "height": 1080}]
        with tempfile.TemporaryDirectory() as tmp:
            cfg = os.path.join(tmp, "launch-display.cfg")
            command, env = apply_display(["/x/retroarch.sh", "-L", "core.so", "game.srm"],
                                         "HDMI-A-2", cfg, displays)
            self.assertEqual(env, {"SDL_VIDEO_FULLSCREEN_DISPLAY": "1",
                                   "SDL_VIDEO_WINDOW_POS": "1920,0"})
            self.assertEqual(command[-1], f"--appendconfig={cfg}")
            with open(cfg, encoding="utf-8") as handle:
                self.assertEqual(handle.read().strip(), 'video_monitor_index = "1"')

            command, env = apply_display(["/x/cemu.sh", "game.wux"], "HDMI-A-2", cfg, displays)
            self.assertEqual(command, ["/x/cemu.sh", "game.wux"],
                             "an emulator without a monitor argument keeps its own choice")
            self.assertEqual(env["SDL_VIDEO_FULLSCREEN_DISPLAY"], "1")

            command, env = apply_display(["/x/retroarch.sh"], "", cfg, displays)
            self.assertEqual((command, env), (["/x/retroarch.sh"], {}))
            command, env = apply_display(["/x/retroarch.sh"], "GONE-1", cfg, displays)
            self.assertEqual((command, env), (["/x/retroarch.sh"], {}),
                             "an unplugged display changes nothing")

    def test_apply_display_places_ryujinx_window(self):
        displays = [{"name": "HDMI-A-1", "index": 0, "x": 0, "y": 0, "width": 1920, "height": 1080},
                    {"name": "DP-3", "index": 1, "x": 1920, "y": 0, "width": 2560, "height": 1440}]
        with tempfile.TemporaryDirectory() as tmp:
            config_dir = os.path.join(tmp, "config")
            path = os.path.join(config_dir, "Ryujinx", "Config.json")
            os.makedirs(os.path.dirname(path))
            with open(path, "w", encoding="utf-8") as handle:
                json.dump({
                    "version": 73,
                    "start_fullscreen": True,
                    "window_startup": {
                        "window_position_x": 0,
                        "window_position_y": 0,
                        "window_size_width": 1920,
                        "window_size_height": 1080,
                        "window_maximized": False,
                    },
                }, handle)
            previous = os.environ.get("XDG_CONFIG_HOME")
            os.environ["XDG_CONFIG_HOME"] = config_dir
            try:
                cfg = os.path.join(tmp, "launch-display.cfg")
                command, env = apply_display(["/x/Ryujinx.AppImage", "game.nsp"],
                                             "DP-3", cfg, displays, emulator="ryujinx")
            finally:
                if previous is None:
                    os.environ.pop("XDG_CONFIG_HOME", None)
                else:
                    os.environ["XDG_CONFIG_HOME"] = previous
            self.assertEqual(command, ["/x/Ryujinx.AppImage", "game.nsp"],
                             "Ryujinx has no monitor argument to receive")
            self.assertEqual(env["SDL_VIDEO_WINDOW_POS"], "1920,0")
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
            startup = data["window_startup"]
            self.assertTrue(data["start_fullscreen"], "a setting the launch does not own is kept")
            self.assertEqual((startup["window_position_x"], startup["window_position_y"]), (2240, 180),
                             "a 1920x1080 window is centred inside DP-3")
            self.assertEqual((startup["window_size_width"], startup["window_size_height"]), (1920, 1080))

            # A plan (dry run) must not touch the emulator's settings.
            startup["window_position_x"] = 111
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(data, handle)
            os.environ["XDG_CONFIG_HOME"] = config_dir
            try:
                apply_display(["/x/Ryujinx.AppImage", "game.nsp"], "DP-3", cfg, displays,
                              emulator="ryujinx", write=False)
            finally:
                if previous is None:
                    os.environ.pop("XDG_CONFIG_HOME", None)
                else:
                    os.environ["XDG_CONFIG_HOME"] = previous
            with open(path, encoding="utf-8") as handle:
                self.assertEqual(json.load(handle)["window_startup"]["window_position_x"], 111)

    def test_secret_masking(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ConfigStore(os.path.join(tmp, "config.json"))
            store.add_server("http://example.test:1", {"mode": "token", "token": "rmm_secret"})
            masked = store.masked()
            self.assertNotIn("rmm_secret", json.dumps(masked))
            self.assertTrue(masked["servers"][0]["auth"]["has_secret"])

    def test_secret_fields_are_masked_under_any_section_name(self):
        """A rename must not disclose the PIN (#278).

        The mask is keyed on the fields, so the section can be called anything;
        the old rule was "the section named kiosk", which a rename removes.
        """
        from rommarcade import config as config_module

        with tempfile.TemporaryDirectory() as tmp:
            store = ConfigStore(os.path.join(tmp, "config.json"))
            # The section name a rename will use, injected directly: `update`
            # only accepts sections this version knows, which is the next
            # migration step rather than this guard.
            store._data["lock"] = {
                "enabled": True, "pin_hash": "HASH", "pin_salt": "SALT", "pin_set_at": "t",
            }
            masked = store.masked()
            blob = json.dumps(masked)
            self.assertNotIn("HASH", blob)
            self.assertNotIn("SALT", blob)
            self.assertTrue(masked["lock"]["has_pin"])

    def test_a_config_put_cannot_write_the_secret_under_any_section_name(self):
        """The write guard is a field rule too: a renamed section cannot set the PIN."""
        from rommarcade import config as config_module

        cleaned = config_module._sanitize("lock", {"pin_hash": "ATTACKER", "pin_salt": "S"})
        self.assertNotIn("pin_hash", cleaned)
        self.assertNotIn("pin_salt", cleaned)
        with tempfile.TemporaryDirectory() as tmp:
            store = ConfigStore(os.path.join(tmp, "config.json"))
            store.update({"lock": {"pin_hash": "ATTACKER", "pin_salt": "S"}})
            stored = store.get().get("lock") or {}
            # The keys exist from the default; what matters is that the value
            # a browser sent never lands in them.
            self.assertNotEqual(stored.get("pin_hash"), "ATTACKER")
            self.assertNotEqual(stored.get("pin_salt"), "S")

    def test_deeplink(self):
        target = parse_deeplink("rommarcade://open?rom=42&platform=nes&name=1942&play=1")
        self.assertEqual(target["rom"], 42)
        self.assertEqual(target["platform"], "nes")
        self.assertTrue(target["play"])
        with self.assertRaises(Exception):
            parse_deeplink("http://example.com")

    def test_deeplink_platform(self):
        target = parse_deeplink("rommarcade://open?platform=gba&name=Game%20Boy%20Advance")
        self.assertEqual(target["rom"], 0)
        self.assertEqual(target["platform"], "gba")
        self.assertEqual(target["name"], "Game Boy Advance")
        self.assertFalse(target["play"])
        with self.assertRaises(DeepLinkError):
            parse_deeplink("rommarcade://open?name=Nothing")

    def test_deeplink_platform_survives_a_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "deeplink.json")
            DeepLinkQueue(path).push({"rom": 0, "platform": "gba"})
            self.assertEqual(DeepLinkQueue(path).peek()["platform"], "gba")

    def test_a_taken_link_raises_the_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"ROMARCADE_HOME": tmp, "HOME": tmp}):
                app = App(ConfigStore(os.path.join(tmp, "config.json")))
                calls = []
                app.focus_hook = lambda: calls.append("raised")
                app._focus_window()
                self.assertEqual(calls, ["raised"])

                def boom():
                    raise RuntimeError("no display")

                # A window that will not raise must not cost the link.
                app.focus_hook = boom
                app._focus_window()
                app.focus_hook = None
                app._focus_window()
                app.downloads.shutdown()

    def test_deeplink_queue_consumes_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            queue = DeepLinkQueue(os.path.join(tmp, "deeplink.json"))
            queue.push({"rom": 1})
            self.assertEqual(queue.take(), {"rom": 1})
            self.assertIsNone(queue.take())

    def test_game_filter(self):
        self.assertTrue(_is_game_rom({"platform_fs_slug": "nes", "files": [{"file_name": "1942.zip", "is_top_level": True}]}))
        self.assertFalse(_is_game_rom({"platform_fs_slug": "emulators", "files": [{"file_name": "azahar.sh", "is_top_level": True}]}))
        self.assertFalse(_is_game_rom({"platform_fs_slug": "nes", "files": []}))
        self.assertFalse(_is_game_rom({"platform_fs_slug": "xbox360", "files": [{"file_name": "xenia.sh", "is_top_level": True}]}))
        self.assertFalse(_is_game_rom({"platform_fs_slug": "xbox360", "files": [{"file_name": "LICENSE", "is_top_level": True}]}))
        self.assertFalse(_is_game_rom({"platform_fs_slug": "xbox360", "files": [{"file_name": "0b0a5c5c", "is_top_level": False}]}))

    def test_platform_config_dirs(self):
        with patch.dict(os.environ, {"ROMARCADE_HOME": ""}):
            with patch("rommarcade.config.sys.platform", "darwin"):
                self.assertTrue(config_mod.config_dir().endswith("Library/Application Support/RomMArcade"))
                self.assertTrue(config_mod.data_dir().endswith("Library/Application Support/RomMArcade"))
            with patch("rommarcade.config.sys.platform", "win32"), patch.dict(
                os.environ,
                {"APPDATA": "C:/Users/test/AppData/Roaming", "LOCALAPPDATA": "C:/Users/test/AppData/Local"},
            ):
                self.assertTrue(config_mod.config_dir().endswith("AppData/Roaming/RomMArcade"))
                self.assertTrue(config_mod.data_dir().endswith("AppData/Local/RomMArcade"))

    def test_single_archive_game_is_a_folder(self):
        jsrf = {
            "id": 260,
            "name": "Jet Set Radio Future",
            "has_multiple_files": False,
            "files": [
                {"file_name": "default.xbe", "is_top_level": False},
                {"file_name": "s_set_01a.adx", "is_top_level": False},
            ],
        }
        self.assertTrue(is_multi_file(jsrf), "an archive of many files is a tree even when RomM says otherwise")
        self.assertEqual(rom_target_name(jsrf), "Jet Set Radio Future")
        single = {
            "id": 180,
            "has_multiple_files": False,
            "files": [{"file_name": "1942 (Japan, USA).zip", "is_top_level": True}],
        }
        self.assertFalse(is_multi_file(single))
        self.assertEqual(rom_target_name(single), "1942 (Japan, USA).zip")

    def test_save_files_are_not_games(self):
        srm = {
            "platform_fs_slug": "n64",
            "files": [{"file_name": "Super Mario 64 (USA).srm", "is_top_level": True}],
        }
        self.assertFalse(_is_game_rom(srm))
        rom = {
            "platform_fs_slug": "n64",
            "files": [{"file_name": "Super Mario 64 (USA).7z", "is_top_level": True}],
        }
        self.assertTrue(_is_game_rom(rom))

    def test_sibling_collapse_is_stem_aware(self):
        twisted_chd = {
            "id": 192, "name": "Twisted Metal: Black", "fs_size_bytes": 3405164262,
            "files": [{"file_name": "SCUS-97101 (1.00).chd", "is_top_level": True}],
            "sibling_roms": [{"id": 565}],
        }
        twisted_zip = {
            "id": 565, "name": "Twisted Metal: Black", "fs_size_bytes": 2933733719,
            "files": [{"file_name": "Twisted Metal_ Black.zip", "is_top_level": True}],
            "sibling_roms": [{"id": 192}],
        }
        out = collapse_sibling_roms([twisted_chd, twisted_zip])
        visible = [rom for rom in out if not rom.get("hidden_sibling")]
        self.assertEqual([rom["id"] for rom in visible], [192], "the .chd is the representative")
        self.assertEqual(visible[0]["version_count"], 2)
        self.assertEqual({entry["id"] for entry in visible[0]["versions"]}, {192, 565})
        hidden = [rom for rom in out if rom.get("hidden_sibling")][0]
        self.assertEqual(hidden["id"], 565)
        self.assertEqual(hidden["version_of"], 192)
        self.assertEqual(hidden["version_count"], 2, "the hidden page still offers the picker")

        allstars = {
            "id": 210, "name": "Super Mario RPG: Legend of the Seven Stars",
            "files": [{"file_name": "Super Mario All-Stars (USA).zip", "is_top_level": True}],
            "sibling_roms": [{"id": 212}],
        }
        rpg = {
            "id": 212, "name": "Super Mario RPG: Legend of the Seven Stars",
            "files": [{"file_name": "Super Mario RPG - Legend of the Seven Stars (USA).zip", "is_top_level": True}],
            "sibling_roms": [{"id": 210}],
        }
        pokemon_3ds = {
            "id": 493, "name": "Pokémon X",
            "files": [{"file_name": "Pokemon X (USA) (En,Ja,Fr,De,Es,It,Ko) Decrypted.3ds", "is_top_level": True}],
            "sibling_roms": [{"id": 497}],
        }
        pokemon_zip = {
            "id": 497, "name": "Pokémon X",
            "files": [{"file_name": "Pokemon X (USA) (EnJaFrDeEsItKo).7z", "is_top_level": True}],
            "sibling_roms": [{"id": 493}],
        }
        out = collapse_sibling_roms([pokemon_3ds, pokemon_zip])
        visible = [rom for rom in out if not rom.get("hidden_sibling")]
        self.assertEqual([rom["id"] for rom in visible], [493], "region tags do not defeat the stem match")
        self.assertEqual(visible[0]["version_count"], 2)

        out = collapse_sibling_roms([allstars, rpg])
        self.assertEqual(
            sorted(rom["id"] for rom in out if not rom.get("hidden_sibling")),
            [210, 212],
            "a bad IGDB match must not hide a different game",
        )
class IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="rommarcade-test-")
        cls.fake = ThreadingHTTPServer(("127.0.0.1", 0), FakeRomM)
        cls.fake_port = cls.fake.server_address[1]
        threading.Thread(target=cls.fake.serve_forever, daemon=True).start()

        os.environ["ROMARCADE_HOME"] = os.path.join(cls.tmp, "home")
        os.environ["HOME"] = os.path.join(cls.tmp, "user")
        cls._old_xdg_config_home = pin_xdg_config_home(os.environ["HOME"])
        for cores in (".var/app/org.libretro.RetroArch/config/retroarch/cores",
                      ".config/retroarch/cores"):
            folder = os.path.join(os.environ["HOME"], *cores.split("/"))
            os.makedirs(folder, exist_ok=True)
            open(os.path.join(folder, "mesen_libretro.so"), "w").close()

        cls.emu = os.path.join(cls.tmp, "Emulation")
        for sub in ("roms/nes", "roms/switch", "bios", "saves"):
            os.makedirs(os.path.join(cls.emu, sub), exist_ok=True)
        # EmuLibrary detects an emulator as installed when its binary is on
        # PATH; the fake records the argv a launch handed it.
        cls.bindir = os.path.join(cls.tmp, "bin")
        os.makedirs(cls.bindir, exist_ok=True)
        cls._old_path = os.environ.get("PATH", "")
        os.environ["PATH"] = cls.bindir + os.pathsep + cls._old_path
        launcher = os.path.join(cls.bindir, "retroarch")
        cls.args_file = os.path.join(cls.tmp, "launcher-args.txt")
        with open(launcher, "w") as handle:
            handle.write(f"#!/bin/sh\nprintf '%s\\n' \"$@\" > {cls.args_file}\n")
        os.chmod(launcher, 0o755)

        cls.store = ConfigStore()
        cls.store.add_server(f"http://127.0.0.1:{cls.fake_port}", {"mode": "token", "token": TOKEN})
        cls.store.update({"emulation": {"enabled": True}})
        cls.app = App(cls.store)
        try:
            cls.app.emulibrary.set_layout({
                "preset": "custom",
                "root": cls.emu,
                "roms_root": os.path.join(cls.emu, "roms"),
                "bios_root": os.path.join(cls.emu, "bios"),
                "saves_root": os.path.join(cls.emu, "saves"),
                "states_root": os.path.join(cls.emu, "saves", "states"),
                "tools_root": os.path.join(cls.emu, "tools"),
            }, create=True)
            cls.app.emulibrary.refresh()
        except EmuLibraryUnavailable as exc:
            # A contributor who has not installed the package gets one sentence
            # saying how to fix it, rather than twenty-two rows of traceback from
            # tests that cannot run.  This is the same skip the class above takes
            # for a missing checkout; CI installs the package (`pip install -e .`
            # resolves the git dependency), so it never skips there.
            cls.fake.shutdown()
            shutil.rmtree(cls.tmp, ignore_errors=True)
            raise unittest.SkipTest(
                "emulibrary is not installed for the integration test: "
                f"run `pip install -e .` in the repo root ({exc})"
            ) from None
        # Precondition, asserted after the refresh so it fails once here rather
        # than as twenty unrelated downstream failures. The resolver caches the
        # environment-derived paths (EnvironmentCache) and only set_layout /
        # refresh replace them, so a fixture whose HOME was overridden after the
        # first resolve sees a tree it never wrote to - which is the shape of
        # every CI failure in this file (platform_mapping('nes') -> core '').
        cores = cls.app.emulibrary.cores("nes")
        if not cores.get("installed"):
            # Say where the resolver looked, not just that it found nothing:
            # "cores present in the fixture but installed: []" means it resolved
            # a different HOME, "dir empty" means the fixture never wrote them.
            home = os.environ.get("HOME", "")
            seen = {}
            for rel in (".var/app/org.libretro.RetroArch/config/retroarch/cores",
                        ".config/retroarch/cores"):
                folder = os.path.join(home, *rel.split("/"))
                seen[rel] = sorted(os.listdir(folder)) if os.path.isdir(folder) else "<missing>"
            raise AssertionError(
                f"fixture precondition: no nes core detected. HOME={home} "
                f"XDG_CONFIG_HOME={os.environ.get('XDG_CONFIG_HOME', '')} "
                f"PATH0={os.environ.get('PATH', '').split(os.pathsep)[0]} "
                f"fixture_dirs={seen} cores={cores}"
            )
        assert (cls.app.emulibrary.platform_mapping("nes") or {}).get("core"), \
            "fixture precondition: platform_mapping('nes') has no core"
        # The update gate must not depend on the host's flatpak inventory.
        cls.app.emulator_updates.for_emulator = lambda *_args, **_kwargs: None
        cls.httpd = Server(("127.0.0.1", 0), Handler, cls.app)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.app.downloads.shutdown()
        cls.app.emulibrary.close()
        cls.app.updates.stop()
        os.environ["PATH"] = cls._old_path
        cls.fake.shutdown()
        cls.fake.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)
        restore_xdg_config_home(getattr(cls, "_old_xdg_config_home", None))
        os.environ.pop("ROMARCADE_HOME", None)

    def call(self, path, method="GET", body=None):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.base + path, data=data, method=method,
                                         headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                return response.status, json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read() or b"{}")

    def test_01_status(self):
        status, payload = self.call("/api/status")
        self.assertEqual(status, 200)
        self.assertTrue(payload["configured"])
        self.assertTrue(payload["server"]["reachable"])
        self.assertEqual(payload["server"]["user"]["username"], "james")
        self.assertNotIn("emudeck", payload)
        self.assertEqual(payload["emulation"]["provider"], "emulibrary")

    def test_01b_window_fullscreen_needs_a_shell(self):
        """`serve` has no window, and says so instead of pretending."""
        status, payload = self.call("/api/window/fullscreen", "POST", {})
        self.assertEqual(status, 409)
        self.assertIn("browser", payload["error"])

    def test_01c_window_fullscreen_asks_the_shell(self):
        """The route is a thin wire to whatever the desktop shell registered."""
        calls = []

        def control(action=None, fullscreen=None):
            self.assertEqual(action, "fullscreen")
            calls.append(fullscreen)
            state = {"fullscreen": True} if fullscreen is None else {"fullscreen": bool(fullscreen)}
            return {**state, "supported": True}

        self.app.window_control = control
        self.addCleanup(lambda: setattr(self.app, "window_control", None))
        status, payload = self.call("/api/window/fullscreen", "POST", {})
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["fullscreen"], True)
        self.assertEqual(calls, [None])                      # no argument = toggle
        status, payload = self.call("/api/window/fullscreen", "POST", {"fullscreen": False})
        self.assertEqual(status, 200, payload)
        self.assertFalse(payload["fullscreen"])
        self.assertEqual(calls, [None, False])               # an explicit state passes through

    def test_02_platforms_mapping(self):
        status, payload = self.call("/api/platforms")
        self.assertEqual(status, 200)
        by = {p["fs_slug"]: p for p in payload["platforms"]}
        self.assertEqual(by["nes"]["local"]["dir"], "nes")
        self.assertEqual(by["nes"]["local"]["launcher"], "retroarch")
        self.assertEqual(by["nes"]["local"]["core"], "mesen")
        self.assertTrue(by["nes"]["local"]["exists"])
        self.assertTrue(by["nes"]["local"]["launcher_ready"])
        # RetroArch is installed and its platform core is on disk: the provider
        # says the launch can start, not just that the app exists.
        self.assertTrue(by["nes"]["local"]["core_ready"])
        self.assertTrue(by["nes"]["local"]["core_required"])
        self.assertEqual(by["nes"]["local"]["core_missing"], [])
        self.assertEqual(by["nes"]["local"]["launcher_url"], "https://www.retroarch.com/")
        self.assertTrue(by["nes"]["logo_url"].startswith("/api/platform-logo/"))

    def test_02b_platform_without_games_stays_listed(self):
        """The Platforms page's empty filter needs RomM's zero-ROM rows.

        RomM keeps a platform row before its first game arrives (or after the
        last one goes); the API must not drop it, or there is nowhere to open
        the platform and upload that first file.
        """
        status, payload = self.call("/api/platforms")
        self.assertEqual(status, 200)
        dreamcast = {p["fs_slug"]: p for p in payload["platforms"]}["dreamcast"]
        self.assertEqual(dreamcast["game_count"], 0)
        self.assertEqual(dreamcast["rom_count"], 0)
        self.assertTrue(dreamcast["is_game_platform"])
        self.assertEqual(dreamcast["id"], 28)

    def test_02c_platform_icons(self):
        with urllib.request.urlopen(self.base + "/api/platform-icon/nes", timeout=10) as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(response.headers.get("Content-Type"), "image/svg+xml")
            self.assertIn(b"<svg", response.read())
        with urllib.request.urlopen(self.base + "/api/platform-icon/not-a-platform", timeout=10) as response:
            self.assertEqual(response.status, 200)
            self.assertIn(b"<svg", response.read())
        cache = os.path.join(os.environ["ROMARCADE_HOME"], "cache", "platform-icons")
        cached = [name for _, _, files in os.walk(cache) for name in files]
        self.assertTrue(any(name.endswith("nes--none.img") for name in cached), cached)

    def test_02c_save_state_preference_persists(self):
        status, payload = self.call("/api/config", "PUT", {"save_sync": {"states_enabled": False}})
        self.assertEqual(status, 200, payload)
        self.assertFalse(payload["config"]["save_sync"]["states_enabled"])
        status, payload = self.call("/api/config", "PUT", {"save_sync": {"states_enabled": True}})
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["config"]["save_sync"]["states_enabled"])

    def _forget_added_platform(self):
        FakeRomM.platform_added[:] = []
        FakeRomM.platform_add_requests[:] = []
        FakeRomM.platform_named[:] = []
        FakeRomM.platform_forbidden = False
        FakeRomM.platform_missing = False
        FakeRomM.platform_name_forbidden = False
        self.app._cache_clear()

    def test_02d_platform_catalogue_leaves_out_used_platforms(self):
        status, payload = self.call("/api/platforms/supported")
        self.assertEqual(status, 200, payload)
        by = {p["fs_slug"]: p for p in payload["platforms"]}
        self.assertNotIn("nes", by, "a platform already in the library is not offered again")
        self.assertEqual(by["snes"]["display_name"], "Super Nintendo Entertainment System")
        self.assertEqual(by["snes"]["family_name"], "Nintendo")
        self.assertEqual(payload["supported"], 4)
        self.assertEqual(payload["available"], 3)
        self.assertEqual([p["fs_slug"] for p in payload["platforms"]], ["n64", "psx", "snes"])

    def test_02e_add_supported_platform_creates_it(self):
        FakeRomM.platform_added[:] = []
        FakeRomM.platform_add_requests[:] = []
        self.addCleanup(self._forget_added_platform)
        status, payload = self.call("/api/platforms", "POST", {"fs_slug": "snes"})
        self.assertEqual(status, 201, payload)
        self.assertEqual(payload["platform"]["fs_slug"], "snes")
        self.assertEqual(payload["platform"]["id"], 90)
        self.assertEqual(payload["warning"], "")
        self.assertEqual(FakeRomM.platform_add_requests, [{"fs_slug": "snes"}])
        status, after = self.call("/api/platforms")
        self.assertEqual(status, 200)
        self.assertIn("snes", {p["fs_slug"] for p in after["platforms"]})

    def test_02f_add_custom_platform_keeps_its_display_name(self):
        FakeRomM.platform_added[:] = []
        FakeRomM.platform_named[:] = []
        self.addCleanup(self._forget_added_platform)
        status, payload = self.call("/api/platforms", "POST", {
            "fs_slug": "homebrew-test", "custom_name": "Homebrew Test",
        })
        self.assertEqual(status, 201, payload)
        self.assertEqual(payload["platform"]["fs_slug"], "homebrew-test")
        self.assertEqual(payload["platform"]["custom_name"], "Homebrew Test")
        self.assertEqual(payload["platform"]["display_name"], "Homebrew Test")
        self.assertEqual(FakeRomM.platform_named,
                         [{"id": 90, "body": {"custom_name": "Homebrew Test"}}])

    def test_02f1_add_custom_platform_reports_a_name_that_did_not_stick(self):
        FakeRomM.platform_added[:] = []
        self.addCleanup(self._forget_added_platform)
        FakeRomM.platform_name_forbidden = True
        status, payload = self.call("/api/platforms", "POST", {
            "fs_slug": "homebrew-two", "custom_name": "Homebrew Two",
        })
        self.assertEqual(status, 201, payload)
        self.assertEqual(payload["platform"]["fs_slug"], "homebrew-two")
        self.assertIn("display name", payload["warning"])

    def test_02g_add_platform_refuses_bad_folder_names(self):
        self.addCleanup(self._forget_added_platform)
        for slug in ("My Platform", "homebrew_test", "../escape", "homebrew-", "-homebrew", "a--b"):
            status, payload = self.call("/api/platforms", "POST", {"fs_slug": slug})
            self.assertEqual(status, 400, (slug, payload))
            self.assertIn("lowercase letters", payload["error"])
        status, payload = self.call("/api/platforms", "POST", {"fs_slug": "nes"})
        self.assertEqual(status, 409, payload)
        self.assertIn("already has", payload["error"])
        status, payload = self.call("/api/platforms", "POST", {"fs_slug": "emulators"})
        self.assertEqual(status, 400, payload)
        self.assertIn("reserved", payload["error"])

    def test_02h_add_platform_explains_a_missing_scope(self):
        self.addCleanup(self._forget_added_platform)
        FakeRomM.platform_forbidden = True
        status, payload = self.call("/api/platforms", "POST", {"fs_slug": "snes"})
        self.assertEqual(status, 403, payload)
        self.assertIn("platforms.write", payload["error"])

    def test_02i_platform_catalogue_needs_romm_54(self):
        self.addCleanup(self._forget_added_platform)
        FakeRomM.platform_missing = True
        status, payload = self.call("/api/platforms/supported")
        self.assertEqual(status, 409, payload)
        self.assertIn("5.4", payload["error"])

    def test_02j_platform_emulator_choice_updates_the_game_mapping(self):
        """A remembered emulator outranks the library's installed-build default."""
        status, payload = self.call("/api/platforms")
        self.assertEqual(status, 200)
        dc = next(p for p in payload["platforms"] if p["fs_slug"] == "dreamcast")
        self.assertEqual(dc["local"]["launcher"], "retroarch",
                         "with no choice, EmuLibrary prefers the installed emulator")
        self.assertEqual(dc["local"]["emulator_choice"], "")
        self.assertEqual({row["id"] for row in dc["local"]["emulators"]},
                         {"flycast", "retroarch"})
        self.assertTrue(next(row for row in dc["local"]["emulators"]
                             if row["id"] == "retroarch")["installed"])
        self.assertFalse(next(row for row in dc["local"]["emulators"]
                              if row["id"] == "flycast")["installed"])

        status, chosen = self.call("/api/emulation/platform/dreamcast/emulator", "POST",
                                   {"emulator": "flycast"})
        self.assertEqual(status, 200, chosen)
        self.assertEqual(chosen["emulator"], "flycast")
        self.assertFalse(chosen["emulator_installed"],
                         "a person may pick it before installing it")
        self.assertEqual(self.app.config.get()["emulation"]["platform_emulators"],
                         {"dreamcast": "flycast"})

        status, payload = self.call("/api/platforms")
        dc = next(p for p in payload["platforms"] if p["fs_slug"] == "dreamcast")
        self.assertEqual(dc["local"]["launcher"], "flycast")
        self.assertEqual(dc["local"]["launcher_ready"], False)
        self.assertEqual(dc["local"]["emulator_choice"], "flycast")

        # The game page copies the platform's mapping: the same field the Play
        # button and the RetroAchievements gate read.
        rom = self.app.enrich_rom({
            "id": 999, "name": "Sonic Adventure", "platform_id": 28,
            "platform_slug": "dreamcast", "platform_fs_slug": "dreamcast",
            "platform_display_name": "Sega Dreamcast",
            "files": [{"file_name": "Sonic Adventure.gdi", "is_top_level": True}],
        }, detail=True)
        self.assertEqual(rom["mapping"]["launcher"], "flycast")
        self.assertEqual(rom["mapping"]["emulator_choice"], "flycast")
        self.assertEqual({row["id"] for row in rom["mapping"]["emulators"]},
                         {"flycast", "retroarch"})

        status, cleared = self.call("/api/emulation/platform/dreamcast/emulator", "POST",
                                    {"emulator": ""})
        self.assertEqual(status, 200, cleared)
        self.assertEqual(cleared["emulator"], "retroarch")
        self.assertEqual(self.app.config.get()["emulation"]["platform_emulators"], {})

    def test_03_cover_proxy(self):
        request = urllib.request.Request(self.base + "/api/cover/180?size=small")
        with urllib.request.urlopen(request, timeout=10) as response:
            self.assertEqual(response.status, 200)
            self.assertTrue(response.read().startswith(b"\x89PNG"))

    def test_04_roms(self):
        status, payload = self.call("/api/roms?limit=10")
        self.assertEqual(status, 200)
        self.assertEqual(payload["total"], 2)
        rom = [r for r in payload["items"] if r["id"] == 180][0]
        self.assertEqual(rom["platform_fs_slug"], "nes")
        self.assertTrue(rom["mapping"]["exists"])
        self.assertTrue(rom["mapping"]["launcher_ready"])
        self.assertEqual(rom["mapping"]["launcher_url"], "https://www.retroarch.com/")
        self.assertEqual(rom["mapping"]["bios_missing"], [])

    def test_05_install_and_download(self):
        # A folder the layout predicts but the disk does not have yet must not
        # hide the install: the catalogue target is used and the install creates it.
        os.rmdir(os.path.join(self.emu, "roms", "nes"))
        self.app.emulibrary.refresh()
        self.app._cache_clear()
        _, platforms = self.call("/api/platforms")
        nes = next(p for p in platforms["platforms"] if p["fs_slug"] == "nes")
        self.assertEqual(nes["local"]["dir"], "nes")
        self.assertEqual(nes["local"]["path"], os.path.join(self.emu, "roms", "nes"))
        cached_platforms = self.app._cache_get("platforms", 90)
        _, detail = self.call("/api/roms/180")
        self.assertEqual(
            detail["rom"]["target"],
            os.path.join(self.emu, "roms", "nes", "1942 (Japan, USA).zip"),
        )
        status, payload = self.call("/api/install", "POST", {"rom_id": 180})
        self.assertEqual(status, 200, payload)
        deadline = time.time() + 15
        job = None
        while time.time() < deadline:
            _, downloads = self.call("/api/downloads")
            job = [j for j in downloads["downloads"] if j["rom_id"] == 180][0]
            if job["status"] in ("done", "error"):
                break
            time.sleep(0.1)
        self.assertEqual(job["status"], "done", job)
        target = os.path.join(self.emu, "roms/nes/1942 (Japan, USA).zip")
        self.assertTrue(os.path.isdir(os.path.join(self.emu, "roms", "nes")))
        self.assertTrue(os.path.exists(target))
        self.assertEqual(open(target, "rb").read(), b"NES-ROM-DATA")
        # The platform list is cached for 90 s; a finished install must not
        # leave the "created on install" banner up until the app restarts.
        _, after = self.call("/api/platforms")
        after_nes = next(p for p in after["platforms"] if p["fs_slug"] == "nes")
        self.assertTrue(after_nes["local"]["exists"])
        self.assertEqual(after_nes["local"]["installed_count"], 1)
        # Patched in place: rebuilding the platform list is the slow path that
        # used to keep the game page's buttons stale after the job finished.
        self.assertIs(self.app._cache_get("platforms", 90), cached_platforms)
        _, after_detail = self.call("/api/roms/180")
        self.assertTrue(after_detail["rom"]["mapping"]["exists"])
        _, installs = self.call("/api/installs")
        self.assertTrue(any(i["rom_id"] == 180 for i in installs["installs"]))
        _, detail = self.call("/api/roms/180")
        self.assertIsNotNone(detail["rom"]["installed"])

    def test_06_play_dry_run_and_spawn(self):
        status, payload = self.call("/api/play", "POST", {"rom_id": 180, "dry_run": True})
        self.assertEqual(status, 200, payload)
        self.assertIn("-L", payload["command"])
        self.assertTrue(any("mesen" in part for part in payload["command"]))
        status, payload = self.call("/api/play", "POST", {"rom_id": 180})
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["launched"])
        _, detail = self.call("/api/roms/180")
        mapping = detail["rom"]["mapping"]
        self.assertEqual(mapping.get("emulator_choice"), "")
        self.assertEqual(mapping.get("launcher"), payload.get("launcher"),
                         "the game page names the emulator the play endpoint launches")
        self.assertTrue(mapping.get("launcher_name"))
        deadline = time.time() + 5
        while time.time() < deadline and not os.path.exists(self.args_file):
            time.sleep(0.05)
        self.assertTrue(os.path.exists(self.args_file))
        args = open(self.args_file).read().splitlines()
        self.assertEqual(args[-1], os.path.join(self.emu, "roms/nes/1942 (Japan, USA).zip"))
        self.assertIn("-L", args)
        # Fullscreen is on by default, and its flag goes right after the launcher
        # rather than in front of the ROM.
        self.assertEqual(args[0], "--fullscreen")
        self.assertLess(args.index("--fullscreen"), args.index("-L"))

    def test_06b_chosen_display_reaches_the_launch(self):
        status, payload = self.call("/api/config", "PUT", {"launch": {"display": "HDMI-A-2"}})
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["config"]["launch"]["display"], "HDMI-A-2")
        _, displays = self.call("/api/displays")
        self.assertIn("displays", displays)
        self.assertEqual(displays["current"], "HDMI-A-2")
        fake = [{"name": "HDMI-A-1", "index": 0}, {"name": "HDMI-A-2", "index": 1}]
        with patch("rommarcade.launching.list_displays", return_value={"source": "test", "displays": fake}):
            status, payload = self.call("/api/play", "POST", {"rom_id": 180, "dry_run": True})
        self.assertEqual(status, 200, payload)
        self.assertTrue(any(part.startswith("--appendconfig=") for part in payload["command"]),
                        "RetroArch is handed the monitor index")
        cfg = os.path.join(os.environ["ROMARCADE_HOME"], "launch-display.cfg")
        with open(cfg, encoding="utf-8") as handle:
            self.assertEqual(handle.read().strip(), 'video_monitor_index = "1"')
        self.call("/api/config", "PUT", {"launch": {"display": ""}})

    def test_07_multifile_zip(self):
        status, payload = self.call("/api/install", "POST", {"rom_id": 181})
        self.assertEqual(status, 200, payload)
        deadline = time.time() + 15
        target = os.path.join(self.emu, "roms/switch/Astral Chain")
        while time.time() < deadline:
            _, downloads = self.call("/api/downloads")
            job = [j for j in downloads["downloads"] if j["rom_id"] == 181][0]
            if job["status"] in ("done", "error"):
                break
            time.sleep(0.1)
        self.assertEqual(job["status"], "done", job)
        self.assertTrue(os.path.isdir(target))
        self.assertEqual(sorted(os.listdir(target)), ["Game [0100].nsp", "Game [0101].nsp"])

    def test_08_bios(self):
        status, payload = self.call("/api/bios", "POST", {"platform_id": 13})
        self.assertEqual(status, 200, payload)
        deadline = time.time() + 15
        target = os.path.join(self.emu, "bios/nes/bios.bin")
        while time.time() < deadline and not os.path.exists(target):
            time.sleep(0.1)
        self.assertTrue(os.path.exists(target))
        self.assertEqual(open(target, "rb").read(), b"BIOS")

    def test_08b_firmware_upload_and_delete(self):
        import base64
        FakeRomM.firmware_uploads = []
        FakeRomM.firmware_deleted = []
        content = base64.b64encode(b"BIOSDATA").decode()
        status, payload = self.call("/api/firmware/upload", "POST", {
            "platform_id": 13, "file_name": "bios.bin", "content": content,
        })
        self.assertEqual(status, 200, payload)
        self.assertEqual(len(FakeRomM.firmware_uploads), 1)
        upload = FakeRomM.firmware_uploads[0]
        self.assertEqual(upload["query"].get("platform_id"), ["13"])
        self.assertIn(b"BIOSDATA", upload["raw"])
        self.assertIn(b'filename="bios.bin"', upload["raw"])
        status, payload = self.call("/api/firmware/900/delete", "POST", {})
        self.assertEqual(status, 200, payload)
        self.assertEqual(FakeRomM.firmware_deleted[-1], {"firmware": [900], "delete_from_fs": [900]})

    def test_08c_local_bios_list_and_delete(self):
        status, payload = self.call("/api/bios/local/13")
        self.assertEqual(status, 200, payload)
        names = [f["name"] for f in payload["files"]]
        self.assertIn("bios.bin", names)
        status, payload = self.call("/api/bios/local/delete", "POST", {"platform_id": 13, "name": "bios.bin"})
        self.assertEqual(status, 200, payload)
        self.assertNotIn("bios.bin", [f["name"] for f in payload["files"]])

    def test_08d_upload_local_bios_file(self):
        FakeRomM.firmware_uploads = []
        path = os.path.join(self.emu, "bios/nes/extra.bin")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(b"LOCALBIOS")
        status, payload = self.call("/api/bios/local/upload", "POST", {
            "platform_id": 13, "name": "extra.bin",
        })
        self.assertEqual(status, 200, payload)
        self.assertEqual(len(FakeRomM.firmware_uploads), 1)
        raw = FakeRomM.firmware_uploads[0]["raw"]
        self.assertIn(b"LOCALBIOS", raw)
        self.assertIn(b'filename="extra.bin"', raw)
        self.assertIn("extra.bin", [f["name"] for f in payload["local"]["files"]])
        os.unlink(path)

    def test_08e_local_bios_upload_rejects_a_path(self):
        status, payload = self.call("/api/bios/local/upload", "POST", {
            "platform_id": 13, "name": "../outside.bin",
        })
        self.assertEqual(status, 400, payload)
        status, payload = self.call("/api/bios/local/upload", "POST", {
            "platform_id": 13, "name": "outside.bin", "path": "/etc/passwd",
        })
        self.assertEqual(status, 400, payload)

    def test_09_deeplink_http(self):
        status, payload = self.call("/api/deeplink", "POST", {"url": "rommarcade://open?rom=180&play=1"})
        self.assertEqual(status, 200)
        self.assertEqual(payload["target"]["rom"], 180)
        _, payload = self.call("/api/deeplink")
        self.assertEqual(payload["target"]["rom"], 180)
        _, payload = self.call("/api/deeplink")
        self.assertIsNone(payload["target"])

    def test_09b_deeplink_platform_http(self):
        status, payload = self.call(
            "/api/deeplink",
            "POST",
            {"url": "rommarcade://open?platform=gba&name=Game%20Boy%20Advance"},
        )
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["target"]["rom"], 0)
        self.assertEqual(payload["target"]["platform"], "gba")
        self.assertEqual(payload["target"]["name"], "Game Boy Advance")
        _, payload = self.call("/api/deeplink")
        self.assertEqual(payload["target"]["platform"], "gba")
        _, payload = self.call("/api/deeplink")
        self.assertIsNone(payload["target"])

    def test_09c_deeplink_take_raises_the_window(self):
        raised = []
        self.app.focus_hook = lambda: raised.append("raised")
        try:
            self.call(
                "/api/deeplink",
                "POST",
                {"url": "rommarcade://open?platform=gba&name=Game%20Boy%20Advance"},
            )
            _, payload = self.call("/api/deeplink")
            self.assertEqual(payload["target"]["platform"], "gba")
            self.assertEqual(raised, ["raised"])

            # An empty queue is not a press: nothing to bring forward.
            _, payload = self.call("/api/deeplink")
            self.assertIsNone(payload["target"])
            self.assertEqual(raised, ["raised"])
        finally:
            self.app.focus_hook = None

    def test_10_pairing(self):
        status, payload = self.call("/api/config/pair/start", "POST", {"url": self.base.replace(str(self.port), str(self.fake_port))})
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["user_code"], "ABCD-1234")
        FakeRomM.approved = False
        _, pending = self.call("/api/config/pair/poll", "POST", {"device_code": payload["device_code"]})
        self.assertEqual(pending["status"], "pending")
        FakeRomM.approved = True
        _, approved = self.call("/api/config/pair/poll", "POST", {"device_code": payload["device_code"]})
        self.assertEqual(approved["status"], "approved")
        self.assertEqual(approved["user"]["username"], "james")

    def test_11_static_ui(self):
        request = urllib.request.Request(self.base + "/")
        with urllib.request.urlopen(request, timeout=5) as response:
            body = response.read().decode()
        self.assertIn("<title>RomMArcade</title>", body)
        self.assertIn("/assets/app-", body)

    def test_12_log_and_debug(self):
        status, payload = self.call("/api/debug")
        self.assertEqual(status, 200)
        self.assertEqual(payload["product"], "RomMArcade")
        status, payload = self.call("/api/log?lines=5")
        self.assertEqual(status, 200)
        self.assertIsInstance(payload["lines"], list)

    def test_14_uninstall_keeps_the_saves(self):
        """Removing a game never deletes saves: they belong to RomM and the emulator."""
        saves = os.path.join(self.emu, "saves/retroarch/saves")
        states = os.path.join(self.emu, "saves/retroarch/states")
        os.makedirs(saves, exist_ok=True)
        os.makedirs(states, exist_ok=True)
        save_file = os.path.join(saves, "1942 (Japan, USA).srm")
        state_file = os.path.join(states, "1942 (Japan, USA).state")
        with open(save_file, "wb") as handle:
            handle.write(b"SAVE")
        with open(state_file, "wb") as handle:
            handle.write(b"STATE")
        platforms_before = self.app.platforms()
        status, payload = self.call("/api/installs/180/uninstall", "POST", {"remove_saves": True})
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["removed"])
        self.assertEqual(payload["saves_removed"], 0)
        self.assertFalse(os.path.exists(os.path.join(self.emu, "roms/nes/1942 (Japan, USA).zip")))
        self.assertTrue(os.path.exists(save_file))
        self.assertTrue(os.path.exists(state_file))
        _, installs = self.call("/api/installs")
        self.assertFalse(any(i["rom_id"] == 180 for i in installs["installs"]))
        # Uninstall must not drop the platform list (a BIOS scan per platform).
        self.assertIs(self.app._cache_get("platforms", 90), platforms_before)
        nes = next(p for p in platforms_before if p["fs_slug"] == "nes")
        self.assertEqual(nes["local"]["installed_count"], 0)
        _, detail = self.call("/api/roms/180")
        self.assertIsNone(detail["rom"]["installed"])

    def test_15_uninstall_keeps_saves_when_unchecked(self):
        save_dir = os.path.join(self.emu, "saves/switch/Astral Chain")
        os.makedirs(save_dir, exist_ok=True)
        save_file = os.path.join(save_dir, "main.sav")
        with open(save_file, "wb") as handle:
            handle.write(b"SAVE")
        status, payload = self.call("/api/installs/181/uninstall", "POST", {"remove_saves": False})
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["saves_removed"], 0)
        self.assertFalse(os.path.exists(os.path.join(self.emu, "roms/switch/Astral Chain")))
        self.assertTrue(os.path.exists(save_file))


class SaveManagementTests(unittest.TestCase):
    """The saves panel: list versions, choose one to play, manage the slot."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="rommarcade-saves-")
        cls.fake = ThreadingHTTPServer(("127.0.0.1", 0), FakeRomM)
        cls.fake_port = cls.fake.server_address[1]
        threading.Thread(target=cls.fake.serve_forever, daemon=True).start()

        os.environ["ROMARCADE_HOME"] = os.path.join(cls.tmp, "home")
        os.environ["HOME"] = os.path.join(cls.tmp, "user")
        cls._old_xdg_config_home = pin_xdg_config_home(os.environ["HOME"])
        for cores in (".var/app/org.libretro.RetroArch/config/retroarch/cores",
                      ".config/retroarch/cores"):
            folder = os.path.join(os.environ["HOME"], *cores.split("/"))
            os.makedirs(folder, exist_ok=True)
            open(os.path.join(folder, "mesen_libretro.so"), "w").close()

        cls.emu = os.path.join(cls.tmp, "Emulation")
        for sub in ("roms/nes", "saves", "bios"):
            os.makedirs(os.path.join(cls.emu, sub), exist_ok=True)
        # EmuLibrary reads RetroArch's own save and state directories, not a
        # folder shape invented by the client.
        cls.save_dir = os.path.join(os.environ["HOME"], ".config/retroarch/saves")
        cls.state_dir = os.path.join(os.environ["HOME"], ".config/retroarch/states")
        os.makedirs(cls.save_dir, exist_ok=True)
        os.makedirs(cls.state_dir, exist_ok=True)
        cls.marker = os.path.join(cls.tmp, "launch-save.txt")
        cls.args_file = os.path.join(cls.tmp, "launcher-args.txt")
        cls.bindir = os.path.join(cls.tmp, "bin")
        os.makedirs(cls.bindir, exist_ok=True)
        cls._old_path = os.environ.get("PATH", "")
        os.environ["PATH"] = cls.bindir + os.pathsep + cls._old_path
        launcher = os.path.join(cls.bindir, "retroarch")
        with open(launcher, "w") as handle:
            handle.write(
                "#!/bin/sh\n"
                f"printf '%s\\n' \"$@\" > {cls.args_file}\n"
                f'cat "{cls.save_dir}/1942 (Japan, USA).srm" > "{cls.marker}" 2>/dev/null || echo missing > "{cls.marker}"\n'
            )
        os.chmod(launcher, 0o755)

        cls.store = ConfigStore()
        cls.store.add_server(f"http://127.0.0.1:{cls.fake_port}", {"mode": "token", "token": TOKEN})
        cls.store.update({"emulation": {"enabled": True}})
        server_id = cls.store.active_server()["id"]
        cls.store.update({"save_sync": {"enabled": True, "play_gate": True,
                                        "devices": {server_id: {"mode": "explicit", "device_id": "dev-test"}}}})
        cls.app = App(cls.store)
        cls.app.emulibrary.set_layout({
            "preset": "custom",
            "root": cls.emu,
            "roms_root": os.path.join(cls.emu, "roms"),
            "bios_root": os.path.join(cls.emu, "bios"),
            "saves_root": os.path.join(cls.emu, "saves"),
            "states_root": os.path.join(cls.emu, "saves", "states"),
        }, create=True)
        cls.app.emulibrary.refresh()
        cls.app.emulator_updates.for_emulator = lambda *_args, **_kwargs: None
        cls.httpd = Server(("127.0.0.1", 0), Handler, cls.app)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.port}"

        target = os.path.join(cls.emu, "roms/nes/1942 (Japan, USA).zip")
        with open(target, "wb") as handle:
            handle.write(b"NES-ROM-DATA")
        cls.app.state.record_install(ROM_NES, target, 12, "nes")

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.app.downloads.shutdown()
        cls.app.emulibrary.close()
        cls.app.updates.stop()
        os.environ["PATH"] = cls._old_path
        cls.fake.shutdown()
        cls.fake.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)
        restore_xdg_config_home(getattr(cls, "_old_xdg_config_home", None))
        os.environ.pop("ROMARCADE_HOME", None)

    def setUp(self):
        FakeRomM.reset_saves("download")
        for name in os.listdir(self.save_dir):
            path = os.path.join(self.save_dir, name)
            shutil.rmtree(path, ignore_errors=True) if os.path.isdir(path) else os.unlink(path)
        for name in os.listdir(self.state_dir):
            path = os.path.join(self.state_dir, name)
            shutil.rmtree(path, ignore_errors=True) if os.path.isdir(path) else os.unlink(path)
        state_file = os.path.join(os.environ["ROMARCADE_HOME"], "save-sync.json")
        if os.path.exists(state_file):
            os.unlink(state_file)
        self.app.save_sync.state = SyncState()
        # The save scan is cached for a few seconds; the files just changed under it.
        self.app.save_sync.library.invalidate()
        for path in (self.marker, self.args_file):
            if os.path.exists(path):
                os.unlink(path)

    def call(self, path, method="GET", body=None):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.base + path, data=data, method=method,
                                         headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.status, json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read() or b"{}")

    def call_raw(self, path):
        with urllib.request.urlopen(self.base + path, timeout=20) as response:
            return response.status, response.headers.get("Content-Type"), response.read()

    def wait_for(self, path, timeout=6):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if os.path.exists(path):
                return True
            time.sleep(0.05)
        return False

    def wait_for_content(self, path, expected, timeout=6):
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                with open(path, "rb") as handle:
                    if handle.read() == expected:
                        return True
            except OSError:
                pass
            time.sleep(0.05)
        return False

    def test_01_saves_panel_lists_versions(self):
        status, payload = self.call("/api/roms/180/saves")
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["supported"])
        self.assertEqual(payload["slot"], "autosave")
        self.assertEqual(payload["playing"], "")
        row = next(item for item in payload["server"] if item["id"] == 900)
        self.assertEqual(row["slot"], "autosave")
        self.assertTrue(row["current"])
        self.assertFalse(row["favorite"])
        self.assertEqual(payload["slots"][0]["slot"], "autosave")

    def test_02_restore_then_play_waits_for_the_save(self):
        status, payload = self.call("/api/roms/180/saves/restore", "POST", {"save_id": 900, "play": True})
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["play"]["launched"], payload)
        local = os.path.join(self.save_dir, "1942 (Japan, USA).srm")
        with open(local, "rb") as handle:
            self.assertEqual(handle.read(), FakeRomM.save_bytes)
        self.assertTrue(self.wait_for_content(self.marker, FakeRomM.save_bytes),
                        "the emulator must start after the save is in place")
        self.assertEqual(payload["uploaded"], 900, "the chosen version is the slot head")
        self.assertFalse(payload["promoted"],
                         "the slot's newest save already holds these bytes")
        self.assertEqual(FakeRomM.uploaded, [], "an identical version is not stored again")
        self.assertEqual(FakeRomM.upload_queries, [],
                         "restoring the head itself uploads nothing")
        _, panel = self.call("/api/roms/180/saves")
        self.assertEqual(panel["playing"], "1942 (Japan, USA).srm")
        self.assertTrue(panel["playing_at"], "the panel must say when the current save was last used")
        self.assertTrue(panel["synced"])
        self.assertTrue(any(item["matches_local"] for item in panel["server"]))

    def test_02b_restore_promotes_into_the_active_slot(self):
        status, payload = self.call("/api/roms/180/saves/slot", "POST", {"slot": "before-boss"})
        self.assertEqual(status, 200, payload)
        status, payload = self.call("/api/roms/180/saves/restore", "POST", {"save_id": 900})
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["promoted"], "a different slot has no head to reuse")
        self.assertEqual(FakeRomM.uploaded[-1]["row"]["slot"], "before-boss")
        self.assertEqual(FakeRomM.uploaded[-1]["data"], FakeRomM.save_bytes)

    def test_03_conflict_stops_the_launch(self):
        with open(os.path.join(self.save_dir, "1942 (Japan, USA).srm"), "wb") as handle:
            handle.write(b"LOCAL-DIFFERENT")
        FakeRomM.reset_saves("conflict")
        status, payload = self.call("/api/play", "POST", {"rom_id": 180})
        self.assertEqual(status, 409, payload)
        self.assertTrue(payload["save_conflict"])
        time.sleep(0.4)
        self.assertFalse(os.path.exists(self.args_file), "the emulator must not start on a conflict")

    def test_04_upload_a_local_save(self):
        with open(os.path.join(self.save_dir, "1942 (Japan, USA).srm"), "wb") as handle:
            handle.write(b"LOCAL-SAVE")
        FakeRomM.reset_saves("upload")
        status, payload = self.call("/api/roms/180/saves/upload", "POST", {"name": "1942 (Japan, USA).srm"})
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["slot"], "autosave")
        self.assertEqual(FakeRomM.uploaded[-1]["data"], b"LOCAL-SAVE")
        self.assertEqual(FakeRomM.uploaded[-1]["row"]["slot"], "autosave")

    def test_05_choose_the_sync_slot(self):
        status, payload = self.call("/api/roms/180/saves/slot", "POST", {"slot": "before-boss"})
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["slot"], "before-boss")
        with open(os.path.join(self.save_dir, "1942 (Japan, USA).srm"), "wb") as handle:
            handle.write(b"LOCAL-SAVE")
        self.app.save_sync.library.invalidate()   # the file appeared after the last scan
        _, panel = self.call("/api/roms/180/saves")
        main = next(item for item in panel["local"] if item["main"])
        self.assertEqual(main["slot"], "before-boss")

    def test_07_repeated_use_and_play_adds_no_saves(self):
        FakeRomM.reset_saves("download")
        status, first = self.call("/api/roms/180/saves/restore", "POST", {"save_id": 900})
        self.assertEqual(status, 200, first)
        _, panel = self.call("/api/roms/180/saves")
        rows = len(panel["server"])
        self.assertEqual(FakeRomM.uploaded, [], "the version is promoted, not duplicated")
        status, second = self.call("/api/roms/180/saves/restore", "POST", {"save_id": 900})
        self.assertEqual(status, 200, second)
        _, panel = self.call("/api/roms/180/saves")
        self.assertEqual(len(panel["server"]), rows, "a second Use must not add a version")
        self.assertEqual(FakeRomM.uploaded, [])
        self.assertEqual([item["name"] for item in panel["local"]],
                         ["1942 (Japan, USA).srm"],
                         "the pre-restore backup is hidden from the save list")

    def test_08_after_play_skips_an_unchanged_save(self):
        status, payload = self.call("/api/roms/180/saves/restore", "POST", {"save_id": 900})
        self.assertEqual(status, 200, payload)
        rom = self.app.rom_detail(180)
        summary = self.app.save_sync.after_play(
            rom, rom["mapping"], self.app.client(), self.app.active_server()
        )
        self.assertEqual(summary["uploaded"], 0)
        self.assertEqual(summary.get("skipped"), 1)
        self.assertEqual(FakeRomM.uploaded, [])

    def test_08b_a_sibling_roms_save_is_not_this_games_save(self):
        # RetroArch keeps every system in one saves folder.  A save for a
        # differently tagged dump of the same title belongs to that other ROM:
        # taking it uploaded a stranger's save into this game's slot and made
        # the real save look like a conflict.
        sibling = os.path.join(self.save_dir, "1942 (Japan, USA) (En,Fr).srm")
        with open(sibling, "wb") as handle:
            handle.write(b"SIBLING-SAVE" * 64)
        status, panel = self.call("/api/roms/180/saves")
        self.assertEqual(status, 200, panel)
        self.assertEqual([row["name"] for row in panel["local"]], [],
                         "no save for this game exists yet")
        FakeRomM.reset_saves("upload")
        status, payload = self.call("/api/play", "POST", {"rom_id": 180})
        self.assertEqual(status, 200, payload)
        self.assertEqual(FakeRomM.uploaded, [],
                         "the sibling's save must not be pushed to this game's slot")

    def test_16_save_states_list_download_and_upload(self):
        FakeRomM.reset_saves("download")
        state_file = os.path.join(self.state_dir, "1942 (Japan, USA).state")
        try:
            os.unlink(state_file)
        except FileNotFoundError:
            pass
        status, panel = self.call("/api/roms/180/states")
        self.assertEqual(status, 200, panel)
        self.assertEqual(panel["root"], self.state_dir)
        self.assertEqual([row["file_name"] for row in panel["server"]],
                         ["1942 (Japan, USA) [2026-11-26 12-00-00-000].state"])
        self.assertEqual(panel["local"], [])
        self.assertEqual(panel["server"][0]["screenshot"]["id"], 700)
        self.assertEqual(panel["server"][0]["screenshot"]["size"], len(FakeRomM.state_shot_bytes))
        status, content_type, raw = self.call_raw("/api/state-screenshot/700")
        self.assertEqual(status, 200)
        self.assertEqual(content_type, "image/png")
        self.assertEqual(raw, FakeRomM.state_shot_bytes)

        status, downloaded = self.call("/api/roms/180/states/950/download", "POST", {})
        self.assertEqual(status, 200, downloaded)
        self.assertEqual(downloaded["file"], "1942 (Japan, USA).state")
        self.assertEqual(downloaded["path"], state_file)
        with open(state_file, "rb") as handle:
            self.assertEqual(handle.read(), FakeRomM.state_bytes)
        _, panel = self.call("/api/roms/180/states")
        self.assertEqual([row["name"] for row in panel["local"]],
                         ["1942 (Japan, USA).state"])
        self.assertTrue(panel["server"][0]["here"])

        status, uploaded = self.call("/api/roms/180/states/upload", "POST",
                                     {"name": "1942 (Japan, USA).state"})
        self.assertEqual(status, 200, uploaded)
        self.assertEqual(FakeRomM.state_uploaded[-1]["data"], FakeRomM.state_bytes)
        self.assertEqual(FakeRomM.state_upload_queries[-1]["query"]["emulator"], ["retroarch"])
        self.assertEqual(FakeRomM.state_upload_queries[-1]["query"]["core"], ["mesen"])

        status, cleared = self.call("/api/roms/180/states/clear", "POST", {})
        self.assertEqual(status, 200, cleared)
        self.assertEqual(cleared["cleared"], ["1942 (Japan, USA).state"])
        self.assertFalse(os.path.exists(state_file))
        self.assertTrue(os.path.isdir(cleared["backup"]))
        self.assertEqual(len(os.listdir(cleared["backup"])), 1)
        _, panel = self.call("/api/roms/180/states")
        self.assertEqual(panel["local"], [])

    def test_17_playing_a_state_launches_with_an_entry_slot(self):
        FakeRomM.reset_saves("download")
        status, payload = self.call("/api/roms/180/states/950/play", "POST", {})
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["launched"])
        self.assertEqual(payload["state"]["entry_slot"], 9)
        self.assertEqual(payload["state"]["file"], "1942 (Japan, USA).state")
        self.assertTrue(os.path.isfile(os.path.join(self.state_dir,
                                                   "1942 (Japan, USA).state9.entry")))
        args = open(self.args_file).read().splitlines()
        self.assertIn("-e", args)
        self.assertEqual(args[args.index("-e") + 1], "9")

    def test_18_bulk_delete_saves_and_states(self):
        FakeRomM.reset_saves("download")
        status, payload = self.call("/api/saves/delete", "POST", {"saves": [900, 901]})
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["deleted"], [900, 901])
        self.assertEqual(FakeRomM.deleted, [900, 901])

        status, payload = self.call("/api/states/delete", "POST", {"states": [950, 951]})
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["deleted"], [950, 951])
        self.assertEqual(FakeRomM.state_deleted, [950, 951])

        status, payload = self.call("/api/saves/delete", "POST", {"saves": []})
        self.assertEqual(status, 400, payload)
        status, payload = self.call("/api/states/delete", "POST", {"states": "nope"})
        self.assertEqual(status, 400, payload)

    def test_10_create_a_sync_slot_seeds_it(self):
        with open(os.path.join(self.save_dir, "1942 (Japan, USA).srm"), "wb") as handle:
            handle.write(b"LOCAL-SAVE")
        FakeRomM.reset_saves("upload")
        status, payload = self.call("/api/roms/180/saves/slots", "POST",
                                    {"slot": "before-boss", "seed": True})
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["slot"], "before-boss")
        self.assertTrue(payload["created"]["seeded"])
        self.assertEqual(FakeRomM.uploaded[-1]["row"]["slot"], "before-boss")
        self.assertEqual(FakeRomM.uploaded[-1]["data"], b"LOCAL-SAVE")
        self.assertIn("before-boss", [slot["slot"] for slot in payload["slots"]])
        self.assertEqual([item["name"] for item in payload["local"]],
                         ["1942 (Japan, USA).srm"])

    def test_11_create_a_slot_without_a_local_save(self):
        FakeRomM.reset_saves("download")
        status, payload = self.call("/api/roms/180/saves/slots", "POST",
                                    {"slot": "no-local", "seed": True})
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["slot"], "no-local")
        self.assertFalse(payload["created"]["seeded"])
        self.assertEqual(FakeRomM.uploaded, [])

    def test_12_reject_an_empty_slot_name(self):
        status, payload = self.call("/api/roms/180/saves/slots", "POST", {"slot": "   "})
        self.assertEqual(status, 400, payload)

    def test_06_manage_flags_and_download(self):
        status, payload = self.call("/api/saves/900/favorite", "POST", {"is_favorite": True})
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["save"]["is_favorite"])
        status, payload = self.call("/api/saves/900/rename", "POST", {"file_name": "before the boss.srm"})
        self.assertEqual(payload["save"]["file_name"], "before the boss.srm")
        status, payload = self.call("/api/saves/900/visibility", "POST", {"is_public": True})
        self.assertTrue(payload["save"]["is_public"])
        request = urllib.request.Request(self.base + "/api/saves/900/download")
        with urllib.request.urlopen(request, timeout=15) as response:
            self.assertEqual(response.read(), FakeRomM.save_bytes)
            self.assertIn("attachment", response.headers.get("Content-Disposition", ""))
        status, payload = self.call("/api/saves/900/delete", "POST", {})
        self.assertTrue(payload["deleted"])
        self.assertIn(900, FakeRomM.deleted)

    # -- RomM 5.5 save channels -------------------------------------------

    def channels_fixture(self, mode=""):
        """Give the fake two snapshots on one channel and drop every cache."""
        FakeRomM.reset_channels(mode=mode)
        self.app.save_sync._snapshots_unsupported.clear()
        self.app._cache_clear()

    def test_20_the_panel_lists_channels_with_the_servers_limits(self):
        self.channels_fixture()
        status, panel = self.call("/api/roms/180/saves")
        self.assertEqual(status, 200, panel)
        self.assertTrue(panel["channels_supported"])
        channel = panel["channels"][0]
        self.assertEqual(channel["label"], "default")
        self.assertTrue(channel["is_own"])
        self.assertEqual(channel["snapshot_count"], 2)
        self.assertEqual(channel["current_snapshot_id"], 702)
        self.assertEqual(channel["current"]["device"], "living-room")
        self.assertEqual(channel["current"]["save_id"], 900)
        self.assertEqual(panel["limits"], {"retention": 10, "branch_days": 30})

    def test_21_channel_history_is_read_on_demand(self):
        self.channels_fixture()
        status, payload = self.call(
            f"/api/roms/180/saves/channels?channel={FakeRomM.channel_id}")
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["channel"]["label"], "default")
        self.assertEqual([row["id"] for row in payload["snapshots"]], [702, 701])
        newest, older = payload["snapshots"]
        self.assertFalse(newest["is_pinned"])
        self.assertEqual(newest["save_id"], 900)
        self.assertEqual(older["save_id"], 905)
        self.assertIsNone(older["parent_snapshot_id"], "the channel's first snapshot is a root")
        self.assertFalse(payload["more"])

    def test_22_restore_names_the_parent_and_the_expected_current(self):
        self.channels_fixture()
        status, payload = self.call("/api/roms/180/saves/snapshots", "POST", {
            "op": "restore", "channel_id": FakeRomM.channel_id, "snapshot_id": 701,
        })
        self.assertEqual(status, 200, payload)
        manifest = FakeRomM.snapshot_pushes[-1]["manifest"]
        self.assertEqual(manifest["channel_id"], FakeRomM.channel_id)
        self.assertEqual(manifest["rom_file_id"], 469)
        self.assertEqual(manifest["parent_snapshot_id"], 701)
        self.assertEqual(manifest["expected_current_id"], 702,
                         "a restore builds on the head it saw")
        self.assertNotIn("save", manifest, "the bytes are already on the server")
        self.assertEqual(payload["channel"]["current_snapshot_id"], 703)

    def test_23_fork_starts_a_channel_from_a_snapshot(self):
        self.channels_fixture()
        status, payload = self.call("/api/roms/180/saves/snapshots", "POST", {
            "op": "fork", "channel_id": FakeRomM.channel_id, "snapshot_id": 701,
            "label": "speedrun",
        })
        self.assertEqual(status, 200, payload)
        manifest = FakeRomM.snapshot_pushes[-1]["manifest"]
        self.assertEqual(manifest["label"], "speedrun")
        self.assertNotIn("channel_id", manifest, "a fork names a new channel")
        self.assertIsNone(manifest["expected_current_id"])
        self.assertEqual(manifest["parent_snapshot_id"], 701)
        self.assertEqual(payload["op"], "fork")
        labels = [row["label"] for row in FakeRomM.channel_rows]
        self.assertIn("speedrun", labels)

    def test_24_pin_and_unpin_a_snapshot(self):
        self.channels_fixture()
        status, payload = self.call("/api/roms/180/saves/snapshots", "POST", {
            "op": "pin", "channel_id": FakeRomM.channel_id, "snapshot_id": 701,
        })
        self.assertEqual(status, 200, payload)
        self.assertEqual(FakeRomM.snapshot_pins[-1],
                         {"id": 701, "body": {"is_pinned": True}})
        self.assertTrue(payload["snapshot"]["is_pinned"])
        status, payload = self.call("/api/roms/180/saves/snapshots", "POST", {
            "op": "unpin", "channel_id": FakeRomM.channel_id, "snapshot_id": 701,
        })
        self.assertEqual(status, 200, payload)
        self.assertEqual(FakeRomM.snapshot_pins[-1],
                         {"id": 701, "body": {"is_pinned": False}})

    def test_25_a_push_another_device_won_is_a_409_branch(self):
        self.channels_fixture(mode="branch")
        status, payload = self.call("/api/roms/180/saves/snapshots", "POST", {
            "op": "restore", "channel_id": FakeRomM.channel_id, "snapshot_id": 701,
        })
        self.assertEqual(status, 409, payload)
        self.assertEqual(payload["code"], "SAVE_SNAPSHOT_BRANCH")
        self.assertEqual(payload["snapshot_status"], "branch")
        self.assertIn("branch", payload["error"])
        _, panel = self.call("/api/roms/180/saves")
        self.assertTrue(panel["channels"], "the panel still lists the channel")

    def test_26_an_older_server_has_no_channel_section(self):
        FakeRomM.channel_rows = []
        self.app.save_sync._snapshots_unsupported.clear()
        self.app._cache_clear()
        status, panel = self.call("/api/roms/180/saves")
        self.assertEqual(status, 200, panel)
        self.assertFalse(panel["channels_supported"])
        self.assertEqual(panel["channels"], [])
        self.assertTrue(panel["supported"], "saves still sync by slot")

    def test_26b_a_download_can_ask_romm_to_convert_the_save(self):
        self.app._cache_clear()
        FakeRomM.save_content_queries = []
        request = urllib.request.Request(self.base + "/api/saves/900/download?core=desmume")
        with urllib.request.urlopen(request, timeout=15) as response:
            self.assertEqual(response.read(), b"CONVERTED-FOR-desmume")
            self.assertEqual(response.headers.get("X-RomMArcade-Converted"), "1")
            self.assertIn("1942%20%28Japan%2C%20USA%29.dsv", response.headers.get("Content-Disposition", ""),
                          "the converted file keeps the name RomM made for this emulator")
        self.assertEqual(FakeRomM.save_content_queries, ["desmume"])

    def test_26c_a_conversion_romm_refuses_falls_back_to_the_stored_file(self):
        FakeRomM.save_content_queries = []
        request = urllib.request.Request(
            self.base + "/api/saves/900/download?core=unsupported-core")
        with urllib.request.urlopen(request, timeout=15) as response:
            self.assertEqual(response.read(), FakeRomM.save_bytes)
            self.assertEqual(response.headers.get("X-RomMArcade-Converted"), "0")
        self.assertEqual(FakeRomM.save_content_queries, ["unsupported-core", ""],
                         "the retry drops the core, it does not fail the download")

    def test_27_a_bad_snapshot_action_is_rejected(self):
        self.channels_fixture()
        status, payload = self.call("/api/roms/180/saves/snapshots", "POST", {
            "op": "explode", "channel_id": FakeRomM.channel_id, "snapshot_id": 701,
        })
        self.assertEqual(status, 502, payload)
        self.assertEqual(FakeRomM.snapshot_pushes, [])

    def test_28_detail_carries_release_type_version_and_steam_id(self):
        FakeRomM.rom_extra = {
            "steam_id": 3590,
            "version": "1.2",
            "files": [{"id": 469, "file_name": "1942 (Japan, USA) [T+Eng].zip",
                       "file_size_bytes": 12, "is_top_level": True,
                       "file_path": "roms/nes", "category": "translation"}],
        }
        try:
            self.app._cache_clear()
            status, payload = self.call("/api/roms/180")
            self.assertEqual(status, 200, payload)
            rom = payload["rom"]
            self.assertEqual(rom["release_type"], "translation")
            self.assertEqual(rom["version"], "1.2")
            self.assertEqual(rom["steam_id"], 3590)
        finally:
            FakeRomM.rom_extra = {}
            self.app._cache_clear()

    def test_29_a_game_file_type_is_not_a_release_type(self):
        self.app._cache_clear()
        status, payload = self.call("/api/roms/180")
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["rom"]["release_type"], "game",
                         "a plain game file stays unlabelled by the UI")
        self.assertIsNone(payload["rom"]["steam_id"],
                          "RomM only sets steam_id for a Steam match")

    def test_30_a_finished_emulator_job_refreshes_the_game_page(self):
        # The game page embeds the platform mapping, and `rom_detail` caches it
        # for two minutes.  Installing a core or uninstalling an emulator drops
        # that cache in the handler that did it; an emulator install is a
        # background job, so the job poll is the only place its completion is
        # seen.  Without that, the page kept answering "no core installed" and
        # offering Install until the entry expired.
        # Settle any platform warm thread the setup started, so dropping the
        # cache below cannot race a snapshot built before the core was removed.
        self.app.platforms()
        _, cores = self.call("/api/emulation/cores?platform=nes&emulator=retroarch")
        self.assertTrue(cores["core_required"], cores)
        core = cores["platform_core"] or (cores["preferred"] or [""])[0]
        self.assertTrue(core, cores)
        paths = [entry["path"] for entry in cores["installed"] if entry["name"] == core]
        self.assertTrue(paths, cores)
        backups = [(path, path + ".backup") for path in paths]
        job = {"id": "job-refresh", "state": "installing", "emulator": "retroarch"}
        original = self.app.emulibrary.job

        def forget_mappings():
            for key in [name for name in list(self.app._cache)
                        if name == "platforms" or name.startswith("rom:")]:
                self.app._cache_forget(key)

        self.app.emulibrary.job = lambda job_id: dict(job, id=job_id)
        try:
            for path, backup in backups:
                os.replace(path, backup)
            forget_mappings()
            status, missing = self.call("/api/roms/180")
            self.assertEqual(status, 200, missing)
            mapping = missing["rom"]["mapping"]
            self.assertFalse(mapping["core_ready"], mapping)
            self.assertIn(core, mapping["core_missing"])

            # A job that is still installing changes nothing ...
            _, running = self.call("/api/emulation/jobs/job-refresh")
            self.assertEqual(running["job"]["state"], "installing")
            _, still = self.call("/api/roms/180")
            self.assertFalse(still["rom"]["mapping"]["core_ready"])

            # ... and the installed core reaches the page on the poll that
            # reports the job finished, not two minutes later.
            for path, backup in backups:
                os.replace(backup, path)
            job["state"] = "succeeded"
            _, done = self.call("/api/emulation/jobs/job-refresh")
            self.assertEqual(done["job"]["state"], "succeeded")
            _, fresh = self.call("/api/roms/180")
            self.assertTrue(fresh["rom"]["mapping"]["core_ready"], fresh["rom"]["mapping"])
            self.assertEqual(fresh["rom"]["mapping"]["core_missing"], [])
            self.assertEqual(fresh["rom"]["mapping"]["core"], core)
        finally:
            self.app.emulibrary.job = original
            for path, backup in backups:
                if os.path.exists(backup):
                    os.replace(backup, path)
            forget_mappings()


class LibraryIntegrationTests(unittest.TestCase):
    """A laptop with a RomM server but no EmuDeck: mirror the server's layout."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="rommarcade-library-")
        cls.previous_home = os.environ.get("HOME")
        cls.fake = ThreadingHTTPServer(("127.0.0.1", 0), FakeRomM)
        cls.fake_port = cls.fake.server_address[1]
        threading.Thread(target=cls.fake.serve_forever, daemon=True).start()

        os.environ["ROMARCADE_HOME"] = os.path.join(cls.tmp, "home")
        os.environ["HOME"] = os.path.join(cls.tmp, "user")
        os.makedirs(os.environ["HOME"], exist_ok=True)
        cls._old_xdg_config_home = pin_xdg_config_home(os.environ["HOME"])

        cls.store = ConfigStore()
        cls.store.add_server(f"http://127.0.0.1:{cls.fake_port}", {"mode": "token", "token": TOKEN})
        cls.store.update({"emulation": {"enabled": True}})
        cls.app = App(cls.store)
        cls.httpd = Server(("127.0.0.1", 0), Handler, cls.app)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.app.downloads.shutdown()
        cls.app.emulibrary.close()
        cls.app.updates.stop()
        cls.fake.shutdown()
        cls.fake.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)
        restore_xdg_config_home(getattr(cls, "_old_xdg_config_home", None))
        os.environ.pop("ROMARCADE_HOME", None)
        if cls.previous_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = cls.previous_home

    def call(self, path, method="GET", body=None):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.base + path, data=data, method=method,
                                         headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                return response.status, json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read() or b"{}")

    def test_01_preview_before_setup(self):
        status, payload = self.call("/api/library")
        self.assertEqual(status, 200, payload)
        self.assertIn("presets", payload)
        self.assertNotIn("emudeck", [preset["id"] for preset in payload["presets"]])
        rows = {row["platform"]: row for row in payload["platforms"]}
        self.assertIn("nes", rows)
        self.assertEqual(rows["nes"]["games"], 1)
        self.assertEqual(rows["nes"]["folder"], "nes")
        self.assertFalse(rows["nes"]["exists"])
        _, status_payload = self.call("/api/status")
        self.assertNotIn("emudeck", status_payload)
        self.assertEqual(status_payload["emulation"]["provider"], "emulibrary")

    def test_02_create_mirror_layout(self):
        root = os.path.join(self.tmp, "RomM")
        status, payload = self.call("/api/library", "POST", {"mode": "romm", "root": root})
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["library"]["configured"])
        self.assertEqual(payload["library"]["roms_root"], os.path.join(root, "roms"))
        self.assertEqual(payload["library"]["bios_root"], os.path.join(root, "bios"))
        self.assertIn("nes", payload["created"])
        self.assertIn("switch", payload["created"])
        for sub in ("roms/nes", "roms/switch", "bios"):
            self.assertTrue(os.path.isdir(os.path.join(root, sub)), sub)

    def test_03_platforms_and_status_use_library(self):
        status, payload = self.call("/api/platforms")
        self.assertEqual(status, 200, payload)
        by = {p["fs_slug"]: p for p in payload["platforms"]}
        self.assertEqual(by["nes"]["local"]["dir"], "nes")
        self.assertEqual(by["nes"]["local"]["launcher"], "retroarch")
        self.assertFalse(by["nes"]["local"]["launcher_ready"])
        _, status_payload = self.call("/api/status")
        layout = status_payload["emulation"]["emulibrary"]["layout"]
        self.assertEqual(layout["preset"], "romm")
        self.assertEqual(layout["roms_root"], os.path.join(self.tmp, "RomM", "roms"))

    def test_04_install_works_without_an_emulator(self):
        # The layout predicts the folder; a missing system folder is created by
        # the first install rather than blocking it.
        os.rmdir(os.path.join(self.tmp, "RomM", "roms", "nes"))
        self.app.emulibrary.refresh()
        self.app._cache_clear()
        _, platforms = self.call("/api/platforms")
        nes = next(p for p in platforms["platforms"] if p["fs_slug"] == "nes")
        self.assertEqual(nes["local"]["dir"], "nes")
        self.assertEqual(
            nes["local"]["path"], os.path.join(self.tmp, "RomM", "roms", "nes")
        )
        self.assertFalse(nes["local"]["exists"])
        status, payload = self.call("/api/install", "POST", {"rom_id": 180})
        self.assertEqual(status, 200, payload)
        deadline = time.time() + 15
        job = None
        while time.time() < deadline:
            _, downloads = self.call("/api/downloads")
            job = [j for j in downloads["downloads"] if j["rom_id"] == 180][0]
            if job["status"] in ("done", "error"):
                break
            time.sleep(0.1)
        self.assertEqual(job["status"], "done", job)
        target = os.path.join(self.tmp, "RomM", "roms/nes/1942 (Japan, USA).zip")
        self.assertTrue(os.path.exists(target))
        status, payload = self.call("/api/play", "POST", {"rom_id": 180})
        self.assertEqual(status, 409)
        self.assertIn("not installed", payload["error"].lower())

    def test_05_setup_later_keeps_the_layout(self):
        status, payload = self.call("/api/library", "POST", {"mode": "later"})
        self.assertEqual(status, 200, payload)
        # "Later" is not a way to un-configure a layout EmuLibrary already has;
        # it must leave the folders and installed games exactly where they are.
        self.assertTrue(payload["library"]["configured"])
        self.assertTrue(os.path.isdir(os.path.join(self.tmp, "RomM", "roms", "nes")))


class MediaTests(unittest.TestCase):
    """The Media tab's server side: list, stream, upload and delete."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="rommarcade-media-")
        cls.fake = ThreadingHTTPServer(("127.0.0.1", 0), FakeRomM)
        threading.Thread(target=cls.fake.serve_forever, daemon=True).start()

        os.environ["ROMARCADE_HOME"] = os.path.join(cls.tmp, "home")
        os.environ["HOME"] = os.path.join(cls.tmp, "user")
        os.makedirs(os.environ["HOME"], exist_ok=True)
        cls._old_xdg_config_home = pin_xdg_config_home(os.environ["HOME"])

        cls.store = ConfigStore()
        cls.store.add_server(f"http://127.0.0.1:{cls.fake.server_address[1]}", {"mode": "token", "token": TOKEN})
        cls.store.update({"emulation": {"enabled": True}})
        cls.app = App(cls.store)
        cls.httpd = Server(("127.0.0.1", 0), Handler, cls.app)
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.app.downloads.shutdown()
        cls.app.emulibrary.close()
        cls.app.updates.stop()
        cls.fake.shutdown()
        cls.fake.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)
        restore_xdg_config_home(getattr(cls, "_old_xdg_config_home", None))
        os.environ.pop("ROMARCADE_HOME", None)

    def setUp(self):
        FakeRomM.reset_media()
        self.app._cache_clear()

    def call(self, path, method="GET", body=None):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.base + path, data=data, method=method,
                                         headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                return response.status, json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read() or b"{}")

    def fetch(self, path):
        with urllib.request.urlopen(self.base + path, timeout=20) as response:
            return response.status, dict(response.headers), response.read()

    def test_01_media_detail(self):
        status, payload = self.call("/api/roms/180")
        self.assertEqual(status, 200, payload)
        media = payload["rom"]["media"]
        self.assertTrue(media["supported"])
        manual = media["manual"]
        self.assertTrue(manual["can_redownload"])
        self.assertEqual([item["id"] for item in manual["items"]], ["scraped", "file-2001"])
        self.assertEqual(manual["items"][0]["kind"], "pdf")
        self.assertTrue(manual["items"][0]["scraped"])
        self.assertEqual(manual["items"][1]["label"], "Printed manual")
        self.assertEqual(media["walkthroughs"][0]["kind"], "text")
        self.assertEqual(media["walkthroughs"][0]["source"], "gamefaqs")
        self.assertEqual(len(media["screenshots"]["scraped"]), 2)
        self.assertEqual(media["screenshots"]["files"][0]["file_id"], 2003)
        self.assertEqual(media["screenshots"]["user"][0]["id"], 52)
        self.assertTrue(media["screenshots"]["user"][0]["url"].startswith("/api/screenshot/52"))

    def test_02_media_streaming(self):
        status, headers, data = self.fetch("/api/media/180/manual")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Content-Type"), "application/pdf")
        self.assertTrue(data.startswith(b"%PDF"))

        status, headers, data = self.fetch("/api/media/180/doc/2001")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Content-Type"), "application/pdf")
        self.assertTrue(data.startswith(b"%PDF"))

        status, headers, data = self.fetch("/api/media/180/doc/2002")
        self.assertEqual(status, 200)
        self.assertIn("text/plain", headers.get("Content-Type"))
        self.assertIn(b"WALKTHROUGH", data)

        shot = "/assets/romm/resources/roms/13/180/screenshots/0.jpg"
        status, headers, data = self.fetch("/api/media/180/asset?path=" + urllib.parse.quote(shot, safe=""))
        self.assertEqual(status, 200)
        self.assertTrue(headers.get("Content-Type", "").startswith("image/"))
        self.assertTrue(data.startswith(b"\x89PNG"))

        status, headers, data = self.fetch("/api/screenshot/52")
        self.assertEqual(status, 200)
        self.assertTrue(headers.get("Content-Type", "").startswith("image/"))

    def test_03_media_paths_are_checked(self):
        status, payload = self.call("/api/media/180/doc/9999")
        self.assertEqual(status, 404, payload)
        status, payload = self.call("/api/media/180/asset?path=/etc/passwd")
        self.assertEqual(status, 400, payload)
        other = "/assets/romm/resources/roms/13/181/screenshots/0.jpg"
        status, payload = self.call("/api/media/180/asset?path=" + urllib.parse.quote(other, safe=""))
        self.assertEqual(status, 404, payload)

    def test_04_upload_manual_and_walkthrough(self):
        content = base64.b64encode(PDF_BYTES).decode()
        status, payload = self.call("/api/roms/180/media/manual/upload", "POST",
                                    {"file_name": "my-manual.pdf", "content": content})
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["ok"])
        self.assertIn("file-3003", [item["id"] for item in payload["media"]["manual"]["items"]])
        upload = FakeRomM.doc_uploads[-1]
        self.assertEqual(upload["path"], "/api/roms/180/manuals/files")
        self.assertEqual(upload["part_name"], "my-manual.pdf")
        self.assertEqual(upload["header"], "my-manual.pdf")
        self.assertEqual(upload["filename"], "my-manual.pdf")
        self.assertEqual(upload["data"], PDF_BYTES)

        status, payload = self.call("/api/roms/180/media/walkthrough/upload", "POST",
                                    {"file_name": "notes.txt", "content": base64.b64encode(b"hello").decode()})
        self.assertEqual(status, 200, payload)
        self.assertEqual(FakeRomM.doc_uploads[-1]["path"], "/api/roms/180/walkthroughs/files")

    def test_05_gamefaqs(self):
        url = "https://gamefaqs.gamespot.com/nes/587693-1942/faqs/1234"
        status, payload = self.call("/api/roms/180/media/walkthrough/gamefaqs", "POST", {"url": url})
        self.assertEqual(status, 200, payload)
        self.assertEqual(FakeRomM.gamefaqs_urls, [url])
        labels = [item["label"] for item in payload["media"]["walkthroughs"]]
        self.assertIn("Fetched guide", labels)

        status, payload = self.call("/api/roms/180/media/walkthrough/gamefaqs", "POST",
                                    {"url": "http://example.com/guide"})
        self.assertEqual(status, 400, payload)
        self.assertIn("gamefaqs", payload["error"].lower())

    def test_06_delete_and_redownload(self):
        status, payload = self.call("/api/roms/180/media/doc/delete", "POST",
                                    {"category": "manual", "file_id": 2001})
        self.assertEqual(status, 200, payload)
        self.assertNotIn("file-2001", [item["id"] for item in payload["media"]["manual"]["items"]])
        self.assertEqual(FakeRomM.doc_deletes, [{"category": "manual", "file_id": 2001}])

        status, payload = self.call("/api/media/180/manual", "DELETE")
        self.assertEqual(status, 200, payload)
        self.assertFalse(payload["media"]["manual"]["items"])
        self.assertFalse(payload["media"]["manual"]["items"])

        status, payload = self.call("/api/roms/180/media/manual/redownload", "POST", {})
        self.assertEqual(status, 200, payload)
        self.assertEqual(FakeRomM.manual_redownloads, 1)

    def test_07_uploads_need_the_scope(self):
        FakeRomM.write_forbidden = True
        status, payload = self.call("/api/roms/180/media/manual/upload", "POST",
                                    {"file_name": "x.pdf", "content": base64.b64encode(b"%PDF").decode()})
        self.assertEqual(status, 400, payload)
        self.assertIn("roms.write", payload["error"])
        status, payload = self.call("/api/roms/180/media/screenshot/upload", "POST",
                                    {"file_name": "x.png", "content": base64.b64encode(PNG).decode()})
        self.assertEqual(status, 400, payload)
        self.assertIn("assets.write", payload["error"])

    def test_08_screenshot_upload_and_delete(self):
        status, payload = self.call("/api/roms/180/media/screenshot/upload", "POST",
                                    {"file_name": "new-shot.png", "content": base64.b64encode(PNG).decode()})
        self.assertEqual(status, 200, payload)
        upload = FakeRomM.shot_uploads[-1]
        self.assertEqual(upload["part_name"], "screenshotFile")
        self.assertEqual(upload["filename"], "new-shot.png")
        self.assertEqual(upload["data"], PNG)
        ids = [shot["id"] for shot in payload["media"]["screenshots"]["user"]]
        self.assertIn(61, ids)

        status, payload = self.call("/api/roms/180/media/screenshot/52", "DELETE")
        self.assertEqual(status, 200, payload)
        self.assertEqual(FakeRomM.shot_deletes, [52])
        self.assertNotIn(52, [shot["id"] for shot in payload["media"]["screenshots"]["user"]])


    def test_09_hero_banner_falls_back_from_artwork_to_a_screenshot(self):
        self.addCleanup(setattr, FakeRomM, "rom_extra", {})
        status, payload = self.call("/api/roms/180")
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["rom"]["hero"], "/api/hero/180")
        self.assertEqual(payload["rom"]["hero_source"], "screenshot")
        status, headers, data = self.fetch("/api/hero/180")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Content-Type"), "image/png")
        self.assertEqual(data, PNG)

        FakeRomM.rom_extra = {"ss_metadata": {"fanart_path": "roms/13/180/fanart/fanart.png"}}
        self.app._cache_clear()
        status, payload = self.call("/api/roms/180")
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["rom"]["hero_source"], "fanart")
        status, headers, data = self.fetch("/api/hero/180")
        self.assertEqual(status, 200)
        self.assertEqual(data, PNG)

        FakeRomM.rom_extra = {"resolved_artwork": [
            {"slot": "hero", "url": "/assets/romm/resources/roms/13/180/hero/hero.png"},
        ]}
        self.app._cache_clear()
        status, payload = self.call("/api/roms/180")
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["rom"]["hero_source"], "hero")

        # A candidate that the server cannot serve must fall through to the
        # screenshot instead of leaving the game page without a banner.
        FakeRomM.rom_extra = {"resolved_artwork": [
            {"slot": "hero", "url": "/api/not-a-banner"},
        ]}
        self.app._cache_clear()
        status, headers, data = self.fetch("/api/hero/180")
        self.assertEqual(status, 200)
        self.assertEqual(data, PNG)

        FakeRomM.rom_extra = {"merged_screenshots": [], "all_user_screenshots": []}
        self.app._cache_clear()
        status, payload = self.call("/api/roms/180")
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["rom"]["hero"], "")
        self.assertEqual(payload["rom"]["hero_source"], "cover")
        status, payload = self.call("/api/hero/180")
        self.assertEqual(status, 404, payload)


class CheevosStoreTests(unittest.TestCase):
    """The remembered account is a secret with a narrow public face."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = AccountStore(Path(self.tmp.name) / "cheevos.json")

    def test_nothing_saved_says_so_without_error(self):
        self.assertEqual(self.store.summary(),
                         {"username": "", "token_set": False, "legacy": False})
        self.assertEqual(self.store.account(), {"username": "", "token": ""})

    def test_the_file_is_private_and_round_trips(self):
        summary = self.store.save("james", "abcd1234")
        self.assertEqual(summary, {"username": "james", "token_set": True, "legacy": False})
        self.assertEqual(self.store.account()["token"], "abcd1234")
        self.assertEqual(stat.S_IMODE(os.stat(self.store.path).st_mode), 0o600)

    def test_a_pre_0131_web_api_key_is_ignored_and_flagged(self):
        self.store.path.parent.mkdir(parents=True, exist_ok=True)
        self.store.path.write_text(json.dumps({"username": "james", "token": "web-api-key"}), encoding="utf-8")
        self.assertEqual(self.store.summary(),
                         {"username": "james", "token_set": False, "legacy": True})
        self.assertEqual(self.store.account(), {"username": "james", "token": ""})

    def test_a_new_save_upgrades_a_legacy_file(self):
        self.store.path.parent.mkdir(parents=True, exist_ok=True)
        self.store.path.write_text(json.dumps({"username": "james", "token": "web-api-key"}), encoding="utf-8")
        self.store.save("james", "login-token")
        self.assertEqual(self.store.summary(),
                         {"username": "james", "token_set": True, "legacy": False})
        self.assertEqual(self.store.account()["token"], "login-token")

    def test_forgetting_removes_the_file(self):
        self.store.save("james", "abcd1234")
        self.store.clear()
        self.assertFalse(self.store.path.exists())
        self.assertFalse(self.store.summary()["token_set"])


class CheevosRouteTests(unittest.TestCase):
    """The RetroAchievements routes: one emulator, all of them, and the secret."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        tmp = self.tmp.name
        env = {
            "ROMARCADE_HOME": os.path.join(tmp, "app"),
            "HOME": os.path.join(tmp, "user"),
            "EMULIBRARY_PATH": "/home/james/Projects/emulibrary",
        }
        os.makedirs(env["HOME"], exist_ok=True)
        patcher = patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.app = App(ConfigStore(os.path.join(tmp, "config.json")))
        self.addCleanup(self.app.downloads.shutdown)
        self.addCleanup(self.app.updates.stop)
        self.addCleanup(self.app.emulibrary.close)
        self.app.cheevos_accounts = AccountStore(Path(tmp) / "cheevos.json")
        self.calls = []

        self.rows = {
            "accounts": [
                {"emulator": "retroarch", "name": "RetroArch", "supported": True,
                 "target": "retroarch-cfg", "format": "cfg", "path": "/tmp/retroarch.cfg",
                 "exists": True, "signed_in": False, "username": "", "token_set": False,
                 "hardcore": None, "supports_hardcore": True, "source": "", "error": ""},
            ],
            "unsupported": [{"emulator": "mame", "name": "MAME", "reason": "no verified settings"}],
            "count": 1, "signed_in": 0, "generated_at": "2026-12-02T00:00:00Z",
        }
        self.app.emulibrary.cheevos_accounts = lambda: json.loads(json.dumps(self.rows))

        def login_all(username, token, hardcore=None, dry_run=False, verify=False):
            self.calls.append(("all", username, token, hardcore, dry_run, verify))
            return {"account": {"username": username, "verified": bool(verify)},
                    "results": [], "written": 1, "would_write": 0, "unchanged": 0,
                    "errors": 0, "dry_run": dry_run}

        def login(emulator, username, token, hardcore=None, dry_run=False, verify=False):
            self.calls.append((emulator, username, token, hardcore, dry_run, verify))
            return {"emulator": emulator, "action": "written", "changed": True,
                    "account": {"username": username, "verified": bool(verify)}}

        def connect(username, password):
            self.calls.append(("connect", username, password))
            return {"username": username, "token": "runtime-token",
                    "profile": {"points": 1200}}

        def verify(username, token):
            self.calls.append(("verify", username, token))
            return {"username": username, "token": "refreshed-token",
                    "profile": {"points": 1200}}

        self.app.emulibrary.cheevos_connect = connect
        self.app.emulibrary.cheevos_verify = verify
        self.app.emulibrary.cheevos_login = login
        self.app.emulibrary.cheevos_login_all = login_all
        self.app.emulibrary.cheevos_logout = lambda emulator, dry_run=False: {
            "emulator": emulator, "action": "written", "changed": True,
        }

        self.httpd = Server(("127.0.0.1", 0), Handler, self.app)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def call(self, path, method="GET", body=None):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.base + path, data=data, method=method,
                                         headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                return response.status, json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read() or b"{}")

    def test_the_page_lists_emulators_and_the_saved_account(self):
        status, payload = self.call("/api/emulation/cheevos")
        self.assertEqual(status, 200, payload)
        self.assertEqual([row["emulator"] for row in payload["accounts"]], ["retroarch"])
        self.assertEqual(payload["account"],
                         {"username": "", "token_set": False, "legacy": False})
        self.assertEqual(set(payload["account"]), {"username", "token_set", "legacy"},
                         "the secret itself must never leave the service")

    def test_signing_in_with_a_password_stores_the_login_token(self):
        status, payload = self.call("/api/emulation/cheevos/login", "POST",
                                    {"username": "james", "password": "hunter2"})
        self.assertEqual(status, 200, payload)
        self.assertEqual(self.calls[0], ("connect", "james", "hunter2"))
        self.assertEqual(self.calls[1][0], "all")
        self.assertEqual(self.calls[1][2], "runtime-token")
        self.assertFalse(self.calls[1][5], "a freshly exchanged token needs no second check")
        self.assertEqual(self.app.cheevos_accounts.account()["token"], "runtime-token")
        self.assertEqual(payload["account"],
                         {"username": "james", "token_set": True, "legacy": False})
        self.assertNotIn("hunter2", json.dumps(payload))
        self.assertNotIn("runtime-token", json.dumps(payload))

    def test_signing_in_to_one_emulator_passes_its_name(self):
        status, payload = self.call("/api/emulation/cheevos/login", "POST",
                                    {"emulator": "retroarch", "username": "james",
                                     "password": "hunter2"})
        self.assertEqual(status, 200, payload)
        self.assertEqual(self.calls[1][0], "retroarch")
        self.assertEqual(self.calls[1][2], "runtime-token")

    def test_a_blank_password_reuses_and_refreshes_the_saved_token(self):
        self.app.cheevos_accounts.save("james", "stored-token")
        status, payload = self.call("/api/emulation/cheevos/login", "POST",
                                    {"emulator": "retroarch", "username": "james"})
        self.assertEqual(status, 200, payload)
        self.assertEqual(self.calls[0], ("verify", "james", "stored-token"))
        self.assertEqual(self.calls[1][2], "refreshed-token")
        self.assertEqual(self.app.cheevos_accounts.account()["token"], "refreshed-token")

    def test_without_any_credential_it_is_a_400(self):
        status, payload = self.call("/api/emulation/cheevos/login", "POST",
                                    {"username": "james"})
        self.assertEqual(status, 400, payload)
        self.assertIn("password", payload["error"])

    def test_a_dry_run_does_not_store_the_account(self):
        status, payload = self.call("/api/emulation/cheevos/login", "POST",
                                    {"username": "james", "password": "hunter2", "dry_run": True})
        self.assertEqual(status, 200, payload)
        self.assertTrue(self.calls[1][4])
        self.assertFalse(self.app.cheevos_accounts.summary()["token_set"])
        self.assertEqual(payload["account"],
                         {"username": "james", "token_set": True, "legacy": False})

    def test_a_rejected_password_keeps_its_status(self):
        from rommarcade.emulibrary import _domain_error

        def refuse(*_args, **_kwargs):
            raise _domain_error("CHEEVOS_LOGIN_REJECTED", "retroachievements.org said no", status=401)

        self.app.emulibrary.cheevos_connect = refuse
        status, payload = self.call("/api/emulation/cheevos/login", "POST",
                                    {"username": "james", "password": "bad"})
        self.assertEqual(status, 401, payload)
        self.assertIn("said no", payload["error"])

    def test_a_dead_saved_token_asks_for_the_password(self):
        from rommarcade.emulibrary import _domain_error

        def refuse(*_args, **_kwargs):
            raise _domain_error("CHEEVOS_LOGIN_REJECTED", "Invalid user/token combination.", status=401)

        self.app.cheevos_accounts.save("james", "old-web-api-key")
        self.app.emulibrary.cheevos_verify = refuse
        status, payload = self.call("/api/emulation/cheevos/login", "POST",
                                    {"username": "james"})
        self.assertEqual(status, 401, payload)
        self.assertIn("Enter your password", payload["error"])

    def test_logging_out_needs_an_emulator(self):
        status, payload = self.call("/api/emulation/cheevos/logout", "POST", {})
        self.assertEqual(status, 400, payload)

    def test_forgetting_the_saved_account_keeps_the_emulator_login(self):
        self.app.cheevos_accounts.save("james", "abcd1234")
        status, payload = self.call("/api/emulation/cheevos/logout", "POST", {"forget": True})
        self.assertEqual(status, 200, payload)
        self.assertEqual(self.calls, [], "forget must not sign an emulator out")
        self.assertFalse(self.app.cheevos_accounts.summary()["token_set"])
