# Updating

RomMArcade updates itself from its own GitHub releases, and it can update the emulators
EmuLibrary installed. The button in the top right answers both questions: it is always
there and always says what is true right now.

| Button | What it means | Clicking it |
| --- | --- | --- |
| ✓ **Up to date** | this copy is the newest release and no emulator is behind; the tooltip says when it last asked | opens the updates sheet |
| **Checking…** with a spinner | it is asking GitHub; the button is disabled until the answer arrives | — |
| ⬇ **Update 0.10.0** | a newer release exists | opens the updates sheet, where the notes and the install button are |
| ⬇ **2 emulator updates** | EmuLibrary-installed emulators are behind their upstream release | opens the updates sheet |
| ⚠ **Check failed** | the check did not finish; the tooltip carries the reason | tries again |
| **Updating 42%** / Installing… / Restarting… | a download or install is running | opens the updates sheet |

The app also asks once per launch, a second or two after the window appears, so a
release does not sit unnoticed for weeks. That check reuses the server's cache, so
restarting the app does not hammer GitHub; a click always asks now.

## The updates sheet

Every update in one place. The sheet has two sections:

- **RomMArcade** — the current version, the latest release, the notes, and the install button.
  This copy's install kind decides what that button does (see below).
- **Emulators** — every emulator EmuLibrary installed, with the version this machine has and the
  version upstream publishes. A **user Flatpak** is updated with `flatpak update`; an **AppImage**
  is compared with the release its own project publishes, and the **Update** button downloads that
  asset, checks the published SHA-256 and replaces the file only if the bytes match. A native
  package is named as the package manager's business, and a build with no checksum or no release
  feed is listed as update-by-hand instead of being downloaded blind. An AppImage the release
  cannot name (a rolling stable build) is still offered: the file's hash is not the latest asset's,
  which is the fact the check reports.

Where the version comes from: Azahar and Cemu write it into their log, xemu answers `--version`,
and a build that records nothing keeps its version from the release the file's SHA-256 matches.
A build whose bytes differ from the latest asset is offered with its version left blank rather than
guessed at. The answer is cached with the file's size and mtime, so a check does not hash 600 MB of
AppImages every time.

The **Check** buttons ask again now; the rest of the time the answer is cached for five minutes so
opening the sheet is instant.

## Updating an emulator before playing

Press **Play** on a game whose emulator has a pending update and the launch stops with one question:
the installed version, the available one, and three answers — **Cancel**, **Play without updating**,
and **Update to … and play**. The update runs as a normal EmuLibrary job; when it succeeds the game
launches on the new build. Nothing is downloaded or replaced without that answer, and a build the
package manager owns is never changed: the prompt only appears for installs the app may update.

A cabinet never asks: it plays the build that is installed, and the operator updates from the main
window.

A failed check stays on the button until a check succeeds. It also raises a toast,
unless it was the launch check.

## Installing

Settings → About has the release notes, the release page, and the install button.
What it does depends on how this copy was installed:

| Platform | Install kind | What happens |
| --- | --- | --- |
| Linux | **AppImage** | the new AppImage is downloaded over the one you are running, and the app restarts into it |
| macOS | app bundle or `.pkg` | the installer is downloaded and opened; finish it there, then open RomMArcade again |
| Windows | `-setup.exe` install | it downloads the installer, runs it silently, and the app reopens on the new build |
| anywhere | running from source | no install button; it links to the release page |

Progress is a real job: downloading with byte counts, then installing, then
restarting. If the window has to close for the swap, the app reopens by itself.

### A headless service is updated, but it is not restarted for you

`rommarcade serve` has no window to close and nothing to start the new copy, so
an update replaces the file and stops there: the job ends with
"The update is installed. Restart the RomMArcade service to run it." The running
process keeps serving the old code until you restart it, and the file on disk is
already the new build. If a service manager supervises the process, restart it
after an update (or let its restart policy do it); nothing is lost by waiting,
because the swap is already complete.

The same ending is used wherever this process cannot come back by itself: a macOS
install that finishes in the installer, and the browser fallback the desktop uses
when no window appears. The card drops its **Reload** button in those cases, since
a page reload would only reload the old build, and says to start RomMArcade again
the same way it was started.

## When it cannot install

The About pane says why instead of failing quietly:

- **no build for this platform** — the release is out but has no asset for your OS;
  the release page link still works.
- **this copy is newer** — you are running something ahead of the published release
  (a local build, or a branch), so there is nothing to install.
- **not a packaged install** — a source checkout has no file to replace.
- **GitHub rate-limited the check** — an unauthenticated check can be throttled; it
  tries again later.

