"""Read and write the tags RomM reads when it scans a soundtrack folder.

RomM reads tags with mutagen at scan time and shows whatever is there, so a rip
with the wrong album or a missing track number stays wrong forever.  This module
is the part RomMArcade needs to fix that before the file is uploaded: read what a
file says about itself, and write a corrected tag back into the bytes.

Supported: MP3 (ID3v2.3 and v2.4 read, v2.4 written, unknown frames kept) and
FLAC (Vorbis comments, picture blocks kept).  Everything else is left alone: the
file is uploaded as it is, with a name RomM will still list.
"""

from __future__ import annotations

import struct
from typing import Any

# The fields the upload dialog offers, mapped to the frame/key each format uses.
TEXT_FIELDS = ("title", "artist", "album", "genre", "year", "track", "disc")

_ID3_TEXT_FRAMES = {
    "title": "TIT2",
    "artist": "TPE1",
    "album": "TALB",
    "genre": "TCON",
    "year": "TDRC",
    "track": "TRCK",
    "disc": "TPOS",
}
_ID3_READ_FRAMES = {
    "TIT2": "title",
    "TPE1": "artist",
    "TALB": "album",
    "TCON": "genre",
    "TRCK": "track",
    "TPOS": "disc",
    "TYER": "year",   # v2.3
    "TDRC": "year",   # v2.4
    "TDOR": "year",
}
_VORBIS_KEYS = {
    "title": "TITLE",
    "artist": "ARTIST",
    "album": "ALBUM",
    "genre": "GENRE",
    "year": "DATE",
    "track": "TRACKNUMBER",
    "disc": "DISCNUMBER",
}
_VORBIS_READ = {value: key for key, value in _VORBIS_KEYS.items()}
_VORBIS_READ.update({"YEAR": "year", "TRACKTOTAL": "", "DISCTOTAL": ""})


def format_of(file_name: str) -> str:
    name = str(file_name or "").lower()
    if name.endswith(".mp3"):
        return "mp3"
    if name.endswith(".flac"):
        return "flac"
    return ""


def _syncsafe(value: int) -> bytes:
    return bytes(((value >> 21) & 0x7F, (value >> 14) & 0x7F, (value >> 7) & 0x7F, value & 0x7F))


def _unsyncsafe(raw: bytes) -> int:
    total = 0
    for byte in raw[:4]:
        total = (total << 7) | (byte & 0x7F)
    return total


# -- ID3 (MP3) -----------------------------------------------------------

def _decode_text(payload: bytes) -> str:
    if not payload:
        return ""
    encoding, body = payload[0], payload[1:]
    for codec in ("utf-8", "utf-16", "latin-1"):
        if encoding == 3 and codec != "utf-8":
            continue
        if encoding == 1 and codec != "utf-16":
            continue
        if encoding in (0, 3) and codec not in ("utf-8", "latin-1"):
            continue
        try:
            return body.decode(codec, "replace").strip("\x00").strip()
        except (UnicodeDecodeError, LookupError):
            continue
    return body.decode("latin-1", "replace").strip("\x00").strip()


def _id3_frames(data: bytes) -> tuple[dict[str, str], list[tuple[str, bytes]], int]:
    """Read an ID3v2 tag: the fields this module knows, every frame, its size."""
    if not data.startswith(b"ID3") or len(data) < 10:
        return {}, [], 0
    major = data[3]
    flags = data[5]
    size = _unsyncsafe(data[6:10])
    end = 10 + size
    body = data[10:end]
    if flags & 0x80:  # unsynchronised: the whole tag was byte-stuffed
        body = body.replace(b"\xff\x00", b"\xff")
    fields: dict[str, str] = {}
    frames: list[tuple[str, bytes]] = []
    offset = 0
    while offset + 10 <= len(body):
        ident = body[offset:offset + 4]
        if not ident.strip(b"\x00") or not ident.isalnum():
            break
        try:
            frame_id = ident.decode("latin-1")
        except UnicodeDecodeError:
            break
        if major >= 4:
            length = _unsyncsafe(body[offset + 4:offset + 8])
        else:
            length = struct.unpack(">I", body[offset + 4:offset + 8])[0]
        payload = body[offset + 10:offset + 10 + length]
        if length <= 0 or offset + 10 + length > len(body):
            break
        frames.append((frame_id, payload))
        key = _ID3_READ_FRAMES.get(frame_id)
        if key and key not in fields and not frame_id.startswith("TXXX"):
            fields[key] = _decode_text(payload)
        offset += 10 + length
    return fields, frames, (end if end <= len(data) else len(data))


