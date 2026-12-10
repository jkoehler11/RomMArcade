# Release 0.19.0 — checklist

Owner: @qa wrote the list, @pm signs B, @ux executes the build/evidence rows. Nothing here is optional
because everything here is silent when wrong.

**Provenance.** Record the exact commit and the run that gated it, and tag *that* SHA:

```
git rev-parse HEAD                     # -> TAG_SHA
gh run list --branch <branch> --limit 3  # -> RUN_ID, must be green on TAG_SHA
git tag -a v0.19.0 TAG_SHA -m "RomMArcade 0.19.0"
```

Tagging whatever `HEAD` happens to be at tag time is how an ungated commit ships.

## A. Freeze

- [ ] `main` frozen; work lands on `release/0.19.0`.
- [ ] `git status --porcelain` empty on the tag commit.
- [ ] Nothing tagged while `ui/declutter` exists on one disk only — push first. (Still true as of writing.)

## B. Version identity — a hard block, verified by @pm, not the author

- [ ] `pyproject.toml` == `rommarcade/__init__.py::__version__` == the version `/api/status` reports
      == the release-notes title.
- [ ] Strictly greater than the previous tag, or the updater never offers the build.
- Enforced by `tests/test_version_identity.py` (identity always; the "greater than" test arms on
  `ROMMARCADE_RELEASE=1`, which CI sets for tag refs only).

## C. Pin

- [ ] `emulibrary` at `v1.5.5` matches the bundled native cores.
- [ ] `test_the_bundled_native_core_is_the_pinned_one` is **green, not skipped** — it has been red on `main`
      before, and it is the only test that catches a shipped core older than the pin.

## D. Build

- [ ] Clean tree → `npm ci` → `npm run build` → `git diff --exit-code rommarcade/web`.
- [ ] The artifact's `main-*.js` hash equals the committed one.
- [ ] `packaging/build_desktop.py` produces `dist/RomMArcade/RomMArcade`.
- [ ] The release carries **`SHA256SUMS`** next to the artifacts, with **bare** names (no `release/<dir>/`
      prefix) — `find … -print0 | sort -z | xargs -0 sha256sum | sed 's#…/##'` in the publish step. Verified
      locally against a nested layout including a filename with a space, and `sha256sum -c` passes on a flat
      download. **Verify after publish**, not at build time: `gh release download <tag> -D flat && cd flat &&
      sha256sum -c SHA256SUMS` — that is the only run that exercises the flat-name assumption the release
      notes tell users to rely on.
