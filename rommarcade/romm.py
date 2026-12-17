"""A small client for the RomM HTTP API.

RomM (and the ROMulus fork) accepts Bearer client tokens and HTTP Basic
credentials on every API route.  Covers under /assets are public, but the
client never assumes that: the cover proxy uses the same auth headers.
"""

from __future__ import annotations

import http.client
import json
import os
import shutil
import socket
import ssl
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any, Iterable

from . import USER_AGENT, tls
from .config import auth_headers, normalize_url


class RomMError(Exception):
    """An error returned by a RomM server (or the network in front of it).

    `kind` names the failures that carry no HTTP status: the client wraps
    URLError, timeouts and InvalidURL into this exception, so the original type
    that could have told "did not answer" from "answered badly" is gone by the
    time a caller sees it.  `offline` is a server that never answered;
    `not_configured` is an address this app cannot even form a request for.
    """

    def __init__(self, message: str, status: int = 0, detail: Any = None, kind: str = ""):
        super().__init__(message)
        self.status = status
        self.detail = detail
        self.kind = kind

    @property
    def auth_failed(self) -> bool:
        return self.status in (401, 403)


class RomMClient:
    def __init__(
        self,
        base_url: str,
        auth: dict[str, Any] | None = None,
        tls_verify: bool = True,
        timeout: float = 25.0,
    ):
        self.base_url = normalize_url(base_url)
        self.auth = auth or {"mode": "none"}
        self.timeout = timeout
        self._headers = {
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        }
        self._headers.update(auth_headers(self.auth))
        if tls_verify:
            self._context: ssl.SSLContext | None = tls.verified_context()
        else:
            self._context = ssl.create_default_context()
            self._context.check_hostname = False
            self._context.verify_mode = ssl.CERT_NONE

    # -- plumbing ---------------------------------------------------------
    def url(self, path: str, params: dict[str, Any] | None = None) -> str:
        if not path.startswith("/"):
            path = "/" + path
        # RomM's asset paths carry a `?ts=2026-08-06 18:34:24` suffix with raw
        # spaces; keep the query structure, encode only what cannot be sent.
        path = urllib.parse.quote(path, safe="/:?&=%+@~!$,;'()*[]")
        url = self.base_url + path
        if params:
            encoded = urllib.parse.urlencode(
                {k: v for k, v in params.items() if v is not None},
                doseq=True,
            )
            if encoded:
                url += ("&" if "?" in url else "?") + encoded
        return url

    def _open(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        body: Any = None,
        timeout: float | None = None,
        headers: dict[str, str] | None = None,
        data: bytes | None = None,
        content_type: str | None = None,
    ):
        request_headers = dict(self._headers)
        if data is not None:
            if content_type:
                request_headers["Content-Type"] = content_type
        elif body is not None:
            data = json.dumps(body).encode("utf-8")
            request_headers["Content-Type"] = "application/json"
        if headers:
            request_headers.update(headers)
        request = urllib.request.Request(
            self.url(path, params), data=data, method=method, headers=request_headers
        )
        try:
            return urllib.request.urlopen(
                request, timeout=timeout or self.timeout, context=self._context
            )
        except urllib.error.HTTPError as exc:
            detail = _error_detail(exc)
            message, status = _describe_http_error(exc, detail)
            exc.close()
            raise RomMError(message, status, detail=detail) from None
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            raise RomMError(f"No RomM server answered at {self.base_url} ({reason}).",
                            kind="offline") from None
        except (TimeoutError, socket.timeout):
            raise RomMError(f"The RomM server at {self.base_url} timed out.",
                            kind="offline") from None
        except http.client.InvalidURL as exc:
            # A malformed port or host reaches `urlopen` as InvalidURL, which is
            # an HTTPException, not an OSError.  Untyped, it escaped every
            # handler and turned /api/status into a 500 on every boot.
            raise RomMError(f"No RomM server answered at {self.base_url} ({exc}).",
                            kind="not_configured") from None

    def json(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        body: Any = None,
        timeout: float | None = None,
    ) -> Any:
        with self._open(method, path, params, body, timeout) as response:
            raw = response.read()
        if not raw:
            return None
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise RomMError("The server answered with something that was not JSON.") from None

    def open(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        timeout: float | None = None,
        headers: dict[str, str] | None = None,
    ):
        """Open a streaming GET; the caller owns the response.

        `headers` carries the browser's `Range` through to RomM, so seeking in an
        audio track costs a partial read instead of the whole file.
        """
        return self._open("GET", path, params, timeout=timeout, headers=headers)

    # -- endpoints --------------------------------------------------------
    def heartbeat(self) -> dict[str, Any]:
        return self.json("GET", "/api/heartbeat") or {}

    def me(self) -> dict[str, Any]:
        return self.json("GET", "/api/users/me") or {}

    def refresh_achievements(self, user_id: int, *, incremental: bool = True) -> bool:
        """Ask RomM to re-read this account's RetroAchievements progression.

        RomM holds the awards behind both its own game page and this app's
        Achievements tab, and it only refreshes them on its own schedule, at
        the end of a play session it recorded itself, or when asked.  A native
        launch is invisible to it, so the session's awards stay unclaimed until
        something asks; the job is queued (202) and lands a few seconds later.
        Returns False when the server has no such route, so an older RomM is a
        missing nicety rather than a failed launch.
        """
        try:
            self.json("POST", f"/api/users/{int(user_id)}/ra/refresh",
                      body={"incremental": bool(incremental)})
        except RomMError as exc:
            if exc.status in (404, 405):
                return False
            raise
        return True

    def platforms(self) -> list[dict[str, Any]]:
        data = self.json("GET", "/api/platforms")
        return data if isinstance(data, list) else []

    def supported_platforms(self) -> list[dict[str, Any]]:
        """RomM's catalogue, including platforms this library has not added.

        Entries for a platform that is not in the database carry `id: -1`;
        `add_platform` is what creates the folder and the row.
        """
        data = self.json("GET", "/api/platforms/supported")
        return data if isinstance(data, list) else []

    def add_platform(self, fs_slug: str) -> dict[str, Any]:
        """Create a platform folder in RomM and scan it."""
        data = self.json(
            "POST", "/api/platforms", body={"fs_slug": fs_slug}, timeout=120
        )
        return data if isinstance(data, dict) else {}

    def update_platform(self, platform_id: int, *, custom_name: str | None = None) -> dict[str, Any]:
        """Set the name RomM shows for a platform.

        `fs_slug` is the folder, so a custom platform's display name is a
        separate write; a supported platform keeps its provider name.
        """
        body: dict[str, Any] = {}
        if custom_name is not None:
            body["custom_name"] = custom_name
        if not body:
            return {}
        data = self.json("PUT", f"/api/platforms/{int(platform_id)}", body=body)
        return data if isinstance(data, dict) else {}

    def roms(
        self,
        platform_ids: Iterable[int] | None = None,
        search: str | None = None,
        limit: int = 60,
        offset: int = 0,
        order_by: str | None = None,
        order_dir: str = "asc",
        with_files: bool = False,
        rom_ids: Iterable[int] | None = None,
        with_provider_metadata: bool | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "limit": max(1, min(int(limit), 500)),
            "offset": max(0, int(offset)),
            "with_total": "true",
        }
        ids = list(platform_ids or [])
        if ids:
            params["platform_ids"] = ids
        wanted = list(rom_ids or [])
        if wanted:
            params["rom_ids"] = wanted
        if search:
            params["search_term"] = search
        if order_by:
            params["order_by"] = order_by
            params["order_dir"] = order_dir
        if with_files:
            params["with_files"] = "true"
        if with_provider_metadata is not None:
            params["with_provider_metadata"] = "true" if with_provider_metadata else "false"
        data = self.json("GET", "/api/roms", params)
        if isinstance(data, list):  # very old builds
            return {"items": data, "total": len(data), "limit": params["limit"], "offset": params["offset"]}
        return data

    def rom(self, rom_id: int) -> dict[str, Any]:
        return self.json("GET", f"/api/roms/{int(rom_id)}") or {}

    def similar_roms(self, rom_id: int, limit: int = 12) -> list[dict[str, Any]]:
        """Library games RomM's similarity index relates to this one."""
        data = self.json("GET", f"/api/roms/{int(rom_id)}/similar",
                         {"limit": max(1, min(int(limit), 50))})
        return data if isinstance(data, list) else []

    def rom_by_igdb(self, igdb_id: int) -> dict[str, Any] | None:
        """The local ROM an IGDB id belongs to, or None when it is not here."""
        try:
            return self.json("GET", "/api/roms/by-metadata-provider",
                             {"igdb_id": int(igdb_id)})
        except RomMError as exc:
            if exc.status == 404:
                return None
            raise

    # -- collections ------------------------------------------------------
    def collections(self) -> list[dict[str, Any]]:
        data = self.json("GET", "/api/collections")
        return data if isinstance(data, list) else []

    def smart_collections(self) -> list[dict[str, Any]]:
        data = self.json("GET", "/api/collections/smart")
        return data if isinstance(data, list) else []

    def virtual_collections(self, kind: str = "collection") -> list[dict[str, Any]]:
        """The read-only groupings RomM builds from metadata, one kind at a time.

        `kind` is RomM's own axis: collection, franchise, genre, mode, company,
        publisher, developer or all. The parameter is required by the route.
        """
        data = self.json("GET", f"/api/collections/virtual?type={urllib.parse.quote(kind)}")
        return data if isinstance(data, list) else []

    def collection_roms(self, collection_id: int, limit: int = 150, order_by: str = "name",
                        offset: int = 0, smart: bool = False) -> dict[str, Any]:
        params: dict[str, Any] = {
            "limit": max(1, min(int(limit), 500)),
            "offset": max(0, int(offset)),
            "with_total": "true",
            ("smart_collection_id" if smart else "collection_id"): int(collection_id),
        }
        if order_by:
            params["order_by"] = order_by
        data = self.json("GET", "/api/roms", params)
        return data if isinstance(data, dict) else {"items": [], "total": 0}

    def _form(self, fields: dict[str, Any]):
        """RomM's collection writes are multipart forms, not JSON bodies."""
        boundary = "RomMArcade" + uuid.uuid4().hex
        parts: list[bytes] = []
        for name, value in fields.items():
            if value is None:
                continue
            text = json.dumps(value) if isinstance(value, list) else str(value)
            parts.append(
                f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'
                f"{text}\r\n".encode("utf-8"))
        body = b"".join(parts) + f"--{boundary}--\r\n".encode("utf-8")
        return body, f"multipart/form-data; boundary={boundary}"

    def create_collection(self, name: str, description: str = "", rom_ids: Iterable[int] | None = None,
                          is_public: bool = False, is_favorite: bool = False) -> dict[str, Any]:
        # `rom_ids` is not part of RomM's create form: the roms are added next.
        # `is_favorite` is a query flag, like `is_public`; it marks the user's
        # favorites collection, which is what a rom-level favorite means in RomM.
        body, content_type = self._form({"name": name, "description": description})
        params = {"is_public": "true" if is_public else "false",
                  "is_favorite": "true" if is_favorite else "false"}
        with self._open("POST", "/api/collections", params,
                        data=body, content_type=content_type, timeout=60) as response:
            raw = response.read()
        created = json.loads(raw.decode("utf-8")) if raw else {}
        ids = [int(value) for value in (rom_ids or [])]
        if created.get("id") and ids:
            return self.add_collection_roms(int(created["id"]), ids)
        return created

    def update_collection(self, collection_id: int, *, name: str | None = None,
                          description: str | None = None, rom_ids: Iterable[int] | None = None,
                          is_public: bool | None = None) -> dict[str, Any]:
        params: dict[str, Any] = {}
        if is_public is not None:
            params["is_public"] = "true" if is_public else "false"
        fields: dict[str, Any] = {}
        if name is not None:
            fields["name"] = name
        if description is not None:
            fields["description"] = description
        # Form is required by RomM: this replaces membership, so callers must pass
        # the whole list (the app reads it back before a rename).
        fields["rom_ids"] = json.dumps([int(value) for value in (rom_ids or [])])
        body, content_type = self._form(fields)
        with self._open("PUT", f"/api/collections/{int(collection_id)}", params,
                        data=body, content_type=content_type, timeout=60) as response:
            raw = response.read()
        return json.loads(raw.decode("utf-8")) if raw else {}

    def delete_collection(self, collection_id: int) -> Any:
        return self.json("DELETE", f"/api/collections/{int(collection_id)}")

    def add_collection_roms(self, collection_id: int, rom_ids: Iterable[int]) -> dict[str, Any]:
        return self.json("POST", f"/api/collections/{int(collection_id)}/roms",
                         body={"rom_ids": [int(value) for value in rom_ids]}, timeout=60) or {}

    def remove_collection_roms(self, collection_id: int, rom_ids: Iterable[int]) -> dict[str, Any]:
        return self.json("DELETE", f"/api/collections/{int(collection_id)}/roms",
                         body={"rom_ids": [int(value) for value in rom_ids]}, timeout=60) or {}

    def firmware(self, platform_id: int) -> list[dict[str, Any]]:
        data = self.json("GET", "/api/firmware", {"platform_id": int(platform_id)})
        if isinstance(data, dict):
            data = data.get("items", [])
        return data if isinstance(data, list) else []

    def upload_firmware(self, platform_id: int, file_name: str, content: bytes) -> dict[str, Any]:
        """Upload one BIOS file to RomM (multipart, replacing a same-named file)."""
        boundary = "RomMArcade" + uuid.uuid4().hex
        safe = str(file_name).replace('"', "_").replace("\r", "_").replace("\n", "_")
        # RomM declares platform_id as a plain int, so FastAPI reads it from the
        # query string; only the file belongs in the multipart body.
        head = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="files"; filename="{safe}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n"
        ).encode("utf-8")
        tail = f"\r\n--{boundary}--\r\n".encode("utf-8")
        with self._open(
            "POST",
            "/api/firmware",
            {"platform_id": int(platform_id)},
            data=head + content + tail,
            content_type=f"multipart/form-data; boundary={boundary}",
            timeout=180,
        ) as response:
            raw = response.read()
        return json.loads(raw.decode("utf-8")) if raw else {}

    def upload_firmware_file(self, platform_id: int, file_name: str, path: str,
                             timeout: float = 1800) -> dict[str, Any]:
        """Upload one BIOS file to RomM from disk, without buffering it.

        RomM takes one multipart part per upload.  A PS3 system update is 206 MB
        and a PS4 one about 460 MB, so the body is assembled in a spool file and
        streamed with an explicit Content-Length — urllib would otherwise fall
        back to chunked encoding, which a proxy in front of RomM may refuse.
        """
        boundary = "RomMArcade" + uuid.uuid4().hex
        safe = str(file_name).replace('"', "_").replace("\r", "_").replace("\n", "_")
        head = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="files"; filename="{safe}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n"
        ).encode("utf-8")
        tail = f"\r\n--{boundary}--\r\n".encode("utf-8")
        spool = tempfile.NamedTemporaryFile(
            prefix="romm-firmware-", suffix=".multipart", delete=False
        )
        try:
            with spool:
                spool.write(head)
                with open(path, "rb") as source:
                    shutil.copyfileobj(source, spool, 1024 * 1024)
                spool.write(tail)
                total = spool.tell()
            with open(spool.name, "rb") as body, self._open(
                "POST",
                "/api/firmware",
                {"platform_id": int(platform_id)},
                data=body,
                headers={"Content-Length": str(total)},
                content_type=f"multipart/form-data; boundary={boundary}",
                timeout=timeout,
            ) as response:
                raw = response.read()
        finally:
            try:
                os.unlink(spool.name)
            except OSError:
                pass
        return json.loads(raw.decode("utf-8")) if raw else {}

    def delete_firmware(self, firmware_id: int) -> dict[str, Any]:
        return self.json(
            "POST",
            "/api/firmware/delete",
            body={"firmware": [int(firmware_id)], "delete_from_fs": [int(firmware_id)]},
        ) or {}

    def patch_rom(self, file_id: int, *, patch_file_id: int | None = None,
                  patch_file: tuple[str, bytes] | None = None,
                  output_file_name: str | None = None,
                  archive_member: str | None = None):
        """Open the patcher response; the caller streams and closes it.

        RomM applies the patch server-side and returns the patched ROM as the
        body, with `X-Patch-Validated` saying whether the patch's source
        checksum matched the base file.
        """
        boundary = "RomMArcade" + uuid.uuid4().hex
        parts: list[bytes] = []

        def field(name: str, value: Any) -> None:
            if value is None:
                return
            parts.append((f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"'
                          f"\r\n\r\n{value}\r\n").encode("utf-8"))

        field("patch_file_id", None if patch_file_id is None else int(patch_file_id))
        field("output_file_name", output_file_name)
        field("archive_member_name", archive_member)
        if patch_file is not None:
            name, content = patch_file
            safe = str(name).replace('"', "_").replace("\r", "_").replace("\n", "_")
            parts.append((
                f'--{boundary}\r\nContent-Disposition: form-data; name="patch_file";'
                f' filename="{safe}"\r\nContent-Type: application/octet-stream\r\n\r\n'
            ).encode("utf-8"))
            parts.append(content)
            parts.append(b"\r\n")
        body = b"".join(parts) + f"--{boundary}--\r\n".encode("utf-8")
        return self._open(
            "POST",
            f"/api/roms/{int(file_id)}/patch",
            data=body,
            content_type=f"multipart/form-data; boundary={boundary}",
            timeout=3600,
        )

    def content_path(self, rom_id: int, file_name: str) -> str:
        quoted = urllib.parse.quote(str(file_name), safe="")
        return f"/api/roms/{int(rom_id)}/content/{quoted}"

    # -- removing game files ----------------------------------------------
    def delete_rom_file(self, rom_id: int, file_id: int) -> Any:
        """Remove one RomFile row and its bytes from the server.

        RomM asks for the `roms.delete` permission on top of the `roms.write`
        scope: this destroys library content, not a side asset.
        """
        return self.json(
            "DELETE", f"/api/roms/{int(rom_id)}/files/{int(file_id)}"
        )

    def delete_rom(self, rom_id: int) -> dict[str, Any]:
        """Remove a whole game: the row, its files on disk and its resources."""
        return self.json(
            "POST",
            "/api/roms/delete",
            body={"roms": [int(rom_id)], "delete_from_fs": [int(rom_id)]},
        ) or {}

    # -- media (manuals, walkthroughs, screenshots) -----------------------
    def media_file_path(self, file_id: int, file_name: str) -> str:
        """RomM serves a RomFile row's bytes under the *file* id, not the ROM id."""
        quoted = urllib.parse.quote(str(file_name), safe="")
        return f"/api/roms/{int(file_id)}/files/content/{quoted}"

    def open_media_file(self, file_id: int, file_name: str):
        """Open one media file's bytes; the caller owns the response."""
        return self.open(self.media_file_path(file_id, file_name), timeout=180)

    def _multipart_upload(
        self,
        path: str,
        params: dict[str, Any] | None,
        field_name: str,
        file_name: str,
        content: bytes,
        timeout: float = 180,
    ) -> Any:
        """Post one file as multipart/form-data with the part named after it.

        RomM's document routes look the part up by the name in the
        `X-Upload-Filename` header, so both carry the same file name.
        """
        boundary = "----rommarcade" + uuid.uuid4().hex
        ascii_name = file_name.encode("ascii", "replace").decode("ascii").replace('"', "_")
        quoted = urllib.parse.quote(file_name)
        part_name = (field_name or ascii_name or "file").replace('"', "_")
        head = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{part_name}"; filename="{ascii_name}"; '
            f"filename*=UTF-8''{quoted}\r\n"
            "Content-Type: application/octet-stream\r\n\r\n"
        ).encode("utf-8")
        body = head + content + f"\r\n--{boundary}--\r\n".encode("ascii")
        with self._open(
            "POST",
            path,
            params,
            data=body,
            content_type=f"multipart/form-data; boundary={boundary}",
            headers={"X-Upload-Filename": file_name},
            timeout=timeout,
        ) as response:
            raw = response.read()
        if not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise RomMError("The server answered that upload with something that was not JSON.") from None

    def upload_rom_doc(self, rom_id: int, category: str, file_name: str, content: bytes) -> Any:
        """Upload a manual or walkthrough into its own subfolder on RomM."""
        kind = "manuals" if str(category) == "manual" else "walkthroughs"
        return self._multipart_upload(
            f"/api/roms/{int(rom_id)}/{kind}/files", None, file_name, file_name, content
        )

    def add_gamefaqs_walkthrough(self, rom_id: int, url: str) -> Any:
        return self.json(
            "POST",
            f"/api/roms/{int(rom_id)}/walkthroughs/gamefaqs",
            body={"url": str(url)},
            timeout=120,
        )

    def delete_rom_doc(self, rom_id: int, category: str, file_id: int) -> Any:
        kind = "manuals" if str(category) == "manual" else "walkthroughs"
        return self.json("DELETE", f"/api/roms/{int(rom_id)}/{kind}/files/{int(file_id)}")

    def redownload_manual(self, rom_id: int) -> Any:
        return self.json("POST", f"/api/roms/{int(rom_id)}/manuals/redownload", timeout=180)

    def delete_manual(self, rom_id: int) -> Any:
        return self.json("DELETE", f"/api/roms/{int(rom_id)}/manuals")

    def upload_screenshot(self, rom_id: int, file_name: str, content: bytes) -> Any:
        return self._multipart_upload(
            "/api/screenshots", {"rom_id": int(rom_id)}, "screenshotFile", file_name, content
        )

    def delete_screenshot(self, screenshot_id: int) -> Any:
        return self.json("DELETE", f"/api/screenshots/{int(screenshot_id)}")

    def firmware_path(self, firmware_id: int, file_name: str) -> str:
        quoted = urllib.parse.quote(str(file_name), safe="")
        return f"/api/firmware/{int(firmware_id)}/content/{quoted}"

    def open_content(self, rom_id: int, file_name: str, file_ids: Iterable[int] | None = None,
                     offset: int = 0):
        """Open a game file's bytes, optionally from an offset.

        An interrupted install leaves a `.part` on disk; asking for the tail
        turns "start the 4 GB disc again" into "fetch what is missing" when the
        server honours Range (a 206), and RomM does.
        """
        params = None
        ids = list(file_ids or [])
        if ids:
            params = {"file_ids": ids}
        headers = {"Range": f"bytes={int(offset)}-"} if int(offset) > 0 else None
        return self.open(self.content_path(rom_id, file_name), params, timeout=90, headers=headers)

    # -- saves and sync ---------------------------------------------------
    def register_device(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self.json("POST", "/api/devices", body=payload) or {}

    def sync_negotiate(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self.json("POST", "/api/sync/negotiate", body=payload) or {}

    def open_save_content(
        self,
        save_id: int,
        device_id: str | None = None,
        optimistic: bool = True,
        session_id: int | None = None,
        core: str | None = None,
    ):
        """Open a save's bytes; the caller owns the response.

        With `core`, RomM converts the save for the emulator that downloads it
        (a melonDS DS save becomes a DeSmuME one) and may answer with several
        files zipped; without it the stored file is served as it is.
        """
        params: dict[str, Any] = {
            "device_id": device_id or None,
            "optimistic": "true" if optimistic else "false",
            "session_id": session_id,
            "core": core or None,
        }
        return self.open(f"/api/saves/{int(save_id)}/content", params, timeout=120)

    def confirm_save_downloaded(
        self, save_id: int, device_id: str, content_hash: str | None = None
    ) -> dict[str, Any]:
        return self.json(
            "POST",
            f"/api/saves/{int(save_id)}/downloaded",
            body={"device_id": device_id, "content_hash": content_hash},
        ) or {}

    def upload_save(
        self,
        rom_id: int,
        data: bytes,
        *,
        file_name: str,
        emulator: str | None = None,
        slot: str | None = None,
        device_id: str | None = None,
        content_hash: str | None = None,
        overwrite: bool = False,
        session_id: int | None = None,
    ) -> dict[str, Any]:
        """POST one save as multipart/form-data (stdlib only)."""
        boundary = "----rommarcade" + uuid.uuid4().hex
        ascii_name = file_name.encode("ascii", "replace").decode("ascii").replace('"', "_")
        quoted = urllib.parse.quote(file_name)
        head = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="saveFile"; filename="{ascii_name}"; '
            f"filename*=UTF-8''{quoted}\r\n"
            "Content-Type: application/octet-stream\r\n\r\n"
        ).encode("ascii")
        body = head + data + f"\r\n--{boundary}--\r\n".encode("ascii")
        params = {
            "rom_id": int(rom_id),
            "emulator": emulator or None,
            "slot": slot or None,
            "device_id": device_id or None,
            "content_hash": content_hash or None,
            "overwrite": "true" if overwrite else None,
            "session_id": session_id,
        }
        with self._open(
            "POST",
            "/api/saves",
            params,
            data=body,
            content_type=f"multipart/form-data; boundary={boundary}",
            timeout=120,
        ) as response:
            raw = response.read()
        if not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise RomMError("The server answered a save upload with something that was not JSON.") from None

    def saves(self, rom_id: int | None = None, **params: Any) -> list[dict[str, Any]]:
        query: dict[str, Any] = dict(params)
        if rom_id is not None:
            query["rom_id"] = int(rom_id)
        data = self.json("GET", "/api/saves", query or None)
        if isinstance(data, dict):
            data = data.get("items") or data.get("saves") or []
        return data if isinstance(data, list) else []

    def push_snapshot(
        self,
        rom_file_id: int,
        *,
        save_id: int,
        label: str = "default",
        channel_id: str | None = None,
        device_id: str | None = None,
        emulator: str | None = None,
        core: str | None = None,
        expected_current_id: int | None = None,
    ) -> dict[str, Any]:
        """File a save the server already holds as a snapshot in a channel.

        RomM's save channels version saves as snapshots; a save uploaded through
        the older slot API is only a legacy row until a snapshot names it, which
        the UI shows as "Older client".  `copy_of` makes the server copy its own
        bytes, so this costs one request and no second upload.

        `channel_id` is what attaches the snapshot to the channel the upload landed
        in.  A label alone names a *new* channel — RomM never looks one up by name.
        """
        manifest: dict[str, Any] = {
            "rom_file_id": int(rom_file_id),
            "save": {"copy_of": int(save_id)},
        }
        if channel_id:
            manifest["channel_id"] = str(channel_id)
        else:
            manifest["label"] = label or "default"
        if expected_current_id is not None:
            manifest["expected_current_id"] = int(expected_current_id)
        if emulator:
            manifest["emulator"] = emulator
        if core:
            manifest["core"] = core
        return self.push_snapshot_manifest(manifest, device_id=device_id)

    def push_snapshot_manifest(
        self, manifest: dict[str, Any], device_id: str | None = None
    ) -> dict[str, Any]:
        """POST one snapshot manifest; no bytes travel, all its hashes are held.

        This is the shape every channel action uses: restoring an older snapshot
        nests it as `parent_snapshot_id`, forking names a new `label` with no
        `channel_id`, and a push from this machine names the save it holds with
        `copy_of`. A 409 carries the branch the server kept.
        """
        boundary = "----rommarcade" + uuid.uuid4().hex
        body = (
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="manifest"\r\n'
            "Content-Type: application/json\r\n\r\n"
            f"{json.dumps(manifest)}\r\n"
            f"--{boundary}--\r\n"
        ).encode("utf-8")
        with self._open(
            "POST",
            "/api/snapshots",
            {"device_id": device_id or None},
            data=body,
            content_type=f"multipart/form-data; boundary={boundary}",
            timeout=120,
        ) as response:
            raw = response.read()
        if not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return {}

    def channels(self, rom_file_id: int | None = None, **params: Any) -> list[dict[str, Any]]:
        """The channels on one ROM file, each with its current snapshot."""
        query: dict[str, Any] = dict(params)
        if rom_file_id is not None:
            query["rom_file_id"] = int(rom_file_id)
        data = self.json("GET", "/api/channels", query or None)
        if isinstance(data, dict):
            data = data.get("items") or []
        return data if isinstance(data, list) else []

    def snapshots(self, channel_id: str, limit: int = 50,
                  cursor: int | str | None = None) -> list[dict[str, Any]]:
        """One channel's snapshot history, newest first."""
        query: dict[str, Any] = {"channel_id": str(channel_id), "limit": int(limit)}
        if cursor not in (None, ""):
            query["cursor"] = str(cursor)
        data = self.json("GET", "/api/snapshots", query)
        if isinstance(data, dict):
            data = data.get("items") or []
        return data if isinstance(data, list) else []

    def set_snapshot_pinned(self, snapshot_id: int, is_pinned: bool) -> dict[str, Any]:
        return self.json(
            "PATCH", f"/api/snapshots/{int(snapshot_id)}",
            body={"is_pinned": bool(is_pinned)},
        ) or {}

    # -- save states ------------------------------------------------------
    def states(self, rom_id: int | None = None, **params: Any) -> list[dict[str, Any]]:
        """Every save state RomM holds for a ROM (or the whole account)."""
        query: dict[str, Any] = dict(params)
        if rom_id is not None:
            query["rom_id"] = int(rom_id)
        data = self.json("GET", "/api/states", query or None)
        if isinstance(data, dict):
            data = data.get("items") or data.get("states") or []
        return data if isinstance(data, list) else []

    def state(self, state_id: int) -> dict[str, Any]:
        return self.json("GET", f"/api/states/{int(state_id)}") or {}

    def open_state_content(self, state_id: int):
        """Open a save state's bytes; the caller owns the response."""
        return self.open(f"/api/states/{int(state_id)}/content", timeout=180)

    def upload_state(
        self,
        rom_id: int,
        data: bytes,
        *,
        file_name: str,
        emulator: str | None = None,
        core: str | None = None,
    ) -> dict[str, Any]:
        """POST one save state as multipart/form-data (stdlib only)."""
        boundary = "----rommarcade" + uuid.uuid4().hex
        ascii_name = file_name.encode("ascii", "replace").decode("ascii").replace('"', "_")
        quoted = urllib.parse.quote(file_name)
        head = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="stateFile"; filename="{ascii_name}"; '
            f"filename*=UTF-8''{quoted}\r\n"
            "Content-Type: application/octet-stream\r\n\r\n"
        ).encode("ascii")
        body = head + data + f"\r\n--{boundary}--\r\n".encode("ascii")
        params = {
            "rom_id": int(rom_id),
            "emulator": emulator or None,
            "core": core or None,
        }
        with self._open(
            "POST",
            "/api/states",
            params,
            data=body,
            content_type=f"multipart/form-data; boundary={boundary}",
            timeout=180,
        ) as response:
            raw = response.read()
        if not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise RomMError("The server answered a save-state upload with something that was not JSON.") from None

    def save(self, save_id: int) -> dict[str, Any]:
        return self.json("GET", f"/api/saves/{int(save_id)}") or {}

    def delete_saves(self, save_ids: Iterable[int]) -> Any:
        return self.json("POST", "/api/saves/delete", body={"saves": [int(i) for i in save_ids]})

    def delete_states(self, state_ids: Iterable[int]) -> Any:
        return self.json("POST", "/api/states/delete", body={"states": [int(i) for i in state_ids]})

    def update_save_favorite(self, save_id: int, is_favorite: bool) -> dict[str, Any]:
        return self.json(
            "PUT", f"/api/saves/{int(save_id)}/favorite", body={"is_favorite": bool(is_favorite)}
        ) or {}

    def update_save_labels(self, save_id: int, labels: Iterable[str]) -> dict[str, Any]:
        return self.json(
            "PUT", f"/api/saves/{int(save_id)}/labels", body={"labels": list(labels)}
        ) or {}

    def update_save_visibility(self, save_id: int, is_public: bool) -> dict[str, Any]:
        return self.json(
            "PUT", f"/api/saves/{int(save_id)}/visibility", body={"is_public": bool(is_public)}
        ) or {}

    def rename_save(self, save_id: int, file_name: str) -> dict[str, Any]:
        return self.json(
            "PUT", f"/api/saves/{int(save_id)}/file-name", body={"file_name": str(file_name)}
        ) or {}

    # -- notes ------------------------------------------------------------
    def notes(self, rom_id: int, **params: Any) -> list[dict[str, Any]]:
        data = self.json("GET", f"/api/roms/{int(rom_id)}/notes", params=params or None)
        if not isinstance(data, list):
            return []
        return [note for note in data if isinstance(note, dict)]

    def create_note(self, rom_id: int, title: str, content: str,
                    is_public: bool = False, tags: Iterable[str] = ()) -> dict[str, Any]:
        return self.json("POST", f"/api/roms/{int(rom_id)}/notes", body={
            "title": str(title).strip(),
            "content": str(content),
            "is_public": bool(is_public),
            "tags": [str(tag) for tag in tags],
        }) or {}

    def update_note(self, rom_id: int, note_id: int, title: str, content: str,
                    is_public: bool = False, tags: Iterable[str] = ()) -> dict[str, Any]:
        return self.json("PUT", f"/api/roms/{int(rom_id)}/notes/{int(note_id)}", body={
            "title": str(title).strip(),
            "content": str(content),
            "is_public": bool(is_public),
            "tags": [str(tag) for tag in tags],
        }) or {}

    def delete_note(self, rom_id: int, note_id: int) -> Any:
        return self.json("DELETE", f"/api/roms/{int(rom_id)}/notes/{int(note_id)}")

    # -- jukebox ----------------------------------------------------------
    def music_stats(self) -> dict[str, Any]:
        return self.json("GET", "/api/music/stats") or {}

    def music_tracks(self, **params: Any) -> dict[str, Any]:
        return self.json("GET", "/api/music/tracks", params=params or None) or {}

    def music_favorites(self, **params: Any) -> dict[str, Any]:
        return self.json("GET", "/api/music/favorites", params=params or None) or {}

    def music_facet(self, kind: str, **params: Any) -> dict[str, Any]:
        """`games`, `albums`, `artists`, `genres`, `platforms`, `years`, `game-genres`."""
        return self.json("GET", f"/api/music/{str(kind)}", params=params or None) or {}

    def set_music_favorite(self, rom_file_ids: Iterable[int], favorite: bool = True) -> Any:
        return self.json(
            "POST" if favorite else "DELETE",
            "/api/music/favorites",
            body={"rom_file_ids": [int(ident) for ident in rom_file_ids]},
        )

    def music_playlists(self) -> list[dict[str, Any]]:
        data = self.json("GET", "/api/music/playlists")
        return [row for row in data if isinstance(row, dict)] if isinstance(data, list) else []

    def music_playlist_tracks(self, playlist_id: int, **params: Any) -> dict[str, Any]:
        return self.json(
            "GET", f"/api/music/playlists/{int(playlist_id)}/tracks", params=params or None
        ) or {}

    def rom_soundtracks(self, rom_id: int) -> list[dict[str, Any]]:
        data = self.json("GET", f"/api/roms/{int(rom_id)}/soundtracks/metadata")
        return [row for row in data if isinstance(row, dict)] if isinstance(data, list) else []

    def upload_rom_soundtrack(self, rom_id: int, file_name: str, content: bytes) -> Any:
        """A soundtrack file lands in the game's `soundtrack/` folder on RomM."""
        return self._multipart_upload(
            f"/api/roms/{int(rom_id)}/soundtracks", None, file_name, file_name, content,
            timeout=600,
        )

    def delete_rom_soundtrack(self, rom_id: int, file_id: int) -> Any:
        return self.json("DELETE", f"/api/roms/{int(rom_id)}/soundtracks/{int(file_id)}")

    # -- uploads ----------------------------------------------------------
    UPLOAD_CHUNK = 16 * 1024 * 1024

    def upload_start(self, platform_id: int, file_name: str, total_size: int,
                     total_chunks: int) -> dict[str, Any]:
        """Open a chunked upload session; RomM caps a chunk at 64 MB."""
        headers = {
            "x-upload-platform": str(int(platform_id)),
            "x-upload-filename": str(file_name),
            "x-upload-total-size": str(int(total_size)),
            "x-upload-total-chunks": str(int(total_chunks)),
        }
        with self._open("POST", "/api/roms/upload/start", headers=headers, timeout=60) as response:
            raw = response.read()
        return json.loads(raw.decode("utf-8")) if raw else {}

    def upload_chunk(self, upload_id: str, index: int, data: bytes) -> None:
        headers = {
            "x-chunk-index": str(int(index)),
            "Content-Type": "application/octet-stream",
        }
        with self._open("PUT", f"/api/roms/upload/{upload_id}", data=data,
                        content_type="application/octet-stream", headers=headers,
                        timeout=600) as response:
            response.read()

    def upload_complete(self, upload_id: str) -> dict[str, Any]:
        # The backend assembles every chunk into the final file here. 13 GB took
        # 437 s on the NAS, so an 85 GB PS4 dump needs ~50 min; stay above the
        # proxy's 7200 s read timeout on the same route.
        with self._open("POST", f"/api/roms/upload/{upload_id}/complete", timeout=7200) as response:
            raw = response.read()
        return json.loads(raw.decode("utf-8")) if raw else {}

    def upload_cancel(self, upload_id: str) -> None:
        try:
            with self._open("POST", f"/api/roms/upload/{upload_id}/cancel", timeout=30) as response:
                response.read()
        except RomMError:
            pass

    def scan(self, rom_ids: Iterable[int] | None = None, platform_ids: Iterable[int] | None = None,
             scan_type: str = "quick") -> dict[str, Any]:
        """Queue a library scan; naming roms keeps it to those games."""
        body: dict[str, Any] = {"type": str(scan_type)}
        roms = [int(ident) for ident in rom_ids or []]
        platforms = [int(ident) for ident in platform_ids or []]
        if roms:
            body["roms_ids"] = roms
        if platforms:
            body["platforms"] = platforms
        return self.json("POST", "/api/tasks/scan", body=body, timeout=60) or {}

    def task(self, task_id: str) -> dict[str, Any]:
        return self.json("GET", f"/api/tasks/{task_id}", timeout=30) or {}

    # -- convenience ------------------------------------------------------
    def probe(self) -> dict[str, Any]:
        heartbeat = self.heartbeat()
        system = heartbeat.get("SYSTEM") or {}
        out: dict[str, Any] = {
            "url": self.base_url,
            "version": system.get("VERSION") or system.get("VERSION_NUMBER") or "",
            "system": system,
            "user": None,
            "platforms": None,
        }
        if self.auth.get("mode") != "none":
            me = self.me()
            out["user"] = {
                "id": me.get("id"),
                "username": me.get("username"),
                "role": me.get("role"),
            }
            out["platforms"] = len(self.platforms())
        return out


