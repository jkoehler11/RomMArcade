"""Archive-aware game media: extract disc archives and pick the launch entry.

RomM can hold a multi-track disc game as a single archive -- a 7z or zip of a
cue sheet and its track files.  No emulator can mount a disc from inside an
archive: RetroArch hands the core a path it cannot open, the core falls back to
the console BIOS, and the user sees "drive empty" (Saturn), the CD player (PSX)
or a black screen instead of the game.

So installing or launching such a game means two things:

* a multi-file archive is extracted next to where the game belongs, and
* the emulator is given the cue/ccd/m3u/chd inside, never the archive.

Single-file archives are left alone -- RetroArch opens a zipped cartridge fine.
A *romset* archive (MAME, FBNeo, Naomi) is a zip of loose ROM files that is
itself the game, so it is never unpacked either: the core opens the zip and
cannot boot a folder of its members.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import zipfile
from typing import Any, Callable

ARCHIVE_EXTENSIONS = (".zip", ".7z", ".rar")

# What an emulator can open, most specific first.  A .m3u covers a multi-disc
# set, a .cue/.ccd/.mds/.gdi describes a single disc's tracks, .chd and .iso
# are already one file.
DISC_ENTRY_ORDER = (".m3u", ".cue", ".ccd", ".mds", ".gdi", ".toc", ".chd", ".iso", ".cso")

# A disc dump's payload: never a launch entry on its own.
DISC_TRACK_EXTENSIONS = (".bin", ".img", ".raw", ".wav", ".flac", ".ape")

# Files an archive ships beside the ROM: a readme, a screenshot, a checksum.
# None of them is content an emulator can load.
PACKAGING_SUFFIXES = {
    ".txt", ".nfo", ".md", ".sfv", ".log", ".url", ".htm", ".html", ".xml",
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".db", ".ini", ".rtf", ".doc",
}

# A console disc tree is a folder, not a file.  The folder RPCS3 boots is the
# one holding PS3_GAME; anything wrapped around it (an archive's own folder
# name, a readme beside it) is not a game.
DISC_ROOT_MARKERS = {"PS3_GAME": "ps3"}

# Platforms whose games are one romset archive the emulator opens itself.  A
# folder of loose files on one of these is an install that unpacked the set, not
# a game that boots as a directory.
ROMSET_PLATFORMS = frozenset({
    "arcade", "mame", "fbneo", "hbmame", "hikaru",
    "neogeo", "neogeomvs", "neogeoaes",
    "naomi", "naomi2", "naomigd", "atomiswave",
    "cps1", "cps2", "cps3",
})

EXTRACT_TIMEOUT = 60 * 30


class MediaError(Exception):
    """An archive could not be read or extracted."""


def is_archive(path: str) -> bool:
    return path.lower().endswith(ARCHIVE_EXTENSIONS)


def is_7z(content_type: str, file_name: str) -> bool:
    name = (file_name or "").lower()
    kind = (content_type or "").lower()
    return name.endswith(".7z") or "7z" in kind or "x-7z" in kind


def _safe_member(name: str) -> list[str]:
    """Split an archive member name, rejecting anything that escapes the target."""
    cleaned = name.replace("\\", "/")
    parts = [part for part in cleaned.split("/") if part not in ("", ".")]
    if cleaned.startswith("/") or any(part == ".." for part in parts):
        raise MediaError("The archive contains a path outside the install folder.")
    return parts


def _zip_members(archive: str) -> list[tuple[str, int]]:
    try:
        with zipfile.ZipFile(archive) as bundle:
            return [
                (member.filename, member.file_size)
                for member in bundle.infolist()
                if not member.is_dir()
            ]
    except zipfile.BadZipFile as exc:
        raise MediaError(f"{os.path.basename(archive)} is not a readable zip archive.") from exc


def _tar_binary() -> str:
    """bsdtar under the name it actually has: `tar` on Windows, `bsdtar` elsewhere.

    Windows ships libarchive's tar as `tar.exe`, and it reads 7z and rar, so a
    machine without the 7-Zip tools can still open a `.7z` library entry.
    """
    for name in ("bsdtar", "tar"):
        found = shutil.which(name)
        if found:
            return found
    return ""


def _tar_members(tar: str, archive: str) -> list[tuple[str, int]]:
    result = subprocess.run([tar, "-tf", archive], capture_output=True, text=True,
                            timeout=EXTRACT_TIMEOUT)
    if result.returncode != 0:
        raise MediaError(
            f"tar could not read {os.path.basename(archive)}: "
            f"{(result.stderr or result.stdout).strip().splitlines()[-1:] or ['no output']}"
        )
    names = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    return [(name, 0) for name in names if not name.endswith("/")]


def _seven_zip_members(archive: str) -> list[tuple[str, int]]:
    """List 7z/rar members with ``7z l -slt``; returns (name, size) for files."""
    seven = shutil.which("7z") or shutil.which("7za") or shutil.which("7zr")
    if not seven:
        tar = _tar_binary()
        if tar:
            return _tar_members(tar, archive)
        raise MediaError("No 7z or tar is installed, so this archive cannot be read.")
    result = subprocess.run(
        [seven, "l", "-slt", "-ba", archive],
        capture_output=True,
        text=True,
        timeout=EXTRACT_TIMEOUT,
    )
    if result.returncode != 0:
        raise MediaError(
            f"7z could not read {os.path.basename(archive)}: "
            f"{(result.stderr or result.stdout).strip().splitlines()[-1:] or ['no output']}"
        )
    members: list[tuple[str, int]] = []
    entry: dict[str, str] = {}
    for line in result.stdout.splitlines() + [""]:
        if not line.strip():
            name = entry.get("Path") or ""
            if name and entry.get("Folder", "-") != "+":
                try:
                    size = int(entry.get("Size") or 0)
                except ValueError:
                    size = 0
                # A bare directory name with no size is still a folder when the
                # listing omits ``Folder =``; counting it as a file would only
                # overstate the member count.
                if size or "." in os.path.basename(name):
                    members.append((name, size))
            entry = {}
            continue
        key, _, value = line.partition(" = ")
        if key:
            entry[key.strip()] = value.strip()
    return members


def archive_members(archive: str) -> list[tuple[str, int]]:
    """Files inside an archive as (name, uncompressed size)."""
    if archive.lower().endswith(".zip"):
        return _zip_members(archive)
    return _seven_zip_members(archive)


def is_multi_file_archive(archive: str) -> bool:
    """True when the archive is a tree of files (a disc dump), not one ROM."""
    return len(archive_members(archive)) > 1


def disc_entry_member(members: list[tuple[str, int]]) -> str:
    """The member that describes a disc, or ``""`` when the archive is a romset.

    A MAME/FBNeo/Naomi set is a zip of loose ROM files: the archive *is* the
    game and the core opens it directly.  A disc dump, by contrast, carries a
    cue/m3u/ccd/gdi/chd that names its tracks and has to be unpacked.
    """
    best = ""
    best_rank = len(DISC_ENTRY_ORDER)
    for name, _size in members:
        suffix = os.path.splitext(str(name).lower())[1]
        if suffix in DISC_ENTRY_ORDER:
            rank = DISC_ENTRY_ORDER.index(suffix)
            if rank < best_rank:
                best, best_rank = str(name), rank
    return best


def is_disc_archive(archive: str) -> bool:
    """True when the archive holds a disc's cue/m3u/chd rather than a romset."""
    return bool(disc_entry_member(archive_members(archive)))


