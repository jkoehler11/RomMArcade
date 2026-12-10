#!/usr/bin/env python3
"""Read what each installed emulator on Linux actually uses for saves, states,
BIOS/system files and cores, and print it as JSON.

Ground truth only: this reads the emulators' own config files, not the library.
"""
import configparser
import json
import os
import re
import subprocess

H = os.path.expanduser("~")


def rd(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except Exception:
        return None


def cfg_keys(path, section, keys):
    text = rd(path)
    if text is None:
        return None
    out = {}
    cur = None
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            cur = s[1:-1]
            continue
        if cur != section or "=" not in s:
            continue
        k, v = s.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"')
        if not keys or k in keys:
            out[k] = v
    return out


def flatpak_ini(path, section, keys):
    return cfg_keys(path, section, keys)


res = {"home": H, "emulators": {}}

# RetroArch (flatpak + native)
ra_cfg = f"{H}/.var/app/org.libretro.RetroArch/config/retroarch/retroarch.cfg"
ra = {"config": ra_cfg, "exists": os.path.exists(ra_cfg)}
text = rd(ra_cfg) or ""
keep = ("savefile_directory", "savestate_directory", "system_directory", "libretro_directory",
        "libretro_info_path", "core_updater_buildbot_url", "core_updater_buildbot_cores_url",
        "video_driver", "menu_driver", "config_save_on_exit", "rgui_browser_directory",
        "screenshot_directory", "playlist_directory", "thumbnails_directory")
ra["keys"] = {k: (re.search(rf'^{k}\s*=\s*"([^"]*)"', text, re.M).group(1)
                  if re.search(rf'^{k}\s*=\s*"([^"]*)"', text, re.M) else None) for k in keep}
cores_dir = ra["keys"].get("libretro_directory") or ""
installed = sorted(f for f in os.listdir(cores_dir) if f.endswith("_libretro.so")) if os.path.isdir(cores_dir) else []
ra["cores_installed"] = len(installed)
ra["cores_sample"] = installed[:8]
ra["cores_dir_exists"] = os.path.isdir(cores_dir)
# where files really are
for label, p in (("cfg_dir", os.path.dirname(ra_cfg)),):
    ra[label] = p
ra["savefiles_in_cfg_dir"] = []
d = os.path.join(os.path.dirname(ra_cfg), "saves")
if os.path.isdir(d):
    ra["savefiles_in_cfg_dir"] = sorted(os.listdir(d))[:10]
ra["states_in_cfg_dir"] = []
d = os.path.join(os.path.dirname(ra_cfg), "states")
if os.path.isdir(d):
    ra["states_in_cfg_dir"] = sorted(os.listdir(d))[:10]
res["emulators"]["retroarch"] = ra

# Dolphin (flatpak)
dp = f"{H}/.var/app/org.DolphinEmu.dolphin-emu/config/dolphin-emu/Dolphin.ini"
res["emulators"]["dolphin"] = {
    "config": dp, "exists": os.path.exists(dp),
    "keys": cfg_keys(dp, "Core", {"StateSavePath", "SlotA", "SlotB", "SerialPort1"}) or {},
    "general": cfg_keys(dp, "General", {"ISOPath0", "ISOPath1", "ISOPath2", "ISOPath3", "ISOPaths", "RecursiveISOPaths", "WirelessSDCard"}) or {},
    "dirs": {p: os.path.isdir(f"{H}/.var/app/org.DolphinEmu.dolphin-emu/data/dolphin-emu/{p}")
             for p in ("GC", "StateSaves", "Wii", "ScreenShots", "Load")},
}

# PCSX2 (AppImage -> native config)
pcsx2 = f"{H}/.config/PCSX2/inis/PCSX2.ini"
res["emulators"]["pcsx2"] = {
    "config": pcsx2, "exists": os.path.exists(pcsx2),
    "folders": cfg_keys(pcsx2, "Folders", None) or {},
}

# DuckStation
duck = f"{H}/.local/share/duckstation/settings.ini"
res["emulators"]["duckstation"] = {
    "config": duck, "exists": os.path.exists(duck),
    "keys": {k: v for k, v in (cfg_keys(duck, "Main", None) or {}).items()
             if any(t in k.lower() for t in ("path", "directory", "bios", "memory", "state"))},
}

# PPSSPP
pp = f"{H}/.var/app/org.ppsspp.PPSSPP/config/ppsspp/PSP/SYSTEM/ppsspp.ini"
res["emulators"]["ppsspp"] = {
    "config": pp, "exists": os.path.exists(pp),
    "keys": cfg_keys(pp, "General", {"SaveDataPath", "MemStickPath", "CurrentDirectory", "SaveStatePath"}) or {},
}

# Cemu
cemu = f"{H}/.config/Cemu/settings.xml"
res["emulators"]["cemu"] = {"config": cemu, "exists": os.path.exists(cemu),
                            "entry": re.findall(r"<(MLCPath|mlc_path)[^>]*>([^<]+)<", rd(cemu) or "")}

# Azahar
az = f"{H}/.config/azahar-emu/qt-config.ini"
aztxt = rd(az) or ""
res["emulators"]["azahar"] = {
    "config": az, "exists": os.path.exists(az),
    "keys": {k: v for k, v in (cfg_keys(az, "Data%20Storage", None) or {}).items()} or
            {k: v for k, v in (cfg_keys(az, "UI", None) or {}).items() if "path" in k.lower()},
}

# RPCS3
rp = f"{H}/.var/app/net.rpcs3.RPCS3/config/rpcs3/config.yml"
rptxt = rd(rp) or ""
res["emulators"]["rpcs3"] = {"config": rp, "exists": os.path.exists(rp),
                             "paths": {k: v.strip().strip('"') for k, v in re.findall(r'^\s*(dev_flash|savestates|screenshots|games|captures)\s*:\s*(.+)$', rptxt, re.M)}}

# Flycast
fc = f"{H}/.var/app/org.flycast.Flycast/config/flycast/emu.cfg"
res["emulators"]["flycast"] = {"config": fc, "exists": os.path.exists(fc),
                               "keys": cfg_keys(fc, "config", {"image", "vmupath", "savestate", "bios", "home"}) or {}}

# xemu
xe = f"{H}/.var/app/app.xemu.xemu/config/xemu/xemu.toml"
xt = rd(xe) or ""
res["emulators"]["xemu"] = {"config": xe, "exists": os.path.exists(xe),
                            "paths": re.findall(r'^\s*([a-z_]*(?:path|dir|rom)[a-z_]*)\s*=\s*"([^"]+)"', xt, re.M)}

# Ryujinx (AppImage -> ~/.config/Ryujinx)
ry = f"{H}/.config/Ryujinx/Config.json"
try:
    rj = json.loads(rd(ry) or "{}")
except Exception:
    rj = {}
res["emulators"]["ryujinx"] = {"config": ry, "exists": os.path.exists(ry),
                               "paths": {k: rj.get(k) for k in ("GameDirs", "SdCardSaveDir", "SdCardDir", "VirtualFileSystem")}}

# MAME (native)
mame = f"{H}/.mame/mame.ini"
mt = rd(mame) or ""
res["emulators"]["mame"] = {"config": mame, "exists": os.path.exists(mame),
                            "keys": {k: v.strip() for k, v in re.findall(r"^(homepath|rompath|samplepath|hashpath|artpath|savepath|state_directory|nvram_directory)\s+(\S+)", mt, re.M)}}

# shadPS4 / RPCS4 (portable style)
for name, base in (("shadps5", f"{H}/.local/share/shadPS4"), ("rpcs4", f"{H}/.local/share/rpcs4")):
    p = f"{base}/config.json"
    try:
        cfg = json.loads(rd(p) or "{}")
    except Exception:
        cfg = {}
    res["emulators"][name] = {"config": p, "exists": os.path.exists(p),
                              "paths": {k: v for k, v in cfg.items() if isinstance(v, str) and "/" in str(v)}}

print(json.dumps(res, indent=1))
