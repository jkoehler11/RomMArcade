# Windows installer, 0.20.0 @ 7a888d7 — #94 / #100

Proves that the installer built from `main` @ `7a888d7` puts RomMArcade on the
user PATH **and** that the same script says it does not, when pointed at an
installer that predates the fix.

- harness: `.github/workflows/windows-install.yml` + `packaging/ci/verify_windows_install.ps1` (#103)
- runners: `windows-2022`, one per job
- verdict run: [48634374807](https://github.com/jkoehler11/RomMArcade/actions/runs/48634374807)
  (branch `qa/smoke-win2`, a throwaway copy of the harness — the branch was
  deleted after this run, the workflow file lives in #103)
- first run, before `App Paths` was asserted: [48619647594](https://github.com/jkoehler11/RomMArcade/actions/runs/48619647594)
- subject: artifact `RomMArcade-windows-x64` of run
  [48617181266](https://github.com/jkoehler11/RomMArcade/actions/runs/48617181266),
  `desktop.yml` dispatched by hand on `main` @ `7a888d76d7be13cf155ec6b3917f87f33ff86045`

| | tip `0.20.0` @ `7a888d7` | control, published `v0.19.1` |
|---|---|---|
| job | [149466693167](https://github.com/jkoehler11/RomMArcade/actions/runs/48634374807/job/149466693167) | [149466693085](https://github.com/jkoehler11/RomMArcade/actions/runs/48634374807/job/149466693085) |
| installer sha256 | `DE202207DBC50EC18779E2A163C43635A952B68F9B1D426A1BFA25CACE7FECAC` | `3D52598DCF8E70B0D0FDEE6940CAF07E8436F1D2A7770A37DD9EA5FDCC138C19` |
| 0 install, exit 0, exe present | PASS | PASS |
| 1 user `Path` names the install dir once | **PASS, 1** | **FAIL as required, 0** |
| 2 fresh shell resolves `RomMArcade`, and `App Paths` names the same exe | **PASS** → `…\Programs\RomMArcade\RomMArcade.exe` for both | **FAIL as required** → `''` and no `App Paths` key |
| 3 build identity | `RomMArcade 0.20.0 (7a888d7)` | `RomMArcade 0.19.1 (261342c)` |
| 4 reinstall keeps one entry | PASS, 1 | PASS, 0 |
| 5 uninstall removes exe, entry **and** the `App Paths` key | PASS | PASS (`App Paths` was never created) |
| result | `all 6 checks passed` | `all 6 checks passed` |

Line 2 uses `Get-Command` in a child process, never `Start-Process`: the
installer writes `HKCU\…\App Paths` in the same commit that writes the PATH
entry (`82a3ff4`), so ShellExecute would resolve the name independently of
PATH and hide exactly the regression this gate exists to catch. Because of that,
`App Paths` is now asserted in both directions: line 2 requires the key to name
the installed exe when the installer is expected to work, and line 5 requires the
key to be gone afterwards (`RomMArcade.iss` writes it with `uninsdeletekey`).
Without the second read, a regression there leaves a name in the Run dialog
pointing at a deleted executable and every line stays green.

Both jobs keep their own Inno log as an artifact (`windows-install-log`,
`windows-install-log-control`), so the control's evidence is not only a 90-day
job log.

## What the control proves

`v0.19.1`'s `.iss` has no `[Registry]` section and no `[Code]` section at all —
`git show v0.19.1:packaging/windows/RomMArcade.iss | grep '^\['` lists only
`[Setup] [Languages] [Tasks] [Files] [Icons] [Run]`. So its installer cannot
touch `HKCU\Environment`, and lines 1-2 must fail. They do, while line 3 still
reports the 0.19.1 build: the control only counts because the installer really
ran.

## Two things measured that were previously assumed

- **`RomMArcade.exe --version` prints on Windows.** `packaging/RomMArcade.spec`
  builds with `console=False`, so this was in doubt; the frozen exe writes
  `RomMArcade 0.20.0 (7a888d7)` to a redirected stdout and exits 0. Line 3 of
  the gate stands as written, no `/api/status` fallback needed (the script
  keeps one anyway for a future where that stops being true).
- **The installer re-serialises the user `Path`.** `AddToUserPath` rewrites the
  whole value and drops empty pieces, so a Path ending in `;` comes back
  without it. Harmless — Windows ignores empty entries — and by design per the
  `.iss` comments, but it means a byte comparison fails on a correct installer.
  The first run of this harness failed on exactly that and was fixed in
  `d1be2c8`, not in the product. The re-serialisation is now printed as a
  `NOTE` line instead of a silent difference.

## Files

- `tip.log`, `control.log` — full job logs, ANSI-stripped.
- `result.json` — the same facts as data.

## Not covered

- **`WM_SETTINGCHANGE`**: `ChangesEnvironment=yes` makes a new terminal see the
  entry on a real desktop. A CI step cannot observe that broadcast — its own
  child processes inherit a stale environment — so line 2 proves the entry is
  *usable*, not that Explorer reloaded. That last step needs a real desktop and
  is not claimed here.
- The installer is unsigned, so SmartScreen warning copy is out of scope for
  this file; see `audit/RELEASE.md`.
