"""One ranked search over everything RomMArcade already holds.

Six kinds of thing live in this app and only games were searchable: the shelf,
the jukebox's tracks, the saves and save states EmuLibrary scans, the BIOS files
a platform needs, and the games installed on this machine.  "Find my save for
Chrono Trigger" meant remembering the shelf it was on.

The pool is built from the endpoints the app already serves and cached here; a
search never fetches the library.  Every hit carries what a result row and its
detail pane need, so opening a hit costs no second call.

Ranking is deterministic: prefix on title, word start on title, substring on
title, subtitle, platform name.  Ties break by type order then name, so one
query never returns two different orders.
"""

from __future__ import annotations

import threading
import time
from typing import Any, Callable, Iterable

from .config import ConfigError

TYPES = ("game", "soundtrack", "save", "state", "bios", "install")
TYPE_ORDER = {name: index for index, name in enumerate(TYPES)}

MIN_QUERY = 2
DEFAULT_LIMIT = 20
MAX_LIMIT = 100

# Rank tiers, highest first.  A hit keeps the best tier any of its fields
# earned; `matched_field` says which one that was, so a row can explain a match
# whose title does not contain the query.
TIER_TITLE_PREFIX = 100
TIER_TITLE_WORD = 80
TIER_TITLE_SUBSTRING = 60
TIER_SUBTITLE = 40
TIER_PLATFORM = 20

# The only failure vocabulary the browser gets: #183 maps each cause to one
# sentence, so a reason that leaks a port, a path or an exception string would
# be untranslatable by construction.  `not_configured` is a source that exists
# but has no credentials (#185's hosted source before setup); `budget_spent` is
# deliberately NOT here, because a spent monthly allowance is a notice, not a
# failure — it travels in `reason`, not `unavailable`.
CAUSES = ("offline", "auth", "server_error", "unavailable", "not_configured", "emulation_off", "emulation_not_configured")

# `reason` is a closed set of codes, never prose.  The modal switches on it
# (#181's "query too short" branch), so a source that returns a sentence of its
# own — "algolia monthly requests spent" — makes the table untranslatable and
# the structural test unwritable.  New reasons are added here, once.
REASONS = ("query too short", "budget_spent")


def _fold(value: Any) -> str:
    """Casefolded, whitespace-collapsed text, the only form ranking compares."""
    return " ".join(str(value or "").split()).casefold()


def _word_start(text: str, term: str) -> bool:
    """True when `term` starts a word inside `text` (both already folded)."""
    if not term:
        return False
    at = text.find(term)
    while at >= 0:
        if at == 0 or not text[at - 1].isalnum():
            return True
        at = text.find(term, at + 1)
    return False


def rank(term: str, title: Any, subtitle: Any = "", platform: Any = "") -> tuple[int, str] | None:
    """The best (tier, field) this candidate earns for `term`, or None.

    `term` is folded here, so callers may pass the raw query; `title`,
    `subtitle` and `platform` are folded too.  Prefix is checked before word
    start so "chrono" ranks "Chrono Trigger" as a prefix rather than a word
    start, and a title hit always outranks the same substring in a subtitle.
    """
    term = _fold(term)
    if not term:
        return None
    return _rank_folded(term, title, subtitle, platform)


def _rank_folded(term: str, title: Any, subtitle: Any = "", platform: Any = "") -> tuple[int, str] | None:
    """`rank` with the query already folded; the search loop's hot path."""
    if not term:
        return None
    folded_title = _fold(title)
    if folded_title.startswith(term):
        return TIER_TITLE_PREFIX, "title"
    if _word_start(folded_title, term):
        return TIER_TITLE_WORD, "title"
    if term in folded_title:
        return TIER_TITLE_SUBSTRING, "title"
    if term in _fold(subtitle):
        return TIER_SUBTITLE, "subtitle"
    if term in _fold(platform):
        return TIER_PLATFORM, "platform"
    return None


def field(label: str, value: Any, href: str = "") -> dict[str, str]:
    """One pane field: a value, or `none` when the backend read it and it is absent.

    There is deliberately no third field state.  A hit only exists because its
    source read returned it, so a field on a hit was read; what can fail is the
    type or the platform read, and that failure is reported once, at the type
    level (`unavailable` / `partial`), never invented per row.  A per-field
    "unread" was unreachable by construction and has been removed.

    `href` is a URL the shell fetches and opens, not an app route (`route` on a
    hit already means "navigate").  A field without one is plain text — never a
    disabled control: absence of an action is not a broken action.
    """
    text = str(value if value is not None else "").strip()
    if text:
        entry = {"label": label, "value": text, "state": "value"}
        if href:
            entry["href"] = href
        return entry
    return {"label": label, "value": "", "state": "none"}


