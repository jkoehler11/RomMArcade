"""A fake RomM server for looking at the app without a real one.

    python3 dev/mock_romm.py [--port 8798]

`--profile big` makes it 10,000 games and 10,000 tracks on 40 platforms, and
`--emudeck <new folder>` writes save, state and BIOS files to go with them:

    python3 dev/mock_romm.py --profile big --emudeck /tmp/emudeck/Emulation

Every number has an option of its own, and the same numbers give the same
library each time.

Point RomMArcade at the address it prints, with the client token beside it.
A second account signs in as bob, password bob.
Give the app a home of its own, or it changes your settings:

    ROMARCADE_HOME=/tmp/rommarcade-dev cargo run --manifest-path src-tauri/Cargo.toml
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import itertools
import json
import os
import random
import re
import tempfile
import threading
import time
import urllib.parse
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


TOKEN = "rmm_mocktoken"
# Who each sign-in is: a second account, to try switching with.
USERS = {
    f"Bearer {TOKEN}": (1, "james", "admin"),
    "Basic " + base64.b64encode(b"bob:bob").decode(): (2, "bob", "viewer"),
}

# Names the mock RomM already holds, so the upload pre-flight and the
# already-present answer can be exercised without sending a byte.
MOCK_EXISTING_NAMES = {"Sonic Adventure (USA).chd"}
MOCK_SCAN_TASK = "mock-scan"

PLATFORMS = [
    (13, "NES", "nes", "Nintendo Entertainment System", 20),
    (6, "SNES", "snes", "Super Nintendo Entertainment System", 18),
    (12, "GBA", "gba", "Game Boy Advance", 14),
    (14, "N64", "n64", "Nintendo 64", 9),
    (21, "PS2", "ps2", "PlayStation 2", 7),
    (4, "GameCube", "gc", "Nintendo GameCube", 8),
]

AGE_RATINGS = [
    ("ESRB", "T"), ("PEGI", "12"), ("CERO", "B"), ("USK", "6"), ("ACB", "MA 15+"),
    ("CLASS_IND", "14"), ("GRAC", "ALL"), ("ESRB", "E10+"), ("PEGI", "18"), ("GRAC", "TESTING"),
]

# A platform RomM knows before its first game arrives: it has a row in the
# platform list, but no ROMs.  It is what the Platforms page's "Without games"
# filter is for — open it and upload a first file.
EMPTY_PLATFORMS = [
    (11, "Dreamcast", "dreamcast", "Sega Dreamcast", 0),
]

# RomM's supported catalogue, including platforms this mock library does not
# have. The picker removes the ones in PLATFORMS + EMPTY_PLATFORMS, so these
# stay selectable and the sheet can be exercised without a real server.
SUPPORTED_PLATFORMS = [
    (4, "GameCube", "gc", "Nintendo GameCube", "Nintendo", 8),
    (13, "NES", "nes", "Nintendo Entertainment System", "Nintendo", 20),
    (6, "SNES", "snes", "Super Nintendo Entertainment System", "Nintendo", 18),
    (12, "GBA", "gba", "Game Boy Advance", "Nintendo", 14),
    (14, "N64", "n64", "Nintendo 64", "Nintendo", 9),
    (21, "PS2", "ps2", "PlayStation 2", "Sony", 7),
    (11, "Dreamcast", "dreamcast", "Sega Dreamcast", "Sega", 0),
    (31, "PlayStation", "psx", "Sony PlayStation", "Sony", 0),
    (33, "Genesis", "genesis", "Sega Genesis", "Sega", 0),
    (34, "Game Boy", "gb", "Nintendo Game Boy", "Nintendo", 0),
    (35, "TurboGrafx-16", "tg16", "TurboGrafx-16", "NEC", 0),
    (36, "WonderSwan", "wonderswan", "WonderSwan", "Bandai", 0),
]
ADDED_PLATFORMS = []

# Chunked uploads, modelled on the deployed server rather than on the client's
# hopes. ROMulus v0.1.5 (byte-identical to upstream on this path) refuses a name
# only when the file is already in the platform folder, stages chunks per
# session, and claims the destination at /complete with O_CREAT|O_EXCL. So of
# two sessions racing for one name, exactly one writes; the loser gets 409 and
# creates no row. A platform upload never creates a ROM row - the scan does.
LIBRARY = ""

# RomM reports whether it could confirm the patch it wrote; the app's warn state
# only appears when this is false, so a render pass needs a way to ask for it.
PATCH_VALIDATED = True
UPLOAD_SESSIONS: dict[str, dict] = {}
UPLOAD_LOCK = threading.Lock()
_UPLOAD_SEQ = itertools.count(1)
PLATFORM_SLUGS = {pid: slug for pid, _n, slug, _d, _c in PLATFORMS + EMPTY_PLATFORMS}

GAMES = {
    "nes": ["1942", "Super Mario Bros. 3", "Mega Man 2", "Contra", "Castlevania III", "Kirby's Adventure", "Metroid", "Punch-Out!!", "DuckTales", "Ninja Gaiden"],
    "snes": ["Super Metroid", "Chrono Trigger", "EarthBound", "Super Mario World", "Donkey Kong Country 2", "Final Fantasy VI", "ActRaiser", "Kirby Super Star"],
    "gba": ["Metroid Fusion", "Golden Sun", "Advance Wars", "Fire Emblem", "Castlevania: Aria of Sorrow", "Mother 3"],
    "n64": ["Super Mario 64", "The Legend of Zelda: Ocarina of Time", "Banjo-Kazooie", "Perfect Dark", "F-Zero X"],
    "ps2": ["Shadow of the Colossus", "Metal Gear Solid 3", "Katamari Damacy", "Okami", "Persona 3 FES"],
    "gc": ["Metroid Prime", "Luigi's Mansion", "F-Zero GX", "Paper Mario: The Thousand-Year Door"],
}

# Genres per game, so the genre shelves and the filter pills have something
# real to group: a mock where every game is "Action" cannot show a row.
GENRES = {
    "nes": {
        "1942": "Shooter", "Super Mario Bros. 3": "Platform", "Mega Man 2": "Platform",
        "Contra": "Shooter", "Castlevania III": "Platform", "Kirby's Adventure": "Platform",
        "Metroid": "Action", "Punch-Out!!": "Sports", "DuckTales": "Platform",
        "Ninja Gaiden": "Action",
    },
    "snes": {
        "Super Metroid": "Action", "Chrono Trigger": "Role-playing (RPG)",
        "EarthBound": "Role-playing (RPG)", "Super Mario World": "Platform",
        "Donkey Kong Country 2": "Platform", "Final Fantasy VI": "Role-playing (RPG)",
        "ActRaiser": "Strategy", "Kirby Super Star": "Platform",
    },
    "gba": {
        "Metroid Fusion": "Action", "Golden Sun": "Role-playing (RPG)",
        "Advance Wars": "Strategy", "Fire Emblem": "Role-playing (RPG)",
        "Castlevania: Aria of Sorrow": "Action", "Mother 3": "Role-playing (RPG)",
    },
    "n64": {
        "Super Mario 64": "Platform", "The Legend of Zelda: Ocarina of Time": "Action",
        "Banjo-Kazooie": "Platform", "Perfect Dark": "Shooter", "F-Zero X": "Racing",
    },
    "ps2": {
        "Shadow of the Colossus": "Adventure", "Metal Gear Solid 3": "Adventure",
        "Katamari Damacy": "Puzzle", "Okami": "Adventure", "Persona 3 FES": "Role-playing (RPG)",
    },
    "gc": {
        "Metroid Prime": "Shooter", "Luigi's Mansion": "Adventure",
        "F-Zero GX": "Racing", "Paper Mario: The Thousand-Year Door": "Role-playing (RPG)",
    },
}

COLORS = [
    ("#39e6ff", "#0b1a2a"), ("#ff4fd8", "#1c0a18"), ("#ffc857", "#241c08"),
    ("#55f2a4", "#082018"), ("#8e9bff", "#11132b"), ("#ff7a59", "#24100a"),
]


def build_library():
    roms = []
    next_id = 100
    for platform_id, _name, slug, display, _count in PLATFORMS:
        for index, title in enumerate(GAMES[slug]):
            rid = next_id
            next_id += 1
            extension = ".iso" if slug in ("ps2", "gc") else ".zip"
            # A digest per game, on the rom and on its file, so the Files tab's
            # per-file database check has something real to attribute. Every
            # seventh game is left unmatched, like a dump no DAT knows.
            digest = hashlib.sha1(f"mock-{rid}".encode()).hexdigest()
            md5 = hashlib.md5(f"mock-{rid}".encode(), usedforsecurity=False).hexdigest()
            matched = rid % 7 != 0
            # Two boards per game, in turn, so each one's badge can be looked at.
            ratings = [AGE_RATINGS[rid % len(AGE_RATINGS)], AGE_RATINGS[(rid + 3) % len(AGE_RATINGS)]]
            game_files = [{
                "id": rid * 10 + 1, "file_name": title.replace("/", "-") + extension,
                "file_size_bytes": 1024 * 1024, "is_top_level": True, "category": "game",
                "sha1_hash": digest, "md5_hash": md5,
            }]
            if rid == 100:
                game_files.append({"id": 99001, "file_name": "Mock Patch.ips",
                                   "file_size_bytes": 32, "is_top_level": True,
                                   "category": "patch"})
            if rid == 101:
                # Two ROMs, so removing one at a time (and no "the game goes
                # with it" warning) can be looked at without a real server.
                game_files.append({
                    "id": 99101, "file_name": f"{title} (Rev 1){extension}",
                    "file_size_bytes": 1000 * 1024, "is_top_level": True,
                    "category": "hack",
                    "sha1_hash": hashlib.sha1(b"mock-rev-1").hexdigest(),
                })
            if rid == 102:
                # Side material: no database badge and no trash button.
                game_files.append({"id": 99102, "file_name": "Mock Manual.pdf",
                                   "file_size_bytes": 4096, "is_top_level": False,
                                   "category": "manual"})
            roms.append({
                "id": rid,
                "name": title,
                "fs_name": title.replace("/", "-") + extension,
                "platform_id": platform_id,
                "platform_slug": slug,
                "platform_fs_slug": slug,
                "platform_display_name": display,
                "fs_size_bytes": (index + 1) * 37 * 1024 * 1024 + rid * 1024,
                "has_multiple_files": rid == 101,
                "sha1_hash": digest,
                "md5_hash": md5,
                "hasheous_metadata": (
                    {"nointro_match": True}
                    if slug in ("nes", "snes", "gba", "n64")
                    else {"redump_match": True}
                ) if matched else {},
                "path_cover_large": f"/assets/roms/{rid}/cover.svg",
                "path_cover_small": f"/assets/roms/{rid}/cover.svg",
                "summary": "A mock entry so RomMArcade's library can be designed without touching a real server.",
                "igdb_id": 9000 + rid,
                "metadatum": {
                    "genres": [GENRES.get(slug, {}).get(title, "Action")],
                    "player_count": "1",
                    "companies": ["Mock Studio"], "developers": ["Mock Studio"],
                    "publishers": [], "franchises": ["Mock Series"],
                    "collections": ["Mock Collection"], "game_modes": ["Single player"],
                    "age_ratings": [rating for _, rating in ratings],
                    "first_release_date": (
                        0 if rid == 104 else
                        time.mktime((1988 + (rid % 12), 1 + (rid * 3) % 12,
                                     1 + (rid * 7) % 27, 0, 0, 0, 0, 0, 0)) * 1000
                    ),
                    "average_rating": 0 if rid == 104 else round(62 + (rid % 37), 1),
                },
                "igdb_metadata": {
                    "age_ratings": [{"rating": rating, "category": board} for board, rating in ratings],
                    "similar_games": [
                        {"id": 9000 + rid + 1, "name": "Mock Neighbour",
                         "slug": "mock-neighbour", "type": "similar",
                         "cover_url": f"/assets/roms/{rid + 1}/cover.svg"},
                    ] if index == 0 else [],
                },
                "hltb_metadata": ({"main_story": 3600 * (4 + (rid % 18)),
                                   "main_story_count": 12}
                                  if rid % 4 != 0 else {}),
                "created_at": f"2026-{(rid % 12) + 1:02d}-{(rid % 27) + 1:02d}T12:00:00Z",
                "languages": (
                    [] if rid % 6 == 0 else
                    ["English"] + (["Japanese"] if rid % 4 == 0 else []) +
                    (["French"] if rid % 9 == 0 else [])
                ),
                "regions": (
                    [] if rid % 7 == 0 else
                    ["USA"] + (["Europe"] if rid % 3 == 0 else []) +
                    (["Japan"] if rid % 5 == 0 else [])
                ),
                "files": game_files,
                "merged_screenshots": (
                    [] if rid == 102 else [
                        f"/assets/romm/resources/roms/{platform_id}/{rid}/screenshots/{shot}.svg"
                        for shot in range(1 + rid % 11)
                    ]
                ),
                "_color": COLORS[rid % len(COLORS)],
            })
    return roms


ROMS = build_library()


def seed_achievements(roms):
    """Give every third game a RetroAchievements set and vary the progress.

    Four flavours come round in order so the trophy case shows every state:
    no progress, a completed set, a set in progress, and a set barely started.
    """
    progress = []
    for index, rom in enumerate(roms):
        if index % 3 != 0:
            continue
        ra_id = 30000 + int(rom["id"])
        rows = []
        for step in range(5):
            ident = ra_id * 10 + step
            rows.append({
                "ra_id": ident,
                "title": f"Mock Feat {step + 1}",
                "description": "A sample RetroAchievements entry for the mock library.",
                "points": 5 * (step + 1),
                "num_awarded": 4200 - step * 600,
                "num_awarded_hardcore": 900 - step * 120,
                "badge_path": f"/assets/badge/{ident}.png",
            })
        rom["ra_id"] = ra_id
        rom["merged_ra_metadata"] = {"achievements": rows}
        flavour = (index // 3) % 4
        earned_count = [0, 5, 2, 1][flavour]
        if not earned_count:
            continue
        earned = [
            {
                "ra_id": rows[step]["ra_id"],
                "date": f"2026-12-{3 + step:02d}T19:0{step}:00+00:00",
                "date_hardcore": f"2026-12-{4 + step:02d}T20:0{step}:00+00:00" if step == 0 and flavour == 1 else "",
            }
            for step in range(earned_count)
        ]
        progress.append({
            "rom_ra_id": ra_id,
            "max_possible": len(rows),
            "num_awarded": earned_count,
            "num_awarded_hardcore": 1 if flavour == 1 else 0,
            "most_recent_awarded_date": earned[-1]["date"],
            "earned_achievements": earned,
        })
    return progress


RA_PROGRESS = seed_achievements(ROMS)

# RomM keeps Favorites and the Play Next queue as collections, so the mock needs
# them for the star and the game page's Play Next button to answer at all.
COLLECTIONS = [
    {
        "id": 1, "name": "Favorites", "description": "Starred games",
        "rom_ids": [100], "is_favorite": True, "is_public": False,
        "is_smart": False, "is_virtual": False,
        "owner_username": "james", "user_id": 1,
        "created_at": "2026-01-01T10:00:00Z", "updated_at": "2026-01-01T10:00:00Z",
    },
    {
        "id": 2, "name": "Co-op night", "description": "Two pads, one couch",
        "rom_ids": [101, 104], "is_favorite": False, "is_public": True,
        "is_smart": False, "is_virtual": False,
        "owner_username": "james", "user_id": 1,
        "created_at": "2026-01-02T10:00:00Z", "updated_at": "2026-01-02T10:00:00Z",
    },
]


# -- a library of any size (#188) ----------------------------------------------

PROFILES = {
    "small": {"games": None, "tracks": 0, "platforms": 6, "saves": 0, "states": 0, "bios": 0},
    "big": {"games": 10000, "tracks": 10000, "platforms": 40, "saves": 2000, "states": 1000, "bios": 100},
}
# Real platforms, so the app finds emulators and folders for them.
MORE_PLATFORMS = """gb gbc genesis psx psp nds n3ds dreamcast saturn mastersystem gamegear segacd
sega32x tg16 wonderswan ngp ngpc atari2600 atari5200 atari7800 lynx jaguar virtualboy wii wiiu
switch ps3 xbox xbox360 arcade neogeo colecovision intellivision msx c64 amiga dos scummvm
3do vectrex fds pcengine""".split()
# The same names turn up on several platforms and start other names, which is
# what makes ranking and ties worth looking at.
SERIES = """Super Mario Bros.|Zelda II: The Adventure of Link|Zelda no Densetsu|Mega Man|Rockman
Castlevania|Akumajou Dracula|Metroid|Contra|Final Fantasy|Dragon Quest|Dragon Warrior|Sonic the Hedgehog
Street Fighter II|Tetris|Bomberman|Kirby's Dream Land|Ys|Gradius|R-Type|Puyo Puyo|Chrono Trigger
Pokémon|Ninja Gaiden|Double Dragon|Golden Axe|Shinobi|Phantasy Star|Fire Emblem|Harvest Moon
Bubble Bobble|Pac-Man|Galaga|Prince of Persia|Lemmings|Tomb Raider|Resident Evil|Biohazard|Tekken
Ridge Racer|Gran Turismo|Wipeout|Parodius|Darius|Ghosts 'n Goblins|1942|Adventure Island|Wonder Boy"""
SERIES = [name for line in SERIES.splitlines() for name in line.split("|")]
SUFFIXES = ["", "", " II", " III", " IV", " Deluxe", " Special", " 64", " Advance", ": The Lost Levels",
            " Collection", " & Friends", " World", " Returns", " Gaiden", " Championship Edition"]
