//! A game where an Android emulator may read it.
//!
//! RetroArch opens a game by file path.  Its Play Store build asks for no
//! storage permission at all, so it cannot read `/storage/emulated/0/RomMArcade`,
//! and Android offers no way to grant it: the core gets nothing and the screen
//! stays black.  The one shared folder every app may always read is its own,
//! `Android/media/<package>`, which RetroArch already uses for its saves and
//! BIOS.  So the game is copied there before it is played, under
//! `RomMArcade/<path under roms/>`, and the copy is used again while it is
//! still the same game.  Uninstalling the game removes its copies.

use std::fs;
use std::io;
use std::path::{Path, PathBuf};

/// The folder under each app's media folder that holds RomMArcade's copies.
const COPIES: &str = "RomMArcade";

/// `package`'s own folder in shared storage, which it may always read.
pub fn media_folder(shared: &Path, package: &str) -> PathBuf {
    shared.join("Android").join("media").join(package)
}

/// Where a game sits relative to the games folder: its path after `/roms/`,
/// else its own name.
fn relative(source: &Path) -> PathBuf {
    let text = source.to_string_lossy();
    text.split_once("/roms/").map_or_else(
        || source.file_name().map(PathBuf::from).unwrap_or_default(),
        |(_, rest)| PathBuf::from(rest),
    )
}

/// Copy the installed game `source` (a file, or the folder of a game made of
/// several files) into `media`, and answer where `file`, the one the emulator
/// opens, is in the copy.  Files already copied, of the same size and no
/// older, are kept.
pub fn copy_for(source: &Path, file: &Path, media: &Path) -> io::Result<PathBuf> {
    let target = media.join(COPIES).join(relative(source));
    if source.is_dir() {
        copy_tree(source, &target)?;
        let inside = file.strip_prefix(source).map_err(|_| {
            io::Error::other(format!("{} is not in {}", file.display(), source.display()))
        })?;
        Ok(target.join(inside))
    } else {
        copy_file(source, &target)?;
        Ok(target)
    }
}

/// Remove the copies of the installed game `source` from every app's media
/// folder.  Answers how many were removed.
pub fn forget_copies(shared: &Path, source: &Path) -> usize {
    let media = shared.join("Android").join("media");
    let Ok(apps) = fs::read_dir(&media) else {
        return 0;
    };
    let relative = relative(source);
    if relative.as_os_str().is_empty() {
        return 0;
    }
    let mut removed = 0;
    for app in apps.flatten() {
        let copy = app.path().join(COPIES).join(&relative);
        let gone = if copy.is_dir() {
            fs::remove_dir_all(&copy)
        } else if copy.is_file() {
            fs::remove_file(&copy)
        } else {
            continue;
        };
        if gone.is_ok() {
            removed += 1;
        }
    }
    removed
}

fn copy_tree(from: &Path, to: &Path) -> io::Result<()> {
    fs::create_dir_all(to)?;
    for entry in fs::read_dir(from)? {
        let entry = entry?;
        let target = to.join(entry.file_name());
        if entry.file_type()?.is_dir() {
            copy_tree(&entry.path(), &target)?;
        } else {
            copy_file(&entry.path(), &target)?;
        }
    }
    Ok(())
}

/// Whether `target` is already a whole copy of `source`.
fn current(source: &Path, target: &Path) -> bool {
    let (Ok(from), Ok(to)) = (fs::metadata(source), fs::metadata(target)) else {
        return false;
    };
    let newer = match (from.modified(), to.modified()) {
        (Ok(from), Ok(to)) => to >= from,
        _ => true,
    };
    from.len() == to.len() && newer
}