def _extract_zip(archive: str, target: str, validate: Callable[[str], None] | None = None) -> None:
    with zipfile.ZipFile(archive) as bundle:
        for member in bundle.infolist():
            if member.is_dir():
                continue
            parts = _safe_member(member.filename)
            if not parts:
                continue
            if validate is not None:
                validate(member.filename)
            destination = os.path.join(target, *parts)
            os.makedirs(os.path.dirname(destination) or ".", exist_ok=True)
            with bundle.open(member) as source, open(destination, "wb") as handle:
                shutil.copyfileobj(source, handle)


def _extract_seven_zip(archive: str, target: str) -> None:
    seven = shutil.which("7z") or shutil.which("7za") or shutil.which("7zr")
    if seven:
        result = subprocess.run(
            [seven, "x", "-y", f"-o{target}", archive],
            capture_output=True,
            text=True,
            timeout=EXTRACT_TIMEOUT,
        )
        if result.returncode != 0:
            tail = (result.stderr or result.stdout).strip().splitlines()[-3:]
            raise MediaError(
                f"7z could not extract {os.path.basename(archive)}: {' / '.join(tail) or 'no output'}"
            )
        return
    bsdtar = _tar_binary()
    if bsdtar:
        result = subprocess.run(
            [bsdtar, "-xf", archive, "-C", target],
            capture_output=True,
            text=True,
            timeout=EXTRACT_TIMEOUT,
        )
        if result.returncode != 0:
            raise MediaError(
                f"bsdtar could not extract {os.path.basename(archive)}: {result.stderr.strip()}"
            )
        return
    raise MediaError("No 7z or bsdtar is installed, so this archive cannot be extracted.")