MADE_GENRES = ["Platform", "Shooter", "Role-playing (RPG)", "Puzzle", "Racing", "Fighting", "Strategy",
               "Sport", "Adventure", "Hack and slash/Beat 'em up", "Simulator", "Arcade"]
TRACKS = []


def grow(games, platforms, tracks):
    """Make the library this big, from the same seed every time."""
    rng = random.Random(188)
    known = {row[2] for row in PLATFORMS}
    for slug in MORE_PLATFORMS:
        if len(PLATFORMS) >= platforms:
            break
        if slug not in known:
            PLATFORMS.append((200 + len(PLATFORMS), slug.upper(), slug, slug.upper(), 0))
            GAMES[slug] = []
    used = {row[2] for row in PLATFORMS}
    EMPTY_PLATFORMS[:] = [row for row in EMPTY_PLATFORMS if row[2] not in used]
    if games is not None:
        del ROMS[games:]
        taken = {(rom["platform_slug"], rom["name"]) for rom in ROMS}
        while len(ROMS) < games:
            index = len(ROMS)
            pid, _name, slug, display, _count = PLATFORMS[index % len(PLATFORMS)]
            name = rng.choice(SERIES) + rng.choice(SUFFIXES)
            series = name
            while (slug, name) in taken:
                name = f"{series} - Disc {rng.randint(1, 10 * games)}"
            taken.add((slug, name))
            rid = 100 + index
            file_name = name.replace("/", "-").replace(":", " -") + ".zip"
            region = rng.choice([["USA"], ["USA", "Europe"], ["Europe"], ["Japan"], []])
            ROMS.append({
                "id": rid, "name": name, "platform_id": pid, "platform_slug": slug,
                "platform_fs_slug": slug, "platform_display_name": display,
                "fs_name": file_name, "fs_size_bytes": rng.randint(16, 4_000_000) * 1024,
                "has_multiple_files": False, "summary": "", "igdb_id": 9000 + rid,
                "path_cover_large": f"/assets/roms/{rid}/cover.svg",
                "path_cover_small": f"/assets/roms/{rid}/cover.svg",
                "metadatum": {
                    "genres": rng.sample(MADE_GENRES, rng.choice([1, 1, 2])),
                    "player_count": rng.choice(["1", "1-2", "1-4"]),
                    "companies": [f"{rng.choice(['North', 'Blue', 'Iron', 'Pixel'])} Studio {rng.randint(1, 60)}"],
                    "franchises": [series.split(":")[0]], "collections": [], "game_modes": ["Single player"],
                    "age_ratings": [], "average_rating": round(rng.uniform(30, 100), 1),
                    "first_release_date": rng.randint(400_000_000, 1_500_000_000) * 1000,
                },
                "rom_user": {"status": rng.choice([None, None, None, "finished", "incomplete"])},
                "created_at": f"2026-{rng.randint(1, 12):02d}-{rng.randint(1, 27):02d}T12:00:00Z",
                "languages": ["English"], "regions": region,
                "files": [{"id": rid * 10 + 1, "file_name": file_name, "file_size_bytes": 1024,
                           "is_top_level": True, "category": "game"}],
                "merged_screenshots": [], "_color": COLORS[rid % len(COLORS)],
            })
    for index in range(tracks):
        rom = ROMS[index % len(ROMS)] if ROMS else None
        TRACKS.append({
            "id": 1 + index, "title": f"{rng.choice(SERIES)} Theme {index % 30 + 1}",
            "artist": f"Composer {rng.randint(1, 200)}", "album": rom["name"] if rom else "",
            "duration": rng.randint(30, 400), "rom_id": rom["id"] if rom else None,
            "rom_name": rom["name"] if rom else "", "platform_slug": rom["platform_slug"] if rom else "",
        })


