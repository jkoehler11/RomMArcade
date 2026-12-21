//! What an emulator can open of an installed game: the disc inside an archive
//! or folder, or an arcade set put back in its archive.

use std::fs;
use std::path::{Path, PathBuf};
use std::sync::atomic::AtomicBool;

use super::downloads::{
    extract, holds_a_disc, is_archive, members, remove, settle, suffix, unwrap_folder, Stop,
    DISC_ENTRIES, DISC_ROOTS,
};

/// Platforms whose core opens the archive itself and no folder.
const ROMSETS: [&str; 15] = [
    "arcade",
    "mame",
    "fbneo",
    "hbmame",
    "hikaru",
    "neogeo",
    "neogeomvs",
    "neogeoaes",
    "naomi",
    "naomi2",
    "naomigd",
    "atomiswave",
    "cps1",
    "cps2",
    "cps3",
];
/// What comes in a folder beside its one ROM.
const PACKAGING: [&str; 18] = [
    ".txt", ".nfo", ".md", ".sfv", ".log", ".url", ".htm", ".html", ".xml", ".jpg", ".jpeg",
    ".png", ".gif", ".webp", ".db", ".ini", ".rtf", ".doc",
];

pub fn is_romset(platform: &str) -> bool {
    ROMSETS.contains(&platform)
}

fn is_hidden(path: &Path) -> bool {
    let name = path.file_name().unwrap_or_default();
    name.to_string_lossy().starts_with('.')
}

fn shown(folder: &Path) -> Vec<PathBuf> {
    let entries = fs::read_dir(folder).into_iter().flatten().flatten();
    let mut paths: Vec<_> = entries
        .map(|entry| entry.path())
        .filter(|path| !is_hidden(path))
        .collect();
    paths.sort();
    paths
}

/// The files in a folder and up to three levels below it.
fn files_in(folder: &Path) -> Vec<PathBuf> {
    fn walk(folder: &Path, depth: usize, out: &mut Vec<PathBuf>) {
        for path in shown(folder) {
            if path.is_file() {
                out.push(path);
            } else if depth > 0 && path.is_dir() && !path.is_symlink() {
                walk(&path, depth - 1, out);
            }
        }
    }
    let mut out = Vec::new();
    walk(folder, 3, &mut out);
    out.sort();
    out
}

fn end_of(path: &Path) -> String {
    suffix(&path.to_string_lossy())
}

/// The file named like its folder.
fn namesake<'a>(folder: &Path, files: &[&'a PathBuf]) -> Option<&'a PathBuf> {
    let name = folder.file_name()?.to_string_lossy().to_lowercase();
    let stem = |path: &Path| {
        let stem = path.file_stem().unwrap_or_default();
        stem.to_string_lossy().to_lowercase()
    };
    files.iter().find(|path| stem(path) == name).copied()
}

/// The disc description in a folder: a playlist before a cue sheet before an
/// image.  A bare `.bin` describes nothing.
fn disc_in(folder: &Path) -> Option<PathBuf> {
    let files = files_in(folder);
    DISC_ENTRIES.iter().find_map(|end| {
        let found: Vec<_> = files.iter().filter(|path| end_of(path) == *end).collect();
        let best = namesake(folder, &found).or(found.first().copied());
        best.cloned()
    })
}

/// The folder a console boots, up to a level below the installed one.
fn disc_tree(folder: &Path) -> Option<PathBuf> {
    let is_disc = |path: &Path| DISC_ROOTS.iter().any(|root| path.join(root).exists());
    if is_disc(folder) {
        return Some(folder.to_path_buf());
    }
    let mut below = shown(folder);
    below.retain(|path| path.is_dir() && !path.is_symlink());
    below.into_iter().take(32).find(|path| is_disc(path))
}

/// The one ROM in a folder that also has a readme.
fn single_rom(folder: &Path) -> Option<PathBuf> {
    let files = files_in(folder);
    let files: Vec<_> = files
        .iter()
        .filter(|path| !PACKAGING.contains(&end_of(path).as_str()))
        .collect();
    let only = || match files.as_slice() {
        [only] => Some(*only),
        _ => None,
    };
    namesake(folder, &files).or_else(only).cloned()
}

