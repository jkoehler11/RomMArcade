This release was built from commit `0b95bb1`.

0.20.2 offers the aarch64 build to x86_64 machines and reports it installed. A service keeps running the old code until its next start; a window closes and does not reopen. If Settings, About still says 0.20.2 after an update said it installed, or RomMArcade will not start, replace the AppImage you launch with the newest x86_64 AppImage from the release page, the one ending -linux-x86_64.AppImage. If the card names an aarch64 file, press Remind me later instead. Steps: docs/updating.md, When it cannot install.

## Both Linux AppImages need glibc 2.35 now, not 2.38

The x86_64 AppImage was built on Ubuntu 24.04, which set a 2.38 floor, and that floor turned out to be one file rather than the build image: the vendored native core. Both Linux legs are built on 22.04 now and the core is rebuilt the same way, so the highest requirement in either payload is the bundled `libpython3.12.so.1.0` at 2.35, and the core itself needs 2.34.

That is what makes Debian 12 (2.36), Ubuntu 22.04 (2.35) and Raspberry Pi OS Bookworm (2.36) work, and the number is measured per architecture rather than read off a build image: `packaging/ci/elf_floor.py` runs on every leg and fails a payload above 2.35, naming the file that set the ceiling (#165).

## The installer refuses a binary built for another CPU

Before it replaces anything, the updater reads the downloaded file's ELF header and compares it with this machine. A mismatch is refused with both values named ("built for aarch64 (ELF machine 0x00b7) and this machine is x86_64"), the target is byte-identical afterwards and no staged file is left behind (#164, #145).

This is the first release that carries the guard, so it protects 0.20.4 and everything after it. It cannot reach a copy of 0.20.2, which picks its own asset before any of this release's code is on disk. That is what the paragraph at the top is for.

## Also in this release

- The downloaded AppImage is run once before it replaces the one you are using, so a build that cannot start no longer takes the working copy with it (#155).
- `/api/status` reports the native core version on the first request after a start, not only on the second (#137).
- The aarch64 AppImage is built and run on an aarch64 machine in CI, so the ARM payload is exercised on ARM (#138).
- Two flaky tests fixed: one read a transient job state as a final one (#161), one timed out under load (#156).
- `docs/updating.md` gained recovery steps under "When it cannot install", including the 0.20.2 case above, and the README states the measured floor instead of a build-image guess.

## Not verified in this release

- #112's Raspberry Pi rows (`apt install retroarch`, a resolved launch plan, a core from the buildbot) have still never run on a Pi. The aarch64 AppImage running in CI on an ARM runner is not that row.
- #145's acceptance row stays open on purpose: it records what a 0.20.2 copy is offered, and there the expected answer is the aarch64 filename. A passing cell would be the wrong result.

## Checksums

`SHA256SUMS` sits beside the assets. The Windows setup is unsigned, so expect a SmartScreen prompt; verify it against `SHA256SUMS` if you want more than the prompt.

