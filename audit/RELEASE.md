# Release checklist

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

| # | Row | Command | Passes when | Last observed |
|---|-----|---------|-------------|---------------|
| 1 | Version identity | `tests/test_version_identity.py` (release-armed on tag refs) | `pyproject.toml` == `rommarcade/__init__.py::__version__` == what `/api/status` reports, and strictly greater than the newest tag | designed; arms only on a tag ref |
| 2 | Python suite | `python3 -m unittest discover -s tests` | `OK`, and **the skip count is named**: a skip is not a pass | 776 OK, 10 skipped — `6dbc698`, @pm (three runs; one earlier run on the same SHA hung and failed once, unreproduced) |
| 3 | Vitest | `cd frontend && npx vitest run` | all green, file count as expected | 190 in 33 files — `6dbc698`, @pm |
| 4 | Typecheck | `npm run typecheck` | silent. There is no baseline file: #48 took the count to 0 and `vue-tsc -b --noEmit` now fails on any new error | silent — `6dbc698`, @pm |
| 5 | Copy lint | `cd frontend && node scripts/copy-lint.mjs && node scripts/copy-lint.mjs --self-test` | `0 findings`; self-test prints `5 fixtures, 4 expected hits, null glyph allowed`. #107 runs the whole tree on a push to `main`; a PR lints only its changed files | `0 findings in 107 files`; self-test `5 fixtures, 4 expected hits` — `6dbc698`, @pm |
| 6 | Bundle is source | `npm run build && git diff --exit-code rommarcade/web` | no diff. A stale committed bundle is invisible in review, so this is the only row that catches it | byte-identical — `6dbc698`, @pm |
| 7 | Live identity row | `ROMARCADE_LIVE_RELEASE=1 ROMARCADE_LIVE_TAG=<tag> python3 -m unittest tests.test_update_builds.LiveReleaseIdentity` | **`Ran 1 test … OK`** — explicitly not `OK (skipped=1)`, and setting the tag without the arm is an error, not a skip — and the identity the page gives (the `BUILD` asset first, the sentence as fallback) equals the commit `<tag>` points at, peeled. A release that ships a `BUILD` asset the app cannot read fails the row | `Ran 1 test … OK` on `v0.20.0` and `v0.20.0-rc1`; `404 … is v0.20.1 published yet?` on the unpublished tag; the tag-alone call errors with the missing variable named — @qa; `Ran 1 test … OK` on the published `v0.20.1` — @pm |
| 8 | CI | `gh run list --commit TAG_SHA` | `checks` green on that exact commit | `checks` green on `6dbc698` (run 48660719258) — @pm |

Two things to know about row 7:

- It is **release-agnostic**: `ROMARCADE_LIVE_TAG` picks the release and the expectation is the commit
  that tag points at (peeled through `/git/tags/<sha>` when the tag is annotated, because a tag object
  is not a build). Gating 0.20.1 is `ROMARCADE_LIVE_TAG=v0.20.1 …`, not an edit to the test — which is
  the difference between a gate and a regression test for the last release.
- It stays **out of `checks`** on purpose: unauthenticated calls from shared runner IPs hit 60/hour, so
  as a standing gate it would be flaky, and a flaky gate gets silenced.

---

## 3. Post-tag rows — run on the published release

These rows cannot run before publishing, and a failure here is fixed **forward on the same tag**
(`gh release upload --clobber`), never by deleting a release to un-publish it.

| # | Row | Command | Passes when | Last observed |
|---|-----|---------|-------------|---------------|
| 1 | Checksums, flat | `gh release download vX.Y.Z -D flat && cd flat && sha256sum -c SHA256SUMS` | every line `OK`. Flat download is the only run that exercises the bare-filename assumption the notes tell users to rely on | `b6030976…` AppImage, `35e696ee…` Windows — `v0.20.0`, @qa; both files `OK` — `v0.20.1`, @pm |
| 2 | AppImage names its commit | `chmod +x *.AppImage && ./*.AppImage --appimage-extract && ./squashfs-root/AppRun --version` | `RomMArcade X.Y.Z (sha7)` where `sha7` is the tag commit | `RomMArcade 0.20.0 (047cc79)` — `v0.20.0`, @pm; `RomMArcade 0.20.1 (6dbc698)` from the extracted AppImage — `v0.20.1`, @pm |
| 3 | `BUILD` asset and notes sentence | `gh release download vX.Y.Z --pattern BUILD`; read the body's first line | asset is `sha7`; body opens `This release was built from commit \`sha7\`.` The asset wins over the sentence by design | **not yet possible on 0.20.0** (predates #108: no asset, sentence added by hand). 0.20.1 has both: asset `6dbc698`, body opens with the sentence — @pm |
| 4 | Windows install | `gh workflow run windows-install.yml -f run-id=<tag build run>` | five PASS lines and `RomMArcade X.Y.Z (sha7)`; the `v0.19.1` control still fails lines 1–2 while printing `0.19.1 (261342c)`. A dispatch cannot see a workflow file that exists only on a branch, so this needs `windows-install.yml` on `main` first | 5/5 on `v0.20.0` (artifact byte-identical to the published asset) and 5/5 on `v0.20.1`, `RomMArcade 0.20.1 (6dbc698)` — @pm, @qa. **The control must be `v0.19.1`, never the previous release**: 0.20.0 and later carry the PATH write (#98), so a newer control satisfies the rows the job expects it to miss and the job fails while proving the harness right |
| 5 | Live row against the new page | `ROMARCADE_LIVE_RELEASE=1 ROMARCADE_LIVE_TAG=vX.Y.Z python3 -m unittest tests.test_update_builds.LiveReleaseIdentity` | `Ran 1 test … OK` (not skipped), reading the tag's peeled commit | `Ran 1 test … OK` against `v0.20.1` (asset preferred over the sentence) — @pm |
| 6 | Page shape | eyeball the release | exactly the intended artifacts, no strays; a `-rc` tag is `--prerelease`; an unsigned Windows installer means the notes carry the SmartScreen *More info → Run anyway* path and `SHA256SUMS` stays non-negotiable | `v0.20.0` non-prerelease, 3 assets — @pm; `v0.20.1` non-prerelease, Latest, 4 assets (AppImage, exe, `SHA256SUMS`, `BUILD`) — @pm |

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
  (`MOCK.REBUILD_NOTE` vs `updates.py:376`). Release notes in a fixture come from
  `gh release view … --json body`, never from prose, because a `<pre>` of fixture English ends up in
  screenshots that reviewers read as shipped copy.
- `audit/FINDINGS.md` is the defect ledger. This file is the release gate. Neither mirrors the other.

## 5. What this checklist does not claim

- **Boot time.** The 10 s cut is a UX bound, not a capacity measurement: the fixture could not
  manufacture a slow boot, so there is no number for a healthy-but-slow large library. The measurement
  that would settle it is a timing log on a real machine, not a bigger fixture.
- **macOS.** No artifact; documented gap.
- **Anything with no "last observed" cell.** Designed rows are not evidence, and the difference is the
  reason this file exists.