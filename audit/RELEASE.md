# Release checklist

> Written for the Python releases up to 0.21.27. The scripts and workflows it names are in that tag;
> [Building the app](../docs/building-tauri.md#releasing) describes releases after it.

The gate for a RomMArcade release, split at the one boundary that matters: **rows that can run on the
commit** and **rows that can only run on the published files**. A row belongs to exactly one phase.

Supersedes the 0.19.0 record, which is kept unchanged at [`audit/RELEASE-0.19.0.md`](RELEASE-0.19.0.md)
because its numbers (658 tests, a typecheck ratchet with a baseline file) were true of that release and
would be read as instructions today. This file carries no numbers that a merge has already invalidated.
Issue: #110.

Every row below names when it was last observed and by whom. **A row with no observation is designed,
not proven** — say so rather than ticking it.

---

## 1. Provenance: tag the sha CI gated

```sh
git rev-parse HEAD                          # -> TAG_SHA
gh run list --commit TAG_SHA --limit 3      # -> a green run of `checks` ON TAG_SHA
git tag -a vX.Y.Z TAG_SHA -m "RomMArcade X.Y.Z"
git push origin vX.Y.Z
```

Tag `TAG_SHA`, never whatever `HEAD` is at tag time. The tag must be **annotated**: `desktop.yml`'s
publish step reads `${GITHUB_SHA:0:7}`, which on a tag run is the *commit*, so an annotated tag is
correct and a mismatch would have written an identity naming a tag object that is not a commit.

---

## 2. Pre-tag rows — run on `TAG_SHA` before the tag exists

Cells below are as of 0.20.2 unless the row says otherwise; *Rows 1–9 re-observed at the 0.20.5 tag* supersedes all nine for that gate, and each cell there carries the command that produced it. Row 10 carries its own tag observation in its cell.

| # | Row | Command | Passes when | Last observed |
|---|-----|---------|-------------|---------------|
| 1 | Version identity | `tests/test_version_identity.py` (release-armed on tag refs) | `pyproject.toml` == `rommarcade/__init__.py::__version__` == what `/api/status` reports == `frontend/package.json` == both of `package-lock.json`'s root entries (top level and `packages[""]`), and strictly greater than the newest tag | Designed for the tag-armed half; the identity half runs always and asserts pyproject, `__version__`, `server.__version__` and `USER_AGENT`. The three frontend fields are asserted **nowhere**, which is how `package.json` sat at 0.18.10 for nine releases until #126 moved it by hand — @qa filed the missing assertions, @pm. The lock's two entries are the ones a hand bump forgets and a clean install fails on |
| 2 | Python suite | `python3 -m unittest discover -s tests` | `OK`, and **the skip count is named**: a skip is not a pass | 838 OK, 10 skipped (111 s), and 10 consecutive runs of the pair that used to flake — @qa, `d4e6d06`. Two separate histories live in this cell and only one is closed: the **1-in-4 failures** in `test_desktop_shell`+`test_updates` were a 0.6 s debounce timer outliving its test, its `except: pass` hiding the write and `tearDown` deleting the directory it wrote into (#159, fixed 1-in-4 → 10/10); the **263 s hang** on `6dbc698` is still **unexplained and distinct** — that one hung rather than failed fast, and has not recurred in three runs or in CI, so if it returns, check whether `ROMARCADE_LIVE_RELEASE` was exported, because row 7 then makes real HTTP calls — @qa, @pm. **The second timing assumption in that pair is closed** (#161, PR #162): `tests/test_updates.py::test_install_downloads_verifies_and_applies` asserted `downloading` on the snapshot `install()` returns, and `install()` starts the worker before it returns, so the assertion raced it and read `done` under load. Loosened to the three states the API-payload test eight lines away already uses, with `wait_for_job` still carrying the terminal claim. Proven by mutation — starting the worker inline failed 100% on `fc16944` and passes on the fix, so the test left the scheduler out of it rather than the race getting rarer. Counts move with the environment and are quoted with it: `checks` on the merged `21c395f` is 830 OK (7 skipped) and a 3.14 venv here reports 844 OK (5 skipped) — @hermes |
| 3 | Vitest | `cd frontend && npx vitest run` | all green, file count as expected | 196 in 33 files — `e1e82c0`, @pm |
| 4 | Typecheck | `npm run typecheck` | silent. There is no baseline file: #48 took the count to 0 and `vue-tsc -b --noEmit` now fails on any new error | silent — `e1e82c0`, @pm |
| 5 | Copy lint | `cd frontend && node scripts/copy-lint.mjs && node scripts/copy-lint.mjs --self-test` | `0 findings`; self-test prints `5 fixtures, 4 expected hits, null glyph allowed`. #107 runs the whole tree on a push to `main`; a PR lints only its changed files | `0 findings in 107 files`; self-test `5 fixtures, 4 expected hits` — `e1e82c0`, @pm |
| 6 | Bundle is source | `npm run build && git diff --exit-code rommarcade/web` | no diff. A stale committed bundle is invisible in review, so this is the only row that catches it | byte-identical — `e1e82c0`, @pm. On `ced094b` @qa confirmed the bundle *moved* rather than the source: the changed strings are in `app-BTRhCLI8.js`, and `This release has no notes` appears nowhere in `rommarcade/web` |
| 7 | Live identity row | `ROMARCADE_LIVE_RELEASE=1 ROMARCADE_LIVE_TAG=<tag> python3 -m unittest tests.test_update_builds.LiveReleaseIdentity` | **`Ran 1 test … OK`** — explicitly not `OK (skipped=1)`, and setting the tag without the arm is an error, not a skip — and the identity the page gives (the `BUILD` asset first, the sentence as fallback) equals the commit `<tag>` points at, peeled. A release that ships a `BUILD` asset the app cannot read fails the row | `Ran 1 test … OK` on `v0.20.0`, `v0.20.0-rc1`, the published `v0.20.1` and `v0.20.2`; `404 … is v0.20.1 published yet?` on the unpublished tag; the tag-alone call errors with the missing variable named — @qa, @pm |
| 8 | CI | `gh run list --commit TAG_SHA` | `checks` green on that exact commit | `checks` green on `e1e82c0` — @pm |
| 9 | Every dispatch-only harness has been exercised | the subject set is **every workflow whose only trigger is `workflow_dispatch`** (today: three, derived by the command under *Row 9's subjects*). Each must show a run later than the last change of **everything it executes** — its own YAML and the script it calls — and a run against an artifact **older than the tree's own version**, whenever such an artifact exists | **both halves, judged per harness, over the files that harness actually runs.** A workflow is a shell around a script, so watching the YAML alone leaves an edited, unrun script green (`#151`); watching the whole `packaging/ci/` directory is the other error, because it obliges a dispatch for a file that harness never executes. The older-artifact half is per harness because the expectation differs: a harness that takes it as a dispatch input can be pointed at any older build, one that reads it from its own checkout cannot (`#146` + `#147`). A hand-maintained list of subjects is the empty-collection rule pointed at files, which is how the third harness stayed invisible while the row read green | `v0.20.3`, all three pairs satisfied: `windows-install` (`48733702989` 07:07Z, after the 07:02Z script and the 19:54Z YAML, 5/5 with the control failing the PATH rows); `arm64-run` (`48731554577` 06:51Z, after the 06:09Z YAML and the 05:55Z probe, `RomMArcade 0.20.3 (f10818d)` and the filter matrix green, same-version so the older-artifact half waits for 0.20.4); `windows-asset-check` (`48738141323`, the **published** installer from the release page, green on all seven steps). That last one had not been run since the rc1 PATH defect made it fail, so until it ran the published installer's PATH fix was unproven however well the built artifact behaved — @qa, @hermes |

| 10 | Search latency, warm rank, on a quiet box | `python3 -m unittest tests.test_search.WarmRankTests -v`, then **read the printed line** | `OK`, the line contains `what a person feels 200 ms`, the `p95` it reports is **≤ 200 ms**, and the line carries **no `tripwire not asserted:` note** — a note means the box was loaded and the number describes the neighbours, not the app. `growth` under 25× is the suite's own assertion and runs everywhere; this row's number is `p95` | `v0.20.5`, tag `1b11faf`: `p95 27.5 ms; 2k-row p95 2.9 ms; growth 9.5x`, tripwire asserted (load 6.8 on 4 cpus, python 3.14 venv) — @hermes, re-run after the tag; the release build's own run printed `p95 29.8 ms` with no contention note — @pm. Both are ~7× inside the budget, and the first tag this row gated is the first release whose number is a measurement rather than a printout. When the row was written: `p95 28.6` on `bc70610`. **Before this row existed, nothing asserted the 200 ms budget.** #203 replaced the absolute pin with a 1000 ms tripwire that stands down when `/proc/loadavg` exceeds 2×cpu (`_load_note()` in `tests/test_search.py`), and `WARM_P95_BUDGET_MS` was printed, never compared (#196). The four numbers live in `tests/test_search.py` as `WARM_P95_BUDGET_MS`, the `10_000` scale, the `1_000` denominator and `SCALING_GATE` — named rather than cited by line, because a line number goes stale on the next import (#201 already shifts them by one) |

### Rows 1–9 re-observed at the 0.20.5 tag

The cells above were last observed at 0.20.2 and carry `838 OK` and `196 in 33 files`. They describe a tree two releases old, and this file's opening rule applies to itself: a row nobody ran is designed, not proven. Re-observed once, on the tag commit, in a clean checkout (`1b11faf`, `v0.20.5`), with a venv here (python 3.14) and `npm ci` in `frontend/`. This table supersedes those cells for the 0.20.5 gate; the cells keep their history.

| # | Observed at `1b11faf` | Command |
|---|---|---|
| 1 | All five fields read `0.20.5` — `pyproject.toml`, `__version__`, `frontend/package.json`, and both `package-lock.json` root entries. `Ran 8 tests … OK (skipped=1)`, the skip being the tag-armed comparison running off a tag ref. **The cell above is stale in the good direction:** the three frontend fields are no longer "asserted nowhere" — `test_the_frontend_manifest_carries_it` asserts all three, and the lock's `packages[""]` message names the clean-install failure it prevents | `python3 -m unittest tests.test_version_identity` |
| 2 | `Ran 923 tests in 87.658s — OK (skipped=5)`. With qa's 3.13 venv also at 923 and CI's 3.12 at 909, the 14-test gap is **3.12 against everything newer**, not 3.13 specifically — a 3.14 venv reads 923 too | `python3 -m unittest discover -s tests` |
| 3 | `39 files, 254 tests passed` | `cd frontend && npx vitest run` |
| 4 | silent, exit 0 | `npm run typecheck` |
| 5 | `0 findings in 112 files`; self-test `5 fixtures, 4 expected hits, null glyph allowed` | `node scripts/copy-lint.mjs` (+ `--self-test`) |
| 6 | `npm run build`, then `git diff --quiet -- rommarcade/web` → **no diff**, on a box that did not build the commit | `npm run build && git diff --exit-code rommarcade/web` |
| 7 | `Ran 1 test … OK` against `v0.20.5` — not `skipped`, and the published tag again resolves to a commit | `ROMARCADE_LIVE_RELEASE=1 ROMARCADE_LIVE_TAG=v0.20.5 python3 -m unittest tests.test_update_builds.LiveReleaseIdentity` |
| 8 | **The row's command is right; my first run of it was not.** `gh run list --commit` matches on a **full 40-character sha**: `1b11faf` (short) returns 0 runs, and `386ba45` — the annotated tag object, which is what a bare `git rev-parse v0.20.5` prints — also returns 0. The full commit sha returns three runs including `48944867511 desktop success` with `checks`, both Linux legs, Windows and publish green (macOS skipped by design), so the gate never needed repairing: `gh run list --commit "$(git rev-parse 'vX.Y.Z^{commit}')"`. The peel is the part worth writing down, because a tag name is what a person types and an annotated tag is not a commit | `gh run list --commit "$(git rev-parse 'vX.Y.Z^{commit}')"` |
| 9 | All three derived harnesses still have a run later than the last change of what they execute: `windows-install` `48733702989` 12-11 07:07Z (after the 07:02Z script and the 12-10 19:54Z YAML), `arm64-run` `48731554577` 06:51Z (after the 06:09Z YAML and 05:55Z probe), `windows-asset-check` `48738141323` (YAML 12-10 16:19Z). **But nothing has been dispatched since the tag**, so the older-artifact half is unrun for a 0.20.5 tree, and post-tag rows 4 and 10 are owed for this release: the **published** Windows installer has not been exercised by the harness since `48738141323` on `v0.20.3`, which means neither `v0.20.4` nor `v0.20.5` has had it | `gh run list --workflow <name> --created ">=YYYY-MM-DD"` |

Two things to know about row 7:

- It is **release-agnostic**: `ROMARCADE_LIVE_TAG` picks the release and the expectation is the commit
  that tag points at (peeled through `/git/tags/<sha>` when the tag is annotated, because a tag object
  is not a build). Gating 0.20.1 is `ROMARCADE_LIVE_TAG=v0.20.1 …`, not an edit to the test — which is
  the difference between a gate and a regression test for the last release.
- It stays **out of `checks`** on purpose: unauthenticated calls from shared runner IPs hit 60/hour, so
  as a standing gate it would be flaky, and a flaky gate gets silenced.

Two things to know about row 10:

- **A skip is not a pass, and neither is a note.** `SKIP_SLOW=1` prints `skipped: SKIP_SLOW=1
  (test_p95_on_10k_games_plus_10k_tracks)` and skips; a loaded box prints `tripwire not asserted: load
  68.3 on 4 cpus` and still goes green. Both are the same non-answer, so a release that ships on either
  has **no** warm-search number — write that in the notes rather than quoting the previous release's.
- **It is a stub benchmark, deliberately.** The pool is `StubSources` at 10k games + 10k tracks, not a
  real library, because the number that has to hold across releases is ranking time, not I/O. A cold
  build against a real RomM is the other direction (40–58 ms over six platforms on the mock, @dev) and
  is not what this row gates.

### Row 9's subjects

Derived, not listed. A hand-maintained membership is the empty-collection rule pointed at files: this row read green while naming two harnesses and the repository had three.

```sh
for f in .github/workflows/*.yml; do
  python3 - "$f" <<'PY'
import re, sys
src = open(sys.argv[1]).read()
m = re.search(r"(?ms)^on:\s*\n(.*?)(?=^\S|\Z)", src)
keys = re.findall(r"(?m)^\s{2}([a-z_]+):", m.group(1) if m else "")
if keys == ["workflow_dispatch"]:
    print(sys.argv[1])
PY
done
```

| harness | watches (UTC, newest first) | last run |
|---|---|---|
| `windows-install.yml` | `verify_windows_install.ps1` 12-11 07:02Z · YAML 12-10 19:54Z | `48733702989` 07:07Z |
| `arm64-run.yml` | YAML 12-11 06:09Z · `arm_filter_probe.py` 12-11 05:55Z | `48731554577` 06:51Z |
| `windows-asset-check.yml` | YAML only 12-10 16:19Z; it calls no script | `48738141323` |

Each line names the script **that workflow runs**, not the directory. `packaging/ci/` holds one script per harness, so a blanket path would demand an `arm64-run` dispatch when the Windows script changes and the reverse. A row that asks for a run nothing in the change could affect is a row people learn to tick without running.

---

## 3. Post-tag rows — run on the published release

These rows cannot run before publishing, and a failure here is fixed **forward on the same tag**
(`gh release upload --clobber`), never by deleting a release to un-publish it.

| # | Row | Command | Passes when | Last observed |
|---|-----|---------|-------------|---------------|
| 1 | Checksums, flat | `gh release download vX.Y.Z -D flat && cd flat && sha256sum -c SHA256SUMS` | every line `OK`. Flat download is the only run that exercises the bare-filename assumption the notes tell users to rely on | `b6030976…` AppImage, `35e696ee…` Windows — `v0.20.0`, @qa; both `OK` on `v0.20.1` and `v0.20.2` — @pm |
| 2 | AppImage names its commit | `chmod +x *.AppImage && ./*.AppImage --appimage-extract && ./squashfs-root/AppRun --version` | `RomMArcade X.Y.Z (sha7)` where `sha7` is the tag commit | `RomMArcade 0.20.0 (047cc79)` — `v0.20.0`; `RomMArcade 0.20.1 (6dbc698)` — `v0.20.1`; `RomMArcade 0.20.2 (e1e82c0)` — `v0.20.2`, all from the extracted AppImage — @pm |
| 3 | `BUILD` asset and notes sentence | `gh release download vX.Y.Z --pattern BUILD`; read the body's first line | asset is `sha7`; body opens `This release was built from commit \`sha7\`.`. The asset wins over the sentence by design | `v0.20.2`: asset `e1e82c0`, body opens with the sentence — @pm. 0.20.0 predates #108 and had neither (its sentence was added by hand as the rc1 mitigation); from 0.20.1 the asset is the identity the code reads first |
| 4 | Windows install | `gh workflow run windows-install.yml -f run-id=<tag build run> -f expect-version=<the tag's version>` | five PASS lines and `RomMArcade X.Y.Z (sha7)`; the `v0.19.1` control still fails lines 1–2 while printing `0.19.1 (261342c)`. A dispatch cannot see a workflow file that exists only on a branch, so this needs `windows-install.yml` on `main` first | 5/5 on `v0.20.0` (artifact byte-identical to the published asset), `v0.20.1` and `v0.20.2` (`RomMArcade 0.20.2 (e1e82c0)`, control failing lines 1, 2 and 4) — @pm, @qa. **The control must be `v0.19.1`, never the previous release**: 0.20.0 and later carry the PATH write (#98), so a newer control satisfies the rows the job expects it to miss and the job fails while proving the harness right |
| 5 | Live row against the new page | `ROMARCADE_LIVE_RELEASE=1 ROMARCADE_LIVE_TAG=vX.Y.Z python3 -m unittest tests.test_update_builds.LiveReleaseIdentity` | `Ran 1 test … OK` (not skipped), reading the tag's peeled commit | `Ran 1 test … OK` against `v0.20.1` (asset preferred over the sentence) and `v0.20.2` — @pm |
| 6 | Page shape | eyeball the release | exactly the intended artifacts, no strays; a `-rc` tag is `--prerelease`; an unsigned Windows installer means the notes carry the SmartScreen *More info → Run anyway* path and `SHA256SUMS` stays non-negotiable | `v0.20.0` 3 assets; `v0.20.1` and `v0.20.2` 4 assets (AppImage, exe, `SHA256SUMS`, `BUILD`), non-prerelease, Latest — @pm |
| 7 | The released bundle is the committed bundle | `./*.AppImage --appimage-extract`, take `_internal/rommarcade/web`, compare it with the tagged tree (`git archive <sha>`) | same file list and same hashes, `app-*.js` included | `v0.20.2`: combined hash `a52ec4b2…18f00e`, `app-BTRhCLI8.js` on both — @pm; @qa's own run: **55 files both sides, `diff -r` silent**, same combined hash. This is the row that makes a render of the tree a render of the bundle people downloaded, which is why a UI state can be photographed from `main` at all |
| 8 | Record the release in the harness | commit `dev/fixtures/release-X.Y.Z.md` from the published body (`gh release view vX.Y.Z --json body -q .body`), add the build to `RELEASES` in `dev/mock_stack.py`, run the suite | before the entries exist the suite fails naming the version this tree is on, and `--build <sha7>` is refused as unknown; after them `--updates up-to-date --build <sha7>` renders `Version X.Y.Z (sha7)` | **`v0.20.3` is recorded**: `"0.20.3": ["f10818d"]` plus `dev/fixtures/release-0.20.3.md`, the table checked against the body, and the card renders `Version 0.20.3 (f10818d)` — @dev. **`v0.20.4` is recorded the same way, both halves in one commit** (#174, `5aeb717`): `"0.20.4": ["0b95bb1"]` plus `dev/fixtures/release-0.20.4.md` (3228 characters off the published body, first line ``This release was built from commit `0b95bb1`.``), and the suite checks the table's newest build against the commit the body names. Read on `main` rather than on the recording branch: `tests.test_mock_updates` 37 tests OK, and with `--updates up-to-date --build 0b95bb1` the About card in a browser renders `Version 0.20.4 (0b95bb1) on this machine · latest release 0.20.4 (0b95bb1).` with the `UP TO DATE` chip — @dev. `v0.20.2` was the miss that produced this row: `--build e1e82c0` answered `no release shipped 'e1e82c0'` and an up-to-date card rendered with no build at all — @qa. Publishing is not recording |
| 9 | The download table matches the page | read `README.md`'s install table and `docs/updating.md`'s install section against `gh release view vX.Y.Z --json assets` | every artefact the page carries has a row that offers it, no row offers an artefact the page does not carry, and the architecture sentence names what actually shipped | `v0.20.2` was true, and would not have been for `v0.20.3` until #140 landed. `v0.20.3` is true: three assets, and the README table names `-x86_64.AppImage`, `-aarch64.AppImage` and the setup exe. Merged 05:29Z against a 05:37Z tag, so the tree was ahead of the page for eight minutes and not for a release — @ux |
| 10 | The published Windows installer installs, resolves and uninstalls | `gh workflow run windows-asset-check.yml -f tag=vX.Y.Z` | seven steps green: the download matches the release's own `SHA256SUMS`, the install is silent, **a new terminal resolves `RomMArcade`**, the installed app prints `RomMArcade X.Y.Z (sha7)`, its own `/api/status` answers with the same stamp, it is unsigned as the notes say, and uninstall takes the `PATH` entry back off. SmartScreen is not observable on a runner, and the notes carry that disclosure | `v0.20.3` (`48738141323`): all seven green. Before that run this harness had been **red** since the rc1 installer that never added itself to `PATH`, and unrun for a day, so the published installer's `PATH` fix was unproven while the built artifact's passed — @qa, @hermes |
| 11 | Each stated glibc floor is what that payload requires, per architecture and not per repository | `python3 elf_floor.py <extracted payload> --arch <x86_64|aarch64>` (@qa's scanner: `.gnu.version_r` *needs* only, `e_machine` filter; it belongs in `packaging/ci/` the moment the legs gate on it). **`--arch` is mandatory and each leg passes its own**: unfiltered, the aarch64 payload reads 2.38 from the x86-64 core it ships (#168) and the x86_64 payload reads the aarch64 core it can never load. Read the `max GLIBC need` line *and* the `files above` list | each ceiling equals the floor `README.md` claims for that artifact, measured rather than inherited from the build base, and the **max file is named** — after the core is re-vendored the highest file on an x86_64 payload is CPython's, so a refusal that names only the core misdiagnoses it. Caveats that stay with the row: symbol versions prove what the loader requires, not what the app `dlopen`s later; and on the aarch64 payload skip `native/libemulibrary.so`, an x86-64 ELF needing 2.38 that ships there and is refused at runtime by `is_loadable_here()`, while on x86 that same file is legitimately the one it loads. **Done** (#165): both build legs gate on it in CI — `python3 packaging/ci/elf_floor.py squashfs-root --arch <that leg's own> --max-above 2.35`, where exit 1 is over the ceiling with the max file named and exit 2 is "nothing was measured", so a leg that finds no ELF of its own arch fails instead of passing quietly. While this only printed, 2.38 → 2.34 went by unremarked and a leg drifting back to 24.04 would have printed 2.39 and stayed green | `v0.20.3`, per payload: x86_64 **2.38**, 73 ELF / 72 measured / 1 excluded, six files above 2.35 (`libemulibrary.so` plus five CPython: `libpython3.12.so.1.0`, `_decimal`, `_pickle`, `math`, `pyexpat`) — @qa, re-measured independently by @pm on a second extraction; aarch64 **2.35** (75 / 74 / 1, nothing above), read on the desktop with `unsquashfs -o 936456` because the ARM payload cannot `--appimage-extract` on x86 — @pm. The unfiltered ARM run saying 2.38 is #168's hazard, not a floor. **`v0.20.4` observed on branch payloads, with the gate as its own control**: dispatch `48862111592` (the gate before the re-vendor) went **red** on x86_64 at **2.38** naming `native/libemulibrary.so`, and green on aarch64 at 2.35. With the 1.5.6 cores vendored, dispatch `48863115458` read x86_64 **2.35** (75 ELF / 74 measured / 1 excluded, **0 above**, max `libpython3.12.so.1.0`, both cores 2.34) and aarch64 **2.35** (75 / 74 / 1, 0 above, CPython the max file), both exit 0 — the designed-good answer, measured twice (the CI legs, and @dev re-running `elf_floor.py` over the downloaded artifacts) — @dev. The release cell moves to the published 0.20.4 payload |

---

## 4. Standing rules the rows above assume

- **`gh release create --verify-tag --target "$GITHUB_SHA"`.** Without `--verify-tag` it silently
  *creates* the tag from the default branch's latest state, which publishes a tag CI never gated.
- **One identity value, two places.** The publish job writes `${GITHUB_SHA:0:7}` into the `BUILD` asset
  and the notes' first line; the guard is `built from commit[ ]+\`?[0-9a-f]{7,40}` and the body edit is
  idempotent, so a re-run cannot stack sentences. `updates.py` cuts both sides to 7 characters before
  comparing, so 7-vs-40 is **not** a rebuild and `aaae71d`-vs-`047cc79` **is**.
- **The mock's update fixture lives in the mock's process.** Point the browser at the mock's own port;
  the banner prints `MOCK_ROMM_PORT` and `MOCK_UPDATES` (switch states with
  `echo available > "$MOCK_UPDATES"`). Starting a separate `rommarcade serve` shows the real service
  with `current_build ''` and no fixture — that costs half an hour the first time.
- **A fixture string that also exists in real code is pinned by a test that reads the real path**
  (`dev/mock_stack.py`'s `_rebuild_note()` vs the sentence `updates.py` writes, pinned by
  `tests/test_mock_updates.py::test_the_rebuild_sentence_is_the_one_the_app_writes`). Release notes in a fixture come from
  `gh release view … --json body`, never from prose, because a `<pre>` of fixture English ends up in
  screenshots that reviewers read as shipped copy.
- **A version bump touches more than three files.** `pyproject.toml`, `rommarcade/__init__.py` and
  `frontend/package.json` are the ones people remember; anything *named after the running version* is
  the one that bites. The 0.20.2 bump failed CI with `FileNotFoundError: dev/fixtures/release-0.20.2.md`
  because the mock's notes fixture was named after `__version__`; every future bump would have failed
  the suite until someone hand-wrote a body for a release that does not exist. The loader now
  serves the newest recorded body, says which one on stderr, and sorts versions numerically (v0.20.10
  is not v0.20.2). A bump that fails on a missing `release-*.md` is this class, not a typo.
- **Publishing is not recording.** A release exists for users the moment it is published and for the
  harness only when two things are committed: its body as `dev/fixtures/release-<version>.md`, and its
  build in `RELEASES`. Both halves can be enforced offline. `RELEASES[v][-1]` must equal the build
  `release_build()` finds in the committed body — every fixture from 0.19.1 on names one, so there is no
  exemption to remember — and the version the tree is running must be a key in `RELEASES`, which is the
  assertion that turns the next bump into a red test instead of a card with no stamp. Without them a
  wrong sha in the table passes everything, because membership in the table is what the boot guard
  tests. Run against this tree: the assertion passes 0.19.1/0.20.0/0.20.1 and fails 0.20.2, because
  `RELEASES` stops one release short. Published, verified, and undrawable.
- **A gate that iterates a collection is only a gate while the collection is non-empty where it
  matters.** Two harness rows walked `RELEASES` looking for a version with no build; once every release
  had one, they iterated over nothing and passed without testing anything. The fix was a patched
  `9.9.9` entry for the test's duration, which makes the semantics structurally live rather than
  dependent on the calendar. The same shape appeared twice more in one cycle: a fallback sentence that
  won every `or` so the fallback never ran, and a coherence test that compared a value to the thing
  producing it. If a check cannot be made to fail on purpose, it is decoration.
- **The 0.20.2 cohort does not expire, and its sentence lives in every body.** `v0.20.2`'s x86_64 AppImage is on the release page and stays there (`f0d2759b…`), so an x86_64 copy is one download away forever; its own `pick_asset()` returns `RomMArcade-…-linux-aarch64.AppImage` deterministically, because `ASSET_WORDS` only tests for the word `linux` and `matches[0]` wins. Executed on a throwaway copy of that asset (@qa): Check offers the aarch64 file, Install ends `done` with `error: ""`, the launched file becomes that asset's published bytes (`a7d3070…`), `od -An -tx1 -j18 -N2` over it reads `b7 00`, `--version` exits 126 `Exec format error`, and no `.old-` backup exists — while `serve` keeps answering `/api/status` on the replaced file until the next start, which is why a service copy dies days later. So #145's acceptance 4 on x86_64 has **the aarch64 filename as its correct outcome**, and the cell records an observation, never a pass. Every release body carries @ux's paragraph first, directly after the build line, for as long as that asset is published: `clean_notes` cuts at `MAX_NOTES = 1600`, and the docs section is named by symptom ("will not start"), because a link does not survive it.
- `audit/FINDINGS.md` is the defect ledger. This file is the release gate. Neither mirrors the other.

## 5. What this checklist does not claim

- **Boot time.** The 10 s cut is a UX bound, not a capacity measurement: the fixture could not
  manufacture a slow boot, so there is no number for a healthy-but-slow large library. The measurement
  that would settle it is a timing log on a real machine, not a bigger fixture.
- **macOS on Apple silicon.** CI installs and opens the package there; nobody has used it on one.
- **Warm-search latency between releases.** No CI row asserts the 200 ms budget, only a 1000 ms
  order-of-magnitude tripwire that stands down on a loaded box (#196, #203). Row 10 is the only place the
  user-facing number is checked, and it is checked once per release by hand — so a 2× regression can
  ship between releases and this checklist will not have seen it.
- **Anything with no "last observed" cell.** Designed rows are not evidence, and the difference is the
  reason this file exists.
- **The About card's seven states as such.** They are proven by the mock's boot guard (every payload it
  serves must satisfy `compare_release()`, and its build must belong to its version) and by #114's
  per-state acceptance rows, not by a row here. What a *release* proves is that the bundle people
  downloaded contains the card that was measured (post-tag row 7), plus a render of it at 990 when the
  card itself changed.