/// What to hand the emulator for an installed path.  A disc in an archive is
/// unpacked beside it, unless `unpack` is off; everything else is as it is.
pub fn playable(path: &Path, unpack: bool) -> PathBuf {
    if path.is_dir() {
        let found = disc_in(path)
            .or_else(|| disc_tree(path))
            .or_else(|| single_rom(path));
        return found.unwrap_or_else(|| path.to_path_buf());
    }
    if !path.is_file() || !is_archive(&path.to_string_lossy()) {
        return path.to_path_buf();
    }
    let folder = path.with_extension("");
    if let Some(entry) = disc_in(&folder) {
        return entry;
    }
    // A romset's archive is the ROM, so only a disc is taken out of one.
    let is_disc = || members(path).is_ok_and(|members| holds_a_disc(&members));
    if !unpack || !is_disc() {
        return path.to_path_buf();
    }
    let mut staging = folder.clone().into_os_string();
    staging.push(".extracting");
    let staging = PathBuf::from(staging);
    remove(&staging);
    let done = extract(path, &staging, &AtomicBool::new(false))
        .and_then(|()| settle(&staging, &folder).map_err(|error| Stop::Failed(error.to_string())));
    if let Err(stop) = done {
        remove(&staging);
        if let Stop::Failed(error) = stop {
            println!("rommarcade: unpacking {} failed: {error}", path.display());
        }
        return path.to_path_buf();
    }
    unwrap_folder(&folder);
    disc_in(&folder).unwrap_or_else(|| path.to_path_buf())
}

/// Flycast on Android resolves a playlist through `DocumentsContract`, which
/// cannot see the relative track names in an m3u.  When the playlist names one
/// standalone disc image, hand Flycast the image itself.  `.chd` and `.cdi`
/// need no sibling files.
pub fn standalone_image(path: &Path) -> Option<PathBuf> {
    if !path.is_file() || end_of(path) != ".m3u" {
        return None;
    }
    let text = fs::read_to_string(path).ok()?;
    let lines: Vec<&str> = text
        .lines()
        .map(str::trim)
        .filter(|line| !line.is_empty() && !line.starts_with('#'))
        .collect();
    let [only] = lines.as_slice() else {
        return None;
    };
    let lower = only.to_lowercase();
    if !lower.ends_with(".chd") && !lower.ends_with(".cdi") {
        return None;
    }
    let image = path.parent()?.join(only);
    image.is_file().then_some(image)
}

