# #77 — the server status line follows the server on disk

Captured on `b6e54cb`, Chromium 1440×900. Sidecars beside each PNG.

| artefact | what it shows |
|---|---|
| `settings-401-b6e54cb.png` | a fake RomM answering **401 to every route**: `/api/status` reports `reachable: false`, `error_code: 401`, `error: The RomM server refused those credentials.` and the panel line reads **"RomM answered, but it refused the credentials for this server. Check the username and password in Settings."** — the address advice is gone for this case. The `ServerPill` title carries the same sentence, so the two cannot disagree. |
| `save-green-b6e54cb.png` | mounted with `http://127.0.0.1:9` on disk (`RomM didn't answer at http://127.0.0.1:9. Check the address and that RomM is running.`, class `…bad`), then the live address typed and saved: line becomes `Reachable · RomM 5.4.1-mock`, class `…good`, **+364 ms** after the click, with no reload. |

Measured with a 20 ms in-page poll of the line's text and class, so "same
second" is a number rather than an impression. Earlier on the 0.19.1 merge the
same measurement read +421 ms and caught the `Server saved` toast in the same
frame.

The 401 case is the one this PR was asked to fix after the review found that
`describe()` had traded a correct credential sentence for "check the address"
(`b6e54cb` carries `error_code` and `frontend/src/lib/serverError.ts`).
