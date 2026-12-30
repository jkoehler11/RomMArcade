# Troubleshooting

Start with the part that matches what you see. If none does, [Reporting a problem](#reporting-a-problem) says what to
send.

## Where to look

| What | Where |
| --- | --- |
| Why one game doesn't start | The game page's `…` button, then **Troubleshoot** |
| What the emulator said | `launcher.log` in the data folder |
| What RomMArcade did | **Settings → About → Service log**, or `rommarcade.log` in the data folder |
| Whether RomM and EmuLibrary are answering | **Settings → About**, or `rommarcade status` |
| What this machine may do in RomM | **Settings → Server**, under **Permissions** |

`rommarcade where` prints the config and data folders.
[Files and data](configuration.md#files-and-data) lists what is in them. On Windows, add `| Out-String` in PowerShell to
see what the command prints. [Command line](building-tauri.md#command-line) says why.

## RomMArcade doesn't start

**Linux, "cannot execute" or a `GLIBC_2.35` error.** The AppImage needs glibc 2.35: Ubuntu 22.04, Debian 12 or newer. If
the file isn't marked as a program yet, run `chmod +x` on it. Check that it is the one for your processor, too:
`uname -m` prints `x86_64` or `aarch64`, and the file's name has the same word.

**Linux, "No suitable fusermount binary found on the $PATH".** Install `fuse3`.
[The AppImage will not mount](updating.md#the-appimage-will-not-mount) has what to do where that isn't possible.

**Linux, "error while loading shared libraries" or "Couldn't open libGLESv2.so.2".** The system is missing libraries that
a desktop brings along. The [README's Raspberry Pi notes](../README.md#1-install) have one command that installs them.

**Windows, "Windows protected your PC".** The installer isn't signed. Choose **More info**, then **Run anyway**.

**macOS, the package can't be checked.** It has no developer certificate. Open **System Settings → Privacy & Security**
and choose **Open Anyway**. [macOS](macos.md#installing) has the steps.

**The window opens and closes, or stays blank.** Start RomMArcade from a terminal on Linux or macOS and read its last
lines.

## RomMArcade can't reach RomM

- **Try the address in a browser on the same machine.** If RomM doesn't open there either, the problem is the server or
  the network.
- **Check `http` and `https`.** Without either, a name such as `romm.lan` or `nas:8080` is tried with `https://`. If your
  server has no certificate, type `http://` in front. [Server addresses](configuration.md#server-addresses) has the rule.
- **macOS:** allow RomMArcade under **System Settings → Privacy & Security → Local Network**.
- **Android 17:** allow it to find nearby devices when it asks.
- **A server behind a sign-in page** (Authelia, Cloudflare Access and the like) answers with that page and not with RomM.
  Let RomM's `/api` through, or use an address that doesn't go through it.

## A page says this machine isn't allowed

RomM gives each token a list of things it may do. **Settings → Server → Permissions** shows yours:

- **Missing until you pair again:** the token is from before RomMArcade asked for this. Pair again.
- **Not allowed for your RomM account:** your account's role doesn't include it. Whoever runs the server can change that.

## A game doesn't start

1. Open **Troubleshoot** on the game page. It checks the file, the folder, the free space, the emulator, the core and the
   BIOS files, and shows the last lines the emulator printed. Problems come first, with a button to the page that fixes
   each.
2. Try another emulator in **Play with**, if there is one.
3. Start the emulator by itself and open the game in it. If that fails too, the game file or the emulator is the
   problem.

| What you see | What it usually is |
| --- | --- |
| A black screen, then back to RomMArcade | A missing or wrong [BIOS file](bios.md) |
| The page says the emulator "has no ... core installed" | RetroArch is here without a core for the platform. Open the platform's **Emulator** button, then **Cores** |
| MAME names files that are `NOT FOUND` | The set is for another version of MAME. Use a set that matches it, or play it in FinalBurn Neo |
| The game doesn't start and asks about a save | The save changed on this machine and in RomM. [Saves](saves.md#around-a-launch) |
| The controller does nothing in the game | [Controller input](emulibrary.md#controller-input) says which emulators are set up for you |
| The game opens on the wrong screen | Choose the screen in **Settings → Emulators → Game display**. On Wayland, only KDE Plasma 6 follows it for every emulator |

## An emulator doesn't install

- **Needs Flatpak** (Linux): the system has no Flatpak and no way to ask for your password. Install the `flatpak` package
  yourself, then refresh the page.
- **No Install button:** that emulator has no version for this system that RomMArcade can install.
  [Every emulator](emulibrary.md#every-emulator) says which. RomMArcade finds one you install yourself.
- **No Uninstall button:** something else installed it, such as your distribution, or removing it would delete your
  saves. [Emulator installs](emulibrary.md#emulator-installs-and-retroarch-cores) has the cases.

## The Jukebox or a video doesn't play on Linux

The Jukebox needs GStreamer's good plugins, and videos also need an H.264 decoder:

```bash
sudo pacman -S gst-plugins-good gst-libav                          # Arch
sudo apt install gstreamer1.0-plugins-good gstreamer1.0-libav      # Debian, Ubuntu
```

Press **Check again** on the Jukebox page afterwards, or restart RomMArcade.

If a game has no video at all, RomM doesn't have one. It doesn't collect them unless you
[turn that on](kiosk.md#the-two-screens).

## Locked out of kiosk mode

[Kiosk mode's own guide](kiosk.md#locked-out) has the way out.

## A game is missing

- **On this machine only:** the platform is hidden here. **Settings → Platforms** lists every platform with its **Show**
  box.
- **Everywhere:** RomM hasn't scanned it, or your RomM account may not see it.
- **From Installed:** the file was moved or deleted. Install it again.

## Questions

**Does RomMArcade come with games?** No. It shows what is on your own RomM server.

**Can I use it without RomM?** No. RomM is the library. [RomM's own page](https://github.com/rommapp/romm) says how to set one up.

**Can I open it in a browser?** Not since 0.21.27. [Browser and headless use](configuration.md#browser-and-headless-use)
has the details.

**Does it change my server?** Only when you do something that says so: uploading, editing notes or collections, deleting
a file. Playing uploads the game's save, unless you turn save sync off.

**Can I play when RomM is off?** Not from RomMArcade: it asks RomM about a game each time you press Play. Installed games
are ordinary files in your [game folders](emulibrary.md#directory-structures), so you can open them in the emulator
itself.

**Do I have to use EmuLibrary?** Yes, to install and play. It is part of the app, so there is nothing to set up. With
emulation turned off you can still browse.

**Will it touch emulators I already have?** It finds and uses them. It updates and removes only what it can do safely, and
the first time it changes an emulator's controller settings it keeps the old file beside it.

**What does it send, and where?** [What RomMArcade connects to](configuration.md#what-rommarcade-connects-to) has the
whole list.

## Reporting a problem

Look through [the open issues](https://github.com/jkoehler11/RomMArcade/issues) first, then open one with:

- what you did, what happened, and what you expected
- the version, from **Settings → About** or `rommarcade --version`
- your system, and how you installed RomMArcade
- your RomM version
- for a game that doesn't start: the platform, the emulator, and what **Troubleshoot** shows

The logs can hold your server's address, your user name in folder paths, and the names of your games. Read what you paste
before you post it, and never post `config.json`: it holds your RomM token.
