"""Unit and integration tests for RomMArcade (stdlib unittest)."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import shutil
import socketserver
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
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
import sys

sys.path.insert(0, ROOT)

from rommarcade import config as config_mod
from rommarcade.config import ConfigStore, normalize_url
from rommarcade.deeplink import DeepLinkError, DeepLinkQueue, parse_deeplink
from rommarcade.downloads import _free_bytes
from rommarcade.saves import save_root, save_unsupported_reason
from rommarcade.emudeck import (
    ALIASES,
    EmuDeckError,
    build_command,
    ryujinx_game_path,
    choose_core,
    choose_launcher,
    create_library,
    discover_launchers,
    find_platform_dir,
    install_path,
    invalidate_cache as invalidate_emudeck,
    library_roots,
    apply_display,
    _parse_kscreen,
    _parse_wlr,
    _parse_windows,
    _parse_xrandr,
    mark_superseded,
    matches_rom_stem,
    plan_library,
    platform_choices,
    is_multi_file,
    missing_emulator_bios,
    bios_status,
    repair_emulator_bios,
    storage_status,
    sync_cemu_keys,
    migration_move,
    migration_snapshot,
    rom_target_name,
    platform_mapping,
    resolve_roots,
    sanitize_name,
)
from rommarcade.romm import RomMClient
from rommarcade.saves import SyncState, local_saves, build_save_context, folder_hash, SaveSyncService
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

    def _bytes(self, status, data, content_type="application/octet-stream", filename=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parsed = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(parsed.path)
        query = urllib.parse.parse_qs(parsed.query)
        if path == "/api/heartbeat":
            return self._json(200, {"SYSTEM": {"VERSION": "5.4.1-test"}})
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
            return self._json(200, [
                {"id": 13, "name": "NES", "slug": "nes", "fs_slug": "nes", "display_name": "Nintendo Entertainment System", "rom_count": 2, "firmware_count": 1, "url_logo": "/assets/nes.png"},
                {"id": 22, "name": "Switch", "slug": "switch", "fs_slug": "switch", "display_name": "Nintendo Switch", "rom_count": 1, "firmware_count": 0, "url_logo": ""},
            ])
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
            return self._json(200, {**ROM_NES, **self.media_fields()})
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
        if path.startswith("/api/saves/900/content"):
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
    "files": [{"file_name": "1942 (Japan, USA).zip", "file_size_bytes": 12, "is_top_level": True, "file_path": "roms/nes"}],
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
    def test_default_provider_is_emulibrary(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ConfigStore(os.path.join(tmp, "config.json"))
            cfg = store.get()
            self.assertEqual(cfg["emulation"]["provider"], "emulibrary")
            self.assertTrue(cfg["emulation"]["fallback_to_emudeck"])

    def test_manager_switch_is_independent_of_emudeck(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"ROMARCADE_HOME": tmp, "HOME": tmp}):
                app = App(ConfigStore(os.path.join(tmp, "config.json")))
                app.emulibrary.status = lambda: {"available": True, "version": "test", "catalog": {}, "os": {}, "device": {}, "emudeck": {}, "warnings": []}
                app.config.update({"emudeck": {"enabled": False}, "emulation": {"enabled": True}})
                status = app.emulation_status()
                self.assertTrue(status["enabled"])
                self.assertEqual(status["provider"], "emulibrary")
                app.config.update({"emulation": {"enabled": False}})
                status = app.emulation_status()
                self.assertFalse(status["enabled"])
                self.assertEqual(status["provider"], "off")
                app.emulibrary.close()
                app.downloads.shutdown()
                app.updates.stop()

    def test_missing_emulibrary_falls_back_to_emudeck(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"ROMARCADE_HOME": tmp, "HOME": tmp}):
                app = App(ConfigStore(os.path.join(tmp, "config.json")))
                app.emulibrary.status = lambda: {"available": False, "error": "test"}
                status = app.emulation_status()
                self.assertEqual(status["requested"], "emulibrary")
                self.assertEqual(status["provider"], "emudeck")
                self.assertTrue(status["fallback"])
                app.emulibrary.close()
                app.downloads.shutdown()
                app.updates.stop()

    def test_installing_does_not_require_emudeck(self):
        """RomM's Play button installs on whatever provider is active.

        The route used to call `require_emudeck()`, so on the default provider
        (EmuLibrary) a Play press answered "EmuDeck is not the active provider"
        while the same install done by hand worked.
        """
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"ROMARCADE_HOME": tmp, "HOME": tmp}):
                app = App(ConfigStore(os.path.join(tmp, "config.json")))
                app.emulibrary.status = lambda: {"available": True, "version": "test", "catalog": {}, "os": {}, "device": {}, "emudeck": {}, "warnings": []}
                self.assertEqual(app.emulation_status()["provider"], "emulibrary")
                # It must get past the provider gate; what it does next depends on
                # whether the platform has a folder, which is a different answer.
                try:
                    app.require_provider()
                except Exception as exc:  # noqa: BLE001 - the old code raised HttpError here
                    self.fail(f"installing was refused on the active provider: {exc}")
                app.config.update({"emulation": {"enabled": False}})
                with self.assertRaises(Exception) as caught:
                    app.require_provider()
                self.assertIn("turned off", str(caught.exception))
                app.emulibrary.close()
                app.downloads.shutdown()
                app.updates.stop()

    def test_unknown_provider_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"ROMARCADE_HOME": tmp, "HOME": tmp}):
                app = App(ConfigStore(os.path.join(tmp, "config.json")))
                with self.assertRaises(config_mod.ConfigError):
                    app._apply_config({"emulation": {"provider": "not-a-provider"}})
                app.emulibrary.close()
                app.downloads.shutdown()
                app.updates.stop()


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
                store.update({"emulation": {"provider": "emulibrary"}})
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
        cls.store.update({"emulation": {"provider": "emulibrary", "fallback_to_emudeck": True}})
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
        self.assertEqual(emulation["requested"], "emulibrary")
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

    def test_05_switch_provider(self):
        status, _ = self.call("/api/emudeck/rescan", "POST", {})
        self.assertEqual(status, 409, "EmuDeck must not control a machine while EmuLibrary is active")
        status, payload = self.call("/api/config", "PUT", {"emulation": {"provider": "emudeck"}})
        self.assertEqual(status, 200)
        self.assertEqual(payload["config"]["emulation"]["provider"], "emudeck")
        _, status_payload = self.call("/api/status")
        self.assertEqual(status_payload["emulation"]["provider"], "emudeck")
        status, _ = self.call("/api/emulation/install", "POST", {
            "platform": "gc", "emulator": "dolphin", "dry_run": True,
        })
        self.assertEqual(status, 409, "EmuLibrary mutations must stop while EmuDeck is active")
        self.call("/api/config", "PUT", {"emulation": {"provider": "emulibrary"}})

    def test_06_layout(self):
        status, payload = self.call("/api/emulation/layout")
        self.assertEqual(status, 200)
        self.assertIn(payload["preset"], ("portable", "romm", "emudeck"))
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


class UnitTests(unittest.TestCase):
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

        windows = "\\\\.\\DISPLAY1|True|0|0|2560|1440\n\\\\.\\DISPLAY2|False|2560|0|1920|1080\n"
        rows = _parse_windows(windows)
        self.assertEqual([row["label"] for row in rows], ["DISPLAY1", "DISPLAY2"])
        self.assertTrue(rows[0]["primary"])
        self.assertEqual(rows[1]["index"], 1)

        wlr = json.dumps([{"name": "eDP-1", "enabled": True, "modes": [
            {"width": 1280, "height": 800, "current": True}]}])
        rows = _parse_wlr(wlr)
        self.assertEqual((rows[0]["name"], rows[0]["width"], rows[0]["height"]), ("eDP-1", 1280, 800))

    def test_apply_display_asks_the_emulator(self):
        displays = [{"name": "HDMI-A-1", "index": 0}, {"name": "HDMI-A-2", "index": 1}]
        with tempfile.TemporaryDirectory() as tmp:
            cfg = os.path.join(tmp, "launch-display.cfg")
            command, env = apply_display(["/x/retroarch.sh", "-L", "core.so", "game.srm"],
                                         "HDMI-A-2", cfg, displays)
            self.assertEqual(env, {"SDL_VIDEO_FULLSCREEN_DISPLAY": "1"})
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

    def test_secret_masking(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ConfigStore(os.path.join(tmp, "config.json"))
            store.add_server("http://example.test:1", {"mode": "token", "token": "rmm_secret"})
            masked = store.masked()
            self.assertNotIn("rmm_secret", json.dumps(masked))
            self.assertTrue(masked["servers"][0]["auth"]["has_secret"])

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

    def test_platform_aliases(self):
        self.assertEqual(ALIASES["ngc"], ["gc"])
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "gc"))
            self.assertEqual(find_platform_dir("ngc", tmp), "gc")
            self.assertEqual(find_platform_dir("n3ds", tmp), None)
        self.assertEqual(sanitize_name("A/B"), "A-B")
        self.assertEqual(choose_core("nes", {"mesen", "snes9x"}), "mesen")

    def test_missing_platform_folder_keeps_its_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            roms = os.path.join(tmp, "roms")
            os.makedirs(roms)
            self.assertGreater(_free_bytes(os.path.join(roms, "new-system", "game.zip")), 0)
            launchers = [{"id": "retroarch", "name": "RetroArch", "ready": True}]
            empty = platform_mapping(
                {"fs_slug": "nes", "slug": "nes"},
                {"mode": "emudeck", "roms_root": roms, "bios_root": os.path.join(tmp, "bios")},
                launchers, ["mesen"], {},
            )
            self.assertEqual(empty["dir"], "nes")
            self.assertEqual(empty["path"], os.path.join(roms, "nes"))
            self.assertFalse(empty["exists"], "the folder is created by the install")
            rom = {"id": 1, "files": [{"file_name": "game.nes", "is_top_level": True}]}
            self.assertEqual(install_path(rom, empty), os.path.join(roms, "nes", "game.nes"))
            alias = platform_mapping(
                {"fs_slug": "ps1", "slug": "ps1"},
                {"mode": "emudeck", "roms_root": roms, "bios_root": os.path.join(tmp, "bios")},
                [{"id": "duckstation", "name": "DuckStation", "ready": True}], [], {},
            )
            self.assertEqual(alias["dir"], "psx", "the EmuDeck folder name, not RomM's fs_slug")
            self.assertEqual(alias["path"], os.path.join(roms, "psx"))
            library = platform_mapping(
                {"fs_slug": "ps1", "slug": "ps1"},
                {"mode": "library", "roms_root": roms, "bios_root": os.path.join(tmp, "bios")},
                [], [], {},
            )
            self.assertEqual(library["dir"], "ps1", "a plain library keeps the layout it created")
            hostile = platform_mapping(
                {"fs_slug": "../escape", "slug": "escape"},
                {"mode": "emudeck", "roms_root": roms, "bios_root": os.path.join(tmp, "bios")},
                [], [], {},
            )
            self.assertEqual(hostile["path"], "", "a slug cannot escape the ROM root")
            # A root that is not mounted must not turn an install into folders
            # on the system drive.
            absent = platform_mapping(
                {"fs_slug": "nes", "slug": "nes"},
                {"mode": "emudeck", "roms_root": os.path.join(tmp, "missing", "roms"), "bios_root": ""},
                launchers, ["mesen"], {},
            )
            self.assertEqual(absent["dir"], "")
            self.assertEqual(absent["path"], "")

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

    def test_library_plan_and_creation(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan = plan_library("romm", tmp)
            self.assertEqual(plan["roms_root"], os.path.join(tmp, "roms"))
            self.assertEqual(plan["bios_root"], os.path.join(tmp, "bios"))
            result = create_library(
                plan,
                [
                    {"fs_slug": "nes", "game_count": 2},
                    {"fs_slug": "switch", "game_count": 1},
                    {"fs_slug": "empty", "game_count": 0},
                ],
            )
            self.assertEqual(sorted(result["created"]), ["nes", "switch"])
            self.assertTrue(os.path.isdir(os.path.join(tmp, "roms", "nes")))
            self.assertTrue(os.path.isdir(os.path.join(tmp, "bios")))
            self.assertFalse(os.path.exists(os.path.join(tmp, "roms", "empty")))
            # An existing alias-named folder is reused, never duplicated.
            os.makedirs(os.path.join(tmp, "roms", "psx"))
            result = create_library(plan, [{"fs_slug": "ps1", "game_count": 5}])
            self.assertEqual(result["created"], [])
            row = [item for item in result["platforms"] if item["platform"] == "ps1"][0]
            self.assertEqual(row["dir"], "psx")

    def test_library_roots_and_validation(self):
        state = library_roots({"library": {"mode": "custom", "root": "/games/roms"}})
        self.assertEqual(state["roms_root"], "/games/roms")
        self.assertEqual(state["bios_root"], "/games/bios")
        state = library_roots({"library": {"mode": "romm", "root": "/games"}})
        self.assertEqual(state["roms_root"], "/games/roms")
        self.assertEqual(state["bios_root"], "/games/bios")
        with self.assertRaises(Exception):
            plan_library("romm", "relative/folder")
        with self.assertRaises(Exception):
            plan_library("romm", "/")
        with self.assertRaises(Exception):
            plan_library("emudeck", "/games")

    def test_library_overrides_emudeck_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            emu = os.path.join(tmp, "Emulation")
            os.makedirs(os.path.join(emu, "roms"))
            library = os.path.join(tmp, "RomM")
            os.makedirs(os.path.join(library, "roms"))
            roots = resolve_roots(
                {"emudeck": {"root": emu}, "library": {"mode": "romm", "root": library}}
            )
            self.assertEqual(roots["mode"], "library")
            self.assertEqual(roots["roms_root"], os.path.join(library, "roms"))
            self.assertFalse(roots["detected"])

    def test_platform_choices_only_valid_emulators(self):
        launchers = [
            {"id": "retroarch", "name": "RetroArch", "ready": True},
            {"id": "duckstation", "name": "DuckStation", "ready": True},
            {"id": "xenia", "name": "Xenia", "ready": True},
            {"id": "xenia-emu", "name": "Xenia", "ready": False, "superseded": True},
            {"id": "melonds", "name": "melonDS", "ready": False},
        ]
        cores = ["mesen", "snes9x"]
        nes = platform_choices("nes", launchers, cores)
        self.assertEqual(nes["launchers"], ["retroarch"])
        self.assertEqual(nes["cores"], ["mesen"])
        xbox = platform_choices("xbox360", launchers, cores)
        self.assertEqual(xbox["launchers"], ["xenia"])
        self.assertEqual(xbox["cores"], [])
        psx = platform_choices("psx", launchers, cores)
        self.assertEqual(psx["launchers"], ["duckstation"])
        self.assertEqual(psx["cores"], [])
        switch = platform_choices("switch", launchers, cores)
        self.assertEqual(switch["launchers"], [], "no Switch emulator is installed, so none is offered")
        unknown = platform_choices("mystery", launchers, cores)
        self.assertIn("retroarch", unknown["launchers"])
        self.assertEqual(unknown["cores"], ["mesen", "snes9x"])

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

    def test_xbox_uses_xemu_not_retroarch(self):
        launchers = [
            {"id": "retroarch", "name": "RetroArch", "ready": True},
            {"id": "xemu-emu", "name": "xemu", "ready": True},
        ]
        choices = platform_choices("xbox", launchers, ["mesen"])
        self.assertEqual(choices["launchers"], ["xemu-emu"])
        self.assertEqual(choices["cores"], [])
        chosen = choose_launcher("xbox", launchers, {"mesen"})
        self.assertEqual(chosen["id"], "xemu-emu")
        only_retroarch = [{"id": "retroarch", "name": "RetroArch", "ready": True}]
        stub = choose_launcher("xbox", only_retroarch, {"mesen"}) or {}
        self.assertEqual(stub.get("id"), "xemu-emu")
        self.assertTrue(stub.get("stub"))
        self.assertFalse(stub.get("ready"))
        self.assertEqual(platform_choices("xbox", only_retroarch, ["mesen"])["launchers"], [])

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

    def test_xemu_reports_missing_bios(self):
        with tempfile.TemporaryDirectory() as tmp:
            bios = os.path.join(tmp, "bios")
            os.makedirs(bios)
            self.assertEqual(
                missing_emulator_bios("xemu-emu", bios),
                ["mcpx_1.0.bin", "Complex_4627v1.03.bin"],
            )
            mapping = platform_mapping(
                {"fs_slug": "xbox", "slug": "xbox"},
                {"roms_root": os.path.join(tmp, "roms"), "bios_root": bios},
                [{"id": "xemu-emu", "name": "xemu", "ready": True, "path": "/xemu"}],
                [],
                {},
            )
            self.assertEqual(mapping["launcher"], "xemu-emu")
            self.assertEqual(mapping["bios_required"], ["mcpx_1.0.bin", "Complex_4627v1.03.bin"])
            self.assertEqual(mapping["bios_missing"], ["mcpx_1.0.bin", "Complex_4627v1.03.bin"])
            with open(os.path.join(bios, "MCPX_1.0.BIN"), "wb") as handle:
                handle.write(b"\0" * 512)
            with open(os.path.join(bios, "Complex_4627v1.03.bin"), "wb") as handle:
                handle.write(b"\0" * (1024 * 1024))
            self.assertEqual(missing_emulator_bios("xemu-emu", bios), [], "names match case-insensitively")
            self.assertEqual(missing_emulator_bios("retroarch", bios), [])

    def test_migration_moves_missing_files_into_the_active_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            outer = os.path.join(tmp, "Emulation")
            active = os.path.join(outer, "Emulation")
            os.makedirs(os.path.join(outer, "bios"))
            os.makedirs(os.path.join(outer, "roms", "nes"))
            os.makedirs(os.path.join(active, "bios"))
            os.makedirs(os.path.join(active, "roms"))
            with open(os.path.join(outer, "bios", "bios.bin"), "wb") as handle:
                handle.write(b"bios")
            with open(os.path.join(outer, "roms", "nes", "game.nes"), "wb") as handle:
                handle.write(b"game")
            roots = {
                "root": active, "bios_root": os.path.join(active, "bios"),
                "roms_root": os.path.join(active, "roms"),
            }
            with patch("rommarcade.emudeck.resolve_roots", return_value=roots):
                plan = migration_snapshot({"emudeck": {"root": tmp}})
                self.assertEqual(plan["totals"]["move_files"], 2)
                result = migration_move({"emudeck": {"root": tmp}})
            self.assertEqual(result["moved_files"], 2)
            self.assertTrue(os.path.isfile(os.path.join(active, "bios", "bios.bin")))
            self.assertTrue(os.path.isfile(os.path.join(active, "roms", "nes", "game.nes")))
            self.assertFalse(os.path.exists(os.path.join(outer, "bios", "bios.bin")))

    def test_dreamcast_bios_requirements_are_platform_level(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = os.path.join(tmp, "dreamcast")
            os.makedirs(folder)
            with open(os.path.join(folder, "dc_boot.bin"), "wb") as handle:
                handle.write(b"\0" * (2 * 1024 * 1024))
            with open(os.path.join(folder, "dc_flash.bin"), "wb") as handle:
                handle.write(b"\0" * (128 * 1024))
            status = {entry["name"]: entry["status"] for entry in bios_status("flycast", tmp, "dreamcast")}
            self.assertEqual(status, {"dc_boot.bin": "present", "dc_flash.bin": "present"})
            self.assertEqual(missing_emulator_bios("flycast", tmp, "dreamcast"), [])
            root_only = os.path.join(tmp, "root-only")
            os.makedirs(root_only)
            with open(os.path.join(root_only, "dc_boot.bin"), "wb") as handle:
                handle.write(b"\0" * (2 * 1024 * 1024))
            misplaced = {entry["name"]: entry for entry in bios_status("flycast", root_only, "dreamcast")}
            self.assertEqual(misplaced["dc_boot.bin"]["status"], "misplaced")
            self.assertTrue(misplaced["dc_boot.bin"]["can_repair"])

    def test_storage_status_reads_the_xemu_disk_and_eeprom(self):
        with tempfile.TemporaryDirectory() as tmp:
            storage = os.path.join(tmp, "storage", "xemu")
            os.makedirs(storage)
            missing = storage_status("xemu-emu", os.path.join(tmp, "storage"))
            self.assertEqual({entry["kind"]: entry["status"] for entry in missing},
                             {"hdd": "missing", "eeprom": "missing"})
            header = bytearray(64)
            header[:4] = b"QFI\xfb"
            header[4:8] = (3).to_bytes(4, "big")
            header[24:32] = (8 * 1024 ** 3).to_bytes(8, "big")
            with open(os.path.join(storage, "xbox_hdd.qcow2"), "wb") as handle:
                handle.write(bytes(header))
            with open(os.path.join(storage, "eeprom.bin"), "wb") as handle:
                handle.write(b"\0" * 256)
            status = {entry["kind"]: entry for entry in storage_status("xemu-emu", os.path.join(tmp, "storage"))}
            self.assertEqual(status["hdd"]["status"], "present")
            self.assertEqual(status["hdd"]["virtual_size"], 8 * 1024 ** 3)
            self.assertEqual(status["eeprom"]["status"], "present")

    def test_a_corrupt_zip_is_rejected_before_launch(self):
        with tempfile.TemporaryDirectory() as tmp:
            launcher = os.path.join(tmp, "retroarch.sh")
            with open(launcher, "w") as handle:
                handle.write("")
            os.chmod(launcher, 0o755)
            game = os.path.join(tmp, "Sonic Labyrinth (U) [!].zip")
            with open(game, "w") as handle:
                handle.write("<!DOCTYPE html><html>Just a moment...</html>")
            with self.assertRaises(EmuDeckError):
                build_command(
                    {"launcher": "retroarch", "launcher_path": launcher, "name": "Game Gear", "core": "genesis_plus_gx"},
                    game,
                )

    def test_ryujinx_picks_a_game_file_from_an_install_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            launcher = os.path.join(tmp, "ryujinx.sh")
            with open(launcher, "w") as handle:
                handle.write("")
            os.chmod(launcher, 0o755)
            game = os.path.join(tmp, "Pikmin 3 Deluxe")
            os.makedirs(game)
            base = os.path.join(game, "Pikmin 3 Deluxe [0100f4c009322000] [v0].nsp")
            update = os.path.join(game, "Pikmin 3 Deluxe [0100F4C009322800] [v65536].nsp")
            with open(base, "wb") as handle:
                handle.write(b"base-content")
            with open(update, "wb") as handle:
                handle.write(b"update")
            self.assertEqual(ryujinx_game_path(game), base)
            command = build_command(
                {"launcher": "ryujinx", "launcher_path": launcher, "name": "Switch"}, game
            )
            self.assertEqual(command[-1], base)
            bare = os.path.join(tmp, "loose")
            os.makedirs(bare)
            with self.assertRaises(EmuDeckError):
                build_command(
                    {"launcher": "ryujinx", "launcher_path": launcher, "name": "Switch"}, bare
                )

    def test_cemu_uses_g_and_merges_the_disc_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            launcher = os.path.join(tmp, "cemu.sh")
            with open(launcher, "w") as handle:
                handle.write("")
            os.chmod(launcher, 0o755)
            game = os.path.join(tmp, "Wind Waker HD.wux")
            with open(game, "wb") as handle:
                handle.write(b"wux")
            command = build_command(
                {"launcher": "cemu", "launcher_path": launcher, "name": "Wii U"}, game
            )
            self.assertEqual(command[-2:], ["-g", game])

            bios = os.path.join(tmp, "bios")
            os.makedirs(bios)
            source = os.path.join(bios, "keys.txt")
            target = os.path.join(tmp, "Cemu", "keys.txt")
            os.makedirs(os.path.dirname(target))
            common = "A" * 32
            disc = "B" * 32
            with open(source, "w") as handle:
                handle.write(f"{common}\n{disc}\n")
            with open(target, "w") as handle:
                handle.write(f"{common}\n")
            result = sync_cemu_keys(tmp, target)
            self.assertEqual(result["status"], "updated")
            self.assertEqual(result["added"], 1)
            self.assertTrue(result["backup"])
            with open(target) as handle:
                keys = handle.read()
            self.assertIn(common, keys)
            self.assertIn(disc, keys)

    def test_xemu_launches_an_iso_with_dvd_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            launcher = os.path.join(tmp, "xemu-emu.sh")
            with open(launcher, "w") as handle:
                handle.write("")
            os.chmod(launcher, 0o755)
            game = os.path.join(tmp, "Jet Set Radio Future")
            os.makedirs(game)
            iso = os.path.join(game, "rommarcade.iso")
            with open(iso, "w") as handle:
                handle.write("")
            command = build_command(
                {"launcher": "xemu-emu", "launcher_path": launcher, "name": "Xbox"}, game
            )
            self.assertEqual(command[-2:], ["-dvd_path", iso])
            bare = os.path.join(tmp, "loose")
            os.makedirs(bare)
            with self.assertRaises(EmuDeckError):
                build_command(
                    {"launcher": "xemu-emu", "launcher_path": launcher, "name": "Xbox"}, bare
                )

    def test_bios_status_finds_misplaced_and_repairs(self):
        with tempfile.TemporaryDirectory() as tmp:
            bios = os.path.join(tmp, "bios")
            platform = os.path.join(bios, "xbox")
            os.makedirs(platform)
            with open(os.path.join(platform, "Complex_4627.bin"), "wb") as handle:
                handle.write(b"\0" * (1024 * 1024))
            with open(os.path.join(platform, "mcpx_1.0.bin"), "wb") as handle:
                handle.write(b"\0" * 100)
            status = {entry["name"]: entry for entry in bios_status("xemu-emu", bios, "xbox")}
            self.assertEqual(status["Complex_4627v1.03.bin"]["status"], "misplaced")
            self.assertTrue(status["Complex_4627v1.03.bin"]["can_repair"])
            self.assertEqual(status["mcpx_1.0.bin"]["status"], "invalid")
            self.assertEqual(status["mcpx_1.0.bin"]["actual_size"], 100)
            result = repair_emulator_bios("xemu-emu", bios, "xbox")
            self.assertEqual([item["name"] for item in result["copied"]], ["Complex_4627v1.03.bin"])
            self.assertTrue(os.path.isfile(os.path.join(bios, "Complex_4627v1.03.bin")))
            self.assertEqual(result["failed"][0]["name"], "mcpx_1.0.bin")
            self.assertIn("expected", result["failed"][0]["reason"])

    def test_storage_base_follows_emudeck_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            outer = os.path.join(tmp, "Emulation")
            nested = os.path.join(outer, "Emulation")
            for root in (outer, nested):
                os.makedirs(os.path.join(root, "roms", "nes"))
            with mock.patch("rommarcade.emudeck._read_settings", return_value={"storagePath": outer}):
                roots = resolve_roots({"emudeck": {"root": tmp}})
                self.assertEqual(
                    roots["root"], nested,
                    "a storage base must resolve to the tree EmuDeck's launchers use",
                )
                explicit = resolve_roots({"emudeck": {"root": outer}})
                self.assertEqual(explicit["root"], outer, "an explicit Emulation folder wins")

    def test_superseded_duplicate_launcher(self):
        launchers = [
            {"id": "xenia", "name": "Xenia", "ready": True},
            {"id": "xenia-emu", "name": "Xenia", "ready": False},
            {"id": "melonds", "name": "melonDS", "ready": False},
        ]
        flags = {l["id"]: l["superseded"] for l in mark_superseded(launchers)}
        self.assertFalse(flags["xenia"])
        self.assertTrue(flags["xenia-emu"], "a dead variant beside a working launcher is not missing")
        self.assertFalse(flags["melonds"], "a lone dead launcher is still a missing emulator")

    def test_proton_launcher_readiness(self):
        """EmuDeck's Xenia is a Proton .exe; it is installed without an AppImage."""
        with tempfile.TemporaryDirectory() as tmp:
            emu = os.path.join(tmp, "Emulation")
            launchers = os.path.join(emu, "tools", "launchers")
            xbox = os.path.join(emu, "roms", "xbox360")
            os.makedirs(launchers)
            os.makedirs(xbox)
            exe = os.path.join(xbox, "xenia_canary.exe")
            with open(exe, "wb") as handle:
                handle.write(b"MZ")
            script = os.path.join(launchers, "xenia.sh")
            with open(script, "w", encoding="utf-8") as handle:
                handle.write(
                    "#!/usr/bin/env bash\n"
                    '. "$HOME/.config/EmuDeck/backend/functions/all.sh"\n'
                    'PROTONLAUNCH="${toolsPath}/proton-launch.sh"\n'
                    'XENIA="$romsPath/xbox360/xenia_canary.exe"\n'
                    '"${PROTONLAUNCH}" -p "Experimental" -- "${XENIA}" "${@}"\n'
                )
            os.chmod(script, 0o755)
            emu_script = os.path.join(launchers, "xenia-emu.sh")
            with open(emu_script, "w", encoding="utf-8") as handle:
                handle.write(
                    "#!/usr/bin/env bash\n"
                    'XENIA="$HOME/Applications/NoSuchXeniaVariant.AppImage"\n'
                    '"$XENIA" "${@}"\n'
                )
            os.chmod(emu_script, 0o755)
            found = discover_launchers(launchers, set(), emu)
            entry = [item for item in found if item["id"] == "xenia"][0]
            self.assertTrue(entry["ready"], entry)
            self.assertTrue(entry["backend"].startswith("proton:"))
            self.assertFalse([item for item in found if item["id"] == "xenia-emu"][0]["ready"])
            chosen = choose_launcher("xbox360", found) or {}
            self.assertEqual(chosen.get("id"), "xenia")
            mapping = platform_mapping(
                {"fs_slug": "xbox360", "slug": "xbox360"},
                {"roms_root": os.path.join(emu, "roms")},
                found,
                [],
                {"xbox360": {"dir": "xbox360", "launcher": "xenia-emu"}},
            )
            self.assertEqual(mapping["launcher"], "xenia")
            self.assertTrue(mapping["launcher_ready"])
            os.unlink(exe)
            found = discover_launchers(launchers, set(), emu)
            entry = [item for item in found if item["id"] == "xenia"][0]
            self.assertFalse(entry["ready"], entry)


class IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="rommarcade-test-")
        cls.fake = ThreadingHTTPServer(("127.0.0.1", 0), FakeRomM)
        cls.fake_port = cls.fake.server_address[1]
        threading.Thread(target=cls.fake.serve_forever, daemon=True).start()

        os.environ["ROMARCADE_HOME"] = os.path.join(cls.tmp, "home")
        os.environ["HOME"] = os.path.join(cls.tmp, "user")
        os.makedirs(os.path.join(os.environ["HOME"], ".var/app/org.libretro.RetroArch/config/retroarch/cores"), exist_ok=True)
        open(os.path.join(os.environ["HOME"], ".var/app/org.libretro.RetroArch/config/retroarch/cores/mesen_libretro.so"), "w").close()

        cls.emu = os.path.join(cls.tmp, "Emulation")
        for sub in ("roms/nes", "roms/switch", "bios", "tools/launchers"):
            os.makedirs(os.path.join(cls.emu, sub), exist_ok=True)
        launcher = os.path.join(cls.emu, "tools/launchers/retroarch.sh")
        cls.args_file = os.path.join(cls.tmp, "launcher-args.txt")
        with open(launcher, "w") as handle:
            handle.write(f"#!/bin/sh\nprintf '%s\\n' \"$@\" > {cls.args_file}\n")
        os.chmod(launcher, 0o755)

        cls.store = ConfigStore()
        cls.store.add_server(f"http://127.0.0.1:{cls.fake_port}", {"mode": "token", "token": TOKEN})
        cls.store.update({"emudeck": {"root": cls.emu}, "emulation": {"provider": "emudeck"}})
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
        cls.fake.shutdown()
        cls.fake.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)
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
        self.assertIn("installer", payload["emudeck"])

    def test_01b_window_fullscreen_needs_a_shell(self):
        """`serve` has no window, and says so instead of pretending."""
        status, payload = self.call("/api/window/fullscreen", "POST", {})
        self.assertEqual(status, 409)
        self.assertIn("browser", payload["error"])

    def test_01c_window_fullscreen_asks_the_shell(self):
        """The route is a thin wire to whatever the desktop shell registered."""
        calls = []

        def control(fullscreen=None):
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
        self.assertEqual(by["nes"]["local"]["launcher_url"], "https://www.retroarch.com/")
        self.assertTrue(by["nes"]["logo_url"].startswith("/api/platform-logo/"))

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

    def test_02b_emudeck_rescan(self):
        status, payload = self.call("/api/emudeck/rescan", "POST", {})
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["detected"])
        self.assertTrue(payload["launchers"])
        self.assertEqual(payload["options"]["nes"]["launchers"], ["retroarch"])
        self.assertIn("mesen", payload["options"]["nes"]["cores"])
        self.assertEqual(payload["options"]["switch"]["launchers"], [])

    def test_02c_save_state_preference_persists(self):
        status, payload = self.call("/api/config", "PUT", {"save_sync": {"states_enabled": False}})
        self.assertEqual(status, 200, payload)
        self.assertFalse(payload["config"]["save_sync"]["states_enabled"])
        status, payload = self.call("/api/config", "PUT", {"save_sync": {"states_enabled": True}})
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["config"]["save_sync"]["states_enabled"])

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
        # EmuDeck only creates the system folders selected during its own
        # setup. A missing folder must not hide the install: the catalogue
        # target is used and the install creates it.
        os.rmdir(os.path.join(self.emu, "roms", "nes"))
        invalidate_emudeck()
        self.app._cache_clear()
        _, platforms = self.call("/api/platforms")
        nes = next(p for p in platforms["platforms"] if p["fs_slug"] == "nes")
        self.assertEqual(nes["local"]["dir"], "nes")
        self.assertEqual(nes["local"]["path"], os.path.join(self.emu, "roms", "nes"))
        self.assertFalse(nes["local"]["exists"])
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
        with patch("rommarcade.emudeck.list_displays", return_value={"source": "test", "displays": fake}):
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
        self.assertIn("/js/app.js", body)

    def test_12_log_and_debug(self):
        status, payload = self.call("/api/debug")
        self.assertEqual(status, 200)
        self.assertEqual(payload["product"], "RomMArcade")
        status, payload = self.call("/api/log?lines=5")
        self.assertEqual(status, 200)
        self.assertIsInstance(payload["lines"], list)

    def test_13_emudeck_toggle(self):
        try:
            status, payload = self.call("/api/config", "PUT", {"emudeck": {"enabled": False}})
            self.assertEqual(status, 200)
            self.assertFalse(payload["config"]["emudeck"]["enabled"])
            _, status_payload = self.call("/api/status")
            self.assertFalse(status_payload["emudeck"]["enabled"])
            _, platforms = self.call("/api/platforms")
            self.assertFalse(next(p for p in platforms["platforms"] if p["fs_slug"] == "nes")["local"]["enabled"])
            code, payload = self.call("/api/install", "POST", {"rom_id": 180})
            self.assertEqual(code, 409)
            self.assertIn("off", payload["error"].lower())
        finally:
            self.call("/api/config", "PUT", {"emudeck": {"enabled": True}})

    def test_14_uninstall_with_saves(self):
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
        status, payload = self.call("/api/installs/180/uninstall", "POST", {"remove_saves": True})
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["removed"])
        self.assertEqual(payload["saves_removed"], 2)
        self.assertFalse(os.path.exists(os.path.join(self.emu, "roms/nes/1942 (Japan, USA).zip")))
        self.assertFalse(os.path.exists(save_file))
        self.assertFalse(os.path.exists(state_file))
        _, installs = self.call("/api/installs")
        self.assertFalse(any(i["rom_id"] == 180 for i in installs["installs"]))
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
        os.makedirs(os.path.join(os.environ["HOME"], ".var/app/org.libretro.RetroArch/config/retroarch/cores"), exist_ok=True)
        open(os.path.join(os.environ["HOME"], ".var/app/org.libretro.RetroArch/config/retroarch/cores/mesen_libretro.so"), "w").close()

        cls.emu = os.path.join(cls.tmp, "Emulation")
        for sub in ("roms/nes", "saves/retroarch/saves", "saves/retroarch/states", "bios", "tools/launchers"):
            os.makedirs(os.path.join(cls.emu, sub), exist_ok=True)
        cls.save_dir = os.path.join(cls.emu, "saves/retroarch/saves")
        cls.state_dir = os.path.join(cls.emu, "saves/retroarch/states")
        cls.marker = os.path.join(cls.tmp, "launch-save.txt")
        cls.args_file = os.path.join(cls.tmp, "launcher-args.txt")
        launcher = os.path.join(cls.emu, "tools/launchers/retroarch.sh")
        with open(launcher, "w") as handle:
            handle.write(
                "#!/bin/sh\n"
                f"printf '%s\\n' \"$@\" > {cls.args_file}\n"
                f'cat "{cls.save_dir}/1942 (Japan, USA).srm" > "{cls.marker}" 2>/dev/null || echo missing > "{cls.marker}"\n'
            )
        os.chmod(launcher, 0o755)

        cls.store = ConfigStore()
        cls.store.add_server(f"http://127.0.0.1:{cls.fake_port}", {"mode": "token", "token": TOKEN})
        cls.store.update({"emudeck": {"root": cls.emu}, "emulation": {"provider": "emudeck"}})
        server_id = cls.store.active_server()["id"]
        cls.store.update({"save_sync": {"enabled": True, "play_gate": True,
                                        "devices": {server_id: {"mode": "explicit", "device_id": "dev-test"}}}})
        cls.app = App(cls.store)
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
        cls.fake.shutdown()
        cls.fake.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)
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
            rom, rom["mapping"], self.emu, self.app.client(), self.app.active_server()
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

    def test_12_retroarch_uses_its_emulator_save_folder(self):
        self.assertEqual(
            save_root("/tmp/Emulation", "nes", "retroarch"),
            "/tmp/Emulation/saves/retroarch/saves",
        )
        self.assertEqual(
            save_root("/tmp/Emulation", "nes"),
            "/tmp/Emulation/saves/nes",
        )

    def test_13_structured_emulators_report_save_sync_unavailable(self):
        self.assertIn("not implemented", save_unsupported_reason({"launcher": "dolphin-emu"}))
        self.assertIn("not implemented", save_unsupported_reason({"launcher": "ryujinx"}))
        self.assertEqual(save_unsupported_reason({"launcher": "retroarch"}), "")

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

    def test_09_local_scan_ignores_our_artifacts(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("Game.srm", "Game.srm.pre-restore-20261126-110357",
                         "Game.srm.part", ".Game.srm.tmp"):
                with open(os.path.join(tmp, name), "wb") as handle:
                    handle.write(b"x")
            os.makedirs(os.path.join(tmp, ".rommarcade", "backups"))
            self.assertEqual([save.name for save in local_saves(tmp, "Game")], ["Game.srm"])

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

        cls.store = ConfigStore()
        cls.store.add_server(f"http://127.0.0.1:{cls.fake_port}", {"mode": "token", "token": TOKEN})
        cls.store.update({"emulation": {"provider": "emudeck"}})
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
        cls.fake.shutdown()
        cls.fake.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)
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
        self.assertFalse(payload["configured"])
        self.assertTrue(payload["suggestions"]["romm"].endswith("RomM"))
        rows = {row["platform"]: row for row in payload["platforms"]}
        self.assertIn("nes", rows)
        self.assertEqual(rows["nes"]["games"], 1)
        self.assertEqual(rows["nes"]["folder"], "nes")
        self.assertFalse(rows["nes"]["exists"])
        _, status_payload = self.call("/api/status")
        self.assertEqual(status_payload["emudeck"]["mode"], "")
        self.assertFalse(status_payload["emudeck"]["detected"])
        self.assertFalse(status_payload["emudeck"]["usable"])

    def test_02_create_mirror_layout(self):
        root = os.path.join(self.tmp, "RomM")
        status, payload = self.call("/api/library", "POST", {"mode": "romm", "root": root})
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["library"]["configured"])
        self.assertEqual(payload["library"]["roms_root"], os.path.join(root, "roms"))
        self.assertEqual(payload["library"]["bios_root"], os.path.join(root, "bios"))
        self.assertEqual(sorted(payload["created"]), ["nes", "switch"])
        for sub in ("roms/nes", "roms/switch", "bios"):
            self.assertTrue(os.path.isdir(os.path.join(root, sub)), sub)

    def test_03_platforms_and_status_use_library(self):
        status, payload = self.call("/api/platforms")
        self.assertEqual(status, 200, payload)
        by = {p["fs_slug"]: p for p in payload["platforms"]}
        self.assertEqual(by["nes"]["local"]["dir"], "nes")
        self.assertTrue(by["nes"]["local"]["exists"])
        self.assertEqual(by["nes"]["local"]["launcher"], "")
        _, status_payload = self.call("/api/status")
        self.assertEqual(status_payload["emudeck"]["mode"], "library")
        self.assertTrue(status_payload["emudeck"]["usable"])
        self.assertFalse(status_payload["emudeck"]["detected"])
        self.assertEqual(
            status_payload["emudeck"]["library"]["roms_root"],
            os.path.join(self.tmp, "RomM", "roms"),
        )

    def test_04_install_works_without_emudeck(self):
        # A plain library uses its own layout; a missing system folder is
        # created by the first install rather than blocking it.
        os.rmdir(os.path.join(self.tmp, "RomM", "roms", "nes"))
        invalidate_emudeck()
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
        self.assertIn("launcher", payload["error"].lower())

    def test_05_clear_setup(self):
        status, payload = self.call("/api/library", "POST", {"mode": "later"})
        self.assertEqual(status, 200, payload)
        self.assertFalse(payload["library"]["configured"])
        # Clearing the choice must not delete folders or installed games.
        self.assertTrue(os.path.isdir(os.path.join(self.tmp, "RomM", "roms", "nes")))
        _, status_payload = self.call("/api/status")
        self.assertEqual(status_payload["emudeck"]["mode"], "")
        self.assertFalse(status_payload["emudeck"]["usable"])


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

        cls.store = ConfigStore()
        cls.store.add_server(f"http://127.0.0.1:{cls.fake.server_address[1]}", {"mode": "token", "token": TOKEN})
        cls.store.update({"emulation": {"provider": "emudeck"}})
        cls.app = App(cls.store)
        cls.httpd = Server(("127.0.0.1", 0), Handler, cls.app)
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.app.downloads.shutdown()
        cls.fake.shutdown()
        cls.fake.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)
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