def extract_archive(archive: str, target: str) -> None:
    """Extract ``archive`` into ``target``, rejecting members that escape it."""
    os.makedirs(target, exist_ok=True)
    if archive.lower().endswith(".zip"):
        _extract_zip(archive, target, validate=lambda name: _safe_member(name))
    else:
        _extract_seven_zip(archive, target)
        # 7z/rar are extracted by a subprocess; make sure nothing landed outside.
        for entry in os.listdir(target):
            if entry not in (".", "..") and os.path.isabs(entry):  # pragma: no cover - defensive
                raise MediaError("The archive contains a path outside the install folder.")


def _entries_in(directory: str, depth: int = 3) -> list[tuple[str, int, str]]:
    """Every non-hidden file under ``directory`` as (path, size, suffix)."""
    found: list[tuple[str, int, str]] = []
    base_depth = directory.rstrip(os.sep).count(os.sep)
    for dirpath, dirnames, filenames in os.walk(directory):
        if dirpath.rstrip(os.sep).count(os.sep) - base_depth >= depth:
            dirnames[:] = []
        dirnames[:] = [name for name in dirnames if not name.startswith(".")]
        for filename in filenames:
            if filename.startswith("."):
                continue
            path = os.path.join(dirpath, filename)
            try:
                size = os.path.getsize(path)
            except OSError:
                continue
            found.append((path, size, os.path.splitext(filename)[1].lower()))
    return found


def pick_entry(directory: str) -> str:
    """The file a disc emulator should be handed from an extracted game folder.

    Preference follows :data:`DISC_ENTRY_ORDER` (a .m3u covers a multi-disc set,
    a .cue the tracks of one disc).  A folder holding only track files yields
    nothing: a bare .bin is not a disc description.
    """
    if not os.path.isdir(directory):
        return ""
    files = _entries_in(directory)
    for suffix in DISC_ENTRY_ORDER:
        matches = sorted((item for item in files if item[2] == suffix), key=lambda item: item[0])
        if not matches:
            continue
        if len(matches) == 1:
            return matches[0][0]
        # Several cues (a multi-disc folder without an .m3u): prefer the one
        # named after the folder, else the first in name order.
        stem = os.path.basename(os.path.normpath(directory)).lower()
        for path, _size, _suffix in matches:
            if os.path.splitext(os.path.basename(path))[0].lower() == stem:
                return path
        return matches[0][0]
    return ""


def single_rom_in(directory: str) -> str:
    """The cartridge ROM in a folder, or ``""``.

    A zip of one ROM plus a readme is installed as a folder (the archive has
    more than one member), and the installed path is then a directory.  A
    cartridge core cannot open a directory, and the disc heuristics return
    nothing for it, so the folder resolves to the one file that is not packaging
    metadata: the ROM, preferring the file named after the folder.
    """
    if not os.path.isdir(directory):
        return ""
    files = [item for item in _entries_in(directory) if item[2] not in PACKAGING_SUFFIXES]
    if not files:
        return ""
    stem = os.path.basename(os.path.normpath(directory)).lower()
    for path, _size, _suffix in files:
        if os.path.splitext(os.path.basename(path))[0].lower() == stem:
            return path
    if len(files) == 1:
        return files[0][0]
    return ""


def disc_root(directory: str, depth: int = 2) -> str:
    """The folder an emulator boots for a console disc tree, or ``""``.

    A PS3 dump is a folder holding ``PS3_GAME`` (with ``PS3_DISC.SFB`` beside
    it), not a ROM file.  Archives wrap it in a folder named after the game, and
    a release can leave a readme beside that folder, so the installed path is
    often one or two levels above the tree that boots.  Handing the wrapper to
    RPCS3 opens the emulator with nothing to boot.
    """
    if not os.path.isdir(directory):
        return ""
    frontier = [directory]
    for _ in range(max(1, depth)):
        next_frontier: list[str] = []
        for candidate in frontier:
            try:
                names = [name for name in os.listdir(candidate) if not name.startswith(".")]
            except OSError:
                continue
            if any(name in DISC_ROOT_MARKERS for name in names):
                return candidate
            for name in sorted(names)[:32]:
                child = os.path.join(candidate, name)
                if os.path.isdir(child) and not os.path.islink(child):
                    next_frontier.append(child)
        frontier = next_frontier
        if not frontier:
            break
    return ""


def flatten_single_dir(target: str) -> None:
    """Collapse ``target/Game/Game.cue`` to ``target/Game.cue``.

    Archivers wrap a game in a folder named after it, and the install target is
    already that folder; without this the tree grows a duplicate level.  A
    wrapper often ships a readme beside the folder, so a single directory is
    collapsed even when loose files sit next to it — but never when the folder
    is the disc tree itself (``PS3_GAME``), which must keep its parent.
    """
    try:
        entries = [name for name in os.listdir(target) if not name.startswith(".")]
    except OSError:
        return
    directories = [name for name in entries if os.path.isdir(os.path.join(target, name))]
    if len(directories) != 1:
        return
    if any(name in DISC_ROOT_MARKERS for name in entries):
        return
    inner = os.path.join(target, directories[0])
    for name in os.listdir(inner):
        destination = os.path.join(target, name)
        if os.path.exists(destination):
            continue
        os.replace(os.path.join(inner, name), destination)
    try:
        os.rmdir(inner)
    except OSError:
        pass