def write_emudeck(root, saves, states, bios):
    """Files for the part of a search RomM has no say in: what is on disk."""
    root = Path(root)
    if root.exists() and any(root.iterdir()):
        raise SystemExit(f"{root} is not empty. Name a new folder: this writes thousands of files.")
    folders = {name: root / "saves/retroarch" / name for name in ("saves", "states")}
    for folder in (*folders.values(), root / "bios", root / "roms"):
        folder.mkdir(parents=True, exist_ok=True)
    stems = list(dict.fromkeys(rom["files"][0]["file_name"].rsplit(".", 1)[0] for rom in ROMS))
    made = {}
    for name, wanted, ending in (("saves", saves, ".srm"), ("states", states, ".state")):
        for stem in stems[:wanted]:
            (folders[name] / f"{stem}{ending}").write_bytes(b"mock")
        made[name] = len(stems[:wanted])
    catalogue = Path(__file__).resolve().parents[1] / "rommarcade/native/bios.json"
    groups = json.loads(catalogue.read_text(encoding="utf-8"))["groups"]
    names = list(dict.fromkeys(row["name"] for group in groups for row in group["files"]))
    for name in names[:bios]:
        path = root / "bios" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"mock")
    made["bios"] = len(names[:bios])
    return made


def collection_row(row):
    """A collection as RomM lists it, with the count the app reads."""
    out = {key: value for key, value in row.items() if key != "rom_ids"}
    out["rom_ids"] = list(row["rom_ids"])
    out["rom_count"] = len(row["rom_ids"])
    return out