def _id3_build(frames: list[tuple[str, bytes]], fields: dict[str, Any]) -> bytes:
    """An ID3v2.4 tag: the given text fields, plus every frame that was kept."""
    wanted = {_ID3_TEXT_FRAMES[key]: str(fields[key]) for key in TEXT_FIELDS
              if fields.get(key) not in (None, "")}
    out: list[tuple[str, bytes]] = []
    for frame_id, payload in frames:
        if frame_id in wanted or frame_id in _ID3_READ_FRAMES:
            continue  # replaced by the values below, or stale after a rename
        out.append((frame_id, payload))
    for frame_id, value in wanted.items():
        # Text frames are UTF-8 with the encoding byte 3 in v2.4; TRCK keeps "3/5".
        out.append((frame_id, b"\x03" + value.encode("utf-8")))
    out.sort(key=lambda item: item[0])
    body = b"".join(
        frame_id.encode("latin-1") + _syncsafe(len(payload)) + b"\x00\x00" + payload
        for frame_id, payload in out
    )
    return b"ID3\x04\x00\x00" + _syncsafe(len(body)) + body


def _id3_write(data: bytes, fields: dict[str, Any]) -> bytes:
    _, frames, size = _id3_frames(data)
    rest = data[size:] if size else data
    # The old tag is dropped entirely, not padded: a v2.3 tag with a frame this
    # module does not understand would otherwise survive beside the new one.
    return _id3_build(frames, fields) + rest


# -- FLAC (Vorbis comments) ----------------------------------------------

def _vorbis_parse(block: bytes) -> tuple[str, list[str]]:
    vendor_len = struct.unpack("<I", block[:4])[0]
    offset = 4 + vendor_len
    vendor = block[4:offset].decode("utf-8", "replace")
    count = struct.unpack("<I", block[offset:offset + 4])[0]
    offset += 4
    comments = []
    for _ in range(count):
        if offset + 4 > len(block):
            break
        length = struct.unpack("<I", block[offset:offset + 4])[0]
        offset += 4
        comments.append(block[offset:offset + length].decode("utf-8", "replace"))
        offset += length
    return vendor, comments


def _vorbis_build(vendor: str, comments: list[str]) -> bytes:
    out = [struct.pack("<I", len(vendor.encode("utf-8"))), vendor.encode("utf-8"),
           struct.pack("<I", len(comments))]
    for comment in comments:
        raw = comment.encode("utf-8")
        out.append(struct.pack("<I", len(raw)))
        out.append(raw)
    return b"".join(out)


def _flac_blocks(data: bytes) -> tuple[list[tuple[int, bytes]], int]:
    if not data.startswith(b"fLaC"):
        return [], 0
    offset = 4
    blocks: list[tuple[int, bytes]] = []
    while offset + 4 <= len(data):
        first = data[offset]
        last = bool(first & 0x80)
        kind = first & 0x7F
        length = int.from_bytes(data[offset + 1:offset + 4], "big")
        payload = data[offset + 4:offset + 4 + length]
        blocks.append((kind, payload))
        offset += 4 + length
        if last:
            break
    return blocks, offset


def _flac_fields(blocks: list[tuple[int, bytes]]) -> dict[str, str]:
    fields: dict[str, str] = {}
    for kind, payload in blocks:
        if kind != 4:
            continue
        _, comments = _vorbis_parse(payload)
        for comment in comments:
            key, _, value = comment.partition("=")
            field = _VORBIS_READ.get(key.upper())
            if field and field not in fields:
                fields[field] = value
    return fields