def repack_romset(directory: str, log: Callable[[str], None] | None = None) -> str:
    """Rebuild the archive an older install unpacked, and return its path.

    A MAME/FBNeo/Naomi set is a zip of loose ROM files: the core opens the
    archive itself and cannot boot the folder.  Installs made before the
    installer learned that left ``<set>/`` beside where ``<set>.zip`` belongs, so
    a flat folder with no disc entry in it is repaired here by zipping the files
    back under their bare names and dropping the folder.

    Returns ``""`` when the folder is something else -- a disc tree, or a
    directory game (a Switch dump, a PS3 disc) its own emulator opens as a
    folder -- so callers can leave it alone.
    """
    if not os.path.isdir(directory):
        return ""
    if pick_entry(directory) or disc_root(directory):
        return ""
    folder = directory.rstrip(os.sep)
    archive = folder + ".zip"
    if os.path.exists(archive):
        return ""
    entries = _entries_in(folder)
    if not entries:
        return ""
    if any(os.path.dirname(path) != folder for path, _size, _suffix in entries):
        return ""
    staging = archive + ".part"
    try:
        with zipfile.ZipFile(staging, "w", zipfile.ZIP_DEFLATED) as bundle:
            for path, _size, _suffix in entries:
                bundle.write(path, os.path.basename(path))
        os.replace(staging, archive)
    except OSError as exc:
        if log is not None:
            log(f"repacking {os.path.basename(folder)} failed: {exc}")
        try:
            os.unlink(staging)
        except OSError:
            pass
        return ""
    shutil.rmtree(folder, ignore_errors=True)
    if log is not None:
        log(f"repacked romset {os.path.basename(folder)} -> {os.path.basename(archive)}")
    return archive


def playable_path(path: str, log: Callable[[str], None] | None = None) -> str:
    """Return the path an emulator can actually open.

    * a disc archive is extracted beside itself and the disc entry inside is
      returned;
    * a romset archive -- a MAME/FBNeo/Naomi zip of loose ROM files -- is
      returned unchanged, because the core opens the archive itself;
    * a directory yields the disc entry inside;
    * anything else (a plain ROM, a .chd, a single-file archive) is returned
      unchanged so callers never depend on this module for the common case.
    """
    if not path:
        return ""
    if os.path.isdir(path):
        # A console disc tree boots as a folder (PS3_GAME inside), not as a
        # file; an install that kept the archive's wrapper folder is resolved
        # to the tree here, so games installed before the installer learned to
        # flatten still launch.
        return pick_entry(path) or disc_root(path) or single_rom_in(path) or path
    if not (os.path.isfile(path) and is_archive(path)):
        return path
    target, _ = os.path.splitext(path)
    if not target:
        return path
    # An earlier extraction (or the archiver's own wrapper folder) may still be
    # nested one level deep; collapse it before looking for the entry.
    flatten_single_dir(target)
    existing = pick_entry(target)
    if existing:
        return existing
    try:
        members = archive_members(path)
    except MediaError as exc:
        if log is not None:
            log(f"archive {os.path.basename(path)}: {exc}")
        return path
    if not disc_entry_member(members):
        # Unpacking a romset would hand the core a folder it cannot boot; the
        # archive is the ROM.
        return path
    staging = target + ".extracting"
    if os.path.isdir(staging):
        shutil.rmtree(staging, ignore_errors=True)
    if log is not None:
        log(f"extracting {os.path.basename(path)} ({len(members)} files) -> {target}")
    try:
        extract_archive(path, staging)
        os.makedirs(target, exist_ok=True)
        for entry in os.listdir(staging):
            source = os.path.join(staging, entry)
            destination = os.path.join(target, entry)
            if os.path.isdir(source):
                if os.path.isdir(destination):
                    shutil.rmtree(destination, ignore_errors=True)
                shutil.move(source, destination)
            else:
                os.replace(source, destination)
    except (OSError, MediaError, subprocess.SubprocessError) as exc:
        if log is not None:
            log(f"extracting {os.path.basename(path)} failed: {exc}")
        return path
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    flatten_single_dir(target)
    entry = pick_entry(target)
    if not entry and log is not None:
        log(f"extracted {os.path.basename(path)} but found no cue/chd/m3u to launch")
    return entry or path