def multipart_fields(raw, content_type):
    """The text fields of a multipart/form-data body, which is what RomM uses."""
    match = re.search(r"boundary=([^;]+)", content_type or "")
    if not match:
        return {}
    boundary = match.group(1).strip().strip('"')
    fields = {}
    for part in raw.split(f"--{boundary}".encode()):
        if b"\r\n\r\n" not in part:
            continue
        head, body = part.split(b"\r\n\r\n", 1)
        name = re.search(rb'name="([^"]+)"', head)
        if not name:
            continue
        fields[name.group(1).decode()] = body.rstrip(b"\r\n").decode("utf-8", "replace")
    return fields


def platform_logo_svg(slug, label):
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="240" height="90" viewBox="0 0 240 90">
<rect width="240" height="90" rx="14" fill="#f4f7ff"/>
<text x="120" y="58" text-anchor="middle" fill="#0b0e1a" font-family="system-ui,sans-serif" font-size="34" font-weight="800">{label}</text>
<text x="120" y="76" text-anchor="middle" fill="#5a6480" font-family="system-ui,sans-serif" font-size="11" letter-spacing="2">{slug.upper()}</text>
</svg>'''


def cover_svg(rom):
    a, b = rom["_color"]
    title = rom["name"]
    words = title.split()
    lines = []
    current = ""
    for word in words:
        if len(current) + len(word) > 14:
            lines.append(current)
            current = word
        else:
            current = (current + " " + word).strip()
    if current:
        lines.append(current)
    tspans = "".join(
        f'<tspan x="200" y="{300 + i * 44}">{line.replace("&", "&amp;").replace("<", "&lt;")}</tspan>'
        for i, line in enumerate(lines[:4])
    )
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="400" height="533" viewBox="0 0 400 533">
<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{a}"/><stop offset="1" stop-color="{b}"/></linearGradient></defs>
<rect width="400" height="533" fill="url(#g)"/>
<rect x="18" y="18" width="364" height="497" rx="12" fill="none" stroke="rgba(255,255,255,.35)" stroke-width="2"/>
<text x="200" y="240" text-anchor="middle" fill="rgba(5,8,14,.85)" font-family="system-ui,sans-serif" font-size="46" font-weight="800">{rom["platform_slug"].upper()}</text>
<text x="200" text-anchor="middle" fill="#f4f7ff" font-family="system-ui,sans-serif" font-size="34" font-weight="750">{tspans}</text>
</svg>'''


def screenshot_svg(rom):
    """A wide placeholder shot so the game page can show its banner art."""
    a, b = rom["_color"]
    title = rom["name"].replace("&", "&amp;").replace("<", "&lt;")
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="620" viewBox="0 0 1920 620">
<defs>
<linearGradient id="sky" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{a}"/><stop offset=".55" stop-color="{b}"/><stop offset="1" stop-color="#0b1220"/></linearGradient>
<radialGradient id="glow" cx=".72" cy=".3" r=".55"><stop offset="0" stop-color="rgba(255,255,255,.38)"/><stop offset="1" stop-color="rgba(255,255,255,0)"/></radialGradient>
</defs>
<rect width="1920" height="620" fill="url(#sky)"/>
<rect width="1920" height="620" fill="url(#glow)"/>
<path d="M0 470 L360 330 L640 445 L980 280 L1320 430 L1600 310 L1920 430 L1920 620 L0 620 Z" fill="rgba(7,11,20,.55)"/>
<path d="M0 520 L280 420 L560 505 L900 360 L1250 500 L1540 390 L1920 520 L1920 620 L0 620 Z" fill="rgba(7,11,20,.75)"/>
<text x="64" y="104" fill="rgba(244,248,252,.72)" font-family="system-ui,sans-serif" font-size="30" letter-spacing="10" font-weight="700">{rom["platform_slug"].upper()}</text>
<text x="64" y="190" fill="#f4f8fc" font-family="system-ui,sans-serif" font-size="74" font-weight="800">{title}</text>
</svg>'''


def virtual_collections(kind):
    """RomM's generated groups: every name three or more games share."""
    fields = {"collection": "collections", "franchise": "franchises", "genre": "genres",
              "mode": "game_modes", "company": "companies"}
    groups = {}
    for rom in ROMS:
        for name in rom["metadatum"].get(fields.get(kind, ""), []):
            groups.setdefault(name, []).append(rom["id"])
    return [{"id": base64.urlsafe_b64encode(json.dumps({"name": name, "type": kind}).encode()).decode(),
             "name": name, "type": kind, "rom_ids": ids, "rom_count": len(ids),
             "description": "", "is_virtual": True, "path_covers_small": []}
            for name, ids in groups.items() if len(ids) > 2]


class MockRomM(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _json(self, payload, status=200):
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _bytes(self, data, content_type, status=200):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = urllib.parse.urlsplit(self.path).path
        if path == f"/api/tasks/{MOCK_SCAN_TASK}":
            return self._json({"task_id": MOCK_SCAN_TASK, "status": "finished"})
        parsed = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(parsed.path)
        query = urllib.parse.parse_qs(parsed.query)
        if path == "/api/heartbeat":
            return self._json({
                "SYSTEM": {"VERSION": "5.4.1-mock"},
                "ROM_PATCHER": {"SUPPORTED_EXTENSIONS": [".ips", ".bps", ".ups", ".xdelta"]},
            })
        if path.startswith("/assets/platforms/"):
            slug = path.split("/")[-1].removesuffix(".svg")
            match = next((p for p in PLATFORMS if p[2] == slug), None)
            if not match:
                return self._bytes(b"not found", "text/plain", 404)
            return self._bytes(platform_logo_svg(slug, match[1]).encode(), "image/svg+xml")
        if path.startswith("/assets/romm/resources/"):
            try:
                rid = int(path.split("/")[6])
                rom = next(r for r in ROMS if r["id"] == rid)
            except Exception:
                return self._bytes(b"not found", "image/svg+xml", 404)
            return self._bytes(screenshot_svg(rom).encode(), "image/svg+xml")
        if path.startswith("/assets/"):
            try:
                rid = int(path.split("/")[3])
                rom = next(r for r in ROMS if r["id"] == rid)
            except Exception:
                return self._bytes(b"not found", "text/plain", 404)
            return self._bytes(cover_svg(rom).encode(), "image/svg+xml")
        if self.headers.get("Authorization") not in USERS:
            return self._json({"detail": "Not authenticated"}, 401)
        if path == "/api/users/me":
            user, name, role = USERS[self.headers["Authorization"]]
            return self._json({
                "id": user, "username": name, "role": role,
                "ra_username": "mockplayer",
                "ra_progression": {"total": len(RA_PROGRESS), "results": RA_PROGRESS},
            })
        if path == "/api/platforms":
            counts = Counter(rom["platform_slug"] for rom in ROMS)
            return self._json([
                {"id": pid, "name": name, "slug": slug, "fs_slug": slug, "display_name": display,
                 "rom_count": counts[slug], "firmware_count": 4 if slug == "ps2" else 0,
                 "url_logo": f"/assets/platforms/{slug}.svg"}
                for pid, name, slug, display, _count in PLATFORMS + EMPTY_PLATFORMS
            ] + list(ADDED_PLATFORMS))
        if path == "/api/platforms/supported":
            used = {slug for _pid, _name, slug, _display, _count in PLATFORMS + EMPTY_PLATFORMS}
            used.update(row["fs_slug"] for row in ADDED_PLATFORMS)
            return self._json([
                {"id": -1, "name": name, "slug": slug, "fs_slug": slug,
                 "display_name": display, "family_name": family, "category": "Console",
                 "rom_count": len(GAMES.get(slug, [])),
                 "url_logo": f"/assets/platforms/{slug}.svg" if pid in {13, 6, 12, 14, 21, 4} else ""}
                for pid, name, slug, display, family, _count in SUPPORTED_PLATFORMS
                if slug not in used
            ])
        if path == "/api/collections":
            return self._json([collection_row(row) for row in COLLECTIONS])
        if path == "/api/collections/smart":
            return self._json([])
        if path == "/api/collections/virtual":
            return self._json(virtual_collections((query.get("type") or ["collection"])[0]))
        if path == "/api/firmware":
            if (query.get("platform_id") or [""])[0] == "21":
                return self._json([
                    {"id": 1, "platform_id": 21, "file_name": "SCPH-70012_BIOS_V12_USA_200.BIN", "file_path": "bios/ps2", "file_size_bytes": 4 * 1024 * 1024},
                ])
            return self._json([])
        if path == "/api/music/tracks" and TRACKS:
            limit = int((query.get("limit") or ["50"])[0])
            offset = int((query.get("offset") or ["0"])[0])
            return self._json({"items": TRACKS[offset:offset + limit], "total": len(TRACKS),
                               "limit": limit, "offset": offset})
        if path == "/api/roms":
            items = list(ROMS)
            platform = (query.get("platform_ids") or [""])[0]
            if platform:
                items = [r for r in items if str(r["platform_id"]) == platform]
            search = (query.get("search_term") or [""])[0].lower()
            if search:
                items = [r for r in items if search in r["name"].lower()]
            if (query.get("with_files") or ["false"])[0] != "true":
                items = [{k: v for k, v in r.items() if k not in ("files", "_color")} for r in items]
            limit = int((query.get("limit") or ["50"])[0])
            offset = int((query.get("offset") or ["0"])[0])
            return self._json({"items": items[offset:offset + limit], "total": len(items), "limit": limit, "offset": offset})
        if path == "/api/roms/by-metadata-provider":
            wanted = (query.get("igdb_id") or [""])[0]
            rom = next((r for r in ROMS if str(r.get("igdb_id")) == str(wanted)), None)
            if not rom:
                return self._json({"detail": "not found"}, 404)
            return self._json({k: v for k, v in rom.items() if k != "_color"})
        if path.startswith("/api/roms/") and path.endswith("/similar"):
            parts = path.strip("/").split("/")
            try:
                rid = int(parts[2])
            except (IndexError, ValueError):
                return self._json({"detail": "bad id"}, 400)
            neighbours = [r for r in ROMS if r["id"] != rid][:3]
            return self._json([
                {
                    "rom": {k: v for k, v in row.items() if k != "_color"},
                    "score": round(0.9 - index * 0.2, 3),
                    "reasons": [
                        {"facet": "genre", "value": "Action"},
                        {"facet": "company", "value": "Mock Studio"},
                    ],
                }
                for index, row in enumerate(neighbours)
            ])
        if path.startswith("/api/roms/"):
            parts = path.strip("/").split("/")
            try:
                rid = int(parts[2])
            except (IndexError, ValueError):
                return self._json({"detail": "bad id"}, 400)
            rom = next((r for r in ROMS if r["id"] == rid), None)
            if not rom:
                return self._json({"detail": "not found"}, 404)
            if len(parts) == 3:
                return self._json({k: v for k, v in rom.items() if k != "_color"})
            return self._bytes(b"MOCK-ROM-DATA", "application/octet-stream")
        if path == "/api/installs/repair":
            return self._json({"removed": 0})
        return self._json({"detail": "not found"}, 404)

    def do_POST(self):
        path = urllib.parse.urlsplit(self.path).path
        length = int(self.headers.get("Content-Length") or 0)
        if path == "/api/roms/upload/start":
            # A name is refused only when the file is already in the platform
            # folder, in upstream's exact words - the client's already-present
            # probe string-matches on "already exists", so a paraphrase here
            # would test the app against our wording instead of the server's.
            platform_id = int(self.headers.get("x-upload-platform") or 0)
            name = str(self.headers.get("x-upload-filename") or "")
            size = int(self.headers.get("x-upload-total-size") or 0)
            total_chunks = int(self.headers.get("x-upload-total-chunks") or 0)
            slug = PLATFORM_SLUGS.get(platform_id, "gc")
            dest = os.path.join(LIBRARY, slug, os.path.basename(name))
            # MOCK_EXISTING_NAMES stands in for a file already in every platform
            # folder without materialising one (a real file would be picked up
            # by the scan and change every fixture total).
            if name in MOCK_EXISTING_NAMES or os.path.exists(dest):
                return self._json({"detail": f"File {name} already exists"}, 400)
            with UPLOAD_LOCK:
                upload_id = f"mock-upload-{next(_UPLOAD_SEQ)}"
                UPLOAD_SESSIONS[upload_id] = {
                    "platform": platform_id, "slug": slug, "name": name,
                    "size": size, "chunks": total_chunks, "data": {},
                }
            return self._json({"upload_id": upload_id, "file_name": name})
        complete = re.fullmatch(r"/api/roms/upload/([^/]+)/complete", path)
        if complete:
            return self._upload_complete(complete.group(1))
        if re.fullmatch(r"/api/roms/upload/[^/]+/cancel", path):
            with UPLOAD_LOCK:
                UPLOAD_SESSIONS.pop(path.split("/")[4], None)
            return self._json({})
        if path == "/api/tasks/scan":
            self._scan_library()
            return self._json({"task_id": MOCK_SCAN_TASK})
        if re.fullmatch(r"/api/roms/\d+/patch", path):
            # Consume the multipart body so the connection stays usable, then
            # stream a synthetic patched file with RomM's validation header.
            self.rfile.read(length)
            data = b"MOCK-PATCHED-ROM"
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Disposition", 'attachment; filename="Mock (patched).ips"')
            self.send_header("X-Patch-Validated", "true" if PATCH_VALIDATED else "false")
            self.end_headers()
            self.wfile.write(data)
            return
        raw = self.rfile.read(length) or b"{}"
        content_type = self.headers.get("Content-Type") or ""
        if content_type.startswith("multipart/form-data"):
            body = multipart_fields(raw, content_type)
        else:
            try:
                body = json.loads(raw)
            except ValueError:
                body = {}
        if path == "/api/collections":
            name = str(body.get("name") or "").strip()
            if not name:
                return self._json({"detail": "A collection needs a name."}, 422)
            if any(row["name"].casefold() == name.casefold() for row in COLLECTIONS):
                return self._json({"detail": "A collection with this name already exists."}, 409)
            flags = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            row = {
                "id": max((item["id"] for item in COLLECTIONS), default=0) + 1,
                "name": name, "description": str(body.get("description") or ""),
                "rom_ids": [],
                "is_favorite": (flags.get("is_favorite") or ["false"])[0] == "true",
                "is_public": (flags.get("is_public") or ["false"])[0] == "true",
                "is_smart": False, "is_virtual": False,
                "owner_username": "james", "user_id": 1,
                "created_at": "2026-12-08T10:00:00Z", "updated_at": "2026-12-08T10:00:00Z",
            }
            COLLECTIONS.append(row)
            return self._json(collection_row(row), 201)
        match = re.fullmatch(r"/api/collections/(\d+)/roms", path)
        if match:
            row = next((item for item in COLLECTIONS if item["id"] == int(match.group(1))), None)
            if row is None:
                return self._json({"detail": "No such collection."}, 404)
            for value in body.get("rom_ids") or []:
                if int(value) not in row["rom_ids"]:
                    row["rom_ids"].append(int(value))
            return self._json(collection_row(row))
        if path == "/api/roms/delete":
            # The whole-game route the Files tab uses for a game's last ROM.
            ids = [int(value) for value in body.get("roms") or []]
            failed = [rid for rid in ids if not any(r["id"] == rid for r in ROMS)]
            ROMS[:] = [r for r in ROMS if r["id"] not in ids]
            return self._json({
                "successful_items": len(ids) - len(failed),
                "failed_ids": failed,
                "errors": [f"ROM with ID {rid} not found" for rid in failed],
            })
        if path == "/api/auth/device/init":
            return self._json({
                "device_code": "mock-device", "user_code": "MOCK-1234",
                "verification_path": "/pair/device",
                "verification_path_complete": "/pair/device?user_code=MOCK-1234",
                "expires_in": 600, "interval": 5,
            })
        if path == "/api/auth/device/token":
            return self._json({"id": 1, "access_token": TOKEN, "device_id": "mock", "scopes": ["roms.read"], "expires_at": None})
        if path == "/api/platforms":
            fs_slug = str(body.get("fs_slug") or "")
            known = next(((name, display) for _pid, name, slug, display, _family, _count
                          in SUPPORTED_PLATFORMS if slug == fs_slug), None)
            title = known[1] if known else fs_slug.replace("-", " ").title()
            row = {
                "id": 90 + len(ADDED_PLATFORMS),
                "name": known[0] if known else title,
                "slug": fs_slug, "fs_slug": fs_slug,
                "display_name": title,
                "rom_count": 0, "firmware_count": 0, "url_logo": "",
            }
            ADDED_PLATFORMS.append(row)
            return self._json(row, 201)
        return self._json({"detail": "not found"}, 404)

    def do_DELETE(self):
        path = urllib.parse.unquote(urllib.parse.urlsplit(self.path).path)
        if self.headers.get("Authorization") not in USERS:
            return self._json({"detail": "Not authenticated"}, 401)
        match = re.fullmatch(r"/api/collections/(\d+)/roms", path)
        if match:
            length = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
            except ValueError:
                body = {}
            row = next((item for item in COLLECTIONS if item["id"] == int(match.group(1))), None)
            if row is None:
                return self._json({"detail": "No such collection."}, 404)
            drop = {int(value) for value in body.get("rom_ids") or []}
            row["rom_ids"] = [value for value in row["rom_ids"] if value not in drop]
            return self._json(collection_row(row))
        match = re.fullmatch(r"/api/roms/(\d+)/files/(\d+)", path)
        if not match:
            return self._json({"detail": "not found"}, 404)
        rid, fid = int(match.group(1)), int(match.group(2))
        rom = next((r for r in ROMS if r["id"] == rid), None)
        if not rom:
            return self._json({"detail": "ROM not found"}, 404)
        before = len(rom["files"])
        rom["files"] = [f for f in rom["files"] if int(f["id"]) != fid]
        if len(rom["files"]) == before:
            return self._json({"detail": "File not found"}, 404)
        # RomM answers a file delete with an empty 200.
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _upload_complete(self, upload_id: str) -> None:
        """Assemble the staged chunks, then claim the destination exactly once.

        `claim_destination()` upstream is `os.open(..., O_CREAT|O_EXCL)`: the
        first session to get there writes the file, every other session gets a
        conflict and leaves no bytes behind. The ROM row is not created here -
        only the scan after it.
        """
        with UPLOAD_LOCK:
            session = UPLOAD_SESSIONS.pop(upload_id, None)
        if session is None:
            return self._json({"detail": "no such upload"}, 404)
        folder = os.path.join(LIBRARY, session["slug"])
        dest = os.path.join(folder, os.path.basename(session["name"]))
        os.makedirs(folder, exist_ok=True)
        try:
            handle = os.open(dest, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            return self._json({"detail": f"File {session['name']} already exists"}, 409)
        with os.fdopen(handle, "wb") as out:
            for index in sorted(session["data"]):
                out.write(session["data"][index])
        return self._json({"status": "completed", "file_name": session["name"]})

    def _scan_library(self) -> int:
        """Walk the platform folders and give every unknown file a ROM row.

        This is the only path that creates a row for an upload, which is why the
        concurrent case can never produce two games: the loser never writes a
        file, so there is nothing for the scan to find.
        """
        added = 0
        for platform_id, slug in PLATFORM_SLUGS.items():
            folder = os.path.join(LIBRARY, slug)
            if not os.path.isdir(folder):
                continue
            for file_name in sorted(os.listdir(folder)):
                known = any(
                    int(row.get("platform_id") or 0) == platform_id
                    and any(f.get("file_name") == file_name for f in row.get("files") or ())
                    for row in ROMS
                )
                if known:
                    continue
                rid = 500 + len(ROMS)
                size = os.path.getsize(os.path.join(folder, file_name))
                display = next((d for pid, _n, s, d, _c in PLATFORMS + EMPTY_PLATFORMS
                                if pid == platform_id), slug)
                ROMS.append({
                    "id": rid, "name": os.path.splitext(file_name)[0],
                    "platform_id": platform_id, "platform_slug": slug,
                    "platform_fs_slug": slug, "platform_display_name": display,
                    "fs_size_bytes": size, "has_multiple_files": False,
                    "hasheous_metadata": {}, "summary": "",
                    "path_cover_large": "", "path_cover_small": "",
                    "metadatum": {"genres": [], "player_count": "1", "companies": [],
                                  "developers": [], "publishers": [], "franchises": [],
                                  "collections": [], "game_modes": [], "age_ratings": []},
                    "igdb_metadata": {}, "hltb_metadata": {},
                    "files": [{"id": rid * 10 + 1, "file_name": file_name,
                               "file_size_bytes": size, "is_top_level": True,
                               "category": "game"}],
                    "_color": COLORS[rid % len(COLORS)],
                })
                added += 1
        return added

    def do_PUT(self):
        path = urllib.parse.urlsplit(self.path).path
        length = int(self.headers.get("Content-Length") or 0)
        chunk = re.fullmatch(r"/api/roms/upload/([^/]+)", path)
        if chunk:
            index = int(self.headers.get("x-chunk-index") or 0)
            data = self.rfile.read(length) if length else b""
            with UPLOAD_LOCK:
                session = UPLOAD_SESSIONS.get(chunk.group(1))
                if session is not None:
                    session["data"][index] = data
            if session is None:
                return self._json({"detail": "no such upload"}, 404)
            return self._json({})
        # Only the platform-rename route speaks JSON. Parsing every PUT body
        # eagerly is what killed binary uploads: a chunk is not JSON, and the
        # handler died before looking at the path.
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            body = {}
        prefix = "/api/platforms/"
        if path.startswith(prefix):
            try:
                platform_id = int(path[len(prefix):])
            except ValueError:
                return self._json({"detail": "bad id"}, 400)
            for row in ADDED_PLATFORMS:
                if int(row["id"]) == platform_id:
                    row["custom_name"] = body.get("custom_name")
                    row["display_name"] = body.get("custom_name") or row["display_name"]
                    return self._json(row)
            return self._json({"detail": "not found"}, 404)
        return self._json({"detail": "not found"}, 404)




def main():
    parser = argparse.ArgumentParser(description="A fake RomM server with a few dozen invented games.")
    parser.add_argument("--port", type=int, default=8798)
    # The patcher's warn state ("Patched, but the checksum didn't match") is
    # only reachable when RomM says it could not confirm the patch.
    parser.add_argument("--patch-unvalidated", action="store_true")
    parser.add_argument("--profile", choices=PROFILES, default="small")
    for name in PROFILES["small"]:
        parser.add_argument(f"--{name}", type=int, help=f"how many {name}, instead of the profile's")
    parser.add_argument("--emudeck", metavar="FOLDER", help="write saves, states and BIOS files here")
    args = parser.parse_args()
    size = {name: value if getattr(args, name) is None else getattr(args, name)
            for name, value in PROFILES[args.profile].items()}
    began = time.monotonic()
    grow(size["games"], size["platforms"], size["tracks"])
    files = {"saves": 0, "states": 0, "bios": 0}
    if args.emudeck:
        files = write_emudeck(args.emudeck, size["saves"], size["states"], size["bios"])
    shown = len({rom["platform_slug"] for rom in ROMS})
    print(f"{len(ROMS)} games on {shown} platforms, {len(TRACKS)} tracks, {files['saves']} saves, "
          f"{files['states']} states, {files['bios']} BIOS files in {time.monotonic() - began:.1f} s. "
          f"A cold search reads {3 + 3 * shown} sources: games, installs, tracks, and three on each platform.",
          flush=True)

    global LIBRARY, PATCH_VALIDATED
    PATCH_VALIDATED = not args.patch_unvalidated
    with tempfile.TemporaryDirectory(prefix="mock-romm-") as tmp:
        LIBRARY = os.path.join(tmp, "library")
        for _pid, _name, slug, _display, _count in PLATFORMS + EMPTY_PLATFORMS:
            os.makedirs(os.path.join(LIBRARY, slug), exist_ok=True)
        server = ThreadingHTTPServer(("127.0.0.1", args.port), MockRomM)
        print(f"Fake RomM on http://127.0.0.1:{server.server_address[1]}  (client token {TOKEN})", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()


if __name__ == "__main__":
    main()