class CemuSaveTests(unittest.TestCase):
    """Cemu saves are title-id folders under the MLC, synced as folder zips."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="rommarcade-cemu-")
        cls.old_home = os.environ.get("HOME")
        cls.old_arcade = os.environ.get("ROMARCADE_HOME")
        os.environ["HOME"] = os.path.join(cls.tmp, "home")
        os.environ["ROMARCADE_HOME"] = os.path.join(cls.tmp, "rommarcade")
        os.makedirs(os.environ["HOME"], exist_ok=True)
        cls.mlc = os.path.join(os.environ["HOME"], ".local", "share", "Cemu", "mlc01")
        cls.title_dir = os.path.join(cls.mlc, "usr", "save", "00050000", "10184d00")
        os.makedirs(os.path.join(cls.title_dir, "meta"), exist_ok=True)
        with open(os.path.join(cls.title_dir, "meta", "meta.xml"), "w", encoding="utf-8") as handle:
            handle.write(
                '<?xml version="1.0" encoding="utf-8"?>\n<menu>\n'
                "  <title_id type=\"hexBinary\" length=\"8\">0005000010184D00</title_id>\n"
                "  <longname_en>Yoshi&apos;s Woolly World</longname_en>\n"
                "  <shortname_en>Yoshi&apos;s Woolly World</shortname_en>\n"
                "</menu>\n"
            )
        cls.rom = {
            "id": 400,
            "name": "Yoshi's Woolly World",
            "platform_fs_slug": "wiiu",
            "title_id": "",
            "fs_name": "Yoshi's Woolly World (USA) (En,Fr,Es).wux",
            "fs_name_no_ext": "Yoshi's Woolly World (USA) (En,Fr,Es)",
            "fs_size_bytes": 100,
            "files": [{
                "file_name": "Yoshi's Woolly World (USA) (En,Fr,Es).wux",
                "is_top_level": True,
                "category": "game",
            }],
        }
        cls.mapping = {"launcher": "cemu", "launcher_name": "Cemu", "dir": "wiiu"}
        cls.server = {"id": "s1", "url": "http://example.test"}

    @classmethod
    def tearDownClass(cls):
        if cls.old_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = cls.old_home
        if cls.old_arcade is None:
            os.environ.pop("ROMARCADE_HOME", None)
        else:
            os.environ["ROMARCADE_HOME"] = cls.old_arcade
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        shutil.rmtree(os.path.join(self.title_dir, "user"), ignore_errors=True)
        state_file = os.path.join(os.environ["ROMARCADE_HOME"], "save-sync.json")
        if os.path.exists(state_file):
            os.unlink(state_file)
        self.store = ConfigStore()
        self.store.update({"save_sync": {"devices": {"s1": {"mode": "explicit", "device_id": "device-test"}}}})
        self.service = SaveSyncService(self.store, lambda message: None, "device-test")
        self.service.state = SyncState(state_file)

    def write_save(self, text="SERVER"):
        folder = os.path.join(self.title_dir, "user", "80000001")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "save.dat"), "w", encoding="utf-8") as handle:
            handle.write(text)
        return folder

    def test_01_context_finds_the_title_by_meta_name(self):
        self.assertEqual(save_unsupported_reason({"launcher": "cemu"}), "")
        context = build_save_context(self.rom, self.mapping, "")
        self.assertEqual(context.kind, "cemu")
        self.assertEqual(context.title_id, "0005000010184d00")
        self.assertEqual(context.stem, "user")
        self.assertEqual(context.root, self.title_dir)
        self.assertEqual(context.saves, [])

        self.write_save("PROGRESS")
        context = build_save_context(self.rom, self.mapping, "")
        self.assertEqual(len(context.saves), 1)
        save = context.saves[0]
        self.assertTrue(save.is_dir)
        self.assertEqual(save.name, "00050000-10184d00")
        self.assertEqual(save.path, os.path.join(self.title_dir, "user"))
        self.assertTrue(save.hash)

    def test_02_meta_folder_name_is_not_required(self):
        # Cemu's log is the fallback when the save folder has no meta yet.
        log = os.path.join(os.environ["HOME"], ".local", "share", "Cemu", "log.txt")
        with open(log, "w", encoding="utf-8") as handle:
            handle.write(
                "[11:10:08.207] Base: /games/Yoshi's Woolly World (USA) (En,Fr,Es).wux [WUD]\n"
                "[11:10:10.940] TitleId: 00050000-10184d00\n"
            )
        shutil.rmtree(os.path.join(self.title_dir, "meta"), ignore_errors=True)
        try:
            context = build_save_context(self.rom, self.mapping, "")
            self.assertEqual(context.title_id, "0005000010184d00")
        finally:
            os.makedirs(os.path.join(self.title_dir, "meta"), exist_ok=True)
            with open(os.path.join(self.title_dir, "meta", "meta.xml"), "w", encoding="utf-8") as handle:
                handle.write(
                    '<?xml version="1.0" encoding="utf-8"?>\n<menu>\n'
                    "  <title_id type=\"hexBinary\" length=\"8\">0005000010184D00</title_id>\n"
                    "  <longname_en>Yoshi&apos;s Woolly World</longname_en>\n"
                    "</menu>\n"
                )

    def test_03_download_then_upload_a_folder_save(self):
        self.write_save("SERVER")
        expected = os.path.join(self.tmp, "expected")
        shutil.rmtree(expected, ignore_errors=True)
        os.makedirs(os.path.join(expected, "80000001"))
        with open(os.path.join(expected, "80000001", "save.dat"), "w", encoding="utf-8") as handle:
            handle.write("SERVER")
        server_hash = folder_hash(expected)
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as bundle:
            bundle.writestr("80000001/save.dat", "SERVER")
        client = _CemuClient(buffer.getvalue(), server_hash)
        shutil.rmtree(os.path.join(self.title_dir, "user"), ignore_errors=True)
        os.makedirs(os.path.join(self.title_dir, "user"), exist_ok=True)

        summary = self.service.before_play(self.rom, self.mapping, "", client, self.server)
        self.assertEqual(summary["status"], "synced", summary)
        self.assertEqual(summary["downloaded"], 1, summary)
        restored = os.path.join(self.title_dir, "user", "80000001", "save.dat")
        with open(restored, "r", encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "SERVER")
        self.assertEqual(client.confirmed, [(900, "device-test", server_hash)])

        with open(restored, "w", encoding="utf-8") as handle:
            handle.write("LOCAL")
        after = self.service.after_play(self.rom, self.mapping, "", client, self.server)
        self.assertEqual(after["status"], "synced", after)
        self.assertEqual(after["uploaded"], 1, after)
        upload = client.uploaded[-1]
        self.assertEqual(upload["slot"], "autosave")
        self.assertEqual(upload["file_name"], "00050000-10184d00.zip")
        with zipfile.ZipFile(io.BytesIO(upload["data"])) as bundle:
            self.assertEqual(bundle.read("80000001/save.dat"), b"LOCAL")

    def test_04_restore_writes_the_user_subtree_and_promotes(self):
        os.makedirs(os.path.join(self.title_dir, "user", "80000001"), exist_ok=True)
        with open(os.path.join(self.title_dir, "user", "80000001", "stale.txt"), "w", encoding="utf-8") as handle:
            handle.write("STALE")
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as bundle:
            bundle.writestr("80000001/save.dat", "RESTORED")
        client = _CemuClient(buffer.getvalue(), "hash")
        client.row = {
            "id": 900, "rom_id": 400, "file_name": "00050000-10184d00.zip",
            "slot": "autosave", "emulator": "cemu", "file_size_bytes": 10,
            "content_hash": "hash", "updated_at": "2026-11-29T10:00:00+00:00",
        }
        result = self.service.restore_save(self.rom, self.mapping, "", client, self.server, 900)
        self.assertEqual(result["file"], "00050000-10184d00")
        with open(os.path.join(self.title_dir, "user", "80000001", "save.dat"), "r", encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "RESTORED")
        self.assertFalse(os.path.exists(os.path.join(self.title_dir, "user", "80000001", "stale.txt")))
        self.assertTrue(client.uploaded)

    def test_05_upload_local_from_the_saves_panel(self):
        self.write_save("PANEL")
        client = _CemuClient(b"", "hash")
        result = self.service.upload_local(
            self.rom, self.mapping, "", client, self.server, "00050000-10184d00"
        )
        self.assertEqual(result["file"], "00050000-10184d00")
        upload = client.uploaded[-1]
        self.assertEqual(upload["slot"], "autosave")
        with zipfile.ZipFile(io.BytesIO(upload["data"])) as bundle:
            self.assertEqual(bundle.read("80000001/save.dat"), b"PANEL")

    def test_06_no_save_yet_is_a_reason_not_a_crash(self):
        log = os.path.join(os.environ["HOME"], ".local", "share", "Cemu", "log.txt")
        if os.path.exists(log):
            os.unlink(log)
        context = build_save_context({**self.rom, "name": "Twilight Princess HD"}, self.mapping, "")
        self.assertEqual(context.title_id, "")
        self.assertIn("Play it once", context.reason)
        # restore meta for the other tests
        os.makedirs(os.path.join(self.title_dir, "meta"), exist_ok=True)
        with open(os.path.join(self.title_dir, "meta", "meta.xml"), "w", encoding="utf-8") as handle:
            handle.write(
                '<?xml version="1.0" encoding="utf-8"?>\n<menu>\n'
                "  <title_id type=\"hexBinary\" length=\"8\">0005000010184D00</title_id>\n"
                "  <longname_en>Yoshi&apos;s Woolly World</longname_en>\n"
                "</menu>\n"
            )


class _FakeResponse:
    def __init__(self, data, content_type="application/octet-stream"):
        self._data = data
        self.headers = {"Content-Type": content_type}

    def read(self, size=-1):
        return self._data if size < 0 else self._data[:size]

    def close(self):
        pass


class _CemuClient:
    def __init__(self, server_zip, server_hash):
        self.server_zip = server_zip
        self.server_hash = server_hash
        self.confirmed = []
        self.uploaded = []
        self.row = {}

    def sync_negotiate(self, payload):
        return {"operations": [{
            "action": "download", "rom_id": 400, "save_id": 900, "slot": "autosave",
            "file_name": "00050000-10184d00.zip", "reason": "server has a save",
            "server_updated_at": "2026-11-29T10:00:00+00:00",
            "server_content_hash": self.server_hash,
        }]}

    def open_save_content(self, save_id, device_id="", optimistic=False):
        return _FakeResponse(self.server_zip, "application/zip")

    def save(self, save_id):
        return self.row

    def confirm_save_downloaded(self, save_id, device_id, content_hash=None):
        self.confirmed.append((save_id, device_id, content_hash))
        return {}

    def upload_save(self, rom_id, data, **kwargs):
        self.uploaded.append({"rom_id": rom_id, "data": data, **kwargs})
        return {"id": 901, "content_hash": kwargs.get("content_hash")}

    def saves(self, rom_id=None, **params):
        return [self.row] if self.row else []


if __name__ == "__main__":
    unittest.main(verbosity=2)
