# #72 — a space in the server URL

Real-machine check of `fix/72-server-url-space` (`c744edd`) against `main`
(`efc2400`, unfixed) as the control. Two scratch homes, the same `config.json`
shape, two services on loopback. Everything here is a response body or a
Chromium screenshot of the web UI; no pywebview window was involved.

| artefact | what it shows |
|---|---|
| `space-url-apis.json` | `PUT /api/config` with `http://my nas:8080`: **main** answers 500 and writes the URL into `config.json`; **PR** answers 400 `The server URL can't contain spaces. Remove them and try again.` with the file byte-identical. Also `POST /api/config/test` and both `GET`s in the same session |
| `space-url-boot.json` | relaunch on a home that already holds the bad URL: main `GET /api/status` and `GET /api/config` are 500; PR both 200, `reachable: false` with the sentence; a good URL then saves over the bad one |
| `control-boot-500-1440.png` | **main**, bad URL on disk: `RomMArcade cannot reach its own service` + the Python text, `Try again` loops, `#/settings` never mounts |
| `pr73-badurl-boot-visible-1440.png` | **PR**, same bad URL on disk: the shell mounts and the library renders |
| `pr73-settings-badurl-1440.png` | **PR**, Settings → Server reachable from that boot, the bad URL shown and the reason spelled out |
| `pr73-settings-recovered-1440.png` | **PR**, a good URL typed and saved over the bad one, `config.json` updated |
| `direct-load-settings-1440.png` | a hard load of `#/settings` renders Settings (checked because one mid-boot navigation looked stuck) |
| `library-dead-server-valid-url-1440.png`, `library-empty-claim-502-1440.png` | the **separate** defect filed as #75: with the server unreachable the Library page renders `NO GAMES YET` / `This library is empty` instead of an error |

Dropped on purpose: three captures taken in a background tab, where Chromium
pauses the retry of a failed query and the skeleton stands still. That is a
property of the harness, not the app — the same page in a focused tab settles in
about a second. Re-captured in the foreground instead of filed.

Sidecars beside each PNG carry engine, tree, port and pixel size.
