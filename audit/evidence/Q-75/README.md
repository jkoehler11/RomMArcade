# #75 — a failed read is not an empty library

Captured on `b6e54cb` (origin/main: #81, #82, #85 merged), Chromium at 1440×900
and 390×844, source checkout, `python3 -m rommarcade serve` on a scratch home.
Sidecars beside each PNG carry the SHA, port and method.

| artefact | what it shows |
|---|---|
| `error-block-1440.png` | server on a refused port: **Your library didn't load** / "RomM answered with an error, so there are no rows to show. Your games are still on the server." + `Try again`, `Server settings`, `Details` |
| `error-block-390.png` | the same state at 390×844: `scrollWidth` 390 = `clientWidth`, text wraps, both actions inside (right edges 181 and 233) |

**No skeleton flash across a retry cycle.** In-page sampler at 100 ms for 80 s,
spanning two 60 s refetches of a failing `/api/platforms`: **796 frames, 0 with
`.page-skeleton`, 796 with the error block.** Refetches landed at +49 s and
+110 s without blanking, which is #81's "keep the last failure until something
succeeds" doing its job.

`Details` reveals `GET /api/platforms · No RomM server answered at
http://127.0.0.1:9 ([Errno 111] Connection refused).` — machine text behind the
disclosure, as specified.

The partial branch (rails + one banner, no rows lost) is exercised in
`audit/evidence/Q-85/partial-banner-nocache-1440.png`; it only became reachable
once #85 stopped answering a failed rom read with an empty list.