### RomMArcade 0.20.2 installed the wrong CPU's build

0.20.2 offers the aarch64 AppImage to every Linux machine, x86_64 included. It replaces the file you
launch, reports the update as installed, and keeps no copy of the old file. Nothing says so at the
time, so this normally reaches you as **RomMArcade will not start**: a service or autostart copy
keeps running the old code until its next start, and a window closes and does not reopen.

Either way, the same two things are true: the process that was running was the working 0.20.2, and
the file on disk is now the aarch64 build. Each release publishes a `-linux-x86_64.AppImage` for
x86_64 machines, so the fix is a download and a copy.

**If it will not start.** None of this needs RomMArcade running.

1. Find the file you launch: the AppImage named in the shortcut, in the autostart entry, or in the
   service's `ExecStart`. Confirm it is the aarch64 build:
   `od -An -tx1 -j18 -N2 /path/to/RomMArcade.AppImage` prints `b7 00` for aarch64 and `3e 00` for
   x86_64.
2. From the release page, download the newest AppImage whose name ends `-linux-x86_64.AppImage`
   (`RomMArcade-0.20.3-linux-x86_64.AppImage` at the time of writing).
3. Put it at the same path as the file from step 1, `chmod +x`, then start RomMArcade the way you
   started it before.
4. Nothing else to remove: RomMArcade deletes the downloaded file when an install finishes, so
   `~/.local/share/rommarcade/updates/` is empty afterwards. A download that was killed can leave a
   `.part` file there, safe to delete. Configuration, servers, library and saves live under
   `~/.config/rommarcade/` and `~/.local/share/rommarcade/`, and none of this touches them.

**If it has not restarted yet.** Settings → About → Updates still names 0.20.2 after an install that
said it installed: that is the same swap, seen before the failure. Replace the file now, using the
steps above, rather than waiting for the reboot to prove it.

**Before you press Install update** on a 0.20.2 copy: the line under the buttons names the file it
will download. If it contains `aarch64` while `uname -m` prints `x86_64`, press **Remind me later**
and install the x86_64 AppImage by hand. 0.20.3 and later do not offer a build that names another
CPU, so this section is about 0.20.2 only.

## The AppImage will not mount

An AppImage is a filesystem image and mounts itself at startup, so it needs a `fusermount` on `PATH`.
Without one the window never appears and the terminal ends with:

```
Error: No suitable fusermount binary found on the $PATH
```

That is a missing prerequisite, not a corrupt download, and `/dev/fuse` being present does not rule it
out: a minimal Debian or Ubuntu image with no `fuse3` package — DietPi is one — has the device and no
helper. Install it, then run the AppImage again:

```bash
sudo apt install fuse3
```

Where mounting is impossible (a container with no `/dev/fuse`, or a system that cannot set the helper
up), the same build runs without one:

```bash
APPIMAGE_EXTRACT_AND_RUN=1 ./RomMArcade-….AppImage
```

That is how the aarch64 build was run on a Raspberry Pi 4 in the README's Linux row: the mount failed on
that box, the extraction did not.

## Two builds of one version

`0.20.0` was published twice: an `rc1` and the final build. A version comparison alone cannot see
that, so every release also names the commit it was built from, in two places on the release page:

- the `BUILD` asset, holding nothing but the short commit (`047cc79`);
- the first line of the notes, ``This release was built from commit `047cc79`.`` — the same value,
  written for people to read.

The code prefers the asset, because a body can be edited after publishing and an asset cannot
change without a re-upload. If the two ever disagree, the asset wins and `app.log` says which
value it ignored. A release cut before either existed compares by version only, exactly as it
always did — and that fallback logs one line per check, so "a rebuild never arrives" can be told
apart from "the publisher wrote nothing".

A full 40-character commit and the 7-character stamp `--version` prints are the same build: the
comparison cuts both to seven characters before comparing them, so a published sha cannot make
every up-to-date copy look like a rebuild of itself.

## Checking without the app

```bash
curl -s https://api.github.com/repos/jkoehler11/RomMArcade/releases/latest \
  | python3 -c "import json,sys; print(json.load(sys.stdin)['tag_name'])"
rommarcade --version
```

The running app exposes the same state it shows in the button:

```bash
curl -s http://127.0.0.1:8790/api/update | python3 -m json.tool
curl -s -X POST http://127.0.0.1:8790/api/update/check -d '{"force": true}' \
  -H 'Content-Type: application/json'
```

`checked_at`, `latest`, `available`, `error` and the job's status are all in there;
the job also carries `restart_required` when the process that installed the update
cannot reopen itself.