def _describe_http_error(exc: urllib.error.HTTPError, detail: Any = None) -> tuple[str, int]:
    message = ""
    if isinstance(detail, dict):
        message = str(detail.get("detail") or detail.get("message") or "")
    elif isinstance(detail, str):
        message = detail
    if not message:
        message = exc.reason if isinstance(exc.reason, str) else f"HTTP {exc.code}"
    if exc.code == 401:
        message = "The RomM server refused those credentials."
    elif exc.code == 403:
        message = "This RomM account is not allowed to do that."
    elif exc.code == 404:
        message = "The RomM server has no such item."
    return message, int(exc.code)


def _error_detail(exc: urllib.error.HTTPError) -> Any:
    try:
        raw = exc.read()
        if not raw:
            return None
        return json.loads(raw.decode("utf-8", "replace"))
    except Exception:
        return None


def content_filename(response, fallback: str) -> str:
    """Pick the server's filename out of Content-Disposition when present."""
    header = ""
    try:
        header = response.headers.get("Content-Disposition", "") or ""
    except Exception:
        pass
    marker = "filename*=UTF-8''"
    if marker in header:
        value = header.split(marker, 1)[1].split(";")[0].strip().strip('"')
        if value:
            return urllib.parse.unquote(value)
    if "filename=" in header:
        value = header.split("filename=", 1)[1].split(";")[0].strip().strip('"')
        if value:
            return urllib.parse.unquote(value)
    return fallback