def human_size(value: Any) -> str:
    try:
        size = int(str(value or 0).strip())
    except (TypeError, ValueError):
        return ""
    if size <= 0:
        return ""
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024.0
    return ""


def candidate(
    kind: str,
    ident: Any,
    title: Any,
    *,
    subtitle: Any = "",
    platform: Any = "",
    platform_slug: str = "",
    thumb: str | None = None,
    route: str = "",
    fields: Iterable[dict[str, str]] | None = None,
) -> dict[str, Any]:
    if kind not in TYPES:
        raise ValueError(f"unknown search type: {kind}")
    return {
        "type": kind,
        "id": ident,
        "title": str(title or "").strip(),
        "subtitle": str(subtitle or "").strip(),
        "platform": str(platform or "").strip(),
        "platform_slug": str(platform_slug or ""),
        "thumb": thumb or None,
        "route": route,
        "fields": list(fields or []),
    }


def game_candidate(rom: dict[str, Any]) -> dict[str, Any]:
    """A shelf row (the shape `enrich_rom` returns)."""
    ident = rom.get("id")
    platform = rom.get("platform_name") or rom.get("platform_display_name") or ""
    slug = rom.get("platform_fs_slug") or rom.get("platform_slug") or ""
    size = human_size(rom.get("size") or rom.get("fs_size_bytes"))
    fields = [field("Platform", platform), field("Size", size)]
    if rom.get("has_multiple_files"):
        fields.append(field("Files", "multi-file"))
    # The scraped manual is an attachment of the game, not a seventh type: it
    # needs no file row and no file id, which is why #191's id-on-files half had
    # no consumer.  `href` is the URL the shell opens (#182).
    if rom.get("has_manual") and ident is not None:
        fields.append(field("Manual", "PDF", href=f"/api/media/{ident}/manual"))
    return candidate(
        "game", ident, rom.get("name") or rom.get("fs_name") or "Untitled game",
        subtitle=platform, platform=platform, platform_slug=slug,
        thumb=f"/api/cover/{ident}" if ident is not None else None,
        route=f"/game/{ident}",
        fields=fields,
    )


def soundtrack_candidate(track: dict[str, Any]) -> dict[str, Any]:
    """A jukebox track (the shape `music.track` returns)."""
    ident = track.get("id") or track.get("rom_file_id")
    duration = track.get("duration")
    length = ""
    if isinstance(duration, (int, float)) and duration > 0:
        seconds = int(duration)
        length = f"{seconds // 60}:{seconds % 60:02d}"
    fields = [
        field("Artist", track.get("artist")),
        field("Album", track.get("album") or track.get("group")),
        field("Length", length),
        field("Game", track.get("game")),
    ]
    rom_id = track.get("rom_id")
    return candidate(
        "soundtrack", ident, track.get("title") or track.get("file_name") or "Untitled track",
        subtitle=" · ".join(part for part in (track.get("artist"), track.get("album") or track.get("group")) if part),
        platform=track.get("platform") or "",
        platform_slug=track.get("platform_slug") or "",
        thumb=f"/api/music/cover/{ident}" if ident else None,
        route=f"/game/{rom_id}/soundtrack" if rom_id else "/jukebox",
        fields=fields,
    )


def save_candidate(save: dict[str, Any], rom: dict[str, Any] | None, *, platform: str = "") -> dict[str, Any]:
    """One EmuLibrary save row, joined to its game when the stem matched."""
    rom = rom or {}
    ident = save.get("id") or save.get("path") or ""
    title = rom.get("name") or save.get("filename") or ""
    fields = [
        field("Platform", platform or rom.get("platform_name")),
        field("Emulator", save.get("emulator_name") or save.get("emulator")),
        field("Size", human_size(save.get("size_bytes"))),
        field("File", save.get("filename")),
    ]
    rom_id = rom.get("id")
    slug = rom.get("platform_fs_slug") or rom.get("platform_slug") or ""
    return candidate(
        "save", ident, title,
        subtitle=save.get("filename") or "",
        platform=platform or rom.get("platform_name") or "",
        platform_slug=slug,
        thumb=f"/api/cover/{rom_id}" if rom_id is not None else None,
        route=f"/game/{rom_id}/saves" if rom_id is not None else (f"/platform/{slug}" if slug else ""),
        fields=fields,
    )


