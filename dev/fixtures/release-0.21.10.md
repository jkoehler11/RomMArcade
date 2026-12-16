This release was built from commit `3b70b54`.

## Why this exists

0.21.9 is superseded before promotion: its What's New card described the frameless-chrome pass, which the shipped pywebview artifact cannot show on a default home. 0.21.10 corrects the copy — the 0.21.9 card is suppressed and this release carries the one visible change a framed home sees — and includes the #442 release-asset filter. 0.21.10 is a pre-release until the desktop and Windows rows are recorded on this artifact and it is promoted to Latest.

## What's new

- **The sidebar keeps the RomMArcade wordmark on windows narrower than 1280 px.** Previously a global `max-width: 1280px` rule hid the label and left only the glyph.
- **Release page hygiene (#442):** the Tauri matrix's NSIS installer no longer attaches to the release assets; only the three default installers, their checksums and `BUILD` are published.

## What was checked before this was published

- On the bump commit: `tests.test_version_identity` 9 tests OK (1 skipped); `tests.test_mock_updates` + `tests.test_updates` 107 tests OK; vitest `changes.spec.ts` + `whatsNew.spec.ts` 16 passed; `npm run typecheck` clean; `npm run build` clean.
- #443's rows pin the card: `CHANGES['0.21.9']` is empty, 0.21.8 -> 0.21.9 draws nothing, and 0.21.8 -> 0.21.10 draws exactly the single wordmark line.

Requires EmuLibrary **1.5.6**.
