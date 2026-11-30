"""Optional EmuLibrary adapter for RomMArcade.

EmuLibrary is the API-first emulator/BIOS/save/config manager.  This module
keeps it optional: RomMArcade must still start on a machine that has never
heard of it, and the EmuDeck integration remains the fallback.  The adapter
uses the library's core API in-process so a desktop install has one service
and one shutdown path.

Nothing here writes to an emulator's tree.  The adapter detects and reads by
default; installation is an explicit job created by the API route.
"""

from __future__ import annotations

import importlib
import os
import sys
import threading
from pathlib import Path
from typing import Any, Callable

from .config import data_dir as romm_data_dir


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

    # -- lifecycle --------------------------------------------------------
    def _emulation_root(self) -> str | None:
        cfg = self.config.get() if self.config else {}
        raw = str(((cfg.get("emudeck") or {}).get("root")) or "").strip()
        return raw or None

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
                    home=Path.home(), emulation_root=self._emulation_root(),
                    layout_config=self._settings.layout,
                )
                self._settings._emudeck_layout = self._path_ctx.emudeck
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
            from .native_emulibrary import NativeLibrary, find_library

            path = find_library()
            if path is None:
                return
            config = {
                "home": str(Path.home()),
                "data_dir": str(data_root),
                "emulation_root": self._emulation_root() or "",
                "config_file": str(Path.home() / ".config" / "emulibrary" / "config.json"),
                "state_dir": str(self._state_dir),
            }
            native = NativeLibrary(path=path, config=config)
            with self._lock:
                old, self._native = self._native, native
                if old is not None:
                    old.close()
            self.log(f"EmuLibrary native core {native.version} ready ({path})")
        except Exception as exc:  # noqa: BLE001 - native acceleration is optional
            self._native_error = f"{type(exc).__name__}: {exc}"
            self.log(f"EmuLibrary native core unavailable: {self._native_error}")

    def _native_call(self, method: str, payload: dict[str, Any] | None = None):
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
            names = {platform.id.lower(), (platform.emudeck_dir or "").lower(),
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
            "emudeck": status.emudeck,
            "install_methods": status.methods,
        }

    def _emulators_for(self, platform_id: str | None) -> list[Any]:
        if platform_id:
            return self._catalog.emulators_for_platform(platform_id)
        return list(self._catalog.emulators.values())

    def _choose_emulator(self, platform_id: str) -> tuple[Any | None, list[dict[str, Any]]]:
        detected = [self._detect(emulator) for emulator in self._emulators_for(platform_id)]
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
                for entry in group.get("files") or []:
                    name = str(entry.get("name") or "")
                    state = str(entry.get("status") or "missing")
                    found = entry.get("found") or {}
                    present = state in ("valid", "present_unverified")
                    if entry.get("required"):
                        required.append(name)
                        if not present:
                            missing.append(name)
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

    def platform_id(self, value: str | None) -> str | None:
        return self._platform_id(value)

    def platform_mapping(self, value: str) -> dict[str, Any] | None:
        """Resolve one RomM platform to an EmuLibrary layout row with a cached BIOS summary."""
        if not self._load():
            raise EmuLibraryUnavailable(self._error or "EmuLibrary is unavailable")
        if self._native is not None:
            try:
                return self._native_call("platform_mapping", {"platform": value})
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
        chosen, detected = self._choose_emulator(platform_id)
        folder = platform_folder(platform, layout["naming"])
        path = Path(layout["roms_root"]) / folder
        bios = self._bios_fields(
            platform_id, chosen["id"] if chosen else None, layout["bios_root"],
        )
        return {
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
            "core": "",
            "source": "emulibrary",
            **bios,
            "bios_folder": layout["bios_root"],
            "storage_status": [],
            "storage_missing": [],
            "storage_folder": "",
            "emulator": chosen,
            "emulators": detected,
            "installed_count": sum(1 for item in detected if item["installed"]),
            "layout": layout,
        }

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
                return self._native_call("layout.set", {**payload, "create": bool(create)})
            except Exception as exc:  # noqa: BLE001
                self.log(f"native layout update failed: {exc}")
        from emulibrary.core.layout import layout_summary, write_config

        settings = self._settings
        if settings is None:  # pragma: no cover - _load() guarantees this
            raise EmuLibraryUnavailable(self._error or "EmuLibrary is unavailable")
        layout = write_config(settings, payload, create=create)
        self._path_ctx = self._path_ctx.__class__.create(
            home=Path(settings.home), emulation_root=self._emulation_root(),
            layout_config=settings.layout,
        )
        settings._emudeck_layout = self._path_ctx.emudeck
        self._env_cache.path_ctx = self._path_ctx
        self._env_cache._value = None
        self._env_cache._at = 0.0
        self._cache.clear()
        self._bios_cache.clear()
        return layout_summary(layout, list(self._catalog.platforms.values()))

    def launch_plan(self, platform: str, rom_path: str,
                    emulator: str | None = None, core: str | None = None) -> dict[str, Any]:
        if self._native is not None:
            try:
                payload = {"platform": platform, "rom_path": rom_path}
                if emulator:
                    payload["emulator"] = emulator
                if core:
                    payload["core"] = core
                return self._native_call("launch_plan", payload)
            except Exception as exc:  # noqa: BLE001
                self.log(f"native launch plan failed: {exc}")
        from emulibrary.core.launch import build_launch_plan

        return build_launch_plan(
            self._catalog, self._env(), self._platform_id(platform) or platform,
            emulator, rom_path, core=core,
        )

    def status(self) -> dict[str, Any]:
        if self._native is not None:
            try:
                return self._native_call("status")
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
                "emudeck": env.path_ctx.emudeck.to_dict(),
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
                return self._native_call("emulators", {"platform": platform or ""})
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
        result = scan_bios(self._catalog, platform_id, env, emulator_id=emulator_id)
        result["platform_known"] = True
        return result

    def saves(self, platform: str, emulator: str | None = None, *, checksum: bool = False,
              include_missing: bool = False) -> dict[str, Any]:
        from emulibrary.core.saves import list_saves_for_platform, scan_saves

        platform_id = self._platform_id(platform)
        if not platform_id:
            return {"platform": platform, "platform_known": False, "count": 0, "saves": []}
        env = self._env()
        if emulator:
            spec = self._catalog.emulators.get(emulator) or self._catalog.find_emulator(emulator)
            if spec is None:
                return {"platform": platform_id, "emulator": emulator, "known": False,
                        "count": 0, "saves": []}
            result = scan_saves(
                self._catalog, platform_id, spec.id, env,
                checksum=checksum, include_missing=include_missing,
            )
        else:
            result = list_saves_for_platform(
                self._catalog, platform_id, env,
                checksum=checksum, include_missing=include_missing,
            )
        result["platform_known"] = True
        return result

    def platform_info(self, platform: str) -> dict[str, Any]:
        platform_id = self._platform_id(platform)
        if not platform_id:
            return {"platform": platform, "known": False}
        chosen, detected = self._choose_emulator(platform_id)
        info: dict[str, Any] = {
            "platform": platform_id,
            "known": True,
            "emulator": chosen,
            "emulators": detected,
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

    def job(self, job_id: str) -> dict[str, Any]:
        return self._jobs_manager().get(job_id).to_dict()

    def jobs(self, limit: int = 25) -> dict[str, Any]:
        return self._jobs_manager().list(limit=limit)