def state_candidate(state: dict[str, Any], rom: dict[str, Any] | None, *, platform: str = "") -> dict[str, Any]:
    """One local save-state file, joined to its game by the file stem."""
    rom = rom or {}
    name = state.get("name") or state.get("file_name") or ""
    title = rom.get("name") or name
    fields = [
        field("Platform", platform or rom.get("platform_name")),
        field("Size", human_size(state.get("size") or state.get("size_bytes"))),
        field("File", name),
    ]
    rom_id = rom.get("id")
    slug = rom.get("platform_fs_slug") or rom.get("platform_slug") or ""
    return candidate(
        "state", state.get("path") or name, title,
        subtitle=name,
        platform=platform or rom.get("platform_name") or "",
        platform_slug=slug,
        thumb=f"/api/cover/{rom_id}" if rom_id is not None else None,
        route=f"/game/{rom_id}/states" if rom_id is not None else (f"/platform/{slug}" if slug else ""),
        fields=fields,
    )


def bios_candidate(entry: dict[str, Any], *, platform: str = "", platform_slug: str = "") -> dict[str, Any]:
    """One BIOS file a platform's scan named (present or missing)."""
    name = entry.get("name") or entry.get("filename") or ""
    found = entry.get("found") or {}
    status = "present" if (found.get("path") or entry.get("status") in ("valid", "present_unverified")) else "missing"
    fields = [
        field("Platform", platform),
        field("Status", status),
        field("File", name),
    ]
    return candidate(
        "bios", found.get("path") or f"{platform_slug}:{name}", name,
        subtitle=f"BIOS for {platform}" if platform else "BIOS",
        platform=platform, platform_slug=platform_slug,
        thumb=None,
        route=f"/platform/{platform_slug}" if platform_slug else "",
        fields=fields,
    )


def install_candidate(entry: dict[str, Any], rom: dict[str, Any] | None) -> dict[str, Any]:
    """One installed game, from the same rows `/api/installs` serves."""
    rom = rom or {}
    rom_id = entry.get("rom_id")
    title = rom.get("name") or entry.get("name") or entry.get("title") or ""
    platform = rom.get("platform_name") or entry.get("platform_name") or ""
    slug = rom.get("platform_fs_slug") or rom.get("platform_slug") or entry.get("platform_slug") or ""
    fields = [
        field("Platform", platform),
        field("Size", human_size(entry.get("size_bytes"))),
        field("Location", entry.get("path")),
    ]
    return candidate(
        "install", rom_id if rom_id is not None else (entry.get("path") or ""), title,
        subtitle=f"Installed · {platform}" if platform else "Installed",
        platform=platform, platform_slug=slug,
        thumb=f"/api/cover/{rom_id}" if rom_id is not None else None,
        route="/installed",
        fields=fields,
    )


def cause_of(exc: BaseException) -> str:
    """Map an exception to the four-cause vocabulary #183 writes sentences for."""
    # The client wraps "never answered" into RomMError, which erases the type
    # that carried the fact; it records `kind` on the way in (#194).
    kind = str(getattr(exc, "kind", "") or "")
    if kind in CAUSES:
        return kind
    # An app-local refusal carries its own code: a 409 from our own emulation
    # guard is not "this server has no such API".
    code = str((getattr(exc, "extra", None) or {}).get("code") or "")
    if code in CAUSES:
        return code
    # A stored server profile that cannot even be parsed is not a server that
    # answered badly: `normalize_url` refused it before any request existed.
    if isinstance(exc, ConfigError):
        return "not_configured"
    status = getattr(exc, "status", None)
    try:
        code = int(status)
    except (TypeError, ValueError):
        code = 0
    if code in (401, 403):
        return "auth"
    # 404/409 are this app's "that API is not on this server" answers (a RomM
    # build without the music or states API, EmuLibrary not loaded); calling
    # them "the server did not answer" would send the reader to check a cable.
    if code in (404, 409):
        return "unavailable"
    if isinstance(exc, (OSError, TimeoutError)):
        return "offline"
    if code >= 500:
        return "server_error"
    if code == 0 and type(exc).__name__ in ("EmuLibraryUnavailable", "Unavailable"):
        return "unavailable"
    return "server_error"