- [ ] The release carries a **`BUILD`** asset holding nothing but the 7-character commit, and its notes open
      with the same commit in the "built from commit" sentence (#108). Both are written by the publish job from
      `${GITHUB_SHA:0:7}`; `python3 -m unittest tests.test_update_builds` reads the workflow and fails if either
      write moves. Verify after publish: `gh release download <tag> --pattern BUILD -D flat && cat flat/BUILD`
      matches the sha in `--version`.
- [ ] **Before** tagging: `ROMARCADE_LIVE_RELEASE=1 python3 -m unittest tests.test_update_builds.LiveReleaseIdentity`
      is green, and its output is pasted into the release PR. That row reads the real release page, which is the
      only place the publish job's two writes are proved together. It is deliberately not in `checks`:
      unauthenticated GitHub calls from shared runner IPs are capped at 60/hour, so putting it in CI would make a
      real gate flaky. A person running it and pasting the output is the cheapest honest gate.

## Pipeline triggers (the arming line only exists if a tag reaches it)

```yaml
on:
  workflow_dispatch:
  push:
    tags: ["v*"]
    branches: [main, "release/**"]
  pull_request:
```

The publish step now creates the release with **`--verify-tag --target "$GITHUB_SHA"`**: without
`--verify-tag`, `gh release create` silently *creates* the tag from the default branch's latest state when it
is missing, which would publish a release whose tag is not the commit CI gated. `--prerelease` is applied
whenever the tag carries a suffix (`v0.19.0-rc1`), so 0.18.10 installs are never offered an rc.

`tags: ["v*"]` sits under `push`, so a tag push does fire `checks`; `build` then has `needs: checks`
and starts only for a tag or a manual dispatch. The armed version-identity step is
`if: startsWith(github.ref, 'refs/tags/v')` with `ROMMARCADE_RELEASE=1`, and the checkout uses
`fetch-depth: 0` so `git describe` can see the tags — without that, the test would skip at exactly the
moment it has to run. **Not yet observed:** the chain tag -> checks (armed) -> needs -> matrix skips macOS
-> checksums survive -> two artifacts has never executed. @pm's `v0.19.0-rc1` prerelease is the dry run.

## E. Tests, on the commit that ships

- [ ] python `unittest`: 658 passed, 9 skipped — **named, because a skip is not a pass**:
      `test_first_run_config` ×3 and `test_play_fallback` ×2 skip on `emulibrary is not on PYTHONPATH` (they run in
      CI, which installs it — so the local count is *below* CI's, not above), `test_media` ×2 on `7z is not
      installed`, `test_procflags` ×1 on `Windows-only`, and the release-armed version test ×1.
      The one to watch at tag time is `test_the_bundled_native_core_is_the_pinned_one` (section C): it is **not**
      in this list locally because `emulibrary` is absent — i.e. **it skips here and must be seen green in CI**.
- [ ] vitest: 132 passed / 23 files.
- [ ] `npm run typecheck`: **zero** errors. The ratchet and `frontend/typecheck-baseline.txt` are gone (#48);
      a non-zero count now fails outright instead of being compared to a stored number.
- [ ] CI `checks` green **on that commit**, with the four controls on record (§Controls).

**Environment caveat for the python row** (@qa, clean container): the suite is not hermetic — 13 failures and
8 errors without the bundled core, `hi2txt`, an emulator binary and a 1 GiB disk reserve; six skip guards exist
in the whole tree, so those tests fail rather than skip. A GitHub runner resembles that container except for
disk (runners have GBs free, so the `PATCH_DISK_RESERVE` tests should pass there). Expect `checks` to be red on
its first run for that reason, and decide before tuning: build the core in `checks`, or give the dependent
tests an explicit environment skip with a reason. Do not make the row green by deleting the guards' targets.

## Deadline calibration — the measurement that could not be made

@qa's plan (scale installed games to 2000, cold scan) was attempted on the mock: 2000 extra directories in
the EmuLibrary `saves/` tree. **`/api/status` did not move: 5–9 ms, against 5–6 ms before**, and `/api/installs`
answered in 1.9 ms. The status payload carries `version`, `device`, `os` and `generated_at` — no per-game
inventory — so on this build boot cost is not a function of library size, and the fixture cannot manufacture
the case.

Consequence, stated plainly: **10 s is a UX bound, not a capacity measurement.** There is no number for a
healthy-but-slow 2000-install boot. Keeping the hard cut (an endless spinner is worse than a retry, and the
4 s "still connecting" line now covers the silent part), and the measurement that would settle it is a timing
log on a real machine with a big EmuLibrary, not a bigger fixture. If that number later comes back over 6 s,
@pm's rule applies and the deadline goes to 20 s.

## F. Smoke

- [ ] Linux GTK 1000 / 1280 / 1920 — control: the pre-W1 bundle at 1000 clips the search field.
- [ ] Win11 QEMU 1000 / 1280 / 1920 (virtio-gpu/llvmpipe): install → launch → uninstall.
- [ ] Q1–Q12 closed with artefacts whose `bundle_hash` matches the tag.
- [ ] Kiosk exercised on the VM only.

## G. Updater — the one step that cannot be undone

- [ ] Publish, then on the VM install **0.18.10** (the previous release, not the new one) and update.
- [ ] PASS: Inno runs silent through `schtasks /it /rl HIGHEST`, the app reopens, `/api/status` reports 0.19.0.
- [ ] The release page carries exactly two artifacts and no `.pkg`.

## H. Public-facing

- [ ] Notes state macOS out of 1.0 as a documented gap.
- [ ] Known issues carried (B2 P3, the 95-error typecheck baseline, the 1000×640 window floor).
- [ ] Required RomM token scope documented (`collections.write` for Play Next; what a read-only token sees).
- [ ] Where to report.
- [ ] Issue ledger mirrored 1:1 from `FINDINGS.md`.
- [ ] Unsigned-Windows story decided: an unsigned Inno installer raises SmartScreen on first run. Accept and
      say so, or sign. If unsigned, the `.sha256` assets are non-negotiable.

## I. Rollback

- [ ] There isn't one in the usual sense: the updater only moves forward, and a deleted release does not
      un-update anyone. Rollback = publish a fixed patch tag.
- [ ] Keep 0.18.10's assets for manual reinstall; `--clobber` can replace a bad build on the same tag when
      the code is fine and only the build was wrong.
- [ ] Archive tag + branch off the workstation to the NAS.

## J. Evidence closure

- [ ] Every `FINDINGS.md` row carries status + artefact path.
- [ ] `REGRESSION.md` lists what was re-run after the last commit, with commands and results.

---

## Controls — the gate has to be provable

A check that has never gone red is not a gate. Four controls, one per check, each failing **at its own
step**. Run locally against `ui/declutter`; the Actions plumbing is unproven until the branch is pushed
(no credential in this profile), so treat the CI column as "designed, not yet observed".

| # | Control | Injected | Expected step | Observed |
|---|---------|----------|---------------|----------|
| 1 | typecheck | `src/__control.ts` = `const broken: number = "not a number"` | `npm run typecheck` (= `node scripts/typecheck-ratchet.mjs`, which runs `npx vue-tsc -b --noEmit` **before** vite touches `rommarcade/web` — it is `npm run typecheck && vite build`, not a postbuild hook) | `typecheck: 96 errors, baseline is 95 — this change added 1.` + `src/__control.ts(1,7): error TS2322` — exit 1 |
| 2 | python | `tests/test_zz_control.py` with `self.fail("control")` | `python -m unittest discover -s tests` (the exact job step) | `Ran 659 tests ... FAILED (failures=1, skipped=9)` |
| 3 | vitest | `tests/zzControl.spec.ts` with `expect(1).toBe(2)` | `npm test` → `vitest run`, run from `frontend/` as the job does | `AssertionError: expected 1 to be 2` — `Tests 1 failed (1)` |
| 4 | bundle diff | one line appended to `rommarcade/web/index.html` | the job's two lines: `git status --porcelain --untracked-files=no` (empty) then `git diff --exit-code -- rommarcade/web` | `CONTROL4 exit=1`, `1 file changed, 1 insertion(+)`; restored → exit 0 |
| 5 | typecheck, **tests/ scope** | `tests/zz_ratchet_control.spec.ts` = `const broken: number = 'x'` | `npm run typecheck` | `typecheck: 37 errors, baseline is 36 — this change added 1.` and the line itself: `tests/zz_ratchet_control.spec.ts(3,7): error TS2322` — exit 1. Proves the ratchet builds the `tsconfig.node.json` project as well as the app one; an app-only ratchet would reproduce the original blind spot one level down |

**What control 1 found, which is the point of having controls at all:** `vue-tsc --noEmit` on this repo
checks **nothing**. The root `tsconfig.json` is `{"files": [], "references": [...]}`, and without `-b` or
`-p` tsc type-checks zero files — so every "typecheck green" quoted in this project, including by me for
four rounds, was vacuous. The real project holds **95 type errors**, two of which were genuine
(`saveArtifact.ts` declared `Record<string, unknown>`, which typed interfaces like `SaveRow` cannot satisfy).
Both are fixed; the rest are now counted, not ignored.

`npm run typecheck` therefore runs `scripts/typecheck-ratchet.mjs`: the count may not go up, and lowering
`typecheck-baseline.txt` is the only way to make it smaller. `npm run build` calls it — `npm run typecheck &&
vite build` — so the ratchet runs **before** vite writes `rommarcade/web`; a failing ratchet cannot leave a
rewritten bundle behind for the next diff run to trip over.

**Superseded by #48:** the count reached zero, so the ratchet, its baseline file and this ceiling are gone.
`npm run typecheck` is now the plain `vue-tsc -b --noEmit`, and `npm run build` still runs it before vite.

### Provenance of the 95 -> 36 (the row @qa held)

`git diff ac9e7ea..5e35d6f -- frontend/tsconfig.node.json`:

```diff
-    "lib": ["ES2023"],
+    "lib": ["ES2023", "DOM", "DOM.Iterable"],
+    "baseUrl": ".",
+    "paths": { "@/*": ["./src/*"] },
```

The checked set did **not** shrink — it grew. `vue-tsc -b --noEmit --listFiles` at each end:

| | ac9e7ea | 5e35d6f |
|---|---|---|
| files listed (total) | 1475 | **1683** |
| of which `frontend/src` | 105 | **175** |
| of which `frontend/tests` | 23 | **24** (the added `a11yState.spec.ts`) |

So all 23 spec files were already being checked at `ac9e7ea` — they were erroring. Fixing the project's
lib/alias turned 57 of those errors off (59 were TS2307/TS2304; two of that class were real and are fixed),
and `AllView` removed 2 more: 95 -> 38 -> 36, with **more** files under the check, not fewer.

### Triage of the 95 (as asked)

By code, the whole `-b` build: TS2307 ×37, TS2304 ×22, TS2339 ×10, TS7006 ×9, TS18048 ×7, TS2532 ×5,
TS2559 ×2, TS2584/TS2551/TS2322 ×1 each. **TS2345, the class that hid `saveArtifactDate`, is now zero.**

The first two codes were not debt at all: **59 of the 95 were `tests/**/*.ts` compiled by `tsconfig.node.json`,
which had `lib: ["ES2023"]` and no `@/*` path alias** — so "cannot find module '@/api/client'" and "cannot find
name 'window'". That project now has DOM lib and the alias: **95 → 36**, and the tests are genuinely
typechecked instead of being counted as noise.

Of the 36, one was a real, user-visible bug: `AllView.vue` read `continueEntries.length` where
`continueEntries` is a `ComputedRef`, so the "Continue playing" header rendered *"undefined games played from
this machine"*. Fixed (B8). The remainder are loose `ref({})` shapes (`Property 'mode' does not exist on type
'{}'`) — real risk, not this release's work — and they stay in the ratchet at 36.
