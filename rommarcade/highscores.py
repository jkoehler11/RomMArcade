"""High scores MAME saved, decoded with hi2txt.

MAME keeps a game's high scores inside the non-volatile memory it emulates:
``nvram/<machine>/nvram`` (or ``eeprom``, ``saveram``, … — the device's tag)
and, with the hiscore plugin, ``hi/<machine>.hi``.  Those files are binary and
each game stores its table differently, so reading them is a decoding job.

**hi2txt** is the tool for that job: one XML description per machine says where
the table lives and how to format it.  RomMArcade does not reimplement it — it
runs the operator's own copy (``hi2txt.jar`` with a Java runtime, or an
``openhi2txt`` executable) and reads the XML it prints.  The definitions are
GPL-licensed, so they are never bundled here; the tool and its ``db`` folder
come from the user.

What *is* bundled is the list of machines hi2txt has a definition for
(``data/hi2txt-games.txt``, names only) so the game page can tell "this game's
scores can be read" from "nothing to show" before anything is installed.  A
definition for a machine does not promise the file exists: a cabinet that never
played the game has no scores to show yet.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

from .config import data_dir

#: Where a decoded table is cached, in seconds.  A page that is left open across
#: a game being played must be able to ask again, which `?fresh=1` does.
CACHE_TTL = 30.0

#: A score file is a few dozen kilobytes; anything far larger is not one.
MAX_SCORE_BYTES = 4 * 1024 * 1024

#: hi2txt reads a file in milliseconds.  A slow decode is a stuck JVM, not a
#: big table.
DECODE_TIMEOUT = 30.0

#: MAME names an NVRAM file after the device tag it belongs to.  These are the
#: ones hi2txt has structures for; the first is by far the most common.
NVRAM_TAGS = ("nvram", "eeprom", "earom", "saveram", "sram", "game", "backup1")

#: How many folders inside a save root are searched.  RetroArch keeps one per
#: core (`saves/fbneo/robocop.hi`), so the root is a parent of the real folder.
MAX_SCORE_DIRS = 64

_SET_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")

_DATA_DIR = Path(__file__).with_name("data")
_GAMES_FILE = _DATA_DIR / "hi2txt-games.txt"
_games: frozenset[str] | None = None

#: Marks "not looked up yet" for the cached decoder.
_UNSET = object()


def supported_games() -> frozenset[str]:
    """Every machine hi2txt ships a definition for, as lower-case names.

    Read once: the list is a build-time copy of hi2txt's ``db`` filenames, so a
    page can answer "is this game supported?" without the tool installed.
    """
    global _games
    if _games is None:
        names: set[str] = set()
        try:
            with open(_GAMES_FILE, "r", encoding="utf-8") as handle:
                for line in handle:
                    value = line.strip().lower()
                    if value and not value.startswith("#"):
                        names.add(value)
        except OSError:
            pass
        _games = frozenset(names)
    return _games


def game_name(rom: dict[str, Any]) -> str:
    """The MAME machine name for a RomM rom: its file name without the zip.

    A MAME set is ``<machine>.zip``; the NVRAM and hiscore files are named after
    the machine, not after the library's display name.
    """
    candidates: list[str] = []
    for item in rom.get("files") or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("file_name") or "").strip()
        if name and str(item.get("category") or "game").lower() in ("game", ""):
            candidates.append(name)
    for key in ("target_name", "file_name", "fs_name"):
        value = str(rom.get(key) or "").strip()
        if value:
            candidates.append(value)
    for name in candidates:
        stem = Path(name).name
        if "." in stem:
            stem = stem.rsplit(".", 1)[0]
        stem = stem.strip()
        if _SET_NAME.match(stem):
            return stem.lower()
    return ""


@dataclass(frozen=True)
class Decoder:
    """A runnable hi2txt, with the paths it needs to decode one file."""

    command: tuple[str, ...]
    definitions: str
    hiscore_dat: str
    label: str
    kind: str

    def as_public(self) -> dict[str, Any]:
        return {
            "installed": True,
            "label": self.label,
            "kind": self.kind,
            "definitions": self.definitions,
        }


def _java() -> str:
    override = os.environ.get("ROMARCADE_JAVA", "").strip()
    if override:
        return override
    found = shutil.which("java")
    if found:
        return found
    home = os.environ.get("JAVA_HOME", "").strip()
    if home:
        for name in ("java", "java.exe"):
            candidate = Path(home) / "bin" / name
            if candidate.is_file():
                return str(candidate)
    return ""


def _definitions_dir(*roots: Path) -> str:
    """The folder holding hi2txt's ``<machine>.xml`` files, under any root."""
    for root in roots:
        if not root:
            continue
        for candidate in (root / "db", root):
            try:
                if any(candidate.glob("*.xml")):
                    return str(candidate)
            except OSError:
                continue
    return ""