def _build_pool(sources: Any) -> tuple[dict[str, list[dict[str, Any]]], dict[str, str], dict[str, str]]:
    """Read every source once.  A failing type is recorded, never fatal.

    Games, tracks and installs are one read each.  BIOS, saves and states are
    per platform: `/api/emulation/bios` and `/api/emulation/saves` both refuse a
    request without one, and a state file belongs to a platform's emulator, so
    the pool enumerates the platforms the shelf knows instead of loosening a
    route's contract.

    A failing platform keeps the rows other platforms returned and marks the
    type `partial`; if every platform read for that type fails, no row survives
    and the type is `unavailable`.  A partial type's count is a floor, not a
    total, which is why `counts[type]` goes null for it: a list that renders as
    complete is the lie #183 is about, but throwing away good rows is a second
    lie in the other direction.
    """
    rows: dict[str, list[dict[str, Any]]] = {kind: [] for kind in TYPES}
    unavailable: dict[str, str] = {}
    partial: dict[str, str] = {}

    def take(kind: str, rows_out: Iterable[dict[str, Any]]) -> None:
        rows[kind].extend(rows_out)

    for kind, reader, mapper in (
        ("game", sources.games, lambda row: game_candidate(row)),
        ("soundtrack", sources.tracks, lambda row: soundtrack_candidate(row)),
        ("install", sources.installs, lambda row: install_candidate(row[0], row[1])),
    ):
        try:
            take(kind, [mapper(row) for row in reader() or []])
        except Exception as exc:  # noqa: BLE001 - one source must not kill the call
            unavailable[kind] = cause_of(exc)
            rows[kind] = []

    # A local source that knows its own setup can say so once, before the
    # per-platform fan-out: with no EmuDeck folder set, `saves()` returns `[]`
    # rather than raising, so three types would otherwise claim a complete zero
    # for a read that never happened (#222).
    # A search that cannot run at all outranks a missing local folder: with no
    # usable server every type already says `not_configured`, and adding a
    # second blocker to three of them would ask for two fixes in one panel.
    setup_cause = getattr(sources, "local_setup_cause", None)
    if callable(setup_cause) and "not_configured" not in unavailable.values():
        cause = str(setup_cause() or "")
        if cause:
            for kind in ("bios", "save", "state"):
                unavailable[kind] = cause
            return rows, unavailable, partial

    try:
        platforms = list(sources.platforms() or [])
    except Exception as exc:  # noqa: BLE001 - no platform list means no per-platform types
        cause = cause_of(exc)
        for kind in ("bios", "save", "state"):
            unavailable[kind] = cause
        return rows, unavailable, partial

    read: dict[str, int] = {kind: 0 for kind in ("bios", "save", "state")}
    failed: dict[str, int] = {kind: 0 for kind in ("bios", "save", "state")}
    cause: dict[str, str] = {}
    for platform in platforms:
        key = str(platform.get("slug") or "")
        name = str(platform.get("name") or key)
        if not key:
            continue
        for kind, reader, mapper in (
            ("bios", sources.bios, lambda row: bios_candidate(row, platform=name, platform_slug=key)),
            ("save", sources.saves, lambda row: save_candidate(row[0], row[1], platform=name)),
            ("state", sources.states, lambda row: state_candidate(row[0], row[1], platform=name)),
        ):
            if kind in unavailable:
                continue
            read[kind] += 1
            try:
                take(kind, [mapper(row) for row in reader(key) or []])
            except Exception as exc:  # noqa: BLE001 - one platform must not kill the type
                failed[kind] += 1
                cause.setdefault(kind, cause_of(exc))

    for kind in ("bios", "save", "state"):
        if not failed[kind] or kind in unavailable:
            continue
        if read[kind] and failed[kind] < read[kind]:
            partial[kind] = cause.get(kind, "server_error")
        else:
            # Every read for this type failed: there is no row to stand behind.
            unavailable[kind] = cause.get(kind, "server_error")
            rows[kind] = []
    return rows, unavailable, partial


