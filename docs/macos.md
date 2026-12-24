# RomMArcade on macOS

One package holds the app for Apple silicon and Intel. It needs macOS 11 or newer.

## Installing

1. Open `RomMArcade-<version>-macos-universal.pkg`. RomMArcade has no Apple developer certificate, so
   macOS says it cannot check the package.
2. Open **System Settings → Privacy & Security**, scroll down and choose **Open Anyway**.
3. Finish the installer. RomMArcade is in **Applications**.

The first time RomMArcade opens, macOS asks whether it may find devices on local networks. Choose
**Allow** if your RomM server is on your own network, or RomMArcade cannot reach it. If you chose
**Don't Allow**, turn it on in **System Settings → Privacy & Security → Local Network**.

It also asks for your **Documents** folder, where RetroArch keeps its BIOS files and saves. Choose
**Allow**, or RomMArcade cannot see them.

An update from Settings → About downloads the next package and opens it.

Closing the window keeps RomMArcade in the menu bar, so downloads carry on. Click its Dock or menu
bar icon to bring the window back, and choose **Quit RomMArcade** there to end it.

Settings and data are in `~/Library/Application Support/RomMArcade`.

## Emulators

RomMArcade installs these into your own `~/Applications` folder, from each project's own release
and only when its SHA-256 matches:

| Emulator | Apple silicon | Intel |
| --- | --- | --- |
| RetroArch, Dolphin, DuckStation, PPSSPP, mGBA, melonDS, Azahar, RPCS3, Flycast, Snes9x, xemu, ares, DeSmuME, Vita3K, Ruffle, Solarus, Visual Pinball | yes | yes |
| PCSX2, Cemu, shadPS4 | through Rosetta | yes |
| Eden (Eglantine), EKA2L1, Supermodel | yes | no Intel build |
| MAME | through Homebrew | through Homebrew |

An emulator you put in **Applications** yourself is found and used, and RomMArcade never removes it.
Supermodel and shadPS4 are bare programs, not apps, so they go to
`~/.local/share/emulibrary/portable` instead. RomMArcade can't remove those two: delete the folder.
shadPS5, Lime3DS and Ryujinx are found once you install them yourself. Xenia and OpenBOR have no
macOS version.

RetroArch needs a core for each platform. RomMArcade downloads them as it does on Linux and Windows.
There is no macOS core for Xbox 360, PS Vita or ST-V.

RetroArch, Dolphin, mGBA, PPSSPP, Cemu and DeSmuME come as disk images. If macOS asks whether
RomMArcade may use files on a removable volume, that is the image being opened.

## BIOS files

Each emulator reads its own folder. RomMArcade copies a BIOS there before a game starts:

| Emulator | Folder |
| --- | --- |
| RetroArch | `~/Documents/RetroArch/system` |
| PCSX2, DuckStation | `~/Library/Application Support/<name>/bios` |
| Dolphin | `~/Library/Application Support/Dolphin` |
| Flycast | `~/Library/Application Support/Flycast/data` |
| melonDS | `~/Library/Preferences/melonDS` |
| xemu | `~/Library/Application Support/xemu/xemu` |
