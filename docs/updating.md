# Updating

RomMArcade updates itself from its own GitHub releases, and it can update the emulators
EmuLibrary installed. Both live on the **Updates** page in the left sidebar. When anything is
waiting, the sidebar entry carries a count badge — the app release plus any emulator updates —
and the badge disappears when there is nothing to install.

## Which releases you are offered

Every new version starts out marked **Pre-release** on the
[Releases](https://github.com/jkoehler11/RomMArcade/releases) page. It becomes **Latest** once it has been tried on real
machines, and only then is it offered to copies that are already installed. If a newer version is on the page and your
copy says it is up to date, that is why. You can install a pre-release by hand over the one you have. Your settings and
games stay.

RomMArcade looks when it starts, and keeps the answer for 6 hours. If GitHub didn't answer, it tries again after 15
minutes.

## When one is waiting

On launch, if a RomMArcade release is waiting, a modal announces it with the version route, the
release notes, the install action and live download progress. **Dismiss** (or the close control)
hides it and records the same "Remind me later" decision as the card, so the next launch does not
reopen that release. The update stays listed on the **Updates** page with its badge and a **Show
the notice again** control, and its install progress stays there even after the modal is dismissed.

The app also asks once per launch, a second or two after the window appears, so a
release does not sit unnoticed for weeks. That check reuses the server's cache, so
restarting the app does not hammer GitHub; a check button always asks now.

## The Updates page

Every update in one place. The page has two sections:

- **RomMArcade** — the current version, the latest release, the notes, and the install button.
  This copy's install kind decides what that button does (see below).
- **Emulators** — every emulator EmuLibrary installed, with the version this machine has and the
  version upstream publishes. A **user Flatpak** is updated with `flatpak update`; an **AppImage**
  is compared with the release its own project publishes, and the **Update** button downloads that
  asset, checks the published SHA-256 and replaces the file only if the bytes match. On Windows, an
  emulator installed with **winget** is updated with winget. A native
  package is named as the package manager's business, and a build with no checksum or no release
  feed is listed as update-by-hand instead of being downloaded blind. An emulator that is a plain
  folder is not checked yet: [replace it by hand](emulibrary.md#emulator-installs-and-retroarch-cores). An AppImage the release
  cannot name (a rolling stable build) is still offered: the file's hash is not the latest asset's,
  which is the fact the check reports.

Where the version comes from: Azahar and Cemu write it into their log, xemu answers `--version`,
and a build that records nothing keeps its version from the release the file's SHA-256 matches.
A build whose bytes differ from the latest asset is offered with its version left blank rather than
guessed at. The answer is cached with the file's size and mtime, so a check does not hash 600 MB of
AppImages every time.

The **Check** buttons ask again now. The rest of the time the answer about emulators is kept for five minutes, so
opening the page is instant.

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
| macOS | `.pkg` | the installer is downloaded and opened; finish it there, then open RomMArcade again |
| Windows | `-setup.exe` install | it downloads the installer, runs it silently, and the app reopens on the new build |
| anywhere | running from source | no install button; it links to the release page |

Progress is a real job: downloading with byte counts, then installing, then
restarting. If the window has to close for the swap, the app reopens by itself. The first start of
the new version shows **What's new**.

An AppImage keeps its file name, so a file that was downloaded as `RomMArcade-0.22.0-…` still says
0.22.0 after an update. Renaming it would break menu entries and Steam shortcuts that point at it,
and the app cannot find those. Settings → About and `--version` name the real version. Calling the
file `RomMArcade.AppImage` once avoids the question. The copy an update leaves to go back to does
say what it holds: `….AppImage.old-0.22.0-<date>`.

## When it cannot install

The About pane says why instead of failing quietly:

- **no build for this platform** — the release is out but has no asset for your OS;
  the release page link still works.
- **this copy is newer** — you are running something ahead of the published release
  (a local build, or a branch), so there is nothing to install.
- **not a packaged install** — a source checkout has no file to replace.
- **GitHub rate-limited the check** — an unauthenticated check can be throttled; it
  tries again later.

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

## 0.20.2 installed the wrong CPU's build

This is about 0.20.2 only. It offers the aarch64 AppImage to every Linux machine, x86-64 included, and reports it as
installed. The copy that was running keeps working, and the next start fails.

To see whether it happened to you, look at the file you launch:

```bash
od -An -tx1 -j18 -N2 /path/to/RomMArcade.AppImage     # 3e 00 is x86-64, b7 00 is aarch64
```

If it says `b7 00` and `uname -m` says `x86_64`, download the newest `-linux-x86_64.AppImage` from the
[Releases](https://github.com/jkoehler11/RomMArcade/releases) page, put it in the same place under the same name, and
run `chmod +x` on it. Your settings, servers, games and saves are not touched.

If you still run 0.20.2, press **Remind me later** on its update and install the new AppImage by hand.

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

## Moving from 0.21.27 or older

Versions up to 0.21.27 were written in Python. Later ones are the same app rebuilt in Rust, and the
update button installs them the usual way. Servers, settings, installed games, saves and play
history stay where they are.

- `rommarcade serve` (a browser, or a service without a window) is gone. See
  [Browser and headless use](configuration.md#browser-and-headless-use) before updating such a setup.
- To go back, install [0.21.27](https://github.com/jkoehler11/RomMArcade/releases/tag/v0.21.27) over
  the new version. It stays downloadable.

## Checking without the app

```bash
curl -s https://api.github.com/repos/jkoehler11/RomMArcade/releases/latest \
  | python3 -c "import json,sys; print(json.load(sys.stdin)['tag_name'])"
rommarcade --version
```

On Windows, use PowerShell. RomMArcade isn't a console program there, so its answer has to be passed on to show up:

```powershell
(Invoke-RestMethod https://api.github.com/repos/jkoehler11/RomMArcade/releases/latest).tag_name
rommarcade --version | Out-String
```

`rommarcade status` prints the version, the RomM server and EmuLibrary.
