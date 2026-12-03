"""Jukebox: RomM's soundtrack library, shaped for the arcade front-end.

RomM keeps a game's music as audio files in a ``soundtrack/`` subfolder and serves
them from two APIs: ``/api/music/*`` for browsing (every track, with facets over
games, albums, artists, platforms, genres and years) and
``/api/roms/<file id>/files/content/<name>`` for the bytes.  The helpers here turn
those rows into the small, stable shape the UI renders, and decide which query
parameters are worth forwarding, so a typo or an unknown key never reaches RomM.
"""

from __future__ import annotations

from typing import Any, Iterable

# The filters RomM accepts on /api/music/tracks (and the facets).  `platform_ids`
# is repeated, everything else is a scalar; anything not listed is dropped.
TRACK_PARAMS = (
    "rom_id",
    "limit",
    "offset",
    "search",
    "artist",
    "album",
    "genre",
    "game_genre",
    "platform_ids",
    "year",
    "min_year",
    "max_year",
    "min_duration",
    "max_duration",
    "order_by",
    "order_dir",
)

# Audio RomM plays.  The console formats are the ones game-music-emu handles in
# the browser; they carry no tags, so they show their file name.
AUDIO_EXTENSIONS = (
    ".mp3", ".ogg", ".oga", ".opus", ".m4a", ".aac", ".wav", ".flac",
    ".spc", ".vgm", ".vgz", ".gym",
)

PLAYLIST_ORDER = ("position", "title", "artist", "album", "duration", "year")


def audio_name(name: Any) -> str:
    """Whether a file name is a soundtrack RomM can play."""
    text = str(name or "").strip().lower()
    return text if text.endswith(AUDIO_EXTENSIONS) else ""


def music_params(raw: dict[str, Any] | None) -> dict[str, Any]:
    """Forward only the filters RomM knows, with empty ones dropped."""
    out: dict[str, Any] = {}
    for key, value in (raw or {}).items():
        if key not in TRACK_PARAMS or value is None or value == "" or value == []:
            continue
        if key == "platform_ids":
            values: Iterable[Any] = value if isinstance(value, (list, tuple)) else str(value).split(",")
            ids = []
            for item in values:
                try:
                    ident = int(str(item).strip())
                except (TypeError, ValueError):
                    continue
                if ident > 0 and ident not in ids:
                    ids.append(ident)
            if ids:
                out[key] = ids
            continue
        if key in ("limit", "offset", "rom_id", "year", "min_year", "max_year"):
            try:
                out[key] = int(value)
            except (TypeError, ValueError):
                continue
            continue
        if key in ("min_duration", "max_duration"):
            try:
                out[key] = float(value)
            except (TypeError, ValueError):
                continue
            continue
        out[key] = str(value)
    return out


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None


def _text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def track_route(rom_file_id: int) -> tuple[str, str]:
    """The two URLs the browser uses for one track: our own stream and cover."""
    return f"/api/music/stream/{int(rom_file_id)}", f"/api/music/cover/{int(rom_file_id)}"


def track(row: dict[str, Any]) -> dict[str, Any]:
    """One MusicTrackSchema row, as the jukebox needs it."""
    try:
        ident = int(row.get("rom_file_id") or 0)
    except (TypeError, ValueError):
        ident = 0
    stream, cover = track_route(ident) if ident else ("", "")
    artist = _text(row.get("artist"))
    album = _text(row.get("album"))
    game = _text(row.get("game_name"))
    title = _text(row.get("title")) or _text(row.get("file_name")) or "Untitled track"
    return {
        "id": ident,
        "rom_id": int(row.get("rom_id") or 0),
        "file_name": _text(row.get("file_name")),
        "title": title,
        "artist": artist,
        "album": album,
        # The jukebox groups by album; an untagged rip still needs a group name.
        "group": album or game,
        "genre": _text(row.get("genre")),
        "year": row.get("year") if isinstance(row.get("year"), int) else None,
        "track": row.get("track") if isinstance(row.get("track"), int) else None,
        "disc": row.get("disc") if isinstance(row.get("disc"), int) else None,
        "duration": _number(row.get("duration_seconds")),
        "favorite": bool(row.get("is_favorite")),
        "game": game,
        "game_genres": [str(value) for value in row.get("game_genres") or [] if str(value)],
        "platform": _text(row.get("platform_name")),
        "platform_slug": _text(row.get("platform_slug")),
        "platform_id": int(row.get("platform_id") or 0),
        "added_at": _text(row.get("added_at")),
        "stream": stream,
        "cover": cover,
        "has_cover": bool(row.get("cover_url") or row.get("game_cover_url")),
        # RomM's own paths, kept for the proxies and never sent to the browser.
        "_stream_url": _text(row.get("stream_url")),
        "_cover_url": _text(row.get("cover_url") or row.get("game_cover_url")),
    }