class SearchIndex:
    """A cached pool plus the ranking over it.

    `sources` needs games(), tracks(), installs(), platforms(), and
    bios(platform) / saves(platform) / states(platform).  Its calls are what the
    cold-build row counts.
    """

    def __init__(self, sources: Any, *, ttl: float = 300.0,
                 clock: Callable[[], float] = time.monotonic, source: str = "local") -> None:
        self.sources = sources
        self.ttl = float(ttl)
        self.clock = clock
        # Which backend answered: "local" today, "hosted" once #184/#185 land.
        # The copy table keys on (cause, source), because `not_configured`
        # means "fix the RomM address" locally and "add your keys" for hosted.
        self.source = source
        self._lock = threading.Lock()
        # One build at a time; see `pool`.  Separate from `_lock` so a caller
        # can read the cache while a build is running elsewhere.
        self._build_lock = threading.Lock()
        self._rows: dict[str, list[dict[str, Any]]] | None = None
        self._unavailable: dict[str, str] = {}
        self._partial: dict[str, str] = {}
        self._built_at = 0.0

    def invalidate(self) -> None:
        # Same order as `pool` (build lock, then state lock): an invalidation
        # that raced a build would otherwise be overwritten by that build's
        # result, and the next search would serve a pool older than the refresh.
        with self._build_lock:
            with self._lock:
                self._rows = None
                self._unavailable = {}
                self._partial = {}
                self._built_at = 0.0

    def pool(self, *, fresh: bool = False) -> tuple[
        dict[str, list[dict[str, Any]]], dict[str, str], dict[str, str]
    ]:
        """The pool, built at most once for however many callers are waiting.

        The check-then-build used to happen outside any build lock, so every
        request that arrived during a cold build started its own fan-out: six
        concurrent searches did 6x the source reads (#208).  The build now holds
        `_build_lock` for its whole duration; waiters block, then re-check and
        share the one result.  A lock rather than a signalled event on purpose:
        there is nothing to forget to clear, so a build that raises cannot leave
        later callers joining a finished build and reading an empty pool as a
        complete zero-hit answer.
        """
        rows, unavailable, partial = self._cached(fresh)
        if rows is not None:
            return rows, unavailable, partial
        with self._build_lock:
            rows, unavailable, partial = self._cached(fresh)
            if rows is not None:
                return rows, unavailable, partial
            rows, unavailable, partial = _build_pool(self.sources)
            with self._lock:
                self._rows = rows
                self._unavailable = unavailable
                self._partial = partial
                self._built_at = self.clock()
            return rows, unavailable, partial

    def _cached(self, fresh: bool) -> tuple[
        dict[str, list[dict[str, Any]]] | None, dict[str, str], dict[str, str]
    ]:
        with self._lock:
            if (not fresh and self._rows is not None
                    and self.clock() - self._built_at <= self.ttl):
                return self._rows, self._unavailable, self._partial
        return None, {}, {}

    def search(self, query: Any, types: Iterable[str] | None = None, limit: int = DEFAULT_LIMIT,
               *, fresh: bool = False) -> dict[str, Any]:
        selected = _selected_types(types)
        raw = str(query or "")
        term = _fold(raw)
        if len(term) < MIN_QUERY:
            return {
                "query": raw.strip(), "total": 0, "groups": [],
                "counts": {kind: 0 for kind in selected},
                "unavailable": {}, "partial": {}, "reason": "query too short",
                "source": self.source,
            }
        pool, unavailable, partial = self.pool(fresh=fresh)
        groups: list[dict[str, Any]] = []
        counts: dict[str, int | None] = {}
        total: int | None = 0
        for kind in TYPES:
            if kind not in selected:
                continue
            hits: list[dict[str, Any]] = []
            for row in pool.get(kind, []):
                ranked = _rank_folded(term, row.get("title"), row.get("subtitle"), row.get("platform"))
                if ranked is None:
                    continue
                score, matched = ranked
                hits.append({**row, "score": score, "matched_field": matched, "unavailable": None})
            hits.sort(key=lambda hit: (-hit["score"], _fold(hit.get("title")), str(hit.get("id"))))
            # A count is only a count when every platform answered.  For a
            # partial or unavailable type this is a floor, and `null` is the
            # honest word for it: the UI says "some could not be read", not
            # "Saves 3".
            complete = kind not in partial and kind not in unavailable
            counts[kind] = len(hits) if complete else None
            # `total` is a sum of floors as soon as one type is incomplete, so
            # it goes null the same way: #181 renders this number.
            if not complete:
                total = None
            elif total is not None:
                total += len(hits)
            if hits:
                # The group's count is the same word as `counts[kind]`: a header
                # built from either must not print a floor as a total (#195).
                groups.append({"type": kind, "count": counts[kind], "items": hits[:limit]})
        return {
            "query": raw.strip(), "total": total, "groups": groups, "counts": counts,
            "unavailable": {kind: cause for kind, cause in unavailable.items() if kind in selected},
            "partial": {kind: cause for kind, cause in partial.items() if kind in selected},
            "reason": "",
            "source": self.source,
        }


def _selected_types(types: Iterable[str] | None) -> set[str]:
    if types is None:
        return set(TYPES)
    wanted = [str(value).strip().lower() for value in types if str(value).strip()]
    if not wanted:
        return set(TYPES)
    unknown = [value for value in wanted if value not in TYPES]
    if unknown:
        raise ValueError(
            f"unknown search type: {unknown[0]}. Allowed types: {', '.join(TYPES)}."
        )
    return set(wanted)


def parse_types(raw: Iterable[str] | None) -> list[str]:
    """Validate a `types=` parameter; raises ValueError naming the allowed set."""
    _selected_types(raw)
    return list(raw or [])
