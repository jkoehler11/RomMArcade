#!/usr/bin/env python3
"""OS-level platform/emulator setup sweep for RomMArcade.

Runs on the machine under test, talks to the running app's local API only,
and writes one JSON file. Stdlib only so it works on Linux and Windows.

    python probe.py <label> <out.json>

Checks, per real RomM platform (from /api/platforms):
  * which emulators the library lists, their install state, install methods
    with applicable/available/reason (i.e. "can this be installed on this OS"),
  * BIOS rows: ready flag and every search dir with exists,
  * RetroArch cores: preferred/required core, installed, can_install,
  * saves: count and the save locations the library reports.

Then one install dry-run per emulator (does a plan exist for this OS?) and one
core dry-run per platform that needs a RetroArch core.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE = os.environ.get("RC_BASE", "http://127.0.0.1:8790")


def call(path, method="GET", body=None, timeout=120):
    url = BASE + path
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"} if data else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "replace")
            return r.status, (json.loads(raw) if raw.strip() else {})
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            payload = json.loads(raw)
        except Exception:
            payload = {"raw": raw[:800]}
        return e.code, payload
    except Exception as e:  # noqa: BLE001
        return 0, {"error": f"{type(e).__name__}: {e}"}


def slim_methods(methods):
    out = []
    for m in methods or []:
        out.append({
            "id": m.get("id"),
            "type": m.get("type"),
            "applicable": m.get("applicable"),
            "available": m.get("available"),
            "reason": m.get("reason"),
            "requires_root": m.get("requires_root"),
            "runtime_support": m.get("runtime_support"),
            "package": m.get("package"),
            "app_id": m.get("app_id"),
            "remote": m.get("remote"),
        })
    return out


def main():
    label = sys.argv[1] if len(sys.argv) > 1 else "unknown"
    out_path = sys.argv[2] if len(sys.argv) > 2 else f"sweep-{label}.json"
    result = {
        "label": label,
        "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "base": BASE,
        "errors": [],
    }

    code, status = call("/api/status")
    result["status_code"] = code
    result["status"] = status
    if code != 200:
        result["errors"].append(f"/api/status -> {code}")
        write(out_path, result)
        return 1

    code, emu = call("/api/emulation")
    result["emulation_code"] = code
    result["emulation"] = emu

    code, layout = call("/api/emulation/layout")
    result["layout"] = layout

    code, plats = call("/api/platforms")
    result["platforms_code"] = code
    platforms = plats.get("platforms") if isinstance(plats, dict) else plats
    if not isinstance(platforms, list):
        platforms = []
    result["platforms"] = platforms

    code, emus = call("/api/emulation/emulators")
    emu_list = emus.get("emulators") if isinstance(emus, dict) else []
    result["emulators_code"] = code
    result["emulators"] = []
    for e in emu_list or []:
        result["emulators"].append({
            "id": e.get("id"),
            "name": e.get("name"),
            "kind": e.get("kind"),
            "installed": e.get("installed"),
            "install_state": e.get("install_state"),
            "preferred_variant": e.get("preferred_variant"),
            "installs": [{k: i.get(k) for k in ("variant", "kind", "app_id", "version", "scope", "path")}
                         for i in e.get("installs") or []],
            "install_methods": slim_methods(e.get("install_methods")),
            "platform_count": len(e.get("platforms") or []),
        })

    seen = set()
    rows = []
    for p in platforms:
        slug = p.get("slug") or p.get("id")
        if not slug or slug in seen:
            continue
        seen.add(slug)
        row = {"slug": slug, "name": p.get("name"), "fs_slug": p.get("fs_slug"), "rom_count": p.get("rom_count")}

        c, pr = call(f"/api/emulation/platform/{slug}")
        row["platform_code"] = c
        if c == 200:
            row["known"] = pr.get("known")
            row["emulator_choice"] = pr.get("emulator_choice")
            row["installed_count"] = pr.get("installed_count")
            row["platform_emulators"] = []
            for e in pr.get("emulators") or []:
                row["platform_emulators"].append({
                    "id": e.get("id"),
                    "installed": e.get("installed"),
                    "install_state": e.get("install_state"),
                    "preferred_variant": e.get("preferred_variant"),
                    "install_methods": slim_methods(e.get("install_methods")),
                })
            bios = pr.get("bios") or {}
            row["bios"] = {
                "ready": bios.get("ready"),
                "summary": bios.get("summary"),
                "missing": bios.get("missing"),
                "search_dirs": [{"path": d.get("path"), "exists": d.get("exists"), "source": d.get("source"),
                                 "file_count": d.get("file_count")} for d in bios.get("search_dirs") or []],
            }
        else:
            row["platform_error"] = pr

        c, cores = call(f"/api/emulation/cores?platform={slug}")
        row["cores_code"] = c
        if c == 200:
            row["cores"] = {
                "supported": cores.get("supported"),
                "core_required": cores.get("core_required"),
                "platform_core": cores.get("platform_core"),
                "preferred": cores.get("preferred"),
                "missing": cores.get("missing"),
                "can_install": cores.get("can_install"),
                "core_dirs": cores.get("core_dirs"),
                "installed_count": len(cores.get("installed") or []),
            }
        else:
            row["cores"] = {"error": cores}

        c, saves = call(f"/api/emulation/saves?platform={slug}")
        row["saves_code"] = c
        if c == 200:
            row["saves"] = {
                "count": saves.get("count"),
                "locations": saves.get("locations"),
                "items": [{"path": s.get("path"), "kind": s.get("kind"), "location_id": s.get("location_id")}
                          for s in (saves.get("saves") or [])[:5]],
            }
        else:
            row["saves"] = {"error": saves}

        rows.append(row)
        print(f"  platform {slug}: {c} emus={len(row.get('platform_emulators') or [])} bios_ready={row.get('bios', {}).get('ready')} saves={row.get('saves', {}).get('count')}")

    result["rows"] = rows

    print("install dry-runs")
    result["install_plans"] = []
    for e in result["emulators"]:
        c, plan = call("/api/emulation/install", "POST", {"emulator": e["id"], "dry_run": True})
        entry = {"emulator": e["id"], "code": c}
        if c in (200, 202):
            job = plan.get("job") or {}
            entry.update({
                "state": job.get("state"),
                "method": job.get("method"),
                "command": job.get("command"),
                "phases": job.get("phases"),
                "message": job.get("message"),
                "error": job.get("error"),
            })
        else:
            entry["error"] = plan
        result["install_plans"].append(entry)
        print(f"  {e['id']}: {c} {entry.get('state')} {entry.get('method') or ''} {str(entry.get('error') or '')[:120]}")

    print("core dry-runs")
    result["core_plans"] = []
    for row in rows:
        core = (row.get("cores") or {}).get("platform_core")
        if not core or row.get("cores_code") != 200:
            continue
        c, plan = call("/api/emulation/cores/install", "POST",
                       {"platform": row["slug"], "core": core, "dry_run": True})
        entry = {"platform": row["slug"], "core": core, "code": c}
        if c == 200:
            entry.update({k: plan.get(k) for k in ("state", "method", "command", "url", "message", "error", "installed")})
        else:
            entry["error"] = plan
        result["core_plans"].append(entry)
        print(f"  {row['slug']} core {core}: {c} {str(entry.get('state') or entry.get('error'))[:100]}")

    result["finished"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    write(out_path, result)
    print(f"wrote {out_path}")
    return 0


def write(path, data):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1, sort_keys=False)


if __name__ == "__main__":
    sys.exit(main())