def _decoder_from(path: str, definitions: str = "", java: str = "") -> Decoder | None:
    """A decoder for a jar, an executable or a folder holding either."""
    if not path:
        return None
    target = Path(path).expanduser()
    if target.is_dir():
        for name in ("hi2txt.jar", "openhi2txt", "hi2txt", "hi2txt.exe",
                     "openhi2txt.exe"):
            candidate = target / name
            if candidate.is_file():
                return _decoder_from(str(candidate), definitions, java)
        return None
    if not target.is_file():
        return None
    if target.suffix.lower() == ".jar":
        runtime = java or _java()
        if not runtime:
            return None
        return Decoder(
            command=(runtime, "-jar", str(target)),
            definitions=definitions or _definitions_dir(target.parent),
            hiscore_dat="",
            label=f"hi2txt {target.name}",
            kind="hi2txt",
        )
    return Decoder(
        command=(str(target),),
        definitions=definitions or _definitions_dir(target.parent),
        hiscore_dat="",
        label=f"hi2txt ({target.name})",
        kind="openhi2txt" if "openhi2txt" in target.name.lower() else "hi2txt",
    )


def find_decoder(section: dict[str, Any] | None = None) -> Decoder | None:
    """The hi2txt this machine will use, or ``None`` when there is none.

    Order: the operator's setting, then ``ROMARCADE_HI2TXT``, then an
    installation RomMArcade downloaded into its data folder, then whatever is on
    ``PATH``.  A jar without a Java runtime is not a decoder, so it is skipped
    rather than offered and then failing on the click.
    """
    section = section or {}
    definitions = str(section.get("definitions") or "").strip()
    java = str(section.get("java") or "").strip()
    hiscore_dat = str(section.get("hiscore_dat") or "").strip()

    candidates = [
        str(section.get("decoder") or "").strip(),
        os.environ.get("ROMARCADE_HI2TXT", "").strip(),
        str(Path(data_dir()) / "hi2txt"),
    ]
    for path in candidates:
        found = _decoder_from(path, definitions, java)
        if found is not None:
            return _with_hiscore_dat(found, hiscore_dat)
    for name in ("hi2txt", "openhi2txt", "hi2txt.exe", "openhi2txt.exe"):
        found = _decoder_from(shutil.which(name) or "", definitions, java)
        if found is not None:
            return _with_hiscore_dat(found, hiscore_dat)
    return None


def _with_hiscore_dat(decoder: Decoder, hiscore_dat: str) -> Decoder:
    if not hiscore_dat:
        return decoder
    return Decoder(decoder.command, decoder.definitions, hiscore_dat,
                   decoder.label, decoder.kind)


def is_supported(name: str, section: dict[str, Any] | None = None,
                 decoder: Decoder | None = None) -> bool:
    """Whether hi2txt has a description for this machine.

    The tool's own ``db`` answers when it is installed — that is the table of
    definitions actually in use.  Without it the bundled list answers, so a game
    page can still say "this one can be read" before anything is set up.
    """
    name = (name or "").strip().lower()
    if not name:
        return False
    decoder = decoder if decoder is not None else find_decoder(section)
    if decoder is not None and decoder.definitions:
        directory = Path(decoder.definitions)
        for candidate in (directory / f"{name}.xml", directory / f"{name.upper()}.xml"):
            if candidate.is_file():
                return True
        # A definition file that is not there is the tool's answer; falling back
        # to the bundled list would claim support the installed db no longer has.
        return False
    return name in supported_games()


def _score_dirs(root: Path) -> list[Path]:
    """A save root and the per-emulator folders one level inside it.

    MAME keeps ``nvram/<machine>/<device>`` and ``hi/<machine>.hi`` directly
    under its home.  RetroArch instead keeps one folder per core — the FBNeo
    core writes ``saves/fbneo/<machine>.hi`` — so the root the catalogue reports
    is a *parent* of the folder that actually holds the file.  Both are searched.
    """
    dirs = [root]
    try:
        children = sorted(entry for entry in root.iterdir() if entry.is_dir())
    except OSError:
        children = []
    # A save root can hold hundreds of core and platform folders; the machine
    # name is unique enough that a bounded sweep is plenty.
    dirs.extend(children[:MAX_SCORE_DIRS])
    return dirs


