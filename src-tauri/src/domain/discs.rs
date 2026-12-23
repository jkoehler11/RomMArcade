//! What an emulator can open of an installed game: the disc inside an archive
//! or folder, or an arcade set put back in its archive.

use std::fs;
use std::path::{Path, PathBuf};
use std::sync::atomic::AtomicBool;

use super::downloads::{
    extract, game_image, holds_a_disc, is_archive, is_zip, members, remove, settle, suffix,
    unwrap_folder, Stop, DISC_ENTRIES, DISC_ROOTS, TITLE_ENTRIES,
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
/// Emulators that read a zip but no other archive.
const ZIP_ONLY: [&str; 1] = ["snes9x"];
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

/// The first of these endings a folder has, by the file named like the folder.
fn entry_in(folder: &Path, files: &[PathBuf], ends: &[&str]) -> Option<PathBuf> {
    ends.iter().find_map(|end| {
        let found: Vec<_> = files.iter().filter(|path| end_of(path) == *end).collect();
        let best = namesake(folder, &found).or(found.first().copied());
        best.cloned()
    })
}

/// The disc description in a folder: a playlist before a cue sheet before an
/// image.  A bare `.bin` describes nothing.
fn disc_in(folder: &Path) -> Option<PathBuf> {
    entry_in(folder, &files_in(folder), &DISC_ENTRIES)
}

/// The game in a folder that is not a disc: one image, or a Wii U title.
fn game_in(folder: &Path) -> Option<PathBuf> {
    let files = files_in(folder);
    let sized: Vec<_> = files
        .iter()
        .map(|path| {
            let size = fs::metadata(path).map_or(0, |meta| meta.len());
            (path.to_string_lossy().into_owned(), size)
        })
        .collect();
    game_image(&sized)
        .map(PathBuf::from)
        .or_else(|| entry_in(folder, &files, &TITLE_ENTRIES))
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
            .or_else(|| game_in(path))
            .or_else(|| single_rom(path));
        return found.unwrap_or_else(|| path.to_path_buf());
    }
    if !path.is_file() || !is_archive(&path.to_string_lossy()) {
        return path.to_path_buf();
    }
    let folder = path.with_extension("");
    let entry = || {
        disc_in(&folder)
            .or_else(|| disc_tree(&folder))
            .or_else(|| game_in(&folder))
    };
    if let Some(entry) = entry() {
        return entry;
    }
    // A romset's archive is the ROM, so only a disc is taken out of one.
    let is_disc = || members(path).is_ok_and(|members| holds_a_disc(&members));
    if !unpack || !is_disc() {
        return path.to_path_buf();
    }
    if !unpack_to(path, &folder) {
        return path.to_path_buf();
    }
    entry().unwrap_or_else(|| path.to_path_buf())
}

/// Unpack an archive into a folder, whole or not at all.
fn unpack_to(archive: &Path, folder: &Path) -> bool {
    let mut staging = folder.as_os_str().to_owned();
    staging.push(".extracting");
    let staging = PathBuf::from(staging);
    remove(&staging);
    let done = extract(archive, &staging, &AtomicBool::new(false))
        .and_then(|()| settle(&staging, folder).map_err(|error| Stop::Failed(error.to_string())));
    if let Err(stop) = done {
        remove(&staging);
        if let Stop::Failed(error) = stop {
            println!(
                "rommarcade: unpacking {} failed: {error}",
                archive.display()
            );
        }
        return false;
    }
    unwrap_folder(folder);
    true
}

/// The ROM out of an archive this emulator cannot read, unpacked beside it
/// unless `unpack` is off.  Snes9x shows a black screen for a 7z.
pub fn readable_by(emulator: &str, path: PathBuf, unpack: bool) -> PathBuf {
    if emulator == "pcsx2" && end_of(&path) == ".cue" {
        return first_track(&path).unwrap_or(path);
    }
    if !ZIP_ONLY.contains(&emulator)
        || !path.is_file()
        || !is_archive(&path.to_string_lossy())
        || is_zip(&path)
    {
        return path;
    }
    let folder = path.with_extension("");
    if let Some(rom) = single_rom(&folder) {
        return rom;
    }
    if !unpack || folder.exists() || !unpack_to(&path, &folder) {
        return path;
    }
    single_rom(&folder).unwrap_or(path)
}