/// Copy beside the target first, so a copy cut short is never taken for the game.
fn copy_file(source: &Path, target: &Path) -> io::Result<()> {
    if current(source, target) {
        return Ok(());
    }
    if let Some(folder) = target.parent() {
        fs::create_dir_all(folder)?;
    }
    let mut name = target.file_name().unwrap_or_default().to_os_string();
    name.push(".rommarcade-part");
    let partial = target.with_file_name(name);
    let copied = fs::copy(source, &partial)?;
    if copied != fs::metadata(source)?.len() {
        let _ = fs::remove_file(&partial);
        return Err(io::Error::other("the copy came out short"));
    }
    fs::rename(&partial, target)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn temp(name: &str) -> PathBuf {
        let dir =
            std::env::temp_dir().join(format!("rommarcade-readable-{name}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn a_single_file_game_is_copied_under_the_apps_media_folder() {
        let shared = temp("single");
        let game = shared.join("RomMArcade/roms/n64/1080 Snowboarding (E) [!].v64");
        fs::create_dir_all(game.parent().unwrap()).unwrap();
        fs::write(&game, b"rom").unwrap();
        let media = media_folder(&shared, "com.retroarch");
        assert_eq!(media, shared.join("Android/media/com.retroarch"));

        let copy = copy_for(&game, &game, &media).unwrap();
        assert_eq!(
            copy,
            media.join("RomMArcade/n64/1080 Snowboarding (E) [!].v64")
        );
        assert_eq!(fs::read(&copy).unwrap(), b"rom");
        // No partial file is left behind.
        assert_eq!(fs::read_dir(copy.parent().unwrap()).unwrap().count(), 1);
    }

    #[test]
    fn the_copy_is_kept_while_it_is_the_same_game_and_redone_when_it_changes() {
        let shared = temp("reuse");
        let game = shared.join("RomMArcade/roms/snes/Game.sfc");
        fs::create_dir_all(game.parent().unwrap()).unwrap();
        fs::write(&game, b"one").unwrap();
        let media = media_folder(&shared, "com.retroarch");
        let copy = copy_for(&game, &game, &media).unwrap();
        // The same size and not older: not copied again (the marker survives).
        fs::write(&copy, b"cpy").unwrap();
        copy_for(&game, &game, &media).unwrap();
        assert_eq!(fs::read(&copy).unwrap(), b"cpy");
        // A different game: copied again.
        fs::write(&game, b"longer").unwrap();
        copy_for(&game, &game, &media).unwrap();
        assert_eq!(fs::read(&copy).unwrap(), b"longer");
    }

    #[test]
    fn a_game_of_several_files_is_copied_whole_and_the_played_file_found_in_it() {
        let shared = temp("folder");
        let folder = shared.join("RomMArcade/roms/psx/Game (USA)");
        fs::create_dir_all(folder.join("extra")).unwrap();
        fs::write(folder.join("Game (USA).cue"), b"cue").unwrap();
        fs::write(folder.join("Game (USA).bin"), b"bin").unwrap();
        fs::write(folder.join("extra/readme.txt"), b"txt").unwrap();
        let media = media_folder(&shared, "com.retroarch");

        let played = copy_for(&folder, &folder.join("Game (USA).cue"), &media).unwrap();
        let copied = media.join("RomMArcade/psx/Game (USA)");
        assert_eq!(played, copied.join("Game (USA).cue"));
        assert_eq!(fs::read(copied.join("Game (USA).bin")).unwrap(), b"bin");
        assert_eq!(fs::read(copied.join("extra/readme.txt")).unwrap(), b"txt");
    }

    #[test]
    fn uninstalling_removes_the_copies_from_every_app() {
        let shared = temp("forget");
        let game = shared.join("RomMArcade/roms/gba/Game.gba");
        fs::create_dir_all(game.parent().unwrap()).unwrap();
        fs::write(&game, b"rom").unwrap();
        for package in ["com.retroarch", "com.retroarch.aarch64"] {
            copy_for(&game, &game, &media_folder(&shared, package)).unwrap();
        }
        let other = media_folder(&shared, "com.retroarch").join("RomMArcade/gba/Other.gba");
        fs::write(&other, b"keep").unwrap();

        assert_eq!(forget_copies(&shared, &game), 2);
        assert!(!media_folder(&shared, "com.retroarch")
            .join("RomMArcade/gba/Game.gba")
            .exists());
        assert!(other.exists(), "only that game's copies go");
        assert_eq!(forget_copies(&shared, &game), 0);
    }
}