/// Put back the archive an older version unpacked: an arcade core cannot boot
/// a folder of loose ROM files.  Nothing for any other folder.
pub fn repack(folder: &Path) -> Option<PathBuf> {
    if !folder.is_dir() || disc_in(folder).is_some() || disc_tree(folder).is_some() {
        return None;
    }
    let mut archive = folder.as_os_str().to_owned();
    archive.push(".zip");
    let archive = PathBuf::from(archive);
    let files = files_in(folder);
    let flat = files.iter().all(|path| path.parent() == Some(folder));
    if archive.exists() || files.is_empty() || !flat {
        return None;
    }
    let part = PathBuf::from(format!("{}.part", archive.display()));
    let write = || -> std::io::Result<()> {
        let mut bundle = zip::ZipWriter::new(fs::File::create(&part)?);
        let options = zip::write::SimpleFileOptions::default().large_file(true);
        for path in &files {
            let name = path.file_name().unwrap_or_default().to_string_lossy();
            bundle.start_file(name, options)?;
            std::io::copy(&mut fs::File::open(path)?, &mut bundle)?;
        }
        bundle.finish()?.sync_all()?;
        fs::rename(&part, &archive)
    };
    if let Err(error) = write() {
        println!("rommarcade: repacking {} failed: {error}", folder.display());
        let _ = fs::remove_file(&part);
        return None;
    }
    let _ = fs::remove_dir_all(folder);
    Some(archive)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write;

    fn temp(files: &[&str]) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("rommarcade-discs-{}", uuid::Uuid::new_v4()));
        for name in files {
            let path = dir.join(name);
            fs::create_dir_all(path.parent().unwrap()).unwrap();
            fs::write(path, name).unwrap();
        }
        dir
    }

    fn zipped(path: &Path, names: &[&str]) {
        let mut bundle = zip::ZipWriter::new(fs::File::create(path).unwrap());
        for name in names {
            let options = zip::write::SimpleFileOptions::default();
            bundle.start_file(*name, options).unwrap();
            bundle.write_all(b"x").unwrap();
        }
        bundle.finish().unwrap();
    }

    #[test]
    fn a_folder_yields_the_disc_the_tree_or_its_one_rom() {
        let dir = temp(&[
            "Two/b.cue",
            "Two/a.cue",
            "Two/two.cue",
            "Two/x.bin",
            "List/a.cue",
            "List/z.m3u",
            "PS3/readme.txt",
            "PS3/Game/PS3_GAME/PARAM.SFO",
            "One/rom.sfc",
            "One/readme.txt",
            "Loose/a.bin",
            "Loose/b.bin",
            "Loose/.hidden.iso",
        ]);
        let play = |name: &str| playable(&dir.join(name), true);
        assert_eq!(play("Two"), dir.join("Two/two.cue"));
        assert_eq!(play("List"), dir.join("List/z.m3u"));
        assert_eq!(play("PS3"), dir.join("PS3/Game"));
        assert_eq!(play("One"), dir.join("One/rom.sfc"));
        assert_eq!(play("Loose"), dir.join("Loose"));
        assert_eq!(play("One/rom.sfc"), dir.join("One/rom.sfc"));
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn a_one_image_playlist_yields_the_chd() {
        let dir = temp(&[
            "Crazy/Crazy.chd",
            "Crazy/Crazy.chd.m3u",
            "Multi/a.chd",
            "Multi/b.chd",
            "Multi/Multi.m3u",
        ]);
        let one = dir.join("Crazy/Crazy.chd.m3u");
        fs::write(&one, "#EXTM3U\nCrazy.chd\n").unwrap();
        assert_eq!(standalone_image(&one), Some(dir.join("Crazy/Crazy.chd")));
        let multi = dir.join("Multi/Multi.m3u");
        fs::write(&multi, "a.chd\nb.chd\n").unwrap();
        assert_eq!(standalone_image(&multi), None);
        assert_eq!(standalone_image(&dir.join("Crazy/Crazy.chd")), None);
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn only_a_disc_is_taken_out_of_its_archive_and_only_once() {
        let dir = temp(&["keep"]);
        let (disc, set) = (dir.join("Disc.v1.zip"), dir.join("pacman.zip"));
        zipped(&disc, &["Disc/Disc.cue", "Disc/Disc.bin"]);
        zipped(&set, &["a.bin", "b.bin"]);
        assert_eq!(playable(&set, true), set);
        assert_eq!(playable(&disc, false), disc);
        assert!(!dir.join("Disc.v1").exists());
        let entry = dir.join("Disc.v1/Disc.cue");
        assert_eq!(playable(&disc, true), entry);
        fs::write(&disc, "gone").unwrap();
        assert_eq!(playable(&disc, true), entry);
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn a_flat_romset_goes_back_in_its_archive() {
        let dir = temp(&["set/a.1", "set/b.2", "deep/x/a.1", "game/disc.iso"]);
        assert_eq!(repack(&dir.join("set")), Some(dir.join("set.zip")));
        assert!(!dir.join("set").exists());
        assert_eq!(members(&dir.join("set.zip")).unwrap().len(), 2);
        assert!(repack(&dir.join("deep")).is_none() && dir.join("deep/x/a.1").exists());
        assert!(repack(&dir.join("game")).is_none());
        fs::remove_dir_all(dir).unwrap();
    }
}
