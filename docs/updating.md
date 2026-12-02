# Updating

RomMArcade updates itself from its own GitHub releases. The button in the top right
is always there and always says what is true right now.

| Button | What it means | Clicking it |
| --- | --- | --- |
| ✓ **Up to date** | this copy is the newest release; the tooltip says when it last asked | asks GitHub again |
| **Checking…** with a spinner | it is asking GitHub; the button is disabled until the answer arrives | — |
| ⬇ **Update 0.10.0** | a newer release exists | opens Settings → About, where the notes and the install button are |
| ⚠ **Check failed** | the check did not finish; the tooltip carries the reason | tries again |
| **Updating 42%** / Installing… / Restarting… | a download or install is running | opens Settings → About |

The app also asks once per launch, a second or two after the window appears, so a
release does not sit unnoticed for weeks. That check reuses the server's cache, so
restarting the app does not hammer GitHub; a click always asks now.

A failed check stays on the button until a check succeeds. It also raises a toast,
unless it was the launch check.

## Installing

Settings → About has the release notes, the release page, and the install button.
What it does depends on how this copy was installed:

| Platform | Install kind | What happens |
| --- | --- | --- |
| Linux | **AppImage** | the new AppImage is downloaded over the one you are running, and the app restarts into it |
| macOS | **app bundle** | the bundle is replaced in place, and the app restarts |
| macOS | `.pkg` install | it downloads the installer and opens it |
| Windows | `-setup.exe` install | it downloads the installer and runs it |
| anywhere | running from source | no install button; it links to the release page |

Progress is a real job: downloading with byte counts, then installing, then
restarting. If the window has to close for the swap, the app reopens by itself.

## When it cannot install

The About pane says why instead of failing quietly:

- **no build for this platform** — the release is out but has no asset for your OS;
  the release page link still works.
- **this copy is newer** — you are running something ahead of the published release
  (a local build, or a branch), so there is nothing to install.
- **not a packaged install** — a source checkout has no file to replace.
- **GitHub rate-limited the check** — an unauthenticated check can be throttled; it
  tries again later.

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

`checked_at`, `latest`, `available`, `error` and the job's status are all in there.
