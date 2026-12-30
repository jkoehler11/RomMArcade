# BIOS files

Some emulators need files from the real machine before they start a game: a PlayStation's BIOS, a Switch's keys and
firmware, a PlayStation 3's system software. RomMArcade calls all of them BIOS files. It doesn't come with any and
doesn't link to any. Dump them from hardware you own and put them in RomM, and every machine you play on can get them
from there.

EmuLibrary knows the file names and checksums for 62 sets of them. That is how RomMArcade can tell you which file is
missing instead of letting the emulator open on a black screen.

## Check a platform

Open the platform's page and press **BIOS files**. The game page also says when a file is missing, and its button leads
to the same page.

**What this platform needs** lists each file with one of these beside it:

| It says | What it means | What to do |
| --- | --- | --- |
| **Present** | The file is in place. | Nothing. |
| **Download** | It is in RomM and not on this machine. | Press it. |
| **Optional** | It isn't here, and the emulator runs without it. Often one region's file is enough. | Nothing, unless a game asks for it. |
| **Missing** | It isn't here and RomM doesn't have it either. | Upload it to RomM, then download it. |
| **Wrong name** | The right file is here under another name. | Press **Fix placement**. |
| **Wrong folder** | The right file is here, but the emulator doesn't look there. | Press **Fix placement**. |
| **Wrong size** | A file with that name is here, but it isn't the one. | Replace it with a good dump. |
| **Incomplete** | A set of many files, such as a console's firmware, has only some of them. | Download the set again. |
| **Still zipped** | The files are here inside an archive the emulator doesn't open. | Unpack it in the same folder. |

**Fix placement** copies files to where the emulator reads them. It shows only when there is something it can fix.

## The rest of the window

- **In RomM** has the files RomM keeps for this platform. **Download** copies one here. **Remove local** deletes the
  copy on this machine and leaves RomM's. **Delete** deletes RomM's.
- **Required but not in RomM** has what no machine can download yet. If this machine has the file, **Upload to RomM**
  shares it with the others.
- **On this machine only** has the files in this machine's BIOS folder that RomM doesn't have. You can upload or delete
  them.

The filter at the top searches all three lists by name.

Downloads run in **Activities** with your games. They continue after a restart the same way.

**Permissions.** Reading BIOS files needs RomM's `firmware.read` scope. Uploading them and deleting them in RomM need
`firmware.write`. Pairing asks for both. If yours is older, pair again in **Settings → Server**.

## Where the files go

They go to the BIOS folder of your [layout](emulibrary.md#directory-structures), such as `~/EmuLibrary/bios`. A
file that is missing everywhere has the path it belongs at in its row. Emulators that read another folder get a copy there before a
game starts. [The list for a Mac](macos.md#bios-files) shows which folders those are.

- **PlayStation 3** needs `PS3UPDAT.PUP`. On Linux, RomMArcade installs it into RPCS3 when a game starts.
- **Xbox** needs its system files too. On Linux, RomMArcade fills them in for xemu and downloads the empty hard drive
  the xemu project publishes.
- **PlayStation in RetroArch** needs a real BIOS too: RetroArch's SwanStation core doesn't start a disc without one.

## On Android

Some Android emulators keep their BIOS files where no other app can write. RomMArcade can't put them there, so the
platform's page and the game page list the steps to import them inside the emulator. [Playing on
Android](android.md#playing) has more.

## Over a phone

With a machine picked in the Android app, **BIOS files** shows and changes that machine's files, not the phone's.