def _flac_write(data: bytes, fields: dict[str, Any]) -> bytes:
    blocks, offset = _flac_blocks(data)
    if not blocks:
        return data
    vendor, comments = "", []
    kept: list[tuple[int, bytes]] = []
    for kind, payload in blocks:
        if kind == 4:
            vendor, existing = _vorbis_parse(payload)
            comments = existing
            continue
        kept.append((kind, payload))
    wanted = {_VORBIS_KEYS[key]: str(fields[key]) for key in TEXT_FIELDS
              if fields.get(key) not in (None, "")}
    # Drop every key we are writing, keep the rest (REPLAYGAIN, MUSICBRAINZ_*…).
    comments = [comment for comment in comments
                if comment.partition("=")[0].upper() not in
                {_VORBIS_KEYS[key].upper() for key in TEXT_FIELDS} | {"YEAR"}]
    comments.extend(f"{key}={value}" for key, value in wanted.items())
    kept.append((4, _vorbis_build(vendor or "RomMArcade", comments)))
    kept.sort(key=lambda item: item[0])
    out = [b"fLaC"]
    for index, (kind, payload) in enumerate(kept):
        last = 0x80 if index == len(kept) - 1 else 0x00
        out.append(bytes([last | kind]) + len(payload).to_bytes(3, "big") + payload)
    return b"".join(out) + data[offset:]


# -- the surface ---------------------------------------------------------

def read_tags(file_name: str, data: bytes) -> dict[str, Any]:
    """What the file says about itself, or {} for a format this cannot read."""
    kind = format_of(file_name)
    try:
        if kind == "mp3":
            fields = _id3_frames(data)[0]
        elif kind == "flac":
            fields = _flac_fields(_flac_blocks(data)[0])
        else:
            return {}
    except (struct.error, IndexError, ValueError):
        return {}
    out: dict[str, Any] = {}
    for key in TEXT_FIELDS:
        value = str(fields.get(key) or "").strip()
        if value:
            out[key] = value
    return out


def looks_like(file_name: str, data: bytes) -> bool:
    """Whether the bytes really are the format the name claims."""
    kind = format_of(file_name)
    if kind == "mp3":
        # An ID3 tag, or the first MPEG frame sync (11 set bits).
        return data.startswith(b"ID3") or (len(data) > 2 and data[0] == 0xFF and (data[1] & 0xE0) == 0xE0)
    if kind == "flac":
        return data.startswith(b"fLaC")
    return False


def write_tags(file_name: str, data: bytes, fields: dict[str, Any]) -> bytes:
    """The same audio with the given fields written in; untouched for other formats."""
    kind = format_of(file_name)
    if not looks_like(file_name, data):
        # Rewriting something that is not the format it claims would corrupt it.
        return data
    clean = {key: str(fields[key]).strip() for key in TEXT_FIELDS
             if fields.get(key) not in (None, "")}
    try:
        if kind == "mp3":
            return _id3_write(data, clean)
        if kind == "flac":
            return _flac_write(data, clean)
    except (struct.error, IndexError, ValueError):
        return data
    return data


def cleaned_name(file_name: str, track: Any, title: str, disc: Any = None) -> str:
    """`NN - Title.ext`, or `D-NN - Title.ext` for a set with more than one disc.

    The disc has to be in the name: two discs of one album both start at track 1,
    and RomM replaces a soundtrack file that arrives with an existing name — the
    second disc would quietly overwrite the first.
    """
    name = str(file_name or "")
    lower = name.lower()
    extension = ""
    for candidate in (".mp3", ".flac", ".ogg", ".oga", ".opus", ".m4a", ".aac", ".wav",
                      ".spc", ".vgm", ".vgz", ".gym"):
        if lower.endswith(candidate):
            extension = candidate
            break
    safe = "".join("-" if ch in '/\\:*?"<>|' else ch for ch in str(title or "").strip())
    safe = " ".join(safe.split())[:90] or "Track"
    try:
        number = int(str(track).split("/")[0])
    except (TypeError, ValueError):
        number = 0
    try:
        disc_number = int(str(disc).split("/")[0]) if disc not in (None, "") else 0
    except (TypeError, ValueError):
        disc_number = 0
    prefix = f"{number:02d} - " if number > 0 else ""
    if disc_number > 0:
        # The caller only passes a disc for a set that has more than one, so this
        # is "1-01 - Title" for disc one and "2-01 - Title" for disc two.
        prefix = f"{disc_number}-{number:02d} - " if number > 0 else f"{disc_number}-"
    return f"{prefix}{safe}{extension or '.mp3'}"
