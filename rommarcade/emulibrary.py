"""Optional EmuLibrary adapter for RomMArcade.

EmuLibrary is the API-first emulator/BIOS/save/config manager and the only
provider RomMArcade has.  The adapter uses the library's core API in-process so
a desktop install has one service and one shutdown path, and it stays optional
at import time only so a machine without the package reports why emulation is
unavailable instead of failing to start.

Nothing here writes to an emulator's tree.  The adapter detects and reads by
default; installation is an explicit job created by the API route.
"""

from __future__ import annotations

import importlib
import inspect
import io
import os
import re
import shutil
import subprocess
import sys
import threading
import uuid
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Callable

from . import tls
from .config import data_dir as romm_data_dir


# RomM 5.5 splits arcade into one platform per emulator family: a folder named
# `mame`, `mame-advmame`, `fbneo` or `fba` gets its own platform, as does a board
# slug such as `naomi` or `daphne`.  EmuLibrary keeps one Arcade catalogue entry,
# so each family is mapped to the platform that owns its emulator, and to the
# emulator that reads those sets.  A slug with no Linux emulator (Lindbergh,
# TeknoParrot) is left unmapped on purpose: naming a launcher that cannot open
# the ROM is worse than saying there is none.
ARCADE_FAMILIES: dict[str, tuple[str, str, str]] = {
    # RomM slug: (library platform, emulator, core)
    "mame": ("arcade", "mame", ""),
    "mame-advmame": ("arcade", "mame", ""),
    "fbneo": ("arcade", "retroarch", "fbneo"),
    "fba": ("arcade", "retroarch", "fbneo"),
    "naomi": ("naomi", "flycast", ""),
    "naomi2": ("naomi2", "flycast", ""),
    "naomigd": ("naomigd", "flycast", ""),
    "atomiswave": ("atomiswave", "flycast", ""),
    "triforce": ("triforce", "dolphin", ""),
    "daphne": ("daphne", "retroarch", ""),
}


class EmuLibraryUnavailable(RuntimeError):
    """The package is missing or its catalogue cannot be loaded."""


def _candidate_roots() -> list[Path]:
    roots: list[Path] = []
    explicit = os.environ.get("EMULIBRARY_PATH", "").strip()
    if explicit:
        roots.append(Path(explicit).expanduser())
    here = Path(__file__).resolve()
    # Side-by-side checkout: Projects/RomMArcade and Projects/emulibrary.
    roots.append(here.parents[2] / "emulibrary")
    roots.append(Path.home() / "Projects" / "emulibrary")
    return roots


def _import_package():
    try:
        return importlib.import_module("emulibrary")
    except ImportError as first_error:
        for root in _candidate_roots():
            if (root / "emulibrary" / "__init__.py").is_file():
                sys.path.insert(0, str(root))
                importlib.invalidate_caches()
                return importlib.import_module("emulibrary")
        raise EmuLibraryUnavailable(
            "emulibrary is not installed; set EMULIBRARY_PATH to the checkout"
        ) from first_error


class _DomainFailure(RuntimeError):
    """The core is not importable yet, but the caller still needs the status."""

    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.http_status = status


def _domain_error(code: str, message: str, *, status: int = 400) -> Exception:
    """Return the core's typed error when available, otherwise a plain error."""
    try:
        from emulibrary.core.errors import EmuError

        return EmuError(code, message, http_status=status)
    except Exception:  # noqa: BLE001 - compatibility core may not be importable yet
        return _DomainFailure(message, status)


# RetroArch's core ABI moves faster than its releases: a core built today asks
# for a VFS interface the stable binary does not implement (V7 versus V3), and the
# emulator exits 1 straight after "Loading dynamic libretro core".  The buildbot
# publishes a core bundle per release, so prefer the bundle that matches the
# installed binary and fall back to the per-core nightly only when it is unknown.
STABLE_CORE_BUNDLE = "https://buildbot.libretro.com/stable/{version}/windows/{tree}/RetroArch_cores.7z"
CORE_BUNDLE_DIR = "cores"


def retroarch_binary_version(path: str) -> str:
    """`1.22.2` from `retroarch --version`, or "" when it cannot be read."""
    if not path:
        return ""
    try:
        done = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=20)
    except Exception:  # noqa: BLE001 - an unreadable version just means "unknown"
        return ""
    match = re.search(r"(\d+\.\d+(?:\.\d+)?)", (done.stdout or "") + (done.stderr or ""))
    return match.group(1) if match else ""


def extract_core_from_bundle(bundle: Path, filename: str, target_dir: Path) -> str:
    """Copy one core out of a `RetroArch_cores.7z`; "" when it is not there.

    The bundle nests everything under `RetroArch-Win64/cores/`, so the member has
    to be looked up in the archive listing rather than guessed from the name.
    """
    tar = shutil.which("tar")
    if not tar:
        return ""
    listing = subprocess.run([tar, "-tf", str(bundle)], capture_output=True, text=True, timeout=300)
    if listing.returncode != 0:
        return ""
    members = [line.strip() for line in (listing.stdout or "").splitlines() if line.strip()]
    matches = [item for item in members if item.rsplit("/", 1)[-1] == filename]
    if not matches:
        return ""
    done = subprocess.run([tar, "-xf", str(bundle), "-C", str(target_dir), matches[0]],
                          capture_output=True, text=True, timeout=1200)
    if done.returncode != 0:
        return ""
    produced = target_dir / matches[0]
    if produced.is_file() and produced.parent != target_dir:
        produced.replace(target_dir / filename)
        parent = produced.parent
        while parent != target_dir:
            try:
                parent.rmdir()
            except OSError:
                break
            parent = parent.parent
    target = target_dir / filename
    return str(target) if target.is_file() else ""


