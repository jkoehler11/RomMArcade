# Adding games from inside the app

Every platform page has **Upload game**. It sends a file straight from this machine
into RomM's folder for that platform, has RomM scan it, and then waits for the game
to appear — so the shelf updates without a browser tab or a trip to the RomM UI.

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

## What happens to the file

1. The file goes to RomM's **chunked upload** endpoint in 16 MB pieces, as it is read
   from the browser. Nothing is buffered whole, so a 4 GB disc costs no more memory
   than a 4 MB one, and there is no temp file to clean up.
2. RomM writes it into the platform folder — `<roms>/<platform>/<file>` — and refuses
   the upload if a file of that name is already there. Rename or delete the old one
   first; RomMArcade will not overwrite a game behind your back.
3. RomMArcade queues a **quick scan of that platform** and follows the scan task.
   When the scan finishes, the page re-reads the library (bypassing its cache) and
   shows the new game. If the scan cannot be queued, it says so rather than pretending.

## Closing the sheet does not cancel it

An upload is a background transfer, not a modal task. **Close** (or Escape, or a click
outside the sheet) hides the queue and its progress moves to the **Downloads tray** in
the bottom-right, next to installs. The file keeps uploading, the scan is still
followed, and the shelf still refreshes when it finishes. The tray row shows bytes,
speed and the target platform; **×** cancels that file, and a finished or failed row
can be dismissed. Reopening **Upload game** starts a new queue — the running transfer
is untouched.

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