/// The image a cue sheet starts with.  PCSX2 opens that, and no cue sheet.
fn first_track(sheet: &Path) -> Option<PathBuf> {
    let text = fs::read(sheet).ok()?;
    let text = String::from_utf8_lossy(&text);
    let named = text.lines().find_map(|line| {
        let (word, rest) = line.trim().split_once(char::is_whitespace)?;
        let rest = rest.trim();
        let name = match rest.strip_prefix('"') {
            Some(quoted) => quoted.split('"').next()?,
            None => rest.split_whitespace().next()?,
        };
        word.eq_ignore_ascii_case("FILE").then(|| name.to_string())
    })?;
    let image = sheet.with_file_name(&named);
    // A renamed sheet still names the old image.
    let image = if image.is_file() {
        image
    } else {
        sheet.with_extension("bin")
    };
    image.is_file().then_some(image)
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
    let boots = || {
        disc_in(folder)
            .or_else(|| disc_tree(folder))
            .or_else(|| game_in(folder))
    };
    if !folder.is_dir() || boots().is_some() {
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

    #[test]
    fn pcsx2_gets_the_image_and_not_its_cue_sheet() {
        let dir = temp(&["Game.bin", "Game.cue", "Old.bin", "Old.cue", "Lost.cue"]);
        let open = |emulator: &str, name: &str| {
            let path = readable_by(emulator, dir.join(name), true);
            path.file_name().unwrap().to_string_lossy().into_owned()
        };
        let sheet = "FILE \"Game.bin\" BINARY\r\n  TRACK 01 MODE2/2352\r\n";
        fs::write(dir.join("Game.cue"), sheet).unwrap();
        fs::write(dir.join("Old.cue"), "FILE \"Before.bin\" BINARY\n").unwrap();
        assert_eq!(open("pcsx2", "Game.cue"), "Game.bin");
        assert_eq!(open("pcsx2", "Old.cue"), "Old.bin");
        assert_eq!(open("pcsx2", "Lost.cue"), "Lost.cue");
        assert_eq!(open("duckstation", "Game.cue"), "Game.cue");
    }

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
        let ps3 = dir.join("Crown (USA, Asia).zip");
        zipped(
            &ps3,
            &["Crown/PS3_DISC.SFB", "Crown/PS3_GAME/USRDIR/EBOOT.BIN"],
        );
        assert_eq!(playable(&ps3, true), dir.join("Crown (USA, Asia)"));
        assert_eq!(playable(&ps3, false), dir.join("Crown (USA, Asia)"));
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
    fn a_console_image_is_taken_out_of_its_archive() {
        let dir = temp(&["keep"]);
        for name in [
            "Party (En,Fr).wux",
            "Kirby.xci",
            "Mario.3ds",
            "Wind.rvz",
            "Crazy.cdi",
        ] {
            let zip = dir.join(format!("{name}.zip"));
            zipped(&zip, &["README.TXT", name]);
            assert_eq!(playable(&zip, false), zip);
            assert_eq!(playable(&zip, true), dir.join(name).join(name));
        }
        // A cartridge ROM stays zipped, and so does a game with a 3D model in it.
        let (cart, game) = (dir.join("cart.zip"), dir.join("game.zip"));
        zipped(&cart, &["cart.sfc"]);
        let mut bundle = zip::ZipWriter::new(fs::File::create(&game).unwrap());
        for (name, size) in [("GAME.EXE", 9), ("SHIP.3DS", 2)] {
            let options = zip::write::SimpleFileOptions::default();
            bundle.start_file(name, options).unwrap();
            bundle.write_all(&vec![0; size]).unwrap();
        }
        bundle.finish().unwrap();
        assert_eq!(playable(&cart, true), cart);
        assert_eq!(playable(&game, true), game);
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn an_emulator_that_reads_only_zips_gets_the_rom_out_of_a_7z() {
        // One stored file, "Game (USA).sfc".
        const SEVEN: &str = "377abcaf271c00048da2699603000000000000004a00000000000000e5dd76d1\
            726f6d0104060001090300070b01000101000c0300080a01a10f527900000501111f0047\
            0061006d0065002000280055005300410029002e0073006600630000001900150601002080a4810000";
        let bytes: Vec<u8> = (0..SEVEN.len() / 2)
            .map(|at| u8::from_str_radix(&SEVEN[at * 2..at * 2 + 2], 16).unwrap())
            .collect();
        let dir = temp(&["keep"]);
        let (seven, zip) = (dir.join("Game.7z"), dir.join("Other.zip"));
        fs::write(&seven, bytes).unwrap();
        zipped(&zip, &["Other.sfc"]);
        if members(&seven).is_err() {
            return; // no 7z or bsdtar on this machine
        }
        let ask = |emulator: &str, path: &Path, unpack: bool| {
            readable_by(emulator, path.to_path_buf(), unpack)
        };
        assert_eq!(ask("retroarch", &seven, true), seven);
        assert_eq!(ask("snes9x", &zip, true), zip);
        assert_eq!(ask("snes9x", &seven, false), seven);
        let rom = dir.join("Game").join("Game (USA).sfc");
        assert_eq!(ask("snes9x", &seven, true), rom);
        assert_eq!(ask("snes9x", &seven, false), rom);
        assert_eq!(fs::read(&rom).unwrap(), b"rom");
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn a_wii_u_folder_yields_what_cemu_opens() {
        let dir = temp(&[
            "Loadiine/code/game.rpx",
            "Loadiine/content/big-content-file.bin",
            "Loadiine/meta/meta.xml",
            "Eshop/title.tmd",
            "Eshop/title.tik",
            "Eshop/00000000.app",
            "Switch/Kirby.nsp",
            "Switch/Kirby [UPD].nsp",
        ]);
        fs::write(dir.join("Switch/Kirby.nsp"), [0; 99]).unwrap();
        let play = |name: &str| playable(&dir.join(name), true);
        assert_eq!(play("Loadiine"), dir.join("Loadiine/code/game.rpx"));
        assert_eq!(play("Eshop"), dir.join("Eshop/title.tmd"));
        assert_eq!(play("Switch"), dir.join("Switch/Kirby.nsp"));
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
