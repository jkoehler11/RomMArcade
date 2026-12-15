"""Download queue for ROMs and BIOS files.

Stdlib only: a small thread pool, atomic `.part` writes and a safe zip
extractor.  Progress is polled by the UI; the service never holds the HTTP
response of a download open for the browser.
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import socket
import threading
import time
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, List

from . import media
from .naming import InstallError, bios_target, install_path, is_multi_file, rom_file, sanitize_name
from .state import StateStore


def _now() -> float:
    return time.time()


def _looks_like_html(header: bytes) -> bool:
    text = header.lstrip().lower()[:512]
    return text.startswith(b"<!doctype") or text.startswith(b"<html") or b"<title>just a moment" in text


def _free_bytes(path: str) -> int:
    """Free space for a target path, even when its folder is created later."""
    probe = os.path.dirname(path) or "."
    while probe and not os.path.exists(probe):
        parent = os.path.dirname(probe)
        if parent == probe:
            break
        probe = parent
    return shutil.disk_usage(probe).free


# A transfer that was still running when the app quit is written here, so the
# next launch can pick it up instead of forgetting it.  Only unfinished work is
# kept: a finished or failed job belongs to the history, not to a queue.
QUEUE_SUFFIXES = (".part", ".download.zip", ".download.7z", ".download")
QUEUE_STATES = ("queued", "downloading", "extracting")


class DownloadManager:
    def __init__(
        self,
        state: StateStore,
        log_file: str,
        concurrency: int = 2,
        on_rom_installed: Callable[[int, str], None] | None = None,
        queue_path: str = "",
    ):
        self._state = state
        self._log_file = log_file
        self._on_rom_installed = on_rom_installed
        self._lock = threading.RLock()
        self._jobs: dict[str, dict[str, Any]] = {}
        self._cancels: dict[str, threading.Event] = {}
        # The response each worker is currently reading, so a cancel can shut
        # its socket down instead of waiting for the next chunk.
        self._responses: dict[str, Any] = {}
        # One writer per destination path.  A canceled worker releases the lock
        # before a retry writes its first byte, so the old job's cleanup can
        # never eat the new job's `.part`.
        self._dest_locks: dict[str, threading.Lock] = {}
        self._pool = ThreadPoolExecutor(max_workers=max(1, int(concurrency or 2)), thread_name_prefix="rommarcade-dl")
        self._closed = False
        # Where the unfinished queue survives a restart.  A browser session or a
        # test may run without one, in which case the queue is memory-only.
        self._queue_path = queue_path

    # -- public -----------------------------------------------------------
    #: A job in one of these states owns its destination; a second request for
    #: the same ROM joins it rather than starting a second writer.
    ACTIVE_STATUSES = ("queued", "downloading", "verifying", "extracting")

    def _cancel_requested(self, job: dict[str, Any]) -> bool:
        event = self._cancels.get(str(job.get("id") or ""))
        return bool(event is not None and event.is_set())

    def active_install_for(self, rom_id: int) -> dict[str, Any] | None:
        """The in-flight job for this ROM, if one already owns the destination."""
        with self._lock:
            for job in self._jobs.values():
                if job.get("kind") == "rom" and int(job.get("rom_id") or 0) == rom_id \
                        and job.get("status") in self.ACTIVE_STATUSES \
                        and not self._cancel_requested(job):
                    return job
        return None

    def active_install_at(self, dest: str) -> dict[str, Any] | None:
        """The *in-flight* ROM install writing this path, whoever it owns.

        In-flight only: a job that finished an hour ago is not here, which is
        why `installed_owner_of()` exists right below it.  Patch output, BIOS
        writes and uploads never appear in this queue and are not guarded.
        """
        with self._lock:
            for job in self._jobs.values():
                if job.get("kind") == "rom" and job.get("dest") == dest \
                        and job.get("status") in self.ACTIVE_STATUSES \
                        and not self._cancel_requested(job):
                    return job
        return None

    def installed_owner_of(self, dest: str, rom_id: int) -> dict[str, Any] | None:
        """The finished install that already occupies this path, if it is another rom.

        StateStore.installs() is a method; the queue is also driven by test
        doubles that keep a plain dict on `.installs`, so both are read here.
        """
        target = os.path.normpath(dest)
        source = getattr(self._state, "installs", ())
        entries = source() if callable(source) else source
        if isinstance(entries, dict):
            entries = list(entries.values())
        for entry in entries or []:
            path = os.path.normpath(str(entry.get("path") or ""))
            owner = int(entry.get("rom_id") or 0)
            # A row with no owner is not a rival install: `record_install()`
            # always writes a positive id, so this only comes from a damaged or
            # hand-edited state file.  Coercing it to 0 made it claim whatever
            # path it named and refuse every later install there, naming a rom
            # that does not exist (#43).  It is named in the log all the same:
            # the install that follows may replace a file this app cannot
            # attribute, and a user who loses that file needs the row.
            if owner <= 0:
                self._log(f"ignoring install record with no rom_id ({owner}) at {path}")
                continue
            if path == target and owner != rom_id:
                return entry
        return None

    def enqueue_rom(self, rom: dict[str, Any], mapping: dict[str, Any], client) -> dict[str, Any]:
        target = install_path(rom, mapping)
        size = int(rom.get("fs_size_bytes") or rom.get("size") or 0)
        rom_id = int(rom.get("id") or 0)
        # The whole check-and-create runs under one lock.  The old code only
        # deduped against a *finished* install (`install_for()` plus
        # `os.path.exists()`), so a job that was still writing was invisible:
        # N clicks - or one click each in two windows, since desktop.py attaches
        # a second launch to the running service - produced N writers on one
        # destination.  _new_job and _submit take the same RLock, so this is
        # re-entrant, not nested-locking.
        with self._lock:
            active = self.active_install_for(rom_id)
            if active is not None:
                shared = self._public(active)
                shared["shared"] = True
                return shared
            # One writer per destination, not just per ROM.  Two RomM entries
            # with the same file name (a hack beside its base game, a variant
            # in the same folder) resolve to one path, and silently handing the
            # second caller the first game's bytes would be worse than the
            # corruption it avoids.  Refuse and say who owns it.
            blocker = self.active_install_at(target)
            if blocker is not None and int(blocker.get("rom_id") or 0) != rom_id:
                raise InstallError(
                    f"{rom.get('name') or 'This game'} would be written to the same file as "
                    f"{blocker.get('name') or 'another game'}, which is installing now. "
                    "Finish or cancel that install first.",
                    payload={
                        "dest_conflict": True,
                        "dest": target,
                        "active_job_id": blocker.get("id"),
                        "active_rom_id": int(blocker.get("rom_id") or 0),
                    },
                )
            # The active-job guard above cannot see a job that finished an hour
            # ago: its file is on disk and this download would os.replace() over
            # it.  Sequential is the likelier shape in normal use - two RomM
            # entries, one file name - and it survives a restart.
            finished = self.installed_owner_of(target, rom_id)
            if finished is not None:
                raise InstallError(
                    f"{rom.get('name') or 'This game'} would overwrite "
                    f"{finished.get('name') or 'another game'}, which is already installed "
                    "under the same file name. Rename one of them in RomM, or remove that "
                    "install first.",
                    payload={
                        "dest_conflict": True,
                        "dest": target,
                        "existing_rom_id": int(finished.get("rom_id") or 0),
                        "existing_name": finished.get("name") or "",
                    },
                )
            existing = self._state.install_for(rom_id)
            if existing and os.path.exists(existing["path"]):
                return {
                    "id": "already-" + str(rom.get("id")),
                    "kind": "rom",
                    "rom_id": rom_id,
                    "name": rom.get("name") or "",
                    "platform": mapping.get("platform") or "",
                    "dest": existing["path"],
                    "total": int(existing.get("size") or size),
                    "received": int(existing.get("size") or size),
                    "status": "done",
                    "error": "",
                    "already": True,
                    "started_at": _now(),
                    "finished_at": _now(),
                }
            if size:
                free = _free_bytes(target)
                if free < size + 64 * 1024 * 1024:
                    raise InstallError(
                        f"Not enough free space for {rom.get('name') or 'this game'} "
                        f"({size / 1e9:.1f} GB needed)."
                    )
            job = self._new_job(
                kind="rom",
                name=rom.get("name") or "",
                platform=mapping.get("platform") or "",
                dest=target,
                total=size,
                rom_id=rom_id,
            )
            job["payload"] = {"rom": rom, "mapping": mapping}
            self._submit(job, client)
            return self._public(job)

    def enqueue_bios(self, platform: dict[str, Any], firmware: list[dict[str, Any]], bios_root: str, client) -> list[dict[str, Any]]:
        if not bios_root:
            raise InstallError("No BIOS folder is set on this machine. Choose where games should be stored first.")
        created = []
        for item in firmware:
            target = bios_target(item, bios_root)
            if os.path.exists(target) and os.path.getsize(target) == int(item.get("file_size_bytes") or 0):
                continue
            created.append(self._public(self.enqueue_firmware(platform, item, bios_root, client)))
        return created

    def enqueue_firmware(self, platform: dict[str, Any] | str, item: dict[str, Any],
                         bios_root: str, client) -> dict[str, Any]:
        """Queue one BIOS file.  A restart resumes it through this method too."""
        slug = (platform.get("fs_slug") or platform.get("slug") or "") if isinstance(platform, dict) else str(platform)
        job = self._new_job(
            kind="bios",
            name=item.get("file_name") or "firmware",
            platform=str(slug or ""),
            dest=bios_target(item, bios_root),
            total=int(item.get("file_size_bytes") or 0),
            firmware_id=int(item.get("id") or 0),
            platform_id=int(platform.get("id") or 0) if isinstance(platform, dict) else 0,
            bios_root=str(bios_root or ""),
        )
        job["payload"] = {"firmware": item}
        self._submit(job, client)
        return job

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            jobs = [self._public(job) for job in self._jobs.values()]
        jobs.sort(key=lambda j: j.get("started_at") or 0, reverse=True)
        return jobs[:50]

    def active(self) -> bool:
        with self._lock:
            return any(j["status"] in ("queued", "downloading", "extracting") for j in self._jobs.values())

    def clear_finished(self) -> List[str]:
        """Drop completed and canceled jobs; active and failed rows stay.

        Done and canceled jobs only live for this run, so clearing them is a
        queue-list operation and touches no file on disk.  Error rows stay so
        a failed download is still there to read after the cleanup.
        """
        with self._lock:
            removed = [
                job_id
                for job_id, job in self._jobs.items()
                if job.get("status") in ("done", "canceled")
            ]
            for job_id in removed:
                self._jobs.pop(job_id, None)
                self._cancels.pop(job_id, None)
                self._responses.pop(job_id, None)
        if removed:
            self._persist()
        return removed

    def cancel(self, job_id: str) -> dict[str, Any] | None:
        """Stop a job now: it reads as canceled before this returns.

        A downloading job used to keep its `downloading` status until its
        worker noticed the flag — a worker waiting on a slow RomM response for
        90 s never did.  The UI kept the Cancel button on a 0% row, and a retry
        joined that dying job (same id, same zero) instead of starting fresh.
        Marking the job canceled here, and waking a blocked read, lets the
        retry be its own job while the old worker unwinds harmlessly.
        """
        response = None
        changed = False
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return None
            event = self._cancels.get(job_id)
            if event:
                event.set()
            if job.get("status") in self.ACTIVE_STATUSES:
                job["status"] = "canceled"
                job["finished_at"] = _now()
                job["speed"] = 0.0
                changed = True
            if job.get("status") == "canceled":
                response = self._responses.get(job_id)
            out = self._public(job)
        if changed:
            self._persist()
        if response is not None:
            _abort_response(response)
        return out

    def shutdown(self) -> None:
        with self._lock:
            self._closed = True
            for event in self._cancels.values():
                event.set()
        self._pool.shutdown(wait=False, cancel_futures=True)

    # -- internals --------------------------------------------------------
    def _new_job(self, *, kind: str, name: str, platform: str, dest: str, total: int, **extra) -> dict[str, Any]:
        job = {
            "id": "j-" + uuid.uuid4().hex[:10],
            "kind": kind,
            "name": name,
            "platform": platform,
            "dest": dest,
            "total": int(total or 0),
            "received": 0,
            "status": "queued",
            "error": "",
            "started_at": _now(),
            "finished_at": None,
            "speed": 0.0,
        }
        job.update(extra)
        with self._lock:
            self._jobs[job["id"]] = job
            self._cancels[job["id"]] = threading.Event()
        self._persist()
        return job

    def _submit(self, job: dict[str, Any], client) -> None:
        cancel = self._cancels[job["id"]]
        self._pool.submit(self._run, job, client, cancel)

    def _update(self, job: dict[str, Any], **fields) -> None:
        status_moved = "status" in fields and fields["status"] != job.get("status")
        with self._lock:
            # A canceled job is terminal the moment cancel() returns, even if
            # its worker is still unwinding from a slow read.
            if job.get("status") == "canceled" and fields.get("status") not in (None, "canceled"):
                fields.pop("status", None)
            job.update(fields)
        if status_moved:
            # Progress changes arrive several times a second; only a state
            # change is worth writing the queue for.
            self._persist()

    def _run(self, job: dict[str, Any], client, cancel: threading.Event) -> None:
        payload = job.pop("payload", {})
        try:
            with self._lock:
                if cancel.is_set() or job.get("status") == "canceled":
                    raise _Canceled()
                self._update(job, status="downloading")
            if job["kind"] == "rom":
                self._download_rom(job, payload["rom"], payload["mapping"], client, cancel)
            else:
                self._download_firmware(job, payload["firmware"], client, cancel)
        except _Canceled:
            self._update(job, status="canceled", finished_at=_now())
        except Exception as exc:  # noqa: BLE001 - a job failure must stay a job failure
            if cancel.is_set() and job.get("status") == "canceled":
                # Closing a socket to wake a canceled read surfaces as an
                # OSError; it is the cancel, not a failed install.
                self._log(f"job {job['id']} stopped after cancel: {exc}")
            else:
                self._update(job, status="error", error=str(exc), finished_at=_now())
                self._log(f"job {job['id']} failed: {exc}")
        finally:
            self._update(job, speed=0.0)

    def _dest_lock(self, dest: str) -> threading.Lock:
        key = os.path.normpath(dest or "")
        with self._lock:
            lock = self._dest_locks.get(key)
            if lock is None:
                lock = threading.Lock()
                self._dest_locks[key] = lock
            return lock

    def _attach_response(self, job: dict[str, Any], response) -> None:
        with self._lock:
            if self._cancel_requested(job):
                raise _Canceled()
            self._responses[str(job["id"])] = response

    def _detach_response(self, job: dict[str, Any], response) -> None:
        with self._lock:
            if self._responses.get(str(job["id"])) is response:
                self._responses.pop(str(job["id"]), None)

    def _download_rom(self, job: dict[str, Any], rom: dict[str, Any], mapping: dict[str, Any], client, cancel: threading.Event) -> None:
        dest = job["dest"]
        parent = os.path.dirname(dest) or "."
        if cancel.is_set():
            raise _Canceled()
        os.makedirs(parent, exist_ok=True)
        file_info = rom_file(rom) or {}
        file_name = file_info.get("file_name") or rom.get("fs_name") or rom.get("file_name")
        if not file_name:
            raise InstallError("The server did not name a file for this game.")
        response = client.open_content(int(rom["id"]), file_name)
        try:
            if cancel.is_set():
                raise _Canceled()
            self._attach_response(job, response)
            lock = self._dest_lock(dest)
            with lock:
                try:
                    if cancel.is_set():
                        raise _Canceled()
                    content_type = (response.headers.get("Content-Type") or "").lower()
                    is_zip = "zip" in content_type or file_name.lower().endswith(".zip")
                    is_7z = media.is_7z(content_type, file_name)
                    # Which `.part` this branch writes, so an interrupted transfer can
                    # ask for the bytes it is missing instead of starting over.  Only a
                    # kept partial costs a second request.
                    if is_multi_file(rom) and is_zip:
                        part = dest + ".download.zip.part"
                    elif is_zip or is_7z:
                        part = f"{dest}.download.{'zip' if is_zip else '7z'}.part"
                    else:
                        part = dest + ".part"
                    offset = _part_size(part)
                    if offset:
                        self._detach_response(job, response)
                        response.close()
                        response = client.open_content(int(rom["id"]), file_name, offset=offset)
                        if cancel.is_set():
                            raise _Canceled()
                        self._attach_response(job, response)
                    if is_multi_file(rom) and is_zip:
                        self._download_zip(job, response, rom, dest, cancel, offset)
                    elif is_zip or is_7z:
                        # A disc game can arrive as one archive (a cue plus its tracks).
                        # The emulator cannot mount a disc from inside an archive, so the
                        # install has to be the extracted folder, not the archive file.
                        dest = self._download_archive(
                            job, response, rom, dest, cancel, "zip" if is_zip else "7z", offset
                        )
                    else:
                        self._download_file(job, response, dest, cancel, offset)
                    if cancel.is_set():
                        raise _Canceled()
                    size = int(rom.get("fs_size_bytes") or rom.get("size") or job.get("received") or 0)
                    self._state.record_install(rom, dest, size, mapping.get("platform") or "")
                    if self._on_rom_installed is not None:
                        try:
                            self._on_rom_installed(int(rom.get("id") or 0), mapping.get("platform") or "")
                        except Exception as exc:  # noqa: BLE001 - the install itself already succeeded
                            self._log(f"install callback failed: {exc}")
                    self._update(job, status="done", finished_at=_now(), received=job.get("total") or job.get("received") or size)
                    self._log(f"installed rom {rom.get('id')} {rom.get('name')!r} -> {dest}")
                except _Canceled:
                    self._cleanup_partials(job)
                    raise
        finally:
            self._detach_response(job, response)
            response.close()

    def _download_firmware(self, job: dict[str, Any], firmware: dict[str, Any], client, cancel: threading.Event) -> None:
        dest = job["dest"]
        if cancel.is_set():
            raise _Canceled()
        os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
        response = client.open(client.firmware_path(int(firmware["id"]), firmware.get("file_name") or "firmware.bin"))
        try:
            if cancel.is_set():
                raise _Canceled()
            self._attach_response(job, response)
            lock = self._dest_lock(dest)
            with lock:
                try:
                    if cancel.is_set():
                        raise _Canceled()
                    self._download_file(job, response, dest, cancel)
                    if cancel.is_set():
                        raise _Canceled()
                    self._update(job, status="done", finished_at=_now(), received=job.get("total") or job.get("received") or 0)
                    self._log(f"bios {firmware.get('file_name')} -> {dest}")
                except _Canceled:
                    self._cleanup_partials(job)
                    raise
        finally:
            self._detach_response(job, response)
            response.close()

    def _download_file(self, job: dict[str, Any], response, dest: str, cancel: threading.Event,
                       offset: int = 0) -> None:
        """Write a response to `dest`, continuing a `.part` when it was kept.

        `offset` is how many bytes the `.part` already holds.  A 206 answer
        means the server sent the rest; a 200 means it ignored the Range, so the
        file starts over rather than being written twice.
        """
        if cancel.is_set():
            raise _Canceled()
        part = dest + ".part"
        resumed = bool(offset) and getattr(response, "status", 0) == 206
        length = int(response.headers.get("Content-Length") or 0)
        if resumed:
            header_total = _content_range_total(response.headers.get("Content-Range")) or (offset + length)
            received = offset
        else:
            offset = 0
            header_total = length
            received = 0
        total = job.get("total") or header_total
        self._update(job, total=total)
        started = _now()
        last_emit = started
        with open(part, "ab" if resumed else "wb") as handle:
            while True:
                if cancel.is_set():
                    raise _Canceled()
                try:
                    chunk = response.read(1024 * 1024)
                except Exception:
                    if cancel.is_set():
                        raise _Canceled() from None
                    raise
                if cancel.is_set():
                    raise _Canceled()
                if not chunk:
                    break
                handle.write(chunk)
                received += len(chunk)
                now = _now()
                speed = max(0, received - offset) / max(0.001, now - started)
                if now - last_emit > 0.15:
                    self._update(job, received=received, speed=speed)
                    last_emit = now
            handle.flush()
            os.fsync(handle.fileno())
        if cancel.is_set():
            raise _Canceled()
        if header_total and received != header_total:
            try:
                os.unlink(part)
            except OSError:
                pass
            raise InstallError(
                f"The download stopped early ({received} of {header_total} bytes); nothing was installed."
            )
        with open(part, "rb") as handle:
            head = handle.read(512)
        if _looks_like_html(head):
            try:
                os.unlink(part)
            except OSError:
                pass
            raise InstallError(
                "The server returned a web page instead of the file. "
                "Check this ROM or BIOS on the server, then try again."
            )
        if cancel.is_set():
            raise _Canceled()
        os.replace(part, dest)
        self._update(job, received=received, speed=0.0)

    def _download_zip(self, job: dict[str, Any], response, rom: dict[str, Any], dest: str,
                      cancel: threading.Event, offset: int = 0) -> None:
        archive = dest + ".download.zip"
        self._download_file(job, response, archive, cancel, offset)
        if cancel.is_set():
            raise _Canceled()
        self._update(job, status="extracting")
        staging = dest + ".extracting"
        if os.path.isdir(staging):
            shutil.rmtree(staging, ignore_errors=True)
        os.makedirs(staging, exist_ok=True)
        try:
            with zipfile.ZipFile(archive) as bundle:
                for member in bundle.infolist():
                    if cancel.is_set():
                        raise _Canceled()
                    if member.is_dir():
                        continue
                    name = member.filename.replace("\\", "/")
                    parts = [p for p in name.split("/") if p not in ("", ".")]
                    if name.startswith("/") or any(p == ".." for p in parts):
                        raise InstallError("The server sent an archive with an unsafe path.")
                    target = os.path.join(staging, *parts)
                    os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
                    with bundle.open(member) as source, open(target, "wb") as out:
                        shutil.copyfileobj(source, out)
        finally:
            try:
                os.unlink(archive)
            except OSError:
                pass
        if cancel.is_set():
            raise _Canceled()
        self._install_staging(staging, dest)

    def _install_staging(self, staging: str, dest: str) -> None:
        """Move an extracted tree into its final folder, flattening one wrapper level."""
        media.flatten_single_dir(staging)
        os.makedirs(dest, exist_ok=True)
        for entry in os.listdir(staging):
            source = os.path.join(staging, entry)
            target = os.path.join(dest, entry)
            if os.path.isdir(source):
                if os.path.isdir(target):
                    shutil.rmtree(target)
                shutil.move(source, target)
            else:
                os.replace(source, target)
        shutil.rmtree(staging, ignore_errors=True)

    def _download_archive(
        self, job: dict[str, Any], response, rom: dict[str, Any], dest: str,
        cancel: threading.Event, kind: str, offset: int = 0,
    ) -> str:
        """Install an archive; only a disc of several files is unpacked.

        A multi-track disc dump (an upload of cue + track files) cannot be played
        from inside its archive: RetroArch hands the core a path it cannot open and
        the console BIOS boots with an empty drive.  So that install is the
        extracted folder, and the archive is dropped once it is unpacked.  Every
        other archive stays the file that was delivered -- a single-file archive
        because RetroArch opens those directly, and a romset (a MAME/FBNeo/Naomi
        zip of loose ROM files) because the archive *is* the game: unpacking it
        leaves a folder no arcade core can boot.
        """
        archive = f"{dest}.download.{kind}"
        self._download_file(job, response, archive, cancel, offset)
        if cancel.is_set():
            raise _Canceled()
        try:
            members = media.archive_members(archive)
        except media.MediaError as exc:
            os.replace(archive, dest)
            self._log(f"{os.path.basename(dest)}: {exc}; kept the archive as delivered")
            return dest
        if is_multi_file(rom) or not media.disc_entry_member(members):
            os.replace(archive, dest)
            return dest
        target = dest
        if target.lower().endswith(media.ARCHIVE_EXTENSIONS):
            target = os.path.splitext(target)[0]
        needed = sum(size for _name, size in members)
        free = _free_bytes(target)
        if needed and free < needed + 64 * 1024 * 1024:
            os.replace(archive, dest)
            raise InstallError(
                f"Not enough free space to unpack {os.path.basename(dest)} "
                f"({needed / 1e9:.1f} GB needed, {free / 1e9:.1f} GB free)."
            )
        self._update(job, status="extracting")
        staging = target + ".extracting"
        if os.path.isdir(staging):
            shutil.rmtree(staging, ignore_errors=True)
        os.makedirs(staging, exist_ok=True)
        try:
            media.extract_archive(archive, staging)
        except (media.MediaError, OSError) as exc:
            shutil.rmtree(staging, ignore_errors=True)
            os.replace(archive, dest)
            self._log(f"unpacking {os.path.basename(dest)} failed: {exc}")
            raise InstallError(
                f"{os.path.basename(dest)} could not be unpacked: {exc}"
            ) from exc
        if cancel.is_set():
            raise _Canceled()
        try:
            os.unlink(archive)
        except OSError:
            pass
        self._install_staging(staging, target)
        self._log(f"unpacked {len(members)} files of {os.path.basename(dest)} -> {target}")
        return target

    def _cleanup_partials(self, job: dict[str, Any]) -> None:
        dest = str(job.get("dest") or "")
        if not dest:
            return
        suffixes = (".part", ".download.zip", ".download.zip.part",
                    ".download.7z", ".download.7z.part", ".extracting")
        paths = [dest + suffix for suffix in suffixes]
        # A disc archive is unpacked into `<name without .zip>.extracting`.
        if os.path.splitext(dest)[1].lower() in media.ARCHIVE_EXTENSIONS:
            paths.append(os.path.splitext(dest)[0] + ".extracting")
        for path in paths:
            if os.path.isdir(path):
                shutil.rmtree(path, ignore_errors=True)
            elif os.path.exists(path):
                try:
                    os.unlink(path)
                except OSError:
                    pass

    def _persist(self) -> None:
        """Write the unfinished jobs where the next launch can find them.

        The payload (a rom dict, a mapping) is not stored: it is stale by the
        next launch.  The identifiers are, and the app re-reads them from RomM.
        """
        if not self._queue_path:
            return
        with self._lock:
            pending = [
                {
                    key: job.get(key)
                    for key in ("id", "kind", "name", "platform", "dest", "total",
                                "status", "rom_id", "firmware_id", "platform_id",
                                "bios_root")
                }
                for job in self._jobs.values()
                if job.get("status") in QUEUE_STATES
            ]
        try:
            os.makedirs(os.path.dirname(self._queue_path) or ".", exist_ok=True)
            temp = self._queue_path + ".tmp"
            with open(temp, "w", encoding="utf-8") as handle:
                json.dump(pending, handle)
            os.replace(temp, self._queue_path)
        except OSError as exc:
            self._log(f"could not save the transfer queue: {exc}")

    def forget(self, job_id: str) -> None:
        """Drop one job from the persisted queue (it can no longer be resumed)."""
        if not job_id:
            return
        with self._lock:
            self._jobs.pop(job_id, None)
            self._cancels.pop(job_id, None)
        if not self._queue_path:
            return
        try:
            with open(self._queue_path, "r", encoding="utf-8") as handle:
                rows = json.load(handle)
        except (OSError, ValueError):
            return
        kept = [row for row in rows if str(row.get("id") or "") != job_id]
        if len(kept) == len(rows):
            return
        try:
            temp = self._queue_path + ".tmp"
            with open(temp, "w", encoding="utf-8") as handle:
                json.dump(kept, handle)
            os.replace(temp, self._queue_path)
        except OSError:
            pass

    def pending(self) -> list[dict[str, Any]]:
        """The transfers a previous launch left unfinished."""
        if not self._queue_path:
            return []
        try:
            with open(self._queue_path, "r", encoding="utf-8") as handle:
                rows = json.load(handle)
        except (OSError, ValueError):
            return []
        return [row for row in rows if isinstance(row, dict) and row.get("kind")]

    def resume(self, entry: dict[str, Any], client, mapping: dict[str, Any] | None = None) -> dict[str, Any]:
        """Re-queue one unfinished transfer from a previous launch.

        A `.part` left beside the target is kept and continued with a Range
        request when the server honours one, so a big disc does not start over.
        """
        kind = str(entry.get("kind") or "")
        if kind == "rom":
            rom_id = int(entry.get("rom_id") or 0)
            if not rom_id or mapping is None:
                raise InstallError("That install could not be resumed: the game is gone.")
            job = self.enqueue_rom(client.rom(rom_id), mapping, client)
        elif kind == "bios":
            firmware_id = int(entry.get("firmware_id") or 0)
            platform_id = int(entry.get("platform_id") or 0)
            rows = client.firmware(platform_id) or []
            item = next((row for row in rows if int(row.get("id") or 0) == firmware_id), None)
            if item is None:
                raise InstallError("That BIOS download could not be resumed: the file is gone.")
            bios_root = str(entry.get("bios_root") or "")
            job = self.enqueue_firmware(str(entry.get("platform") or ""), item, bios_root, client)
        else:
            raise InstallError(f"Unknown transfer kind: {kind!r}")
        with self._lock:
            stored = self._jobs.get(job["id"])
            if stored is not None:
                stored["resumed"] = True
        job["resumed"] = True
        self._log(f"resumed {kind} {entry.get('name')!r} from the previous session")
        return job

    def _public(self, job: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            out = {k: copy.deepcopy(v) for k, v in job.items() if k != "payload"}
        out["progress"] = (
            min(1.0, out["received"] / out["total"]) if out.get("total") else (1.0 if out["status"] == "done" else 0.0)
        )
        return out

    def _log(self, message: str) -> None:
        try:
            os.makedirs(os.path.dirname(self._log_file) or ".", exist_ok=True)
            with open(self._log_file, "a", encoding="utf-8") as handle:
                handle.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}\n")
        except OSError:
            pass


def _abort_response(response: Any) -> None:
    """Wake a worker blocked in ``response.read()``.

    Shutting the socket down makes the blocking recv return so the worker can
    see its cancel flag and drop the transfer.  The response's own close() is
    left to the worker thread: closing a buffered reader another thread is
    blocked on can wait for that reader's lock.
    """
    sock = None
    try:
        sock = response.fp.raw._sock
    except Exception:
        fp = getattr(response, "fp", None)
        raw = getattr(fp, "raw", None)
        sock = getattr(raw, "_sock", None)
    if sock is not None:
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


def _part_size(path: str) -> int:
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def _content_range_total(value: str | None) -> int:
    """The whole-file size from `bytes 100-199/200`."""
    try:
        return int(str(value or "").rsplit("/", 1)[1])
    except (IndexError, ValueError):
        return 0


class _Canceled(Exception):
    pass