def _machine_files(folder: Path, name: str) -> list[Path]:
    """Every file in one folder that could hold this machine's scores."""
    out: list[Path] = []
    for suffix in (".hi", ".nv", ".ram", ".hi2"):
        candidate = folder / f"{name}{suffix}"
        if candidate.is_file():
            out.append(candidate)
    machine_dir = folder / name
    if machine_dir.is_dir():
        # MAME names the file after the NVRAM device tag, which is the name
        # hi2txt's structure looks for.
        for tag in NVRAM_TAGS:
            candidate = machine_dir / tag
            if candidate.is_file():
                out.append(candidate)
        try:
            out.extend(entry for entry in machine_dir.iterdir() if entry.is_file())
        except OSError:
            pass
    return out


def find_score_file(name: str, roots: list[Path]) -> Path | None:
    """The newest score file the emulator wrote for this machine, if any.

    A cabinet that played the game minutes ago has a newer file than one that
    played it last year, and the newest is the one the player expects to see.
    """
    if not name:
        return None
    found: list[Path] = []
    for root in roots:
        for folder in _score_dirs(root):
            found.extend(_machine_files(folder, name))
            # MAME's own `nvram/` and `hi/` subfolders, wherever this root sits.
            found.extend(_machine_files(folder / "nvram", name))
            hi = folder / "hi"
            for candidate in (hi / f"{name}.hi", hi / name / f"{name}.hi"):
                if candidate.is_file():
                    found.append(candidate)
    unique: dict[str, Path] = {}
    for path in found:
        try:
            if path.stat().st_size > MAX_SCORE_BYTES:
                continue
        except OSError:
            continue
        unique[str(path)] = path
    if not unique:
        return None
    return max(unique.values(), key=lambda path: path.stat().st_mtime)


def _structure_names(decoder: Decoder, name: str) -> list[str]:
    """The file names hi2txt's definition for this machine looks for.

    ``structure file="nvram"`` is matched against the file's own name, and MAME
    names the file after the NVRAM device — which is why a real cabinet's file
    decodes.  A file another tool wrote (``<machine>.nv``) has to be shown to
    hi2txt under one of these names instead.
    """
    names: list[str] = []
    if decoder.definitions and name:
        try:
            root = ElementTree.parse(Path(decoder.definitions) / f"{name}.xml").getroot()
            for structure in root.iter("structure"):
                value = (structure.get("file") or "").strip()
                if value and value not in names:
                    names.append(value)
        except (OSError, ElementTree.ParseError):
            pass
    for tag in NVRAM_TAGS:
        if tag not in names:
            names.append(tag)
    return names


def _run(decoder: Decoder, score_file: Path) -> dict[str, Any]:
    command = list(decoder.command)
    if decoder.definitions:
        command += ["-descr", decoder.definitions]
    if decoder.hiscore_dat:
        command += ["-hiscoredat", decoder.hiscore_dat]
    command += ["-r", "-xml", str(score_file)]
    env = dict(os.environ)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    kwargs: dict[str, Any] = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": DECODE_TIMEOUT,
        "stdin": subprocess.DEVNULL,
        "env": env,
    }
    # A jar runs on any platform, but `java` must not pop a console window on
    # Windows when a page asks for scores.
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        done = subprocess.run(command, **kwargs)
    except FileNotFoundError:
        return {"tables": [], "fields": [], "error": f"{command[0]} is not installed."}
    except subprocess.TimeoutExpired:
        return {"tables": [], "fields": [], "error": "hi2txt did not finish."}
    except OSError as exc:
        return {"tables": [], "fields": [], "error": str(exc)}
    parsed = parse_output(done.stdout or "")
    if not parsed["tables"] and not parsed["error"]:
        parsed["error"] = _error_line(done.stderr or "") or "hi2txt read no score table."
    return parsed


def decode(decoder: Decoder, score_file: Path, name: str = "") -> dict[str, Any]:
    """Run hi2txt over one score file and return its tables.

    ``-xml`` is asked for instead of the text table so column names that contain
    the text separator cannot shift a row, and ``-r`` keeps the leaderboard
    rows: the extra entries ``-ra`` adds are memory pointers, not scores.

    The file is decoded where it lies first — a real MAME NVRAM is already named
    the way the definition expects.  Only when that reads nothing is a copy
    staged under each name the definition asks for: the player's own file is
    never renamed or rewritten.
    """
    parsed = _run(decoder, score_file)
    if parsed["tables"]:
        return parsed
    if score_file.suffix.lower() == ".hi" or score_file.name in NVRAM_TAGS:
        return parsed
    staged = None
    try:
        with tempfile.TemporaryDirectory(prefix="rommarcade-hi2txt-") as folder:
            for candidate in _structure_names(decoder, name or score_file.parent.name):
                staged = Path(folder) / candidate
                shutil.copyfile(score_file, staged)
                attempt = _run(decoder, staged)
                if attempt["tables"]:
                    return attempt
    except OSError as exc:
        return {"tables": [], "fields": [], "error": str(exc)}
    finally:
        if staged is not None and staged.exists():
            try:
                staged.unlink()
            except OSError:
                pass
    return parsed


