# #70 — one failed update check, then a six-hour silence

Real-machine check of `fix/70-update-retry-after-failure` (`b26bb38`) for the
scenario in the issue: a copy that answered the question as **0.19.0**, an
in-place update to **0.19.1**, and a relaunch with GitHub unreachable.

Reproduced without installing two builds: `update-state.json` was seeded with
`checked_version: 0.19.0`, `checked_build: 261342c` and a saved `v0.19.1`
release, then the service ran on a 0.19.1 tree with
`ROMMARCADE_UPDATE_API=http://127.0.0.1:9/latest` (connection refused).

| artefact | what it shows |
|---|---|
| `boot-0.19.0-state-running-0.19.1.json` | `GET /api/update` right after boot: `latest: ""`, `ahead: false`, `checked_at: ""` — the saved answer is not served against a build that did not ask for it. After the boot check fails the state file holds `checked_at: 0.0`, `release: null`, `error: Could not reach GitHub…`, `failed_at`, `failures: 1`, and the log line reads `update check failed (attempt 1, next try in 15 min)` |
| `about-update-card-1440.png` | Settings → About: badge **NOT CHECKED YET**, the error under it, `Check now` — never `Ahead of GitHub` |

The header pill in the same state is `class="update-pill warn"` with the same
error in its `title`. Both carry the raw Python text
(`<urlopen error [Errno 111] Connection refused>`); that is copy work, noted for
#67 rather than filed here.