def track_page(raw: dict[str, Any]) -> dict[str, Any]:
    """A paged MusicTrackSchema response, normalized."""
    items = [track(row) for row in raw.get("items") or [] if isinstance(row, dict)]
    return {
        "items": items,
        "total": int(raw.get("total") or len(items)),
        "limit": int(raw.get("limit") or len(items)),
        "offset": int(raw.get("offset") or 0),
    }


def game(row: dict[str, Any]) -> dict[str, Any]:
    """One MusicGameFacetSchema row: a game that has soundtrack tracks."""
    rom_id = int(row.get("rom_id") or 0)
    return {
        "rom_id": rom_id,
        "name": _text(row.get("name")),
        "platform": _text(row.get("platform_name")),
        "platform_slug": _text(row.get("platform_slug")),
        "platform_id": int(row.get("platform_id") or 0),
        "count": int(row.get("count") or 0),
        # The game's own box art, through the cover route the library already uses.
        "cover": f"/api/cover/{rom_id}?size=small" if rom_id else "",
        "has_cover": bool(row.get("cover_url")),
    }


def game_page(raw: dict[str, Any]) -> dict[str, Any]:
    items = [game(row) for row in raw.get("items") or [] if isinstance(row, dict)]
    return {
        "items": items,
        "total": int(raw.get("total") or len(items)),
        "limit": int(raw.get("limit") or len(items)),
        "offset": int(raw.get("offset") or 0),
    }


def facet_page(raw: dict[str, Any]) -> dict[str, Any]:
    """A paged facet (`albums`, `artists`, …): value plus how many tracks carry it."""
    items = []
    for row in raw.get("items") or []:
        if not isinstance(row, dict):
            continue
        value = row.get("value")
        if value is None or value == "":
            continue
        items.append({"value": str(value), "count": int(row.get("count") or 0)})
    return {
        "items": items,
        "total": int(raw.get("total") or len(items)),
        "limit": int(raw.get("limit") or len(items)),
        "offset": int(raw.get("offset") or 0),
    }


def platform_facet(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(row.get("id") or 0),
        "slug": _text(row.get("slug")),
        "name": _text(row.get("name")),
        "count": int(row.get("count") or 0),
    }


def playlist(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(row.get("id") or 0),
        "name": _text(row.get("name")),
        "description": _text(row.get("description")),
        "public": bool(row.get("is_public")),
        "owner": _text(row.get("owner_username")),
        "tracks": int(row.get("track_count") or 0),
        "created_at": _text(row.get("created_at")),
        "updated_at": _text(row.get("updated_at")),
    }


def soundtrack_file(row: dict[str, Any]) -> dict[str, Any]:
    """One soundtrack file of a game, with the tags RomM read from it."""
    raw_meta = row.get("track_meta")
    meta: dict[str, Any] = raw_meta if isinstance(raw_meta, dict) else {}
    file_id = int(row.get("file_id") or 0)
    stream, cover = track_route(file_id) if file_id else ("", "")
    name = _text(row.get("file_name"))
    # RomM persists embedded art as a resource file and names it in `cover_path`;
    # without that path there is nothing for the cover route to fetch, so the
    # bar shows its placeholder instead of a broken image.
    cover_path = _text(meta.get("cover_path")).lstrip("/")
    has_cover = bool(cover_path)
    return {
        "file_id": file_id,
        "file_name": name,
        "size": int(row.get("file_size_bytes") or 0),
        "title": _text(meta.get("title")) or name.rsplit(".", 1)[0],
        "artist": _text(meta.get("artist")),
        "album": _text(meta.get("album")),
        "genre": _text(meta.get("genre")),
        "year": meta.get("year") if isinstance(meta.get("year"), int) else None,
        "track": meta.get("track") if isinstance(meta.get("track"), int) else None,
        "disc": meta.get("disc") if isinstance(meta.get("disc"), int) else None,
        "duration": _number(meta.get("duration_seconds")),
        "tagged": bool(meta),
        "playable": bool(audio_name(name)),
        "stream": stream,
        "cover": cover if has_cover else "",
        "has_cover": has_cover,
        # RomM's own resource path, kept for the cover proxy and never sent out.
        "_cover_url": f"/assets/romm/resources/{cover_path}" if has_cover else "",
    }


def duration_text(seconds: Any) -> str:
    """`m:ss` for a track length, empty when RomM does not know it yet."""
    value = _number(seconds)
    if value is None:
        return ""
    total = int(round(value))
    return f"{total // 60}:{total % 60:02d}"
