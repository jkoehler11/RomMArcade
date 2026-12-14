This release was built from commit `4188761`.

## The page draws again

0.20.6 and 0.20.7 drew the what's-new card in place of the page. Most launches opened to a sidebar and an empty window, and the library only appeared on the runs where an update happened to be available. The card now sits above the page and the page is drawn whatever the card has to say.

That is the whole of this release. If you are on 0.20.6 or 0.20.7, upgrade and your library is there.

- On the first launch after the upgrade the card says what went wrong, in one line, and stays out of the way afterwards.
- Coming from 0.20.5 or earlier you also get the layout card: the sidebar, the cover grid, and the facts panel on the game page are all new to you.
- Every route was affected, not only the library: platforms, installed and collections too.

## Also in this release

- In Big Picture one exit leaves a screen, and it is reachable from a pad, whichever connection state the screen is in. Before this, a keyless leave turned the mode off instead of leaving the screen (#333).

## Do not install 0.20.6 or 0.20.7

Both are marked pre-release, so the in-app updater will not offer them. Their assets stay up so the reports on them can be read, and the tags stay for the same reason. Install 0.20.8 instead.

## Installing

| Platform | File | Notes |
|---|---|---|
| Linux x86_64 | `RomMArcade-0.20.8-linux-x86_64.AppImage` | `chmod +x`, then run it |
| Linux aarch64 | `RomMArcade-0.20.8-linux-aarch64.AppImage` | same |
| Windows x64 | `RomMArcade-0.20.8-windows-x64-setup.exe` | per-user install, no admin prompt |

Windows builds are not code-signed, so the installer trips SmartScreen: **Windows protected your PC**, then **More info**, then **Run anyway**. The app itself can show the same prompt the first time it starts. The `windows-asset-check` job asserts the installer is unsigned and fails if that changes, so these notes and that job move together.

Upgrading keeps your settings: server, theme, sort order and view survive the install, and an existing EmuLibrary folder is adopted rather than replaced.

## Checking what you downloaded

`SHA256SUMS` covers both AppImages and the installer:

```
sha256sum -c SHA256SUMS
```

The built app reports its own identity:

```
RomMArcade --version
RomMArcade 0.20.8 (4188761)
```

`BUILD` holds the same short commit, `4188761`.

## What was checked before this was published

- `989` Python tests pass on the build host, `10` skipped, and `358` frontend tests across `54` files.
- The bundle in the artifact was extracted and compared against `rommarcade/web` at `4188761`: identical, no differences, so the shipped front-end is the committed one.
- `sha256sum -c SHA256SUMS` passes on the downloaded Linux x86_64 asset, and its `--version` prints `RomMArcade 0.20.8 (4188761)`.

Sizes are within 20 KB of 0.20.5 on every asset, which is what one changed component looks like.

## Verified on this release

Both rows were run against these published assets, not against a build tree, and both were read out of the DOM rather than off a screenshot.

- **Linux x86_64.** `RomMArcade-0.20.8-linux-x86_64.AppImage`, sha256 matches `SHA256SUMS`, `--version` prints `RomMArcade 0.20.8 (4188761)`. Against a real RomM at 37 platforms, from a home that had actually run 0.20.5 rather than one written by hand: the library drew 10 sections and 132 game cards, the card carried both lines on the launch that crossed the version, and the next launch showed the same library with no card. Centipede installed and launched under RetroArch.
- **Windows x64.** The installer upgraded a working 0.19.1 install. sha256 matches `SHA256SUMS`, `--version` prints `RomMArcade 0.20.8 (4188761)`. The config came through the migration with `ui.last_seen_version` at `0.20.8` and the server, theme, sort order and view intact, and no second `.broken`. The installer never writes that file: only the app does, on its first start. The library drew 12 sections and 173 cards on the card launch, 11 sections on the next one, the card carried both lines on the first launch only, and the second launch showed the library with no card. Armada launched under `C:\RetroArch-Win64\retroarch.exe`. Section and card counts follow the window width rather than the size of the library, so the two rows do not match each other: both read the same 37-platform server.

## Known limitations

Unchanged from 0.20.5, and none of them touch the library or playing a game:

- With no EmuLibrary folder configured at all, saves, states and BIOS report zero rather than unknown (#222).
- Soundtracks need a RomM with the music API; without one the panel says so rather than hiding the group.
- The frameless Tauri shell (#264) and the 10-foot Big Picture layout (#279) are not in this release.

