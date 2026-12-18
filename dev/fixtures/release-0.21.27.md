This release was built from commit `48741cc`.

Patch release: PS2 saves work again.

## What's fixed

- PS2: save sync reads PCSX2's own `Folders/MemoryCards` from `PCSX2.ini` — EmuDeck points it at `<Emulation>/saves/pcsx2/saves` — instead of the catalogue's `memcards/` default. Memory cards already there are listed, restores land in the folder PCSX2 actually opens, and a missing folder is created there rather than under `~/.config/PCSX2`.
- PS2: a restored memory card drops RomM's version timestamp, so `Mcd001 [2026-12-18_15-41-27-043].ps2` is written as `Mcd001.ps2`, the name PCSX2 reads.
- Bundled EmuLibrary core is 1.5.9 (PCSX2 configured save folder).

## Verified

Desktop gate on the tag-run artifacts (tag `v0.21.27`, run 50402979823, `BUILD 48741cc`):
- `RomMArcade-0.21.27-linux-x86_64.AppImage` sha256 `11ede11f4e344d4160dae7ddeba6271d248f86c176cdab6b78343b163f73bd8a`, installed at `~/Applications/RomMArcade_0.21.27_amd64.AppImage`; `/api/status` answers `version 0.21.27`, `build 48741cc`, `emulibrary 1.5.9`, server reachable.
- PS2 game page (Romance of the Three Kingdoms XI, rom 191): `/api/roms/191/saves` reports root `/home/james/Emulation/saves/pcsx2/saves` with `Mcd001.ps2` and `Mcd002.ps2` local; PCSX2's log reads both as `[File]: Mcd001.ps2 [8 MB, Formatted]` / `Mcd002.ps2 [8 MB, Formatted]`.
- The pre-launch save negotiation returns uploads only (no conflict), and a dry-run `/api/play` builds `/home/james/Applications/pcsx2-Qt.AppImage -fullscreen -batch <rom>.chd`.

## Not claimed

- The Windows VM rows were not re-run for this patch; the change is platform-independent Python plus the EmuLibrary 1.5.9 cores.

