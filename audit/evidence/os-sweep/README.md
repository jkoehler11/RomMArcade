# OS sweep — the emulator surface, read from two real machines

Two runs of `probe.py` on 2026-12-10, one per OS, against a running
`rommarcade serve` on port 8790 of the machine under test. Stdlib only; it talks
to the app's own local API and writes one JSON file per run. No screenshots:
every claim here is a response body, so a JSON sidecar is the whole artefact.

| file | machine | window | build read from `/api/status` |
|---|---|---|---|
| `sweep-linux.json` | EndeavourOS, EmuLibrary 1.5.5, layout `emudeck` at `/home/james/Emulation` | 04:50:45Z → 04:51:33Z | 0.19.1 `261342c` |
| `sweep-windows.json` | Windows 10, EmuLibrary 1.5.5, layout `portable` at `C:/Users/build/EmuLibrary` | 04:54:47Z → 04:55:21Z | 0.19.1 `261342c` |

Both runs ended with `errors: []`. `probe.py` records, per real RomM platform
(from `/api/platforms`): the emulators the library lists with install state and
each install method's applicable/available/reason; BIOS rows with every search
directory and whether it exists; the preferred/required RetroArch core and
whether it can be installed; saves counts and the locations the library reports.
Then one install dry-run per emulator and one core dry-run per platform that
needs a core.

Reproduce:

```bash
python3 audit/evidence/os-sweep/probe.py linux /tmp/sweep-linux.json
```

`linux_emulator_configs.py` / `linux-configs.json` are the Linux ground truth
behind the save/state paths in the sweep: it reads each installed emulator's own
config (RetroArch `retroarch.cfg` keys, Flatpak and native paths) rather than
asking the library what it thinks it uses.

The `win_*` files are the probes that ran on the Windows box, kept because the
sweep is only reproducible with them:

- `win_install.bat` — silent RetroArch setup, exit code to `install.log`.
- `win_start.bat`, `win_start_log.bat` — launch the installed app, with and
  without a log.
- `win_restart_user.ps1` — kill a scheduled/user instance and restart it.
- `win_state.ps1` — host, user, app install path, running processes.
- `win_retroarch.ps1` — which RetroArch install directories exist.
- `win_install_test.ps1` — the real (non-dry) `winget` install path for
  DuckStation, called against the same local API.
