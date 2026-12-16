# Adding games from inside the app

Every platform page has **Upload game**. It sends a file straight from this machine
into RomM's folder for that platform, has RomM scan it, and then waits for the game
to appear — so the shelf updates without a browser tab or a trip to the RomM UI.
Choose files from the sheet, or drag them anywhere onto it.

<p align="center">
  <img src="images/readme-upload-rom.png" alt="The Upload to Dreamcast dialog with two queued files" width="100%">
</p>

## A platform with no games yet

The Platforms page starts on the systems that have games. Switch its filter from
**With games** to **Without games** to see the platforms RomM already knows but has
no ROMs for — a platform created for a first upload, or one whose last game was
deleted. Open the platform and **Upload game** is there: the file lands in that
platform's folder and the scan gives the platform its first game. The filter is a
view preference for this run; the next launch starts on the systems that have games.

## A platform that isn't in RomM yet

**Platforms → Add platform** creates the folder on the RomM server, so a system
that is not in the library can receive its first game without opening RomM's own UI.

- **Supported platform** lists RomM's catalogue, grouped by manufacturer. The picker
  filters as you type — by name or slug — and leaves out the platforms this library
  already has. RomM recognises the slug, so the new platform gets metadata providers
  and emulator support.
- **Custom platform** takes a folder name and an optional display name. The folder
  rules are RomM's: lowercase letters, numbers and dashes, like
  `my-homebrew-console`. RomM recognises the folder but has no metadata or
  emulator support for it.
- After either one is added, RomMArcade opens the new platform page. With no games
  yet, **Upload game** is the next step; the upload's scan gives the platform its
  first entry.

The list comes from RomM rather than a copy inside RomMArcade, so it tracks the
server's version. Adding a platform needs RomM 5.4 or newer and the
`platforms.write` scope on the client token. A token paired by an older
RomMArcade build needs re-pairing before this works; the sheet reports the
refusal rather than hiding the control.

## What happens to the file

1. Before anything is sent, RomMArcade asks RomM whether it already holds that file
   name — RomM refuses a duplicate at `upload/start`, and that refusal costs no bytes.
   A file that is already there gets a scan instead of a second transfer; answering
   the duplicate mid-body is what the browser used to report as "the upload
   connection dropped", on an upload that had in fact landed.
2. The file goes to RomM's **chunked upload** endpoint in 16 MB pieces, as it is read
   from the browser. Nothing is buffered whole, so a 4 GB disc costs no more memory
   than a 4 MB one, and there is no temp file to clean up.
3. RomM writes it into the platform folder — `<roms>/<platform>/<file>` — and refuses
   the upload if a file of that name is already there. Rename or delete the old one
   first; RomMArcade will not overwrite a game behind your back.
4. RomMArcade queues a **quick scan of that platform** and follows the scan task.
   When the scan finishes, the page re-reads the library (bypassing its cache) and
   shows the new game. If the scan cannot be queued, it says so rather than pretending.

## Closing the sheet does not cancel it

An upload is a background transfer, not a modal task. **Close** (or Escape, or a click
outside the sheet) hides the queue and its progress moves to the **Activities tray** in
the bottom-right, next to installs. The file keeps uploading, the scan is still
followed, and the shelf still refreshes when it finishes. The tray row shows bytes,
speed and the target platform; **×** cancels that file, and a finished or failed row
can be dismissed. Reopening **Upload game** starts a new queue — the running transfer
is untouched.

The speed is averaged over the last few seconds rather than taken from the gap between
two progress events. A browser reports an upload in bursts — several megabytes handed
over at once, then silence while the service writes that piece on to RomM — so a
per-event reading shows several times the rate the link is really carrying.

## The tray's — folds it away, it does not cancel anything

With something still moving, the tray's control is a **−**, not a **×**: it minimizes the
panel into a pill in the bottom-right corner that names what is moving, state by state
(*1 downloading · 2 queued*); click the pill to open the tray again. The header carries
the same breakdown as one chip per state, running work first and waiting work last. The
transfers are never hidden behind your back, so a big upload can be put out of the way
for minutes and still be one click from its progress. Once nothing is running the control
is a **×** again, and it dismisses the tray and its finished rows. A new transfer — an
install, an upload — opens the tray again on its own.

**Clear All** in the tray header (and on the Activities page) drops completed and cancelled
rows only: active transfers, interrupted uploads and failures stay where you can still read
them. The **Activities** page in the sidebar lists both queues — installs and firmware
downloads alongside uploads from every platform — with the same progress, cancel, **Add
again** and platform links as the tray.

## A `.zip` stays one file

RomM does **not** unpack an uploaded archive. It keeps the `.zip` as the game's single
file and reads inside it when scanning — listing and hashing the members, which is how
the game still gets matched, named and given box art. The library shows one entry,
named after the archive or its matched game, with the zip as its file.

Check it yourself: a 2-member zip uploaded to a platform produced one entry whose only
file was `ZZ Zip Probe.zip`, `has_multiple_files: false`, size equal to the zip.

What that means in practice:

- **One game per zip.** Two different games inside one archive become one entry with
  both inside it, so keep the "one game, one zip" shape RomM expects.
- **Playing works.** A single-file game installs as the zip, and RetroArch opens zips
  itself. When the game is a folder or a multi-file set, RomMArcade extracts the
  archive at install time instead of writing it out whole — safely, rejecting members
  with `..` or absolute paths, and flattening a single top folder so a CHD+CUE+BIN set
  lands as files.
- **Encrypted zips cannot be read.** RomM would show the entry with no metadata; a
  failed scan leaves the file on the server for you to replace.

## Limits and permissions

- One file per upload, up to **32 GB**. Several files can be queued at once and are
  sent one after another.
- Writing needs RomM's `roms.write` scope on a client token, or a paired account with
  RomM's own permission to add games. With a token that only reads, the button reports
  the refusal RomM gave.
- The scan needs `tasks.run`. Without it the file still lands and RomM still shows the
  game after its next scheduled scan; the app says that instead of waiting forever.
- Multi-file games (a `.cue` with several `.bin` tracks, for example) are not grouped
  by this route: each file is uploaded on its own. Put those on the server directly,
  or upload the archive RomM already understands.

## From a script

The same two calls the sheet makes:

```bash
# What RomM supports and this library does not have yet
curl http://127.0.0.1:8790/api/platforms/supported

# Whether RomM already holds a name, before sending a byte
curl "http://127.0.0.1:8790/api/platforms/dreamcast/upload?name=Sonic%20Adventure%20(USA).chd&size=812000000"

# Create the folder and scan it; custom_name is optional
curl -X POST http://127.0.0.1:8790/api/platforms \
     -H 'Content-Type: application/json' \
     -d '{"fs_slug":"my-homebrew-console","custom_name":"My Homebrew Console"}'
```

`POST /api/platforms` answers `201` with the platform RomM created. A supported
slug returns RomM's own name for it; a custom slug displays as the folder name in
title case unless `custom_name` is given.

An upload:

```bash
curl --data-binary @'Sonic Adventure (USA).chd' \
     -H 'Content-Type: application/octet-stream' \
     "http://127.0.0.1:8790/api/platforms/dreamcast/upload?name=Sonic%20Adventure%20(USA).chd"
```

```json
{"file": "Sonic Adventure (USA).chd", "bytes": 812000000, "platform": "dreamcast",
 "platform_id": 28, "scanned": true, "scan_error": "", "scan_task": "a79bfb38-…"}
```

Follow the scan with `GET /api/tasks/<scan_task>`, then read the list fresh with
`GET /api/roms?platform=dreamcast&fresh=1`. The `fresh` flag is what skips the cached
library — without it a list read in the same second would still be the old one.

## What survives a restart

A transfer is not forgotten when the window closes:

- **Installs** (and BIOS downloads) are written to `transfers.json` in the app's data folder
  while they run. On the next launch they go back on the queue by themselves, and a `.part` file
  left on disk is continued with a Range request instead of being downloaded again from zero.
  A job whose game no longer exists on the server is dropped, so it cannot retry on every launch.
- **Uploads** cannot continue the same way: the bytes live in the browser's file handle, and that
  handle does not survive the window. An upload that was still running comes back in the
  **Activities** tray as *Interrupted*, saying how much had been sent, with **Add again** — one
  click opens that platform's upload sheet so the same file can be chosen. Nothing is silently
  lost, and the game RomM already has is never uploaded twice.
