This release was built from commit `f10818d`.

## Updating from 0.20.2

If you're on 0.20.2 on Linux, don't press Update. That updater takes the first
`linux` AppImage in the asset list, and on this release that is the aarch64
build, so an x86-64 machine gets a 23 MB binary it cannot exec in place of a
working AppImage. Download `RomMArcade-0.20.3-linux-x86_64.AppImage` from the
assets below, or `RomMArcade-0.20.3-linux-aarch64.AppImage` on a Pi, and update
by hand. 0.20.3 checks the CPU before it offers an asset (#133), but that check
runs in the copy doing the installing, so it cannot repair the 0.20.2 one you're
running. Tracked in #145.

## What's Changed
* docs(release): 0.20.2's provenance, the bundle row, and the bump rule by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/125
* chore(frontend): the package version is the app version, not 0.18.10 by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/126
* test(identity): the frontend's three version fields, and the fixture that went stale (#127) by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/128
* docs(release): row 7 carries the method, row 1 carries the five version fields by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/127
* dev(mock): record 0.20.2 in the build table, and check the table against the pages (#129) by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/130
* docs(release): publishing is not recording, and the harness needs a row by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/129
* fix: skip a native core built for another CPU by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/132
* build: an arm64 AppImage that ships the aarch64 core by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/133
* fix(updates): never offer an asset built for another CPU (#133) by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/134
* evidence(about): the current up-to-date card, and why two older captures stay by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/131
* docs(release): the download table is a gate row, and it goes red at 0.20.3 by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/135
* chore(release): 0.20.3, and the harness can say "known, not published yet" (#136) by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/136
* ci(arm64): run the aarch64 AppImage on an aarch64 machine (#112) by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/138
* docs(readme): the download table names aarch64, and still does not name a Pi by @jkoehler11 in https://github.com/jkoehler11/RomMArcade/pull/140


**Full Changelog**: https://github.com/jkoehler11/RomMArcade/compare/v0.20.2...v0.20.3

