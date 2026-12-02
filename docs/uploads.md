# Adding games from inside the app

Every platform page has **Upload game**. It sends a file straight from this machine
into RomM's folder for that platform, has RomM scan it, and then waits for the game
to appear — so the shelf updates without a browser tab or a trip to the RomM UI.

<p align="center">
  <img src="images/readme-upload-rom.png" alt="The Upload to Dreamcast dialog with two queued files" width="100%">
</p>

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

A `.zip` stays zipped: RomM unpacks it during the scan, and the game appears
under the name inside the archive.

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