def parse_output(text: str) -> dict[str, Any]:
    """hi2txt's ``-xml`` output as tables and fields.

    The tool prints error lines before the document when it cannot match a
    structure, so the XML starts wherever the first ``<hi2txt`` is.
    """
    start = text.find("<hi2txt")
    if start < 0:
        return {"tables": [], "fields": [], "error": _error_line(text)}
    document = text[start:]
    try:
        root = ElementTree.fromstring(document)
    except ElementTree.ParseError:
        return {"tables": [], "fields": [], "error": "hi2txt printed a broken document."}
    tables: list[dict[str, Any]] = []
    for table in root.findall("table"):
        columns = [(column.text or "").strip() for column in table.findall("col")]
        rows: list[list[str]] = []
        for row in table.findall("row"):
            cells = [(cell.text or "").strip() for cell in row.findall("cell")]
            if cells:
                rows.append(cells)
        if columns and rows:
            tables.append({
                "id": table.get("id") or "",
                "columns": columns,
                "rows": rows,
            })
    fields = [
        {"id": (node.get("id") or "").strip(), "value": (node.text or "").strip()}
        for node in root.findall("field")
        if (node.get("id") or "").strip()
    ]
    # A document with nothing in it carries its reason on the line before it.
    error = "" if tables or fields else _error_line(text[:start])
    return {"tables": tables, "fields": fields, "error": error}


def _error_line(text: str) -> str:
    for line in (text or "").splitlines():
        value = line.strip()
        if value and not value.startswith("<"):
            return value[:300]
    return ""


def decode(decoder: Decoder, score_file: Path, name: str = "") -> dict[str, Any]:
    """Run hi2txt over one score file and return its tables.

    ``-xml`` is asked for instead of the text table so column names that contain
    the text separator cannot shift a row, and ``-r`` keeps the leaderboard
    rows: the extra entries ``-ra`` adds are memory pointers, not scores.

    The file is decoded where it lies first — a real MAME NVRAM is already named
    the way the definition expects.  Only when that reads nothing is a copy
    staged under each name the definition asks for: the player's own file is
    never renamed or rewritten.
    """
    parsed = _run(decoder, score_file)
    if parsed["tables"]:
        return parsed
    if score_file.suffix.lower() == ".hi" or score_file.name in NVRAM_TAGS:
        return parsed
    staged = None
    try:
        with tempfile.TemporaryDirectory(prefix="rommarcade-hi2txt-") as folder:
            for candidate in _structure_names(decoder, name or score_file.parent.name):
                staged = Path(folder) / candidate
                shutil.copyfile(score_file, staged)
                attempt = _run(decoder, staged)
                if attempt["tables"]:
                    return attempt
    except OSError as exc:
        return {"tables": [], "fields": [], "error": str(exc)}
    finally:
        if staged is not None and staged.exists():
            try:
                staged.unlink()
            except OSError:
                pass
    return parsed


class HighScores:
    """This machine's high scores for one game, as the game page needs them."""

    def __init__(self, config, log, library=None):
        self.config = config
        self.log = log
        self.library = library
        self._decoder: Decoder | None | object = _UNSET
        self._decoder_at = 0.0

    # -- setup ------------------------------------------------------------
    def invalidate(self) -> None:
        """Forget the decoder lookup: a settings change must take effect now."""
        self._decoder = _UNSET

    def status(self) -> dict[str, Any]:
        """What this machine would decode with, for the settings pane.

        A jar found without a Java runtime reads the same as no tool at all, so
        the answer names the runtime too: the two failures look different and
        are fixed differently.
        """
        # The pane exists to answer after a path was typed, so look again rather
        # than repeat a lookup from half a minute ago.
        self._decoder = _UNSET
        decoder = self.decoder()
        definitions = 0
        if decoder is not None and decoder.definitions:
            try:
                definitions = len(list(Path(decoder.definitions).glob("*.xml")))
            except OSError:
                definitions = 0
        return {
            "enabled": self.enabled(),
            "decoder": decoder.as_public() if decoder else {"installed": False},
            "command": list(decoder.command) if decoder else [],
            "definitions_count": definitions,
            "known_games": len(supported_games()),
            "java": _java(),
        }

    def section(self) -> dict[str, Any]:
        value = (self.config.get() or {}).get("highscores")
        return value if isinstance(value, dict) else {}

    def enabled(self) -> bool:
        return self.section().get("enabled") is not False

    def decoder(self) -> Decoder | None:
        """The installed hi2txt, re-checked every half minute.

        Installing the tool while the app is open has to be enough to make the
        tab work, so a missing decoder is not remembered forever.
        """
        now = time.time()
        if self._decoder is not _UNSET and now - self._decoder_at < CACHE_TTL:
            return self._decoder  # type: ignore[return-value]
        try:
            found = find_decoder(self.section())
        except Exception as exc:  # noqa: BLE001 - a bad setting is not a crash
            self.log(f"highscores: decoder lookup failed: {exc}")
            found = None
        self._decoder = found
        self._decoder_at = now
        return found

    def roots(self, platform: str) -> list[Path]:
        """The MAME folders this platform's saves live in, from EmuLibrary."""
        if self.library is None or not platform:
            return []
        try:
            rows = self.library.locations(platform) or []
        except Exception as exc:  # noqa: BLE001 - a library miss is not a crash
            self.log(f"highscores: save folders for {platform} failed: {exc}")
            return []
        roots: list[Path] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            # Every save folder of this platform, not only MAME's: an arcade
            # platform is usually played through RetroArch's FBNeo or MAME core,
            # and those keep their `.hi` files under RetroArch's own saves
            # directory (one folder per core).  The lookup is keyed on the
            # machine name, so a folder that holds no scores simply has no match.
            if row.get("exists") is False:
                continue
            path = str(row.get("path") or "").strip()
            if not path:
                continue
            root = Path(path)
            if root not in roots:
                roots.append(root)
        return roots

    # -- reading ----------------------------------------------------------
    def read(self, rom: dict[str, Any], fresh: bool = False) -> dict[str, Any]:
        """Everything the Highscores tab shows for one game."""
        rom_id = int(rom.get("id") or 0)
        name = game_name(rom)
        section = self.section()
        decoder = self.decoder() if self.enabled() else None
        payload: dict[str, Any] = {
            "rom_id": rom_id,
            "game": name,
            "supported": is_supported(name, section, decoder) if self.enabled() else False,
            "enabled": self.enabled(),
            "state": "unsupported",
            "reason": "",
            "decoder": decoder.as_public() if decoder else {"installed": False},
            "source": {},
            "tables": [],
            "fields": [],
        }
        if not self.enabled():
            payload["reason"] = "High scores are turned off in the settings."
            return payload
        if not name:
            payload["reason"] = "This game has no file name to match a MAME machine against."
            return payload
        if not payload["supported"]:
            payload["reason"] = "hi2txt has no description for this machine, so its scores cannot be read."
            return payload

        platform = str(rom.get("platform_fs_slug") or rom.get("platform_slug") or "")
        score_file = find_score_file(name, self.roots(platform))
        if score_file is None:
            payload["state"] = "no-file"
            payload["reason"] = ("MAME has not saved a high score for this machine yet. "
                                 "Play and finish a game, then come back.")
            return payload
        try:
            stat = score_file.stat()
        except OSError:
            stat = None
        payload["source"] = {
            "name": score_file.name,
            "path": str(score_file),
            "folder": score_file.parent.name,
            "size": stat.st_size if stat else 0,
            "modified": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(stat.st_mtime)) if stat else "",
        }
        if decoder is None:
            payload["state"] = "no-decoder"
            payload["reason"] = ("hi2txt is not installed on this machine, so the "
                                 "saved scores cannot be decoded.")
            return payload
        try:
            decoded = decode(decoder, score_file, name)
        except Exception as exc:  # noqa: BLE001 - a bad file is not a crash
            self.log(f"highscores: decoding {score_file} failed: {exc}")
            decoded = {"tables": [], "fields": [], "error": str(exc)}
        payload["tables"] = decoded.get("tables") or []
        payload["fields"] = decoded.get("fields") or []
        if payload["tables"]:
            payload["state"] = "ok"
            return payload
        payload["state"] = "unreadable"
        payload["reason"] = decoded.get("error") or "hi2txt found no score table in this file."
        return payload