def _config_missing_settings(text: str, settings: dict[str, Any]) -> bool:
    """True when any section/key a configuration sets is absent or holds another value.

    Understands both shaped settings (`{"Interface": {"Key": "Value"}}`) and flat
    ones (`{"video_driver": "gl"}`), because RetroArch's file has no sections.
    """
    section = ""
    present: dict[tuple[str, str], str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped[1:-1].strip().lower()
            continue
        if stripped.startswith((";", "#")):
            continue
        if "=" in stripped:
            key, value = stripped.split("=", 1)
            present[(section, key.strip().lower())] = value.strip().strip('"').lower()
    for name, values in settings.items():
        if isinstance(values, dict):
            for key, value in values.items():
                if present.get((name.lower(), key.lower())) != str(value).strip().strip('"').lower():
                    return True
        elif present.get(("", name.lower())) != str(values).strip().strip('"').lower():
            return True
    return False


def _file_stamp(path: str) -> tuple[int, int, int] | None:
    """The identity of a file on disk, or None when it is absent."""
    try:
        info = os.stat(path)
    except OSError:
        return None
    return (info.st_ino, info.st_mtime_ns, info.st_size)


class EmuLibraryService:
    """Lazy, read-mostly facade over the emulibrary core."""

    def __init__(self, config, log: Callable[[str], None]):
        self.config = config
        self.log = log
        self._lock = threading.RLock()
        self._loaded = False
        self._available = False
        self._error = ""
        self._version = ""
        self._module = None
        self._catalog = None
        self._os_data = None
        self._os = None
        self._path_ctx = None
        self._env_cache = None
        self._jobs = None
        self._configs = None
        self._settings = None
        self._state_dir = Path(romm_data_dir()) / "emulibrary"
        self._cache: dict[str, Any] = {}
        self._bios_cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._native = None
        self._native_error = ""
        # The native handle snapshots the layout config when it is created
        # (API.md: "Settings changed outside the handle require a new handle").
        # Remember the file it loaded so a Rust `layout.set` reopens it.
        self._native_data_root: Path | None = None
        self._native_config_file = ""
        self._native_stamp: tuple[int, int, int] | None = None
        self._native_sync_lock = threading.Lock()

    # -- lifecycle --------------------------------------------------------
    def _load(self) -> bool:
        with self._lock:
            if self._loaded:
                return self._available
            self._loaded = True
            try:
                module = _import_package()
                from emulibrary.core.catalog import Catalog
                from emulibrary.core.detect import EnvironmentCache
                from emulibrary.core.osinfo import detect_os, load_os_catalog
                from emulibrary.core.paths import PathContext
                from emulibrary.core.settings import PACKAGE_DATA_DIR, Settings

                data_root = Path(PACKAGE_DATA_DIR)
                if not (data_root / "catalog.json").is_file():
                    raise EmuLibraryUnavailable(f"catalogue data missing at {data_root}")
                self._module = module
                self._catalog = Catalog.load(data_root, strict=True)
                self._os_data = load_os_catalog(data_root)
                self._os = detect_os()
                self._settings = Settings.from_env(home=Path.home())
                self._settings.data_dir = data_root
                self._settings.state_dir = self._state_dir
                self._path_ctx = PathContext.create(
                    home=Path.home(), emulation_root=None,
                    layout_config=self._settings.layout,
                )
                self._env_cache = EnvironmentCache(
                    self._path_ctx, self._os, self._catalog,
                    ttl=5.0, os_data=self._os_data,
                )
                self._state_dir.mkdir(parents=True, exist_ok=True)
                self._version = str(getattr(module, "__version__", ""))
                self._available = True
                self._load_native(data_root)
                self.log(f"EmuLibrary {self._version} ready ({self._catalog.summary()})")
            except Exception as exc:  # noqa: BLE001 - optional integration
                self._error = f"{type(exc).__name__}: {exc}"
                self._available = False
                self.log(f"EmuLibrary unavailable: {self._error}")
            return self._available

    def _load_native(self, data_root: Path) -> None:
        """Load the native core when a shared library is installed."""
        try:
            from .native_emulibrary import (
                NativeLibrary,
                current_machine,
                find_library,
                library_candidates,
            )

            path = find_library()
            if path is None:
                # A core can be present and still be unloadable here: the one
                # that ships in the source tree is x86-64, so on a Pi it was
                # dlopen'd and the ctypes error logged at every start.  That
                # is a fact about the package, not a fault, so say it once and
                # name the architecture.  No core at all stays silent, the way
                # it always has.
                if any(candidate.is_file() for candidate in library_candidates()):
                    machine = current_machine() or "this machine"
                    self._native_error = f"no native core for {machine}"
                    self.log(f"EmuLibrary native core unavailable: {self._native_error}")
                return
            config_file = str(Path.home() / ".config" / "emulibrary" / "config.json")
            config = {
                "home": str(Path.home()),
                "data_dir": str(data_root),
                "config_file": config_file,
                "state_dir": str(self._state_dir),
            }
            native = NativeLibrary(path=path, config=config)
            self._native_data_root = data_root
            self._native_config_file = config_file
            self._native_stamp = _file_stamp(config_file)
            with self._lock:
                old, self._native = self._native, native
                if old is not None:
                    old.close()
            self.log(f"EmuLibrary native core {native.version} ready ({path})")
        except Exception as exc:  # noqa: BLE001 - native acceleration is optional
            self._native_error = f"{type(exc).__name__}: {exc}"
            self.log(f"EmuLibrary native core unavailable: {self._native_error}")

    def _sync_native(self) -> bool:
        """Reopen the native handle when the layout config changed outside it.

        The ABI handle snapshots its configuration; another writer (the Rust
        core's `layout.set`) leaves it on the old paths until it is recreated.
        A failed reopen forgets the old handle instead of serving stale paths.
        """
        native = self._native
        if native is None:
            return False
        config_file = getattr(self, "_native_config_file", "")
        if not config_file:
            return False
        stamp = getattr(self, "_native_stamp", None)
        if _file_stamp(config_file) == stamp:
            return False
        with getattr(self, "_native_sync_lock", threading.Lock()):
            native = self._native
            if native is None:
                return False
            if _file_stamp(config_file) == stamp:
                return False
            data_root = self._native_data_root
            self.log("EmuLibrary layout config changed outside the service; reopening the native core")
            if data_root is not None:
                self._load_native(data_root)
            if self._native is native:
                with self._lock:
                    if self._native is native:
                        self._native = None
                try:
                    native.close()
                except Exception:  # noqa: BLE001 - already unusable
                    pass
            self._native_stamp = _file_stamp(self._native_config_file)
            self.refresh()
            return True

    def sync_external_config(self) -> bool:
        """Notice a layout write from another process; True when it reloaded."""
        return self._sync_native()

    def _native_call(self, method: str, payload: dict[str, Any] | None = None):
        self._sync_native()
        with self._lock:
            native = self._native
        if native is None:
            raise EmuLibraryUnavailable(self._native_error or "native EmuLibrary core is unavailable")
        return native.call(method, payload or {})

    def close(self) -> None:
        with self._lock:
            native = self._native
            self._native = None
            jobs, configs = self._jobs, self._configs
            self._jobs = None
            self._configs = None
        for resource in (jobs, configs, native):
            if resource is not None:
                try:
                    resource.close()
                except Exception:  # noqa: BLE001
                    pass

    def refresh(self) -> None:
        with self._lock:
            self._cache.clear()
            self._bios_cache.clear()
            if self._env_cache is not None:
                self._env_cache.get(refresh=True)

    def _env(self):
        if not self._load():
            raise EmuLibraryUnavailable(self._error or "EmuLibrary is unavailable")
        return self._env_cache.get()

    def _jobs_manager(self):
        if not self._load():
            raise EmuLibraryUnavailable(self._error or "EmuLibrary is unavailable")
        with self._lock:
            if self._jobs is None:
                from emulibrary.core.installs import JobManager

                self._jobs = JobManager(
                    self._state_dir / "emulibrary.db",
                    self._state_dir / "state",
                    max_workers=2,
                )
            return self._jobs

    def _config_store(self):
        if not self._load():
            raise EmuLibraryUnavailable(self._error or "EmuLibrary is unavailable")
        with self._lock:
            if self._configs is None:
                from emulibrary.core.configdb import ConfigStore

                self._configs = ConfigStore(self._state_dir / "emulibrary.db")
                self._configs.seed_builtins(self._catalog.builtin_configs)
            return self._configs

    # -- helpers ----------------------------------------------------------
    def _platform_id(self, value: str | None) -> str | None:
        key = str(value or "").strip().lower()
        if not key:
            return None
        for platform in self._catalog.platforms.values():
            names = {platform.id.lower(),
                     *(alias.lower() for alias in platform.aliases)}
            if key in names:
                return platform.id
        return None

    def _detect(self, emulator) -> dict[str, Any]:
        from emulibrary.core.detect import detect_emulator

        status = detect_emulator(self._catalog, emulator, self._env())
        return {
            "id": emulator.id,
            "name": emulator.name,
            "platforms": list(emulator.platforms),
            "homepage": emulator.homepage,
            "capabilities": dict(emulator.capabilities),
            "launcher_ids": list(emulator.launcher_ids),
            "installed": status.installed,
            "install_state": status.install_state,
            "preferred_variant": status.preferred_variant,
            "installs": status.installs,
            "install_methods": status.methods,
        }

    def _emulators_for(self, platform_id: str | None) -> list[Any]:
        if platform_id:
            return self._catalog.emulators_for_platform(platform_id)
        return list(self._catalog.emulators.values())

    def _choose_emulator(self, platform_id: str,
                         preferred: str | None = None) -> tuple[Any | None, list[dict[str, Any]]]:
        detected = [self._detect(emulator) for emulator in self._emulators_for(platform_id)]
        if preferred:
            chosen = next((item for item in detected if item["id"] == preferred), None)
            if chosen is not None:
                return chosen, detected
        chosen = next((item for item in detected if item["installed"]), None)
        if chosen is None:
            platform = self._catalog.platforms.get(platform_id)
            default = getattr(platform, "default_emulator", None) if platform else None
            chosen = next((item for item in detected if item["id"] == default), None)
            if chosen is None and detected:
                chosen = detected[0]
        return chosen, detected

    def _bios_fields(self, platform_id: str, emulator_id: str | None,
                     bios_root: str) -> dict[str, Any]:
        import time

        key = f"{platform_id}:{emulator_id or ''}"
        now = time.monotonic()
        cached = self._bios_cache.get(key)
        if cached is not None and now - cached[0] < 30:
            fields = dict(cached[1])
            fields["bios_folder"] = bios_root
            return fields
        fields: dict[str, Any] = {
            "bios_required": [], "bios_missing": [], "bios_status": [],
            "bios_folder": bios_root,
        }
        try:
            result = self.bios(platform_id, emulator_id)
            required: list[str] = []
            missing: list[str] = []
            statuses: list[dict[str, Any]] = []
            for group in result.get("groups") or []:
                # The scanner already knows how this group is satisfied: an
                # any_of BIOS set is complete with one file, and an optional
                # group asks for nothing.  Reading `missing` from the group is
                # what keeps the game-page banner saying the same thing as the
                # BIOS page instead of listing every sibling dump.
                if group.get("required"):
                    missing.extend(str(name) for name in group.get("missing") or [] if name)
                for entry in group.get("files") or []:
                    name = str(entry.get("name") or "")
                    state = str(entry.get("status") or "missing")
                    found = entry.get("found") or {}
                    present = state in ("valid", "present_unverified")
                    if entry.get("required"):
                        required.append(name)
                    statuses.append({
                        "name": name,
                        "status": "present" if present else state,
                        "path": found.get("path") or "",
                        "hash_status": state,
                    })
            fields.update({
                "bios_required": required,
                "bios_missing": missing,
                "bios_status": statuses,
            })
        except Exception as exc:  # noqa: BLE001 - BIOS detail is optional here
            self.log(f"EmuLibrary BIOS summary failed for {platform_id}: {exc}")
        self._bios_cache[key] = (now, fields)
        return fields

    def _core_fields(self, platform_id: str, emulator_id: str | None,
                     emulators: list[dict[str, Any]] | None = None,
                     info: dict[str, Any] | None = None) -> dict[str, Any]:
        """Whether the chosen launcher can actually run this platform.

        RetroArch is installed as one app but runs a platform through a libretro
        core, so `launcher_ready` alone says nothing: a machine with RetroArch
        and no Saturn core looks ready and fails on Play.  Report that separately,
        but only refuse when nothing else could run the game - another installed
        emulator for the platform is a real alternative, and the game page's
        picker can switch to it.
        """
        fields: dict[str, Any] = {"core_ready": True, "core_missing": [], "core_required": False}
        if str(emulator_id or "") != "retroarch":
            return fields
        fields["core_required"] = True
        if info is None:
            try:
                info = self.cores(platform_id, "retroarch")
            except Exception as exc:  # noqa: BLE001 - core detail is optional here
                self.log(f"RetroArch core lookup failed for {platform_id}: {exc}")
                return {"core_ready": True, "core_missing": [], "core_required": False}
        if not info.get("supported") or not info.get("core_required"):
            return {"core_ready": True, "core_missing": [], "core_required": False}
        if info.get("platform_core"):
            return fields
        fields["core_missing"] = [str(name) for name in info.get("missing") or [] if name]
        fields["core_ready"] = any(
            isinstance(row, dict) and str(row.get("id") or "") != "retroarch" and row.get("installed")
            for row in (emulators or [])
        )
        return fields

    def platform_id(self, value: str | None) -> str | None:
        return self._platform_id(value)

    def _retroarch_configs(self, spec: Any) -> list[str]:
        """Where this machine's RetroArch keeps retroarch.cfg, best guess first."""
        from .retroarch import config_candidates

        paths: list[str] = []
        try:
            from emulibrary.core.configrender import resolve_target

            target = spec.config_targets.get("retroarch-cfg")
            if target is not None:
                resolved = resolve_target(target, spec, self._env()) or {}
                if resolved.get("path"):
                    paths.append(str(resolved["path"]))
        except Exception as exc:  # noqa: BLE001 - a missing config target is not a crash
            self.log(f"EmuLibrary config target for {spec.id} failed: {exc}")
        binaries: list[str] = []
        try:
            env = self._env()
            # The catalogue keeps a binary list per OS; `binaries` is the Linux
            # one (bare command names), so a Windows portable install is only
            # found through `binaries_windows` and its absolute path.
            family = (env.os.family or "linux").lower()
            templates = getattr(spec, f"binaries_{family}", None) or getattr(spec, "binaries", None) or []
            for template in templates:
                resolved, _missing = env.path_ctx.expand(template)
                if resolved is not None:
                    binaries.append(str(resolved))
        except Exception as exc:  # noqa: BLE001 - detection trouble is not a crash here
            self.log(f"RetroArch binary lookup failed: {exc}")
        paths.extend(config_candidates(binaries=binaries))
        return list(dict.fromkeys(paths))

    def state_dir(self, platform: str, emulator: str | None = None) -> str:
        """The folder this platform's emulator writes save states into.

        Save states are not saves: the catalogue keeps them in their own
        `state` locations, per emulator, and the flat `<root>/saves/...`
        shape does not describe an EmuLibrary install.  RetroArch's own
        retroarch.cfg outranks both - a machine that moved its state folder says
        so there, and the catalogue only knows the default.
        """
        if not self._load():
            return ""
        catalog = getattr(self, "_catalog", None)
        if catalog is None:
            return ""
        platform_id = self._platform_id(platform)
        if not platform_id:
            return ""
        spec = None
        if emulator:
            spec = catalog.emulators.get(emulator) or catalog.find_emulator(emulator)
        if spec is None:
            chosen, _detected = self._choose_emulator(platform_id)
            spec = catalog.emulators.get(chosen["id"]) if chosen else None
        if spec is None or not spec.supports_platform(platform_id):
            return ""
        if spec.id == "retroarch":
            from .retroarch import savestate_directory

            configured, _cfg = savestate_directory(self._retroarch_configs(spec))
            if configured:
                return configured
        try:
            env = self._env()
            dirs: list[str] = []
            for location in catalog.locations_for(spec.id, kind="state"):
                app_id = next(
                    (variant.split(":", 1)[1] for variant in location.variants
                     if variant.startswith("flatpak:")),
                    spec.flatpak_app_id,
                )
                path, _missing = env.path_ctx.expand(location.path_template, app_id=app_id)
                if path is not None:
                    dirs.append(str(path))
        except Exception as exc:  # noqa: BLE001 - a missing folder is not a crash
            self.log(f"EmuLibrary state folder for {platform_id} failed: {exc}")
            return ""
        if not dirs:
            return ""
        return sorted(dirs, key=lambda item: not os.path.isdir(item))[0]

    def _sync_installed(self, mapping: dict[str, Any], platform_id: str | None) -> None:
        """Make the mapping's install state agree with the catalogue detector.

        The native core's platform mapping was written for Linux install roots:
        on Windows it reports every emulator as `not_installed` with no install
        paths, so a platform row carried `launcher_ready: false` and a game page
        said "PCSX2 is not installed" while the Emulators page -- which asks the
        catalogue detector -- listed the same PCSX2 by path.  Two answers for one
        machine is the bug; the detector wins, because it is what Play uses.
        """
        rows = [row for row in mapping.get("emulators") or [] if isinstance(row, dict)]
        detected: dict[str, dict[str, Any]] = {}
        for spec in self._emulators_for(platform_id):
            try:
                detected[spec.id] = self._detect(spec)
            except Exception as exc:  # noqa: BLE001 - one bad row must not stop the mapping
                self.log(f"install check for {spec.id} on {platform_id} failed: {exc}")
        if not rows and detected:
            # An older core has no rows at all; the detector's list is a better
            # answer than an empty one.
            rows = list(detected.values())
            mapping["emulators"] = rows
        for row in rows:
            item = detected.get(str(row.get("id") or ""))
            if item is None:
                continue
            for key in ("installed", "install_state", "preferred_variant",
                        "installs", "install_methods", "launcher_ids", "homepage"):
                if key in item:
                    row[key] = item[key]
        mapping["installed_count"] = sum(1 for row in rows if row.get("installed"))
        launcher = str(mapping.get("launcher") or "")
        current = next((row for row in rows if str(row.get("id") or "") == launcher), None)
        if current is None or launcher not in detected:
            return
        # Both directions: a core that missed an install and one that claims a
        # build the disk does not have are the same lie to the game page.
        mapping["launcher_ready"] = bool(current.get("installed"))
        if not mapping["launcher_ready"]:
            mapping["launcher_path"] = ""
            return
        if not mapping.get("launcher_path"):
            installs = [item for item in current.get("installs") or [] if isinstance(item, dict)]
            mapping["launcher_path"] = str(installs[0].get("path") or "") if installs else ""

    def _installed_alternate(self, mapping: dict[str, Any], value: str) -> dict[str, Any] | None:
        """An installed emulator for this platform, when the mapped one is not.

        The shipped native core only knows Linux install paths, so on Windows it
        reports every emulator as missing and falls back to the platform default
        (Snes9x for SNES, mGBA for Game Boy).  The catalogue's own detector does
        know the Windows install roots, and a mapping that names a build that is
        not there makes Play answer "Snes9x is not installed for launch" while a
        perfectly good RetroArch sits on the disk.
        """
        platform_id = str(mapping.get("platform") or value)
        current = str(mapping.get("launcher") or "")
        rows = [row for row in mapping.get("emulators") or [] if isinstance(row, dict)]
        current_row = next((row for row in rows if str(row.get("id") or "") == current), None)
        if current_row is not None and current_row.get("installed"):
            return None
        for spec in self._emulators_for(platform_id):
            if spec.id == current:
                continue
            try:
                if self._detect(spec).get("installed"):
                    return {"id": spec.id, "name": spec.name,
                            "homepage": spec.homepage, "installed": True}
            except Exception:  # noqa: BLE001 - one bad row must not stop the mapping
                continue
        return None

    def _preferred_row(self, mapping: dict[str, Any],
                       emulator: str | None) -> dict[str, Any] | None:
        """The detected row a remembered choice names, when the catalogue still offers it."""
        wanted = str(emulator or "").strip()
        if not wanted:
            return None
        rows = [row for row in mapping.get("emulators") or [] if isinstance(row, dict)]
        return (
            next((row for row in rows if str(row.get("id") or "") == wanted), None)
            or next((row for row in rows
                     if str(row.get("name") or "").casefold() == wanted.casefold()), None)
        )

    def _apply_preferred_emulator(self, mapping: dict[str, Any], value: str,
                                  row: dict[str, Any]) -> None:
        """Make one detected emulator the mapping's launcher, with its own BIOS and core.

        The native mapping picks the platform's default; a remembered choice is
        this app's answer, and the BIOS status, core and save-state folder all
        belong to the emulator that will actually run the game.
        """
        platform_id = str(mapping.get("platform") or value)
        emulator_id = str(row.get("id") or "")
        if not emulator_id:
            return
        mapping["launcher"] = emulator_id
        mapping["launcher_name"] = str(row.get("name") or emulator_id)
        mapping["launcher_url"] = str(row.get("homepage") or "")
        mapping["launcher_ready"] = bool(row.get("installed"))
        mapping["emulator"] = row
        mapping["emulator_choice"] = emulator_id
        mapping["core"] = ""
        core_info: dict[str, Any] | None = None
        if emulator_id == "retroarch":
            try:
                core_info = self.cores(platform_id, "retroarch")
                mapping["core"] = str(core_info.get("platform_core") or "")
            except Exception as exc:  # noqa: BLE001 - a missing core is not a mapping failure
                self.log(f"RetroArch core lookup failed for {platform_id}: {exc}")
        layout = mapping.get("layout")
        if not isinstance(layout, dict):
            try:
                layout = self.layout()
            except Exception as exc:  # noqa: BLE001 - BIOS detail is optional here
                self.log(f"EmuLibrary layout lookup failed for {platform_id}: {exc}")
                layout = {}
        bios = self._bios_fields(platform_id, emulator_id, str(layout.get("bios_root") or ""))
        mapping.update(bios)
        mapping.update(self._core_fields(
            platform_id, emulator_id,
            [row for row in mapping.get("emulators") or [] if isinstance(row, dict)],
            core_info,
        ))
        mapping["states_root"] = self.state_dir(platform_id, emulator_id)

    def _keep_family_folder(self, mapping: dict[str, Any], requested: str,
                            platform_id: str) -> None:
        """Install an arcade family's sets under the folder RomM names them with.

        RomM 5.5 keeps `mame`, `fbneo` and the rest as separate platforms with
        their own folders; EmuLibrary's single Arcade entry points at `arcade`.
        A set dumped for FBNeo belongs in `roms/fbneo`, where RomM indexed it,
        not in the folder another family's sets use.
        """
        if not requested or requested == platform_id:
            return
        current = str(mapping.get("path") or "")
        folder = requested.replace("\\", "/").strip("/")
        if not current or not folder:
            return
        root = os.path.dirname(current.rstrip(os.sep))
        if not root:
            return
        mapping["dir"] = folder
        mapping["path"] = os.path.join(root, folder)
        mapping["exists"] = os.path.isdir(mapping["path"])

    def platform_mapping(self, value: str,
                         emulator: str | None = None) -> dict[str, Any] | None:
        """Resolve one RomM platform to an EmuLibrary layout row with a cached BIOS summary.

        `emulator` is the choice this installation remembers for the platform.
        It outranks the library's default (which prefers an installed build)
        because a person who picked DuckStation meant DuckStation, even before
        it is installed.
        """
        if not self._load():
            raise EmuLibraryUnavailable(self._error or "EmuLibrary is unavailable")
        requested = str(value or "").strip()
        family = ARCADE_FAMILIES.get(requested.lower())
        if family is not None:
            # The catalogue is keyed by its own platform id; the RomM slug only
            # decides which emulator family this is. A remembered choice still
            # wins over the family's default.
            value = family[0]
            emulator = emulator or (family[1] or None)
        if self._native is not None:
            try:
                mapping = self._native_call("platform_mapping", {"platform": value})
                if mapping is not None:
                    self._sync_installed(mapping, str(mapping.get("platform") or value))
                    chosen_row = self._preferred_row(mapping, emulator)
                    if chosen_row is None:
                        chosen_row = self._installed_alternate(mapping, value)
                        if chosen_row is not None:
                            self.log(
                                f"{value}: native mapping named {mapping.get('launcher')}, which is not "
                                f"installed here; using {chosen_row['id']}"
                            )
                    core_info: dict[str, Any] | None = None
                    if chosen_row is not None:
                        self._apply_preferred_emulator(mapping, value, chosen_row)
                    else:
                        mapping["emulator_choice"] = ""
                        # The native call predates save states and preferred cores;
                        # the compatibility core here still knows both.
                        if not mapping.get("states_root"):
                            mapping["states_root"] = self.state_dir(
                                mapping.get("platform") or value, mapping.get("launcher"),
                            )
                        if not mapping.get("core") and mapping.get("launcher") == "retroarch":
                            try:
                                core_info = self.cores(mapping.get("platform") or value, "retroarch")
                                mapping["core"] = str(core_info.get("platform_core") or "")
                            except Exception as exc:  # noqa: BLE001 - core detail is optional
                                self.log(f"RetroArch core lookup failed for {value}: {exc}")
                        # The native BIOS summary is narrower than the scanner the
                        # BIOS page uses: it searches the shared layout root, not the
                        # emulator's own system directory, and treats every file in
                        # an all_of group as required.  That made a game page say
                        # "title.keys missing" while the Emulators page was green.
                        # Older cores need the one scanner's answer; so does a
                        # platform the native summary says nothing about at all,
                        # which listed an optional BIOS set (Saturn, Dreamcast) and
                        # left the platform page with no BIOS entry point.
                        if mapping.get("bios_missing") or not mapping.get("bios_status"):
                            try:
                                layout = self.layout()
                                bios = self._bios_fields(
                                    str(mapping.get("platform") or value),
                                    str(mapping.get("launcher") or "") or None,
                                    str(layout.get("bios_root") or ""),
                                )
                                mapping.update(bios)
                            except Exception as exc:  # noqa: BLE001 - a summary is optional
                                self.log(f"EmuLibrary BIOS summary overlay failed for {value}: {exc}")
                    if "core_ready" not in mapping:
                        mapping.update(self._core_fields(
                            str(mapping.get("platform") or value), mapping.get("launcher"),
                            [row for row in mapping.get("emulators") or [] if isinstance(row, dict)],
                            core_info,
                        ))
                if family is not None and mapping is not None:
                    self._keep_family_folder(mapping, requested, value)
                return mapping
            except EmuLibraryUnavailable:
                pass
            except Exception as exc:  # noqa: BLE001 - fall back to the Python core
                if getattr(exc, "code", "") == "PLATFORM_NOT_FOUND":
                    return None
                self.log(f"native platform mapping failed for {value}: {exc}")
        from emulibrary.core.layout import platform_folder

        platform_id = self._platform_id(value)
        if not platform_id:
            return None
        platform = self._catalog.platforms[platform_id]
        layout = self.layout()
        chosen, detected = self._choose_emulator(platform_id, preferred=emulator)
        core = ""
        core_info: dict[str, Any] | None = None
        if chosen and chosen.get("id") == "retroarch":
            # The catalogue's preferred core for this platform, when the machine
            # has it: the UI and the state panel both name the core a launch uses.
            try:
                core_info = self.cores(platform_id, "retroarch")
                core = str(core_info.get("platform_core") or "")
            except Exception as exc:  # noqa: BLE001 - a missing core is not a mapping failure
                self.log(f"RetroArch core lookup failed for {platform_id}: {exc}")
        folder = platform_folder(platform, layout["naming"])
        path = Path(layout["roms_root"]) / folder
        bios = self._bios_fields(
            platform_id, chosen["id"] if chosen else None, layout["bios_root"],
        )
        mapping = {
            "platform": platform_id,
            "slug": platform_id,
            "name": platform.name,
            "dir": folder,
            "path": str(path),
            "exists": path.is_dir(),
            "launcher": chosen["id"] if chosen else "",
            "launcher_name": chosen["name"] if chosen else "",
            "launcher_path": "",
            "launcher_ready": bool(chosen and chosen["installed"]),
            "launcher_url": chosen.get("homepage") if chosen else "",
            "core": core,
            "emulator_choice": str(emulator or "") if chosen and chosen["id"] == emulator else "",
            "source": "emulibrary",
            **bios,
            **self._core_fields(platform_id, chosen["id"] if chosen else None, detected, core_info),
            "bios_folder": layout["bios_root"],
            "states_root": self.state_dir(platform_id, chosen["id"] if chosen else None),
            "storage_status": [],
            "storage_missing": [],
            "storage_folder": "",
            "emulator": chosen,
            "emulators": detected,
            "installed_count": sum(1 for item in detected if item["installed"]),
            "layout": layout,
        }
        if family is not None:
            self._keep_family_folder(mapping, requested, platform_id)
        return mapping

    # -- public read API --------------------------------------------------
    def layout(self) -> dict[str, Any]:
        if not self._load():
            raise EmuLibraryUnavailable(self._error or "EmuLibrary is unavailable")
        if self._native is not None:
            try:
                return self._native_call("layout")
            except Exception as exc:  # noqa: BLE001
                self.log(f"native layout failed: {exc}")
        from emulibrary.core.layout import layout_summary

        return layout_summary(self._path_ctx.layout, list(self._catalog.platforms.values()))

    def set_layout(self, payload: dict[str, Any], *, create: bool = False) -> dict[str, Any]:
        if not self._load():
            raise EmuLibraryUnavailable(self._error or "EmuLibrary is unavailable")
        if self._native is not None:
            try:
                result = self._native_call("layout.set", {**payload, "create": bool(create)})
                # Our own write is what the handle now holds; no reopen needed.
                self._native_stamp = _file_stamp(self._native_config_file)
                return result
            except Exception as exc:  # noqa: BLE001
                self.log(f"native layout update failed: {exc}")
        from emulibrary.core.layout import layout_summary, write_config

        settings = self._settings
        if settings is None:  # pragma: no cover - _load() guarantees this
            raise EmuLibraryUnavailable(self._error or "EmuLibrary is unavailable")
        layout = write_config(settings, payload, create=create)
        self._path_ctx = self._path_ctx.__class__.create(
            home=Path(settings.home), emulation_root=None,
            layout_config=settings.layout,
        )
        self._env_cache.path_ctx = self._path_ctx
        self._env_cache._value = None
        self._env_cache._at = 0.0
        self._cache.clear()
        self._bios_cache.clear()
        return layout_summary(layout, list(self._catalog.platforms.values()))

    def launch_plan(self, platform: str, rom_path: str,
                    emulator: str | None = None, core: str | None = None) -> dict[str, Any]:
        refusal: dict[str, Any] | None = None
        if self._native is not None:
            try:
                payload = {"platform": platform, "rom_path": rom_path}
                if emulator:
                    payload["emulator"] = emulator
                if core:
                    payload["core"] = core
                result = self._native_call("launch_plan", payload)
                if result.get("available"):
                    return result
                # The shipped native core is older than the catalogue: it does
                # not know the Windows install paths, so it refuses an emulator
                # the Python detector can see, or a very old refusal such as
                # OS_NOT_SUPPORTED_YET.  Ask the catalogue planner before
                # repeating a refusal that may no longer be true.
                refusal = result
                self.log(
                    f"native launch plan refused {platform}: {result.get('reason')} "
                    f"({str(result.get('message'))[:120]}); trying the catalogue planner"
                )
            except Exception as exc:  # noqa: BLE001
                self.log(f"native launch plan failed: {exc}")
        from emulibrary.core.launch import build_launch_plan

        platform_id = self._platform_id(platform) or platform
        plan = build_launch_plan(
            self._catalog, self._env(), platform_id, emulator, rom_path, core=core,
        )
        # A missing core is the other half of the same story: RetroArch cannot
        # start this platform without one, so another installed emulator is the
        # better answer than a refusal that names only the emulator.
        if not plan.get("available") and plan.get("reason") in ("EMULATOR_NOT_INSTALLED", "CORE_REQUIRED"):
            # The plan named an emulator this machine does not have — either the
            # caller's choice or the platform's default — but the platform may
            # have another one installed (RetroArch gone, mGBA there; a stale
            # native core naming RetroArch for 3DS while Azahar is installed).
            # Let the planner choose rather than refusing to play.
            alternative = build_launch_plan(
                self._catalog, self._env(), platform_id, None, rom_path, core=None,
            )
            if alternative.get("available"):
                self.log(
                    f"{platform_id}: {plan.get('emulator_name') or emulator or 'the mapped emulator'} "
                    f"is not installed; launching {alternative.get('emulator')} instead"
                )
                return alternative
        # The catalogue plan is built here from the shipped data; the native core's
        # refusal was built when that binary was compiled, so it can name an
        # emulator this machine has not had for months.  Prefer the live answer.
        if plan.get("available") or plan.get("reason") or refusal is None:
            return plan
        return refusal

    def status(self) -> dict[str, Any]:
        # Load before answering.  `/api/status` is the first thing a page asks,
        # and every other read entry point loads first (`layout()` calls
        # `_load()` at the top), so without this the first request answered the
        # unloaded shape — no `native_version`, no `emudeck` — and the second
        # request differed.  Found on a Pi 4 with a core that was loaded fine.
        self._load()
        if self._native is not None:
            try:
                result = self._native_call("status")
                # The native core has its own version string, baked in at build
                # time.  What the app ships and what the Python core reports is
                # the package version: it owns the catalogue, cheevos and every
                # feature added since the last native build.  Say both rather
                # than letting the older number answer for the newer package.
                native_version = result.get("version")
                result["version"] = self._version or native_version
                result["native_version"] = native_version
                return result
            except Exception as exc:  # noqa: BLE001
                self.log(f"native status failed: {exc}")
        try:
            env = self._env()
            return {
                "available": True,
                "version": self._version,
                "os": env.os.to_dict(),
                "device": env.device.to_dict(),
                "catalog": self._catalog.summary(),
                "layout": self.layout(),
                "warnings": list(env.warnings),
                "generated_at": env.generated_at,
            }
        except Exception as exc:  # noqa: BLE001
            return {
                "available": False,
                "version": self._version or None,
                "error": self._error or f"{type(exc).__name__}: {exc}",
            }

    def emulators(self, platform: str | None = None) -> dict[str, Any]:
        if self._native is not None:
            try:
                result = self._native_call("emulators", {"platform": platform or ""})
                # The native inventory owns detection, but install method
                # applicability is richer in the compatibility core.  Merge it
                # so the page can offer a safe install/uninstall action.
                catalog = self._catalog
                for row in result.get("emulators") or []:
                    spec = catalog.emulators.get(str(row.get("id") or ""))
                    if spec is None:
                        continue
                    detected = self._detect(spec)
                    row["install_methods"] = detected.get("install_methods", row.get("install_methods", []))
                    row["installs"] = detected.get("installs", row.get("installs", []))
                    row["binaries"] = detected.get("binaries", row.get("binaries", []))
                    row["installed"] = bool(detected.get("installed"))
                    row["install_state"] = detected.get("install_state", row.get("install_state", ""))
                    row["preferred_variant"] = detected.get("preferred_variant")
                return result
            except Exception as exc:  # noqa: BLE001
                self.log(f"native emulator inventory failed: {exc}")
        env = self._env()
        platform_id = self._platform_id(platform) if platform else None
        if platform and not platform_id:
            return {
                "platform": platform,
                "platform_known": False,
                "count": 0,
                "emulators": [],
            }
        items = [self._detect(emulator) for emulator in self._emulators_for(platform_id)]
        items.sort(key=lambda item: (not item["installed"], item["name"].casefold()))
        return {
            "platform": platform_id or platform,
            "platform_known": True,
            "host_os": env.os.canonical,
            "count": len(items),
            "installed_count": sum(1 for item in items if item["installed"]),
            "emulators": items,
        }

    def bios(self, platform: str, emulator: str | None = None) -> dict[str, Any]:
        from emulibrary.core.bios import scan_bios

        platform_id = self._platform_id(platform)
        if not platform_id:
            return {"platform": platform, "platform_known": False, "ready": False, "groups": []}
        env = self._env()
        # Emulator ids are not platform ids; use the catalogue directly.
        emulator_id = None
        if emulator:
            spec = self._catalog.emulators.get(emulator) or self._catalog.find_emulator(emulator)
            if spec is None:
                return {"platform": platform_id, "emulator": emulator, "known": False,
                        "ready": False, "groups": []}
            emulator_id = spec.id
        else:
            chosen, _ = self._choose_emulator(platform_id)
            emulator_id = chosen["id"] if chosen else None
        # RetroArch's cores load firmware from its own `system_directory`, which a
        # portable Windows install keeps beside the executable; scanning the
        # catalogue's folders alone reported "ready" while a core refused to start.
        extras = self._retroarch_config_dirs("system_directory") if emulator_id == "retroarch" else []
        # `extra_dirs` arrived in a later catalogue than some machines carry. Asked
        # for on one without it, `scan_bios` raised TypeError, the caller fell back
        # to an empty summary, and every platform whose BIOS it had to scan lost its
        # list: a platform page then showed no BIOS button at all.
        scan_kwargs: dict[str, Any] = {"emulator_id": emulator_id}
        if extras and "extra_dirs" in inspect.signature(scan_bios).parameters:
            scan_kwargs["extra_dirs"] = extras
        result = scan_bios(self._catalog, platform_id, env, **scan_kwargs)
        result["platform_known"] = True
        return result

    def _retroarch_config_dirs(self, key: str) -> list[str]:
        """Folders a RetroArch install names in its own config (`key`), in order.

        RetroArch remembers where it keeps saves, states and firmware; on a
        portable Windows build those are `:\\saves`, `:\\states` and `:\\system`
        beside the executable, which no catalogue row can describe.
        """
        out: list[str] = []
        catalog = getattr(self, "_catalog", None)
        spec = catalog.emulators.get("retroarch") if catalog is not None else None
        if spec is None:
            return out
        try:
            from .retroarch import parse_cfg, resolve_path

            for cfg_path in self._retroarch_configs(spec):
                try:
                    with open(cfg_path, "r", encoding="utf-8", errors="replace") as handle:
                        folder = resolve_path(parse_cfg(handle.read()).get(key, ""), cfg_path)
                except OSError:
                    continue
                if folder:
                    out.append(folder)
                    break
        except Exception as exc:  # noqa: BLE001 - a missing config is not a crash
            self.log(f"RetroArch {key} lookup failed: {exc}")
        return out

    def _configured_save_dirs(self, platform_id: str | None = None) -> dict[str, list[str]]:
        """Save folders an emulator's own config names, keyed by emulator id.

        RetroArch can be told to keep saves anywhere (`savefile_directory`) -
        a portable Windows build sets it to `:\\saves` beside the executable - so
        the catalogue's default folder can be empty while saves are right there.
        """
        out: dict[str, list[str]] = {}
        catalog = getattr(self, "_catalog", None)
        spec = catalog.emulators.get("retroarch") if catalog is not None else None
        if spec is None:
            return out
        try:
            from .retroarch import config_candidates, parse_cfg, resolve_path

            env = self._env()
            for cfg_path in self._retroarch_configs(spec):
                try:
                    with open(cfg_path, "r", encoding="utf-8", errors="replace") as handle:
                        folder = resolve_path(parse_cfg(handle.read()).get("savefile_directory", ""), cfg_path)
                except OSError:
                    continue
                if folder:
                    out.setdefault("retroarch", []).append(folder)
                    break
        except Exception as exc:  # noqa: BLE001 - a missing config is not a crash
            self.log(f"RetroArch save folder lookup failed: {exc}")
        return out

    def saves(self, platform: str, emulator: str | None = None, *, checksum: bool = False,
              include_missing: bool = False, include_locations: bool = False) -> dict[str, Any]:
        from emulibrary.core.saves import list_saves_for_platform, scan_saves

        # A caller that never asked for status (a launch's save check) still has to
        # get the typed "unavailable" answer, not an AttributeError on a catalogue
        # that was never loaded.
        if not self._load():
            raise EmuLibraryUnavailable(self._error or "EmuLibrary is unavailable")
        platform_id = self._platform_id(platform)
        if not platform_id:
            return {"platform": platform, "platform_known": False, "count": 0, "saves": []}
        env = self._env()
        extras = self._configured_save_dirs(platform_id)
        if emulator:
            spec = self._catalog.emulators.get(emulator) or self._catalog.find_emulator(emulator)
            if spec is None:
                return {"platform": platform_id, "emulator": emulator, "known": False,
                        "count": 0, "saves": []}
            result = scan_saves(
                self._catalog, platform_id, spec.id, env,
                checksum=checksum, include_missing=include_missing,
                include_locations=include_locations,
                extra_dirs=tuple(extras.get(spec.id, ())),
            )
        else:
            result = list_saves_for_platform(
                self._catalog, platform_id, env,
                checksum=checksum, include_missing=include_missing,
                include_locations=include_locations, extra_dirs=extras,
            )
        result["platform_known"] = True
        return result

    def ensure_emulator_setting(self, emulator: str, target_id: str,
                                settings: dict[str, str]) -> dict[str, Any]:
        """Make sure a few settings in an emulator's own config file have values.

        Dolphin stops a GameCube or Wii launch on a modal "NKit Warning" for NKit
        disc images unless `[Interface] SkipNKitWarning` is set, and a modal the
        user never asked for is not a launch.  The settings go through the same
        renderer a curated config uses, so the file is merged — not replaced —
        and every other key keeps its value.
        """
        from emulibrary.core import configrender

        result: dict[str, Any] = {"emulator": emulator, "target": target_id, "applied": False}
        catalog = getattr(self, "_catalog", None)
        if catalog is None:
            return result
        spec = catalog.emulators.get(emulator) or catalog.find_emulator(emulator)
        if spec is None:
            return result
        target = (getattr(spec, "config_targets", None) or {}).get(target_id)
        if target is None:
            return result
        env = self._env()
        config = {
            "id": f"runtime-{spec.id}-{target_id}",
            "slug": f"runtime-{spec.id}-{target_id}",
            "name": f"{spec.name or spec.id} — launch settings",
            "emulator": spec.id,
            "platforms": [],
            "os": {"families": [env.os.family]},
            "settings": {"files": [{"target": target_id, "settings": dict(settings)}]},
            "description": "Settings RomMArcade needs in place before it launches a game.",
            "author": "rommarcade",
        }
        try:
            applied = configrender.apply_config(config, catalog, env, dry_run=False,
                                                backup=True, force=True)
        except Exception as exc:  # noqa: BLE001 - a setting is not worth failing a launch
            self.log(f"{spec.id}: could not set {sorted(settings)} in {target_id}: {exc}")
            result["error"] = str(exc)
            return result
        result["applied"] = True
        result["detail"] = applied
        return result

    def ensure_first_run_config(self, emulator: str, platform: str | None = None) -> dict[str, Any]:
        """Give a never-configured emulator the minimum it needs to open a game.

        A fresh PCSX2 opens its Setup Wizard and shows nothing else, so Play
        reports an emulator that is running while the user sees a wizard.  When the
        emulator has no configuration file yet — or still has the wizard marked
        incomplete — apply the catalogue's first-run entry for this OS.  An
        existing, complete configuration is never touched.
        """
        from emulibrary.core import configrender

        result: dict[str, Any] = {"emulator": emulator, "applied": False}
        catalog = getattr(self, "_catalog", None)
        store = self._config_store()
        if catalog is None or store is None:
            return result
        spec = catalog.emulators.get(emulator) or catalog.find_emulator(emulator)
        if spec is None:
            return result
        env = self._env()
        try:
            entries = store.list_configs(emulator=spec.id, os_value=env.os.canonical,
                                         include_non_public=False, limit=50)["items"]
        except Exception as exc:  # noqa: BLE001 - a config lookup is not a launch blocker
            self.log(f"first-run config lookup failed for {spec.id}: {exc}")
            return result
        entry = next((row for row in entries if "first-run" in (row.get("tags") or [])), None)
        if entry is None:
            return result
        if not self._config_needs_first_run(spec, entry, env):
            return result
        config = store.get_config(entry["id"], include_non_public=False)
        config = self._with_identity_defaults(spec, config, env)
        try:
            applied = configrender.apply_config(config, catalog, env, dry_run=False,
                                                backup=True, force=True)
        except Exception as exc:  # noqa: BLE001
            self.log(f"first-run config for {spec.id} failed: {exc}")
            result["error"] = str(exc)
            return result
        result["applied"] = True
        result["detail"] = applied
        self.log(f"{spec.id}: applied the first-run configuration so it opens the game")
        return result

    def _with_identity_defaults(self, spec, config: dict[str, Any], env) -> dict[str, Any]:
        """Fill in the install identity an emulator expects before it trusts its own file.

        Dolphin mints an analytics ID on first run and, finding none, writes a fresh
        Dolphin.ini holding nothing but that ID - every setting a first-run entry
        just wrote is gone.  Supplying an ID of our own keeps the rest of the file.
        """
        if spec.id != "dolphin":
            return config
        from emulibrary.core import configrender

        targets = getattr(spec, "config_targets", None) or {}
        target = targets.get("dolphin-main") if isinstance(targets, dict) else None
        if target is None:
            return config
        resolved = configrender.resolve_target(target, spec, env) or {}
        try:
            text = open(str(resolved.get("path")), "r", encoding="utf-8", errors="replace").read()
        except OSError:
            text = ""
        if re.search(r"(?im)^\s*id\s*=", text.split("[Analytics]")[-1] if "[Analytics]" in text else ""):
            return config
        settings = dict(config.get("settings") or {})
        files = [dict(item) for item in settings.get("files") or []]
        for item in files:
            if item.get("target") != "dolphin-main":
                continue
            values = dict(item.get("settings") or {})
            analytics = dict(values.get("Analytics") or {})
            analytics.setdefault("ID", uuid.uuid4().hex)
            values["Analytics"] = analytics
            item["settings"] = values
        settings["files"] = files
        patched = dict(config)
        patched["settings"] = settings
        return patched

    def _config_needs_first_run(self, spec, entry: dict[str, Any], env) -> bool:
        """True when the emulator's config file is absent, pre-setup, or missing a key.

        A file that exists is not the same as a file that is ready: Dolphin writes
        a Dolphin.ini holding nothing but an analytics ID, and a first-run entry
        that only checked for the file would never be applied to it.
        """
        from emulibrary.core import configrender

        targets = getattr(spec, "config_targets", None) or {}
        by_id = targets if isinstance(targets, dict) else {t.id: t for t in targets}
        for item in ((entry.get("settings") or {}).get("files")) or []:
            target = by_id.get(item.get("target"))
            if target is None:
                continue
            resolved = configrender.resolve_target(target, spec, env) or {}
            path = resolved.get("path")
            if not path:
                continue
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as handle:
                    text = handle.read()
            except OSError:
                return True  # no file yet: this is a first run
            squashed = text.lower().replace(" ", "")
            if "setupwizardincomplete" in squashed and "setupwizardincomplete=false" not in squashed:
                return True
            if _config_missing_settings(text, item.get("settings") or {}):
                return True
        return False
    def repair_bios(self, platform: str, emulator: str | None = None) -> dict[str, Any]:
        """Copy BIOS files the scan found elsewhere into the folder the emulator reads.

        The library keeps firmware in one place and each emulator reads another:
        RetroArch wants it in its own `system_directory`, so a file that is
        present but in the library folder leaves the core answering "Cannot open
        BIOS file".  Copy the found file to the folder the scan reports the
        emulator uses, and never invent one that is not on this machine.
        """
        from .retroarch import parse_cfg, resolve_path

        result: dict[str, Any] = {"copied": [], "failed": [], "platform": platform}
        scan = self.bios(platform, emulator)
        targets: list[str] = []
        if emulator == "retroarch" or not emulator:
            targets = self._retroarch_config_dirs("system_directory")
        catalog = getattr(self, "_catalog", None)
        if catalog is not None:
            try:
                env = self._env()
                spec = catalog.emulators.get(emulator or "retroarch") or catalog.find_emulator(emulator or "retroarch")
                for row in (getattr(spec, "bios_dirs", None) or []) if spec is not None else []:
                    path, _missing = env.path_ctx.expand(getattr(row, "path_template", ""))
                    if path is not None and str(path) not in targets:
                        targets.append(str(path))
            except Exception as exc:  # noqa: BLE001 - a missing folder is not a failure
                self.log(f"BIOS target lookup failed for {platform}: {exc}")
        target_root = next((path for path in targets if path and os.path.isdir(path)), "")
        if not target_root:
            target_root = next((path for path in targets if path), "")
        result["target"] = target_root
        if not target_root:
            return result
        for group in scan.get("groups") or []:
            for entry in group.get("files") or []:
                found = (entry.get("found") or {}).get("path") if entry.get("found") else None
                if not found or not os.path.isfile(found):
                    continue
                # The scan's own name is a file name. An unknown-named file can
                # arrive as an absolute path, though, and joining that onto the
                # target gives back the source: take the last component.
                name = os.path.basename(str(entry.get("name") or found).replace("\\", "/"))
                destination = os.path.join(target_root, name)
                if os.path.abspath(found) == os.path.abspath(destination):
                    continue
                if os.path.exists(destination):
                    continue
                try:
                    os.makedirs(os.path.dirname(destination) or target_root, exist_ok=True)
                    shutil.copy2(found, destination)
                    result["copied"].append({"name": entry.get("name"), "from": found,
                                             "to": destination})
                except OSError as exc:
                    result["failed"].append({"name": entry.get("name"), "reason": str(exc)})
        try:
            result["status"] = self.bios(platform, emulator)
        except Exception:  # noqa: BLE001 - the copy result is the answer either way
            pass
        return result

    def platform_info(self, platform: str, emulator: str | None = None) -> dict[str, Any]:
        platform_id = self._platform_id(platform)
        if not platform_id:
            return {"platform": platform, "known": False}
        chosen, detected = self._choose_emulator(platform_id, preferred=emulator)
        info: dict[str, Any] = {
            "platform": platform_id,
            "known": True,
            "emulator": chosen,
            "emulators": detected,
            "emulator_choice": str(emulator or "") if chosen and chosen["id"] == emulator else "",
            "installed_count": sum(1 for item in detected if item["installed"]),
        }
        if chosen:
            try:
                info["bios"] = self.bios(platform_id, chosen["id"])
            except Exception as exc:  # noqa: BLE001
                info["bios"] = {"ready": False, "error": f"{type(exc).__name__}: {exc}", "groups": []}
        return info

    def configs(self, *, emulator: str | None = None, platform: str | None = None,
                device: str | None = None, q: str | None = None, limit: int = 50) -> dict[str, Any]:
        store = self._config_store()
        env = self._env()
        result = store.list_configs(
            emulator=emulator, platform=platform, os_value=env.os.canonical,
            device=device, q=q, include_non_public=False, limit=limit, sort="name",
        )
        for item in result["items"]:
            item["applicable_on_this_host"] = bool(
                item.get("device") in (None, "", env.device.device_id)
            )
        return result

    def render_config(self, id_or_slug: str, *, include_content: bool = True) -> dict[str, Any]:
        from emulibrary.core.configrender import render_config

        store = self._config_store()
        config = store.get_config(id_or_slug, include_non_public=False)
        rendered = render_config(
            config, self._catalog, self._env(),
            include_content=include_content, include_diff=True,
        )
        return {"config": config, "render": rendered}

    # -- emulator and core lifecycle --------------------------------------
    def uninstall(self, emulator: str, *, kind: str | None = None,
                  dry_run: bool = False) -> dict[str, Any]:
        """Remove a user-scoped emulator install, never a system package.

        Flatpak uninstalls use the user installation and keep app data. AppImage
        removal is restricted to RomMArcade's conventional user directories.
        Native binaries and distro packages remain package-manager owned.
        """
        if not self._load():
            raise EmuLibraryUnavailable(self._error or "EmuLibrary is unavailable")
        result = self.emulators(None)
        row = next((item for item in result.get("emulators") or []
                    if str(item.get("id")) == emulator), None)
        if row is None:
            raise _domain_error("EMULATOR_NOT_FOUND", f"unknown emulator {emulator}", status=404)
        installs = list(row.get("installs") or [])
        candidates = [item for item in installs if item.get("kind") in ("flatpak", "appimage")]
        if kind:
            candidates = [item for item in candidates if item.get("kind") == kind]
        target = candidates[0] if candidates else None
        if target is None:
            if installs:
                raise _domain_error(
                    "UNINSTALL_SYSTEM_MANAGED",
                    f"{row.get('name') or emulator} is managed by the system package manager or another installer. "
                    "RomMArcade will not remove it.",
                    status=409,
                )
            raise _domain_error("EMULATOR_NOT_INSTALLED", f"{row.get('name') or emulator} is not installed.", status=409)

        target_kind = str(target.get("kind") or "")
        app_id = str(target.get("app_id") or "")
        path = str(target.get("path") or "")
        if target_kind == "flatpak":
            if not app_id:
                raise _domain_error("UNINSTALL_UNSUPPORTED", "This Flatpak install has no app id.", status=409)
            if str(target.get("scope") or "").lower() == "system":
                raise _domain_error(
                    "UNINSTALL_SYSTEM_MANAGED",
                    "This Flatpak is installed system-wide. RomMArcade only removes user-scoped apps.",
                    status=409,
                )
            flatpak = shutil.which("flatpak")
            if not flatpak:
                raise _domain_error("FLATPAK_NOT_AVAILABLE", "flatpak is not installed.", status=409)
            command = [flatpak, "uninstall", "--user", "--noninteractive", app_id]
            action = {
                "emulator": emulator, "name": row.get("name") or emulator,
                "kind": "flatpak", "app_id": app_id, "path": None,
                "command": command, "dry_run": bool(dry_run),
                "deletes_user_data": False,
            }
            if dry_run:
                return action
            completed = subprocess.run(
                command, capture_output=True, text=True, timeout=300,
                env=dict(os.environ), check=False,
            )
            if completed.returncode != 0:
                detail = (completed.stderr or completed.stdout or "").strip()
                raise _domain_error(
                    "FLATPAK_UNINSTALL_FAILED",
                    detail[-1500:] or f"flatpak exited {completed.returncode}",
                    status=502,
                )
            action["removed"] = True
            action["output"] = (completed.stdout or "").strip()[-2000:]
            self.refresh()
            return action

        if target_kind == "appimage":
            if not path:
                raise _domain_error("UNINSTALL_UNSUPPORTED", "This AppImage install has no path.", status=409)
            image = Path(path).expanduser().resolve()
            if not image.is_file():
                raise _domain_error("EMULATOR_NOT_INSTALLED", f"AppImage is missing: {image}", status=409)
            roots = [
                (Path.home() / "Applications").resolve(),
                (Path.home() / ".local" / "bin").resolve(),
            ]
            try:
                tools_root = str(self.layout().get("tools_root") or "").strip()
                if tools_root:
                    roots.append(Path(tools_root).expanduser().resolve())
            except Exception:  # noqa: BLE001 - layout is optional for safety
                pass
            if not any(image == root or image.is_relative_to(root) for root in roots if str(root)):
                raise _domain_error(
                    "UNINSTALL_PATH_UNSAFE",
                    f"Refusing to remove an AppImage outside a user-managed directory: {image}",
                    status=409,
                )
            action = {
                "emulator": emulator, "name": row.get("name") or emulator,
                "kind": "appimage", "app_id": None, "path": str(image),
                "command": None, "dry_run": bool(dry_run),
                "deletes_user_data": False,
            }
            if dry_run:
                return action
            image.unlink()
            action["removed"] = True
            self.refresh()
            return action

        raise _domain_error("UNINSTALL_UNSUPPORTED", "This install cannot be removed from RomMArcade.", status=409)

    def cores(self, platform: str, emulator: str = "retroarch") -> dict[str, Any]:
        """Return libretro core inventory and the preferred cores for a platform."""
        if not self._load():
            raise EmuLibraryUnavailable(self._error or "EmuLibrary is unavailable")
        from emulibrary.core.detect import detect_emulator
        from emulibrary.core.launch import _available_cores, _expand, load_specs

        platform_id = self._platform_id(platform) or platform
        spec = self._catalog.emulators.get(emulator) or self._catalog.find_emulator(emulator)
        if spec is None:
            return {"platform": platform_id, "emulator": emulator, "supported": False,
                    "reason": "EMULATOR_NOT_FOUND", "installed": [], "preferred": [], "missing": []}
        env = self._env()
        launch = load_specs(self._catalog, family=env.os.family or "linux").get(spec.id)
        if launch is None or not launch.core_required:
            return {"platform": platform_id, "emulator": spec.id, "supported": False,
                    "reason": "NO_CORE_CONTRACT", "installed": [], "preferred": [], "missing": []}
        detected = detect_emulator(self._catalog, spec, env)
        app_id = next((item.get("app_id") for item in detected.installs
                       if item.get("kind") == "flatpak" and item.get("app_id")), None)
        dirs: list[str] = []
        for template in launch.core_dirs:
            resolved = _expand(env, template, app_id)
            if resolved is not None:
                dirs.append(str(resolved))
        installed = [
            {
                "name": name,
                "path": str(path),
                "size_bytes": path.stat().st_size if path.is_file() else None,
            }
            for name, path in _available_cores(env, launch, app_id)
        ]
        preferred = list(launch.platform_cores.get(platform_id, []))
        present = {item["name"] for item in installed}
        missing = [name for name in preferred if name not in present]
        chosen = next((name for name in preferred if name in present), None)
        return {
            "platform": platform_id, "emulator": spec.id, "supported": True,
            "core_required": True, "core_dirs": dirs, "installed": installed,
            "preferred": preferred, "missing": missing, "platform_core": chosen,
            "can_install": env.os.family in ("linux", "windows"),
            "install_note": "Install downloads a core from the Libretro buildbot."
                            if env.os.family in ("linux", "windows")
                            else "Core installation is not implemented for this OS; use RetroArch's online updater.",
        }

    def _core_from_stable_bundle(self, core: str, filename: str, target_dir: Path,
                                 tree: str, env: Any) -> str:
        """Install a core from the bundle published for the installed RetroArch."""
        catalog = getattr(self, "_catalog", None)
        spec = catalog.emulators.get("retroarch") if catalog is not None else None
        binary = ""
        if spec is not None:
            for template in (getattr(spec, "binaries_windows", None) or []):
                resolved, _missing = env.path_ctx.expand(template)
                if resolved is not None and Path(str(resolved)).is_file():
                    binary = str(resolved)
                    break
        version = retroarch_binary_version(binary)
        if not version:
            self.log(f"{core}: RetroArch version unknown; using the nightly core")
            return ""
        cache_root = Path(str(getattr(env.path_ctx, "cache_home", target_dir))) / "rommarcade" / CORE_BUNDLE_DIR
        try:
            cache_root.mkdir(parents=True, exist_ok=True)
        except OSError:
            return ""
        bundle = cache_root / f"RetroArch_cores-{version}.7z"
        if not bundle.is_file() or bundle.stat().st_size < 1024 * 1024:
            url = STABLE_CORE_BUNDLE.format(version=version, tree=tree)
            try:
                request = urllib.request.Request(url, headers={"User-Agent": "RomMArcade/EmuLibrary"})
                with urllib.request.urlopen(request, timeout=600, context=tls.verified_context()) as response, open(bundle, "wb") as handle:
                    while True:
                        chunk = response.read(1024 * 1024)
                        if not chunk:
                            break
                        handle.write(chunk)
            except Exception as exc:  # noqa: BLE001 - the nightly path is the fallback
                self.log(f"{core}: no core bundle for RetroArch {version} ({exc})")
                try:
                    if bundle.exists():
                        bundle.unlink()
                except OSError:
                    pass
                return ""
        installed = extract_core_from_bundle(bundle, filename, target_dir)
        if installed:
            self.log(f"{core}: installed from the RetroArch {version} core bundle")
        return installed

    def install_core(self, platform: str, core: str, emulator: str = "retroarch",
                     *, allow_download: bool = False, force: bool = False) -> dict[str, Any]:
        if not allow_download:
            raise _domain_error(
                "CORE_DOWNLOAD_NOT_ALLOWED",
                "Core installation downloads a binary from the Libretro buildbot; confirm the download first.",
                status=409,
            )
        if not re.fullmatch(r"[A-Za-z0-9_.+-]{1,64}", core or ""):
            raise _domain_error("CORE_NAME_INVALID", "Invalid core name.", status=400)
        info = self.cores(platform, emulator)
        if not info.get("supported"):
            raise _domain_error("CORE_NOT_SUPPORTED", info.get("reason") or "This emulator has no core contract.", status=409)
        if not force and any(item["name"] == core for item in info.get("installed") or []):
            raise _domain_error("CORE_ALREADY_INSTALLED", f"{core} is already installed.", status=409)
        if core not in (info.get("preferred") or []):
            raise _domain_error("CORE_NOT_PREFERRED", f"{core} is not a preferred core for this platform.", status=400)
        if not info.get("can_install"):
            raise _domain_error("CORE_INSTALL_UNSUPPORTED", info.get("install_note") or "Core install is unsupported on this OS.", status=409)
        dirs = [Path(item) for item in info.get("core_dirs") or []]
        target_dir = next((item for item in dirs if item.is_dir()), None)
        if target_dir is None:
            if not dirs:
                raise _domain_error("CORE_DIRECTORY_MISSING", "No RetroArch core directory was found.", status=409)
            target_dir = dirs[0]
            target_dir.mkdir(parents=True, exist_ok=True)
        env = self._env()
        family = env.os.family or "linux"
        suffix = "_libretro.dll" if family == "windows" else "_libretro.so"
        filename = f"{core}{suffix}"
        if env.os.arch in ("x86_64", "amd64", "AMD64"):
            arch = "x86_64"
        elif env.os.arch in ("aarch64", "arm64"):
            arch = "aarch64"
        else:
            raise _domain_error("CORE_ARCH_UNSUPPORTED", f"Core downloads are not available for {env.os.arch}.", status=409)
        if family == "windows":
            # The buildbot's Windows tree is keyed by architecture only; the
            # aarch64 build lives under arm64/.
            tree = "x86_64" if arch == "x86_64" else "arm64"
            bundled = self._core_from_stable_bundle(core, filename, target_dir, tree, env)
            if bundled:
                self.refresh()
                return {"platform": info.get("platform"), "emulator": info.get("emulator"),
                        "core": core, "path": bundled, "channel": "stable-bundle"}
            url = f"https://buildbot.libretro.com/nightly/windows/{tree}/latest/{core}{suffix}.zip"
        else:
            url = f"https://buildbot.libretro.com/nightly/linux/{arch}/latest/{core}{suffix}.zip"
        request = urllib.request.Request(url, headers={"User-Agent": "RomMArcade/EmuLibrary"})
        try:
            with urllib.request.urlopen(request, timeout=60, context=tls.verified_context()) as response:
                payload = response.read(64 * 1024 * 1024 + 1)
        except Exception as exc:  # noqa: BLE001
            raise _domain_error("CORE_DOWNLOAD_FAILED", f"Could not download {core}: {exc}", status=502) from exc
        if len(payload) > 64 * 1024 * 1024:
            raise _domain_error("CORE_DOWNLOAD_TOO_LARGE", "The core archive is larger than 64 MiB.", status=413)
        try:
            with zipfile.ZipFile(io.BytesIO(payload)) as archive:
                names = [name for name in archive.namelist() if name.rsplit("/", 1)[-1] == filename]
                if not names:
                    raise _domain_error("CORE_ARCHIVE_INVALID", f"The archive does not contain {filename}.", status=502)
                data = archive.read(names[0])
        except zipfile.BadZipFile as exc:
            raise _domain_error("CORE_ARCHIVE_INVALID", f"{core} was not a valid zip archive.", status=502) from exc
        target = target_dir / filename
        temp = target.with_name(f".{filename}.tmp-{os.getpid()}")
        try:
            with open(temp, "wb") as handle:
                handle.write(data)
            os.chmod(temp, 0o644)
            os.replace(temp, target)
        finally:
            try:
                if temp.exists():
                    temp.unlink()
            except OSError:
                pass
        self.refresh()
        return {"platform": info.get("platform"), "emulator": info.get("emulator"), "core": core,
                "path": str(target), "size_bytes": len(data), "source": url, "installed": True}

    def uninstall_core(self, platform: str, core: str, emulator: str = "retroarch") -> dict[str, Any]:
        info = self.cores(platform, emulator)
        item = next((entry for entry in info.get("installed") or [] if entry["name"] == core), None)
        if item is None:
            raise _domain_error("CORE_NOT_INSTALLED", f"{core} is not installed.", status=404)
        path = Path(item["path"]).resolve()
        roots = [Path(value).resolve() for value in info.get("core_dirs") or []]
        if not any(path == root or path.is_relative_to(root) for root in roots):
            raise _domain_error("CORE_PATH_UNSAFE", "Refusing to remove a file outside the core directories.", status=409)
        path.unlink()
        self.refresh()
        return {"platform": info.get("platform"), "emulator": info.get("emulator"),
                "core": core, "path": str(path), "removed": True}

    # -- install jobs -----------------------------------------------------
    def install(self, emulator: str, *, method: str | None = None, dry_run: bool = True,
                scope: str | None = None, allow_sudo: bool = False) -> dict[str, Any]:
        from emulibrary.core.installs import resolve_plan
        from emulibrary.core.errors import EmuError

        spec = self._catalog.emulators.get(emulator)
        if spec is None:
            raise EmuError("EMULATOR_NOT_FOUND", f"unknown emulator {emulator}", http_status=404)
        env = self._env()
        plan = resolve_plan(
            self._catalog, spec, env, method_id=method, scope=scope,
            allow_sudo=bool(allow_sudo),
        )
        job = self._jobs_manager().create(
            spec, plan, env, dry_run=dry_run, on_success=lambda _job: self.refresh()
        )
        return job

    def update_appimage(self, emulator: str, *, path: str, url: str, sha256: str,
                        version: str = "", dry_run: bool = False) -> dict[str, Any]:
        """Update one user-scoped AppImage install from its own release asset.

        EmuLibrary already knows how to fetch and verify an AppImage: the same
        executor that installs one also replaces one, writing a `.part` file,
        checking the published SHA-256 and renaming it into place.  This method
        only builds that plan against a file the inventory says is installed, so
        nothing outside the app's own emulator directory can be replaced.
        """
        if not self._load():
            raise EmuLibraryUnavailable(self._error or "EmuLibrary is unavailable")
        spec = self._catalog.emulators.get(emulator) or self._catalog.find_emulator(emulator)
        if spec is None:
            raise _domain_error("EMULATOR_NOT_FOUND", f"unknown emulator {emulator}", status=404)
        target = Path(str(path or "")).expanduser()
        digest = str(sha256 or "").strip().lower()
        source = str(url or "").strip()
        if not source.startswith(("https://", "http://")):
            raise _domain_error("UPDATE_ASSET_MISSING", "This release has no downloadable AppImage.", status=409)
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise _domain_error(
                "UPDATE_UNVERIFIABLE",
                "The release does not publish a SHA-256 for this AppImage, so it will not be downloaded.",
                status=409,
            )
        if not target.is_absolute() or not target.is_file():
            raise _domain_error("EMULATOR_NOT_INSTALLED", f"{target} is not an installed file.", status=409)
        installed = [item for item in (self._detect(spec).get("installs") or [])
                     if item.get("kind") == "appimage" and Path(str(item.get("path") or "")) == target]
        if not installed:
            raise _domain_error(
                "UPDATE_NOT_OWNED",
                f"{target} is not an AppImage install EmuLibrary manages for {spec.name}.",
                status=409,
            )
        from emulibrary.core.installs import InstallPlan

        plan = InstallPlan(
            emulator=spec.id,
            method_id="appimage-update",
            method_type="appimage",
            scope="user",
            applicable=True,
            reason=None,
            already_installed=False,   # this job replaces the file; it is not a no-op
            steps=[],
            provider_data={
                "url": source,
                "sha256": digest,
                "destination": str(target),
            },
            notes=[f"Replaces {target} with {version or 'the latest release'} from the emulator's own channel."],
        )
        return self._jobs_manager().create(
            spec, plan, self._env(), dry_run=dry_run,
            on_success=lambda _job: self.refresh(),
        )

    def update_flatpak(self, emulator: str, app_id: str, *, dry_run: bool = False) -> dict[str, Any]:
        """Update one user-scoped Flatpak app through the library's job runner.

        The job streams `flatpak update` exactly as an install streams
        `flatpak install`, so the UI's progress and cancel paths work unchanged.
        EmuLibrary's lifecycle rule still holds: only a user-scoped app the user
        installed may be changed from here.
        """
        if not self._load():
            raise EmuLibraryUnavailable(self._error or "EmuLibrary is unavailable")
        spec = self._catalog.emulators.get(emulator) or self._catalog.find_emulator(emulator)
        if spec is None:
            raise _domain_error("EMULATOR_NOT_FOUND", f"unknown emulator {emulator}", status=404)
        app = str(app_id or "").strip()
        if not app:
            raise _domain_error("FLATPAK_APP_ID_MISSING", "This install has no Flatpak app id.", status=409)
        installs = [item for item in (self._detect(spec).get("installs") or [])
                    if item.get("kind") == "flatpak" and item.get("app_id") == app]
        if not installs:
            raise _domain_error("EMULATOR_NOT_INSTALLED", f"{spec.name} is not installed as {app}.", status=409)
        if str(installs[0].get("scope") or "").lower() == "system":
            raise _domain_error(
                "UPDATE_SYSTEM_MANAGED",
                "This Flatpak is installed system-wide. Update it from your package manager.",
                status=409,
            )
        flatpak = shutil.which("flatpak")
        if not flatpak:
            raise _domain_error("FLATPAK_NOT_AVAILABLE", "flatpak is not installed.", status=409)
        from emulibrary.core.installs import InstallPlan, InstallStep

        plan = InstallPlan(
            emulator=spec.id,
            method_id="flatpak-update",
            method_type="flatpak",
            scope="user",
            applicable=True,
            reason=None,
            already_installed=False,
            steps=[
                InstallStep(
                    "update", "installing", f"Update {spec.name} from Flathub",
                    [flatpak, "update", "--user", "--noninteractive", app],
                    timeout=3600,
                ),
                InstallStep(
                    "verify", "verifying", f"Verify {spec.name}",
                    [flatpak, "info", app], timeout=120,
                ),
            ],
            provider_data={"app_id": app},
        )
        return self._jobs_manager().create(
            spec, plan, self._env(), dry_run=dry_run,
            on_success=lambda _job: self.refresh(),
        )


    def update_winget(self, emulator: str, package_id: str, *, dry_run: bool = False) -> dict[str, Any]:
        """Update one winget-managed emulator through the library's job runner.

        `winget upgrade` streams exactly like an install, so progress and cancel
        work unchanged.  The verify step reads `winget list` afterwards because a
        winget exit code alone does not say which version is on the disk now.
        """
        if not self._load():
            raise EmuLibraryUnavailable(self._error or "EmuLibrary is unavailable")
        spec = self._catalog.emulators.get(emulator) or self._catalog.find_emulator(emulator)
        if spec is None:
            raise _domain_error("EMULATOR_NOT_FOUND", f"unknown emulator {emulator}", status=404)
        package = str(package_id or "").strip()
        if not package:
            raise _domain_error("WINGET_PACKAGE_ID_MISSING", "This install has no winget package id.", status=409)
        winget = shutil.which("winget")
        if not winget:
            raise _domain_error("WINGET_NOT_AVAILABLE", "winget is not installed.", status=409)
        from emulibrary.core.installs import InstallPlan, InstallStep

        plan = InstallPlan(
            emulator=spec.id,
            method_id="winget-update",
            method_type="winget",
            scope="user",
            applicable=True,
            reason=None,
            already_installed=False,
            steps=[
                InstallStep(
                    "update", "installing", f"Update {spec.name} with winget",
                    [winget, "upgrade", "--id", package, "--exact", "--silent",
                     "--accept-package-agreements", "--accept-source-agreements",
                     "--disable-interactivity"],
                    timeout=3600,
                ),
                InstallStep(
                    "verify", "verifying", f"Verify {package}",
                    [winget, "list", "--id", package, "--exact",
                     "--accept-source-agreements", "--disable-interactivity"],
                    timeout=180,
                ),
            ],
            provider_data={"package_id": package},
        )
        return self._jobs_manager().create(
            spec, plan, self._env(), dry_run=dry_run,
            on_success=lambda _job: self.refresh(),
        )

    # -- RetroAchievements ---------------------------------------------------
    # Each emulator keeps the account in its own settings file; EmuLibrary owns
    # the key names, the path and the merge.  The app only decides which emulator
    # to sign in and remembers the account so a new emulator can inherit it.
    def _cheevos(self):
        if not self._load():
            raise EmuLibraryUnavailable(self._error or "EmuLibrary is unavailable")
        from emulibrary.core.cheevos import Cheevos

        return Cheevos(
            self._catalog, self._env(),
            backups_root=self._state_dir / "backups",
        )

    def cheevos_accounts(self) -> dict[str, Any]:
        return self._cheevos().accounts()

    def cheevos_connect(self, username: str, password: str) -> dict[str, Any]:
        """Exchange a password for a Connect API login token; writes nothing."""
        return self._cheevos().connect(username, password)

    def cheevos_verify(self, username: str, token: str) -> dict[str, Any]:
        """Validate a saved login token and return a fresh one; writes nothing."""
        return self._cheevos().verify(username, token)

    def cheevos_login(self, emulator: str, username: str, token: str, *,
                      hardcore: bool | None = None, dry_run: bool = False,
                      verify: bool = False) -> dict[str, Any]:
        return self._cheevos().login(
            emulator, username, token, hardcore=hardcore,
            dry_run=dry_run, verify=verify,
        )

    def cheevos_login_all(self, username: str, token: str, *,
                          hardcore: bool | None = None, dry_run: bool = False,
                          verify: bool = False) -> dict[str, Any]:
        return self._cheevos().login_all(
            username, token, hardcore=hardcore, dry_run=dry_run, verify=verify,
        )

    def cheevos_logout(self, emulator: str, *, dry_run: bool = False) -> dict[str, Any]:
        return self._cheevos().logout(emulator, dry_run=dry_run)

    def job(self, job_id: str) -> dict[str, Any]:
        return self._jobs_manager().get(job_id).to_dict()

    def jobs(self, limit: int = 25) -> dict[str, Any]:
        return self._jobs_manager().list(limit=limit)