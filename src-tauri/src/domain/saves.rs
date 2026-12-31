//! A game's saves on this machine, ported from the file half of
//! `rommarcade/saves.py`: which file belongs to which game, the hash RomM
//! knows it by, and writing a save without losing the one it replaces.

use std::collections::{BTreeSet, HashMap, HashSet};
use std::fs::{self, File};
use std::io::{Cursor, Read, Write};
use std::path::{Path, PathBuf};
use std::sync::{LazyLock, Mutex, MutexGuard, PoisonError};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use md5::{Digest, Md5};
use regex::Regex;
use serde_json::{json, Map, Value};

use super::config::{comparable_url, format_utc_iso, py_string};
use super::deeplink::local_stamp;
use super::downloads::safe_member;
use super::library::splitext;
use super::naming::rom_target_name;

/// The slot a game's own save goes by, the same one other clients use.
pub const SLOT: &str = "autosave";
/// A file beside it, such as an N64 clock.
const SIDECAR: &str = "autosave-";
pub const MAX_UPLOAD: u64 = 64 * 1024 * 1024;
const MAX_UNPACKED: u64 = 2 * 1024 * 1024 * 1024;
const KEPT_BACKUPS: usize = 10;
/// Hidden, so neither the emulator nor the next scan takes one for a save.
const BACKUPS: &str = ".rommarcade";

/// What emulators call a battery save.  With several files for one game, the
/// one of these is the shared slot, so a clock cannot overwrite the save.
const MAIN_EXTENSIONS: [&str; 15] = [
    ".srm", ".sav", ".sra", ".fla", ".eep", ".nv", ".mpk", ".mcd", ".ps2", ".bcr", ".bks", ".crv",
    ".dci", ".gci", ".raw",
];

fn text(row: &Value, key: &str) -> String {
    match &row[key] {
        Value::Null | Value::Bool(false) => String::new(),
        Value::String(text) => text.clone(),
        other => py_string(other),
    }
}

/// The last component of a name that came from somewhere else.
pub fn base_name(name: &str) -> &str {
    let base = name.trim().rsplit(['/', '\\']).next().unwrap_or("");
    if matches!(base, "." | "..") {
        ""
    } else {
        base
    }
}

/// The name an emulator gives this game's files, without an extension.
pub fn rom_stem(rom: &Value) -> String {
    splitext(&rom_target_name(rom)).0
}

/// Whether a file belongs to one ROM.  The stem has to match whole:
/// `Game (USA) (En,Fr).srm` is another ROM's save, not `Game (USA)`'s.
pub fn matches_stem(name: &str, stem: &str) -> bool {
    let (name, stem) = (name.to_lowercase(), stem.to_lowercase());
    let rest = name.strip_prefix(&stem).filter(|_| !stem.is_empty());
    rest.is_some_and(|rest| rest.is_empty() || rest.starts_with('.'))
}

// -- times ---------------------------------------------------------------------

pub fn iso(seconds: f64) -> String {
    let micros = (seconds * 1e6).round() as i64;
    let whole = format_utc_iso(micros.div_euclid(1_000_000));
    match micros.rem_euclid(1_000_000) {
        0 => whole,
        part => whole.replace("+00:00", &format!(".{part:06}+00:00")),
    }
}

fn now_iso() -> String {
    iso(seconds_of(SystemTime::now()))
}

fn seconds_of(time: SystemTime) -> f64 {
    time.duration_since(UNIX_EPOCH)
        .map_or(0.0, |since| since.as_secs_f64())
}

/// Seconds since 1970 of an ISO time; one without a zone is UTC.
pub fn parse_iso(text: &str) -> Option<f64> {
    static ISO: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(
            r"^(\d{4})-(\d\d)-(\d\d)[T ](\d\d):(\d\d)(?::(\d\d)(\.\d+)?)?(?:Z|([+-])(\d\d):?(\d\d))?$",
        )
        .expect("a valid pattern")
    });
    let parts = ISO.captures(text.trim())?;
    let number = |at: usize| -> i64 {
        parts
            .get(at)
            .map_or(0, |part| part.as_str().parse().unwrap_or(0))
    };
    let (year, month, day) = (number(1), number(2), number(3));
    if !(1..=12).contains(&month) || !(1..=31).contains(&day) {
        return None;
    }
    // Days since 1970, by Howard Hinnant's algorithm.
    let year = if month <= 2 { year - 1 } else { year };
    let era = year.div_euclid(400);
    let of_era = year - era * 400;
    let of_year = (153 * ((month + 9) % 12) + 2) / 5 + day - 1;
    let days = era * 146_097 + of_era * 365 + of_era / 4 - of_era / 100 + of_year - 719_468;
    let mut seconds = days * 86_400 + number(4) * 3600 + number(5) * 60 + number(6);
    let offset = number(9) * 3600 + number(10) * 60;
    seconds -= match parts.get(8).map(|sign| sign.as_str()) {
        Some("-") => -offset,
        _ => offset,
    };
    let part: f64 = parts
        .get(7)
        .map_or(0.0, |part| part.as_str().parse().unwrap_or(0.0));
    Some(seconds as f64 + part)
}

/// `20261219-160501` on this machine's clock, for a backup's name.
fn file_stamp() -> String {
    let stamp: String = local_stamp()
        .chars()
        .filter(char::is_ascii_digit)
        .take(14)
        .collect();
    let (date, time) = stamp.split_at(stamp.len().min(8));
    format!("{date}-{time}")
}

// -- files and folders -----------------------------------------------------------

pub fn md5_hex(data: &[u8]) -> String {
    hex(Md5::digest(data).as_slice())
}

fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|byte| format!("{byte:02x}")).collect()
}

fn md5_file(path: &Path) -> std::io::Result<String> {
    let mut digest = Md5::new();
    std::io::copy(&mut File::open(path)?, &mut digest)?;
    Ok(hex(digest.finalize().as_slice()))
}

/// Every file below a folder, as `folder/name` with its path, sorted.
fn files_below(folder: &Path) -> std::io::Result<Vec<(String, PathBuf)>> {
    fn walk(folder: &Path, prefix: &str, out: &mut Vec<(String, PathBuf)>) -> std::io::Result<()> {
        for entry in fs::read_dir(folder)? {
            let entry = entry?;
            let name = format!("{prefix}{}", entry.file_name().to_string_lossy());
            if entry.file_type()?.is_dir() {
                walk(&entry.path(), &format!("{name}/"), out)?;
            } else if entry.path().is_file() {
                out.push((name, entry.path()));
            }
        }
        Ok(())
    }
    let mut out = Vec::new();
    walk(folder, "", &mut out)?;
    out.sort();
    Ok(out)
}

/// The hash RomM keeps for a save.  It stores a folder as a zip and hashes the
/// sorted `name:md5` lines, so an unchanged folder stays a no-op.
pub fn hash_of(path: &Path) -> Option<String> {
    if !path.is_dir() {
        return md5_file(path).ok();
    }
    let files = files_below(path).ok()?;
    let mut lines = Vec::new();
    for (name, path) in &files {
        lines.push(format!("{name}:{}", md5_file(path).ok()?));
    }
    lines.sort();
    (!lines.is_empty()).then(|| md5_hex(lines.join("\n").as_bytes()))
}

pub fn write_atomic(path: &Path, data: &[u8]) -> std::io::Result<()> {
    if let Some(folder) = path.parent() {
        fs::create_dir_all(folder)?;
    }
    let mut temp = path.as_os_str().to_owned();
    temp.push(".part");
    let temp = PathBuf::from(temp);
    let written = File::create(&temp)
        .and_then(|mut file| file.write_all(data).and_then(|()| file.sync_all()))
        .and_then(|()| fs::rename(&temp, path));
    written.inspect_err(|_| {
        let _ = fs::remove_file(&temp);
    })
}

/// Give a file the time RomM has for it, so "newest" means the same on both.
pub fn set_time(path: &Path, stamp: &str) {
    let Some(seconds) = parse_iso(stamp).filter(|seconds| *seconds > 0.0) else {
        return;
    };
    if let Ok(file) = File::options().write(true).open(path) {
        let _ = file.set_modified(UNIX_EPOCH + Duration::from_secs_f64(seconds));
    }
}

fn copy_all(from: &Path, to: &Path) -> std::io::Result<()> {
    if !from.is_dir() {
        return fs::copy(from, to).map(|_| ());
    }
    fs::create_dir_all(to)?;
    for entry in fs::read_dir(from)? {
        let entry = entry?;
        copy_all(&entry.path(), &to.join(entry.file_name()))?;
    }
    Ok(())
}

/// Where replaced files go.
fn backup_folder(beside: &Path) -> PathBuf {
    beside.join(BACKUPS).join("backups")
}

/// A name in the backup folder that is not taken.
pub fn backup_name(folder: &Path, label: &str) -> std::io::Result<PathBuf> {
    let folder = backup_folder(folder);
    fs::create_dir_all(&folder)?;
    let base = format!("{label}-{}", file_stamp());
    let mut path = folder.join(&base);
    let mut next = 1;
    while path.symlink_metadata().is_ok() {
        path = folder.join(format!("{base}-{next}"));
        next += 1;
    }
    Ok(path)
}

/// Copy a save aside before it is replaced.  An error means there is no copy,
/// and the caller must leave the save alone.
pub fn back_up(path: &Path) -> std::io::Result<PathBuf> {
    let folder = path.parent().unwrap_or(Path::new("."));
    let name = path.file_name().unwrap_or_default().to_string_lossy();
    let backup = backup_name(folder, &name)?;
    copy_all(path, &backup)?;
    prune(&backup_folder(folder), &format!("{name}-"));
    Ok(backup)
}

fn prune(folder: &Path, prefix: &str) {
    let Ok(entries) = fs::read_dir(folder) else {
        return;
    };
    // `Game-20261219-…` is a backup of `Game`; `Game-Two-2026…` is not.
    let mut names: Vec<_> = entries
        .flatten()
        .map(|entry| entry.file_name().to_string_lossy().into_owned())
        .filter(|name| {
            let rest = name.strip_prefix(prefix);
            rest.is_some_and(|rest| rest.starts_with(|ch: char| ch.is_ascii_digit()))
        })
        .collect();
    names.sort();
    let old = names.len().saturating_sub(KEPT_BACKUPS);
    for name in &names[..old] {
        let path = folder.join(name);
        let _ = if path.is_dir() {
            fs::remove_dir_all(path)
        } else {
            fs::remove_file(path)
        };
    }
}

/// Older versions left `<save>.pre-restore-…` where the emulator looks.
pub fn tidy_old_backups(folder: &Path) {
    for entry in fs::read_dir(folder).into_iter().flatten().flatten() {
        let name = entry.file_name();
        if name
            .to_string_lossy()
            .to_lowercase()
            .contains(".pre-restore-")
        {
            let target = backup_folder(folder);
            let _ = fs::create_dir_all(&target)
                .and_then(|()| fs::rename(entry.path(), target.join(name)));
        }
    }
}

pub fn is_zip(content: &[u8], content_type: &str) -> bool {
    content.starts_with(b"PK\x03\x04") || content_type.to_lowercase().contains("zip")
}

fn unpack(content: &[u8], folder: &Path) -> Result<(), String> {
    let said = |error: &dyn std::fmt::Display| error.to_string();
    let mut bundle = zip::ZipArchive::new(Cursor::new(content)).map_err(|error| said(&error))?;
    let mut left = MAX_UNPACKED;
    for index in 0..bundle.len() {
        let mut member = bundle.by_index(index).map_err(|error| said(&error))?;
        if member.is_dir() {
            continue;
        }
        let name = member.name().map_err(|error| said(&error))?;
        let path = folder.join(safe_member(&name)?);
        let parent = path.parent().unwrap_or(folder);
        fs::create_dir_all(parent).map_err(|error| said(&error))?;
        let mut out = File::create(&path).map_err(|error| said(&error))?;
        let copied = std::io::copy(&mut (&mut member).take(left + 1), &mut out)
            .map_err(|error| said(&error))?;
        left = left
            .checked_sub(copied)
            .ok_or("It unpacks to more than a save should hold.")?;
    }
    Ok(())
}

/// Put a zipped folder save in place, keeping the one it replaces.  Nothing
/// here changes until the whole archive is unpacked and the backup is made.
pub fn restore_folder(content: &[u8], target: &Path) -> Result<Option<PathBuf>, String> {
    let mut staging = target.as_os_str().to_owned();
    staging.push(".extracting");
    let staging = PathBuf::from(staging);
    let _ = fs::remove_dir_all(&staging);
    let done = fs::create_dir_all(&staging)
        .map_err(|error| error.to_string())
        .and_then(|()| unpack(content, &staging))
        .and_then(|()| {
            let mut backup = None;
            if target.is_dir() {
                backup = Some(back_up(target).map_err(|error| {
                    format!("the save here could not be backed up first: {error}")
                })?);
                fs::remove_dir_all(target).map_err(|error| error.to_string())?;
            }
            fs::rename(&staging, target).map_err(|error| error.to_string())?;
            Ok(backup)
        });
    done.inspect_err(|_| {
        let _ = fs::remove_dir_all(&staging);
    })
}

/// A folder save as the zip RomM stores.
pub fn zip_folder(folder: &Path) -> std::io::Result<Vec<u8>> {
    let options = zip::write::SimpleFileOptions::default();
    let mut bundle = zip::ZipWriter::new(Cursor::new(Vec::new()));
    for (name, path) in files_below(folder)? {
        bundle.start_file(name, options)?;
        std::io::copy(&mut File::open(path)?, &mut bundle)?;
    }
    Ok(bundle.finish()?.into_inner())
}

// -- names -----------------------------------------------------------------------

/// A sync slot's name, or nothing when no usable character is left.
pub fn clean_slot(slot: &str) -> String {
    slot.trim()
        .chars()
        .filter(|ch| ch.is_alphanumeric() || "._-".contains(*ch))
        .take(64)
        .collect()
}

fn sidecar_slot(name: &str, slot: &str) -> String {
    let cleaned: String = name
        .to_lowercase()
        .trim_start_matches('.')
        .chars()
        .filter(|ch| ch.is_alphanumeric() || "-_".contains(*ch))
        .collect();
    let cleaned = if cleaned.is_empty() {
        "extra"
    } else {
        &cleaned
    };
    format!("{slot}-{cleaned}")
}

/// The folder RomM archived under a `.zip`.
pub fn archived_name(name: &str) -> &str {
    let base = base_name(name);
    let cut = base.len().saturating_sub(4);
    match base.get(cut..) {
        Some(end) if end.eq_ignore_ascii_case(".zip") => base_name(&base[..cut]),
        _ => base,
    }
}

/// The file name the emulator opens for a save RomM holds.
///
/// RomM adds its own version tag (`1942 [2026-11-26_12-00].srm`), which no
/// emulator looks for.  A memory card's own name (a product code) is kept.
pub fn emulator_name(server_name: &str, stem: &str, slot: &str) -> String {
    static ANY_TAG: LazyLock<Regex> =
        LazyLock::new(|| Regex::new(r"\s*\[[^\]]*\]$").expect("a valid pattern"));
    static VERSION_TAG: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(r"\s*\[\d{4}-\d{2}-\d{2}[_ ]\d{2}-\d{2}-\d{2}(?:-\d{3})?\]$")
            .expect("a valid pattern")
    });
    let base = base_name(server_name);
    if slot != SLOT && !slot.starts_with(SIDECAR) {
        return base.to_string();
    }
    let (head, extension) = splitext(base);
    let head = head.as_str();
    if matches_stem(ANY_TAG.replace(head, "").trim(), stem) {
        return format!("{stem}{extension}");
    }
    let untagged = VERSION_TAG.replace(head, "");
    let untagged = untagged.trim();
    if !untagged.is_empty() && untagged != head {
        return format!("{untagged}{extension}");
    }
    base.to_string()
}

/// Where a restored file goes below the save folder.
pub fn restored_name(server_name: &str, stem: &str, slot: &str) -> String {
    let name = emulator_name(server_name, stem, slot);
    if !name.is_empty() {
        return name;
    }
    match slot.strip_prefix(SIDECAR) {
        Some(extension) => format!("{stem}.{extension}"),
        None => format!("{stem}.srm"),
    }
}

// -- Dreamcast VMU cards -----------------------------------------------------------
//
// A VMU image is blocks of 512 bytes.  Each save on it is a file whose first
// block starts with the game's own name in two 16-character lines.  That is the
// only place a per-game card says which game it belongs to, because its file
// name is a product code.  Flycast keeps the directory elsewhere than a stock
// card does, so the directory is found by its shape.

const BLOCK: usize = 512;
const CARD: usize = BLOCK * 256;
const PLAIN_LABELS: [&str; 5] = ["main file", "game data", "save data", "data", "save"];

fn card_text(raw: &[u8]) -> String {
    let end = raw.iter().position(|byte| *byte == 0).unwrap_or(raw.len());
    let text = String::from_utf8_lossy(&raw[..end]);
    text.split_whitespace().collect::<Vec<_>>().join(" ")
}

fn printable(raw: &[u8]) -> bool {
    raw.iter()
        .all(|byte| *byte == 0 || (32..127).contains(byte))
}

/// The named files in one block read as a directory.
fn card_entries(block: &[u8]) -> Vec<(String, usize)> {
    block
        .as_chunks::<32>()
        .0
        .iter()
        .filter(|entry| !matches!(entry[0], 0 | 0xff) && printable(&entry[4..16]))
        .map(|entry| {
            let first = u16::from_le_bytes([entry[2], entry[3]]) as usize;
            (card_text(&entry[4..16]), first)
        })
        .filter(|(name, first)| !name.is_empty() && *first < 256)
        .collect()
}

/// What a card says it holds: `files`, `titles` and the one `title`.
pub fn card_contents(path: &Path) -> Value {
    let mut out = json!({"files": [], "titles": [], "title": ""});
    let size = path.metadata().map_or(0, |meta| meta.len());
    let Some(data) = (size <= CARD as u64).then(|| fs::read(path).ok()).flatten() else {
        return out;
    };
    let mut files: Vec<String> = Vec::new();
    let mut lines: Vec<[String; 2]> = Vec::new();
    for block in data.as_chunks::<BLOCK>().0 {
        let found = card_entries(block);
        // A block of save data that happens to look like entries is denser
        // than the handful of files a directory holds.
        if found.is_empty() || found.len() > 8 {
            continue;
        }
        for (name, first) in found {
            if files.contains(&name) {
                continue;
            }
            files.push(name);
            if let Some(header) = data.get(first * BLOCK..first * BLOCK + 32) {
                if printable(header) {
                    lines.push([card_text(&header[..16]), card_text(&header[16..])]);
                }
            }
        }
    }
    let says =
        |line: &&String| !line.is_empty() && !PLAIN_LABELS.contains(&line.to_lowercase().as_str());
    let title = lines.iter().map(|pair| &pair[1]).find(says);
    let title = title.or_else(|| lines.iter().map(|pair| &pair[0]).find(says));
    out["title"] = json!(title.cloned().unwrap_or_default());
    files.truncate(16);
    out["files"] = json!(files);
    let mut titles: Vec<_> = lines.iter().flatten().filter(|l| !l.is_empty()).collect();
    titles.truncate(16);
    out["titles"] = json!(titles);
    out
}

// -- which saves are this game's ------------------------------------------------------

#[derive(Clone, Debug, Default)]
pub struct LocalSave {
    pub path: PathBuf,
    pub name: String,
    pub slot: String,
    pub is_dir: bool,
    pub size: u64,
    /// ISO, or empty when it is not known.
    pub modified: String,
    /// What RomM would call these bytes; empty when they cannot be read.
    pub hash: String,
    /// What the save itself calls the game it holds.
    pub title: String,
}

impl LocalSave {
    /// A file or folder as it is now.
    pub fn read(path: &Path, slot: &str) -> Self {
        let name = path.file_name().unwrap_or_default().to_string_lossy();
        let mut save = LocalSave {
            path: path.to_path_buf(),
            name: name.into_owned(),
            slot: slot.to_string(),
            is_dir: path.is_dir(),
            hash: hash_of(path).unwrap_or_default(),
            ..Default::default()
        };
        let files = if save.is_dir {
            files_below(path).unwrap_or_default()
        } else {
            vec![(String::new(), path.to_path_buf())]
        };
        let mut newest = 0.0_f64;
        for meta in files.iter().filter_map(|(_, path)| path.metadata().ok()) {
            save.size += meta.len();
            newest = newest.max(meta.modified().map_or(0.0, seconds_of));
        }
        if newest > 0.0 {
            save.modified = iso(newest);
        }
        save
    }

    fn of_artifact(artifact: &Value, slot: &str) -> Self {
        let path = PathBuf::from(text(artifact, "path"));
        let name = artifact_name(artifact);
        let modified = parse_iso(&text(artifact, "mtime")).map(iso);
        LocalSave {
            slot: sidecar_slot(&name, slot),
            name,
            is_dir: artifact["is_dir"] == true,
            size: artifact["size_bytes"].as_u64().unwrap_or(0),
            modified: modified.unwrap_or_default(),
            hash: hash_of(&path).unwrap_or_default(),
            title: text(&artifact_card(artifact), "title"),
            path,
        }
    }
}

fn artifact_name(artifact: &Value) -> String {
    let name = text(artifact, "filename");
    if name.is_empty() {
        base_name(&text(artifact, "path")).to_string()
    } else {
        name
    }
}

fn artifact_card(artifact: &Value) -> Value {
    let is_card = text(artifact, "format").eq_ignore_ascii_case("vmu")
        || artifact_name(artifact).to_lowercase().ends_with(".vmu");
    if artifact["is_dir"] == true || !is_card {
        return Value::Null;
    }
    card_contents(Path::new(&text(artifact, "path")))
}

/// EmuLibrary's saves for one platform.
#[derive(Default)]
pub struct Inventory {
    pub artifacts: Vec<Value>,
    pub locations: Vec<Value>,
    /// The emulators whose folder belongs to this platform first; `None` when
    /// the catalogue would not say.  Flycast keeps Dreamcast and arcade cards
    /// in one folder, and offering it under both lists one's under the other.
    pub offering: Option<HashSet<String>>,
    /// The emulator these folders belong to, as EmuLibrary names it, when the
    /// inventory was asked for one emulator rather than all of them.
    pub emulator_name: String,
    /// Every emulator the catalogue lists for this platform, whether or not it
    /// comes first for it.
    pub platform_emulators: HashSet<String>,
}

/// What is already known about who owns a save.
#[derive(Default)]
pub struct Claims {
    /// Bound to this game, by artifact id.
    pub bound: HashSet<String>,
    /// Bound to other games.
    pub elsewhere: HashSet<String>,
    /// Bound on another server.  They can still be chosen here, but a file
    /// name RomM holds does not make one this game's.
    pub abroad: HashSet<String>,
    /// What RomM calls the saves it holds for this game.
    pub server_names: HashSet<String>,
}

/// Where one game's saves are, and which they are.
#[derive(Debug, Default)]
pub struct Context {
    pub root: String,
    pub stem: String,
    /// The game's own save first.
    pub saves: Vec<LocalSave>,
    pub reason: String,
    pub title_id: String,
    /// Saves no game has claimed, for the operator to claim.
    pub bindable: Vec<Value>,
}

/// The title id a Switch dump carries in its file name.
fn switch_title_id(rom: &Value) -> Option<String> {
    static TITLE: LazyLock<Regex> =
        LazyLock::new(|| Regex::new(r"(?i)\b(0100[0-9A-F]{12})\b").expect("a valid pattern"));
    let keys = ["fs_name", "file_name", "target_name", "name", "path"];
    let names = keys.map(|key| text(rom, key));
    names
        .iter()
        .find_map(|name| TITLE.find(name))
        .map(|found| found.as_str().to_uppercase())
}

/// The folder these files are in.
fn folder_of(path: &str) -> String {
    let parent = Path::new(path).parent();
    parent
        .map(|folder| folder.to_string_lossy().into_owned())
        .unwrap_or_default()
}

/// The folder the emulator writes to: where its other saves are, else one the
/// catalogue knows.  One its own settings name comes first:
/// writing a card to the default folder would leave the emulator blind to it.
fn likely_folder(inventory: &Inventory, usable: &[&Value]) -> String {
    let mut usable = usable.to_vec();
    // The shallowest, so a folder inside a save is not taken for one.
    let depth = |item: &Value| Path::new(&text(item, "path")).components().count();
    usable.sort_by_key(|item| (item["platform_scope"] != "specific", depth(item)));
    let held = usable.iter().find(|item| !text(item, "path").is_empty());
    if let Some(item) = held {
        return folder_of(&text(item, "path"));
    }
    let mut known: Vec<_> = inventory.locations.iter().collect();
    known.sort_by_key(|item| {
        (
            item["configured"] != true,
            item["exists"] != true,
            item["scope"] != "game",
        )
    });
    let usable = |item: &&&Value| {
        let path = text(item, "path");
        !path.is_empty() && (item["configured"] == true || Path::new(&path).is_dir())
    };
    known
        .iter()
        .find(usable)
        .map(|item| text(item, "path"))
        .unwrap_or_default()
}

/// The game's own save first, the files beside it after.
fn put_main_first(saves: &mut Vec<LocalSave>, slot: &str) {
    let is_main = |save: &LocalSave| {
        let extension = splitext(&save.name).1.to_lowercase();
        MAIN_EXTENSIONS.contains(&extension.as_str())
    };
    let biggest = |wanted: &dyn Fn(&LocalSave) -> bool| {
        let found = saves.iter().enumerate().filter(|(_, save)| wanted(save));
        found
            .max_by_key(|(_, save)| (save.size, save.name.clone()))
            .map(|(at, _)| at)
    };
    let main = if saves.iter().all(|save| save.is_dir) {
        0
    } else {
        biggest(&is_main)
            .or_else(|| biggest(&|save| !save.is_dir))
            .unwrap_or(0)
    };
    if main < saves.len() {
        let mut main = saves.remove(main);
        main.slot = slot.to_string();
        saves.insert(0, main);
    }
}

/// Which of a platform's saves are one game's, on evidence only: an operator's
/// binding, the file name the emulator derives from the ROM, a title id in the
/// dump's name, or the name RomM already holds for this game.  What is left is
/// offered, never assumed: a guess is how a sync moves the wrong file.
pub fn context(rom: &Value, inventory: &Inventory, slot: &str, claims: &Claims) -> Context {
    let stem = rom_stem(rom);
    let id = |item: &Value| text(item, "id");
    let usable: Vec<&Value> = inventory
        .artifacts
        .iter()
        .filter(|item| item["kind"] == "save" || item["kind"] == "memory_card")
        .filter(|item| !claims.elsewhere.contains(&id(item)))
        // The backups kept beside the saves are not saves.
        .filter(|item| {
            let path = text(item, "path");
            !Path::new(&path).iter().any(|part| part == BACKUPS)
        })
        .collect();
    let title_id = switch_title_id(rom);
    let mine = |item: &&&Value| {
        if !claims.bound.is_empty() {
            return claims.bound.contains(&id(item));
        }
        matches_stem(&text(item, "rom_key"), &stem)
            || (item["format"] == "switch-title-save"
                && title_id.as_deref() == Some(text(item, "title_id").to_uppercase().as_str()))
            || (claims.server_names.contains(&text(item, "filename"))
                && !claims.abroad.contains(&id(item)))
    };
    let chosen: Vec<&Value> = usable.iter().filter(mine).copied().collect();
    let mut saves: Vec<_> = chosen
        .iter()
        .map(|item| LocalSave::of_artifact(item, slot))
        .collect();
    put_main_first(&mut saves, slot);

    let taken: HashSet<String> = chosen.iter().map(|item| id(item)).collect();
    let offered = |item: &&&Value| {
        let emulator = text(item, "emulator");
        let offering = inventory.offering.as_ref();
        offering.is_none_or(|offering| offering.contains(&emulator))
            && !taken.contains(&id(item))
            && !claims.bound.contains(&id(item))
            // RetroArch keeps every system in one folder, so nothing says a
            // file there is even this platform's.
            && item["platform_scope"] != "shared"
    };
    let bindable = usable.iter().filter(offered).map(|item| {
        let card = artifact_card(item);
        let emulator = text(item, "emulator_name");
        json!({
            "id": item["id"],
            "name": artifact_name(item),
            "emulator": if emulator.is_empty() { text(item, "emulator") } else { emulator },
            "format": text(item, "format"),
            "size": item["size_bytes"].as_u64().unwrap_or(0),
            "mtime": text(item, "mtime"),
            "path": text(item, "path"),
            "title_id": text(item, "title_id"),
            "title": text(&card, "title"),
            "titles": card.get("titles").cloned().unwrap_or(json!([])),
            "files": card.get("files").cloned().unwrap_or(json!([])),
        })
    });
    let bindable = bindable.collect();
    let readable = match saves.first() {
        Some(main) => folder_of(&main.path.to_string_lossy()),
        None => likely_folder(inventory, &usable),
    };
    // Another app's Android/data folder: EmuLibrary names it, but Android 11
    // and later keep it to that app, so there is nothing here to list or sync.
    // Naming the folder still tells the player where the saves are.
    let private = if readable.is_empty() {
        inventory
            .locations
            .iter()
            .find(|row| text(row, "reason").starts_with("ANDROID_APP_PRIVATE"))
    } else {
        None
    };
    let root = match private {
        Some(row) => text(row, "path"),
        None => readable,
    };
    let reason = if let Some(row) = private {
        let emulator = match inventory.emulator_name.as_str() {
            "" => "This emulator".to_string(),
            name => name.to_string(),
        };
        let offered = inventory.platform_emulators.contains("retroarch");
        let way = if offered {
            format!(
                "play this platform in RetroArch to sync saves, or move them with {emulator}'s own export"
            )
        } else {
            format!("move saves in and out with {emulator}'s own export")
        };
        format!(
            "{emulator} keeps its saves in {}, which Android 11 and later hide from other apps, \
             so RomMArcade cannot read or sync them. To sync, {way}.",
            text(row, "path")
        )
    } else if usable.is_empty() && root.is_empty() {
        "The catalogue knows no save folder for this platform.".to_string()
    } else {
        String::new()
    };
    let title_ids = chosen.iter().map(|item| text(item, "title_id"));
    Context {
        title_id: title_ids
            .into_iter()
            .find(|id| !id.is_empty())
            .unwrap_or_default(),
        reason: reason.to_string(),
        root,
        stem,
        saves,
        bindable,
    }
}

// -- what was last agreed -----------------------------------------------------------------

/// A RomM account, as far as telling two of them apart goes.
#[derive(Clone, Debug, PartialEq)]
pub struct Account {
    pub id: i64,
    pub name: String,
    pub url: String,
}

impl Account {
    /// From RomM's answer about the signed-in user.
    pub fn new(url: &str, me: &Value) -> Option<Self> {
        let id = me["id"].as_i64().filter(|id| *id > 0)?;
        Some(Account {
            id,
            name: text(me, "username"),
            url: comparable_url(url),
        })
    }

    fn read(stored: &Value) -> Option<Self> {
        let id = stored["id"].as_i64()?;
        let (name, url) = (text(stored, "name"), text(stored, "url"));
        Some(Account { id, name, url })
    }

    fn write(&self) -> Value {
        json!({"id": self.id, "name": self.name, "url": self.url})
    }

    /// One server is often saved twice, by its address at home and the one
    /// outside, so on another address the name decides.
    pub fn same(&self, other: &Account) -> bool {
        if self.url == other.url {
            self.id == other.id
        } else {
            !self.name.is_empty() && self.name.to_lowercase() == other.name.to_lowercase()
        }
    }
}

/// Whose progress a save here is.
#[derive(Clone, Debug, PartialEq)]
pub struct Owner {
    pub account: Account,
    /// The bytes that account's RomM holds; empty when it never got them.
    pub synced: String,
}

/// `save-sync.json`: what this machine last agreed with each server, the slot
/// each game syncs, and which account each save here belongs to.  The file is the truth, read for every call, because
/// the Python half writes it too while it still starts the emulators.
pub struct SyncRecord {
    path: PathBuf,
    lock: Mutex<()>,
}

/// One save as a server last agreed on it: game, slot, RomM's id, bytes.
type Agreed = (String, String, String, String);

/// What `save-sync.json` says about the servers themselves.
#[derive(Default)]
pub struct Sightings {
    pub servers: BTreeSet<String>,
    /// The addresses each was signed in to at.
    pub urls: HashMap<String, HashSet<String>>,
    agreed: HashMap<String, HashSet<Agreed>>,
}

impl Sightings {
    /// The servers a game of this number was synced with.
    pub fn synced<'a>(&'a self, rom: &'a str) -> impl Iterator<Item = &'a String> {
        let held = move |id: &&String| {
            let rows = self.agreed.get(*id);
            rows.is_some_and(|rows| rows.iter().any(|row| row.0 == rom))
        };
        self.servers.iter().filter(held)
    }

    /// Whether both hold the same save: one game number, id and content.
    pub fn agree(&self, one: &str, other: &str) -> bool {
        let rows = self.agreed.get(one).zip(self.agreed.get(other));
        rows.is_some_and(|(one, other)| {
            one.intersection(other)
                .any(|(_, _, id, hash)| !id.is_empty() && !hash.is_empty())
        })
    }
}

impl SyncRecord {
    /// The servers this machine synced with, `name` making one of a key.
    pub fn sightings(&self, name: impl Fn(&str) -> &str) -> Sightings {
        let data = self.load();
        let mut out = Sightings::default();
        let mut at = |server: &str, account: &Value| {
            let url = text(account, "url");
            if !url.is_empty() {
                out.urls.entry(server.into()).or_default().insert(url);
            }
            out.servers.insert(server.into());
        };
        for (key, account) in data["first"].as_object().into_iter().flatten() {
            at(name(key), account);
        }
        for (key, row) in data["saves"].as_object().into_iter().flatten() {
            let mut parts = key.splitn(3, '|');
            let (Some(server), Some(rom), Some(slot)) = (parts.next(), parts.next(), parts.next())
            else {
                continue;
            };
            let server = name(server);
            at(server, &row["account"]);
            let agreed = (
                rom.to_string(),
                slot.to_string(),
                text(row, "save_id"),
                text(row, "server_hash"),
            );
            out.agreed.entry(server.into()).or_default().insert(agreed);
        }
        out
    }

    pub fn new(path: PathBuf) -> Self {
        SyncRecord {
            path,
            lock: Mutex::new(()),
        }
    }

    fn guard(&self) -> MutexGuard<'_, ()> {
        self.lock.lock().unwrap_or_else(PoisonError::into_inner)
    }

    fn load(&self) -> Map<String, Value> {
        let stored = fs::read(&self.path).ok();
        let stored = stored.and_then(|raw| serde_json::from_slice::<Value>(&raw).ok());
        let mut data = Map::new();
        data.insert("version".into(), json!(1));
        for key in ["saves", "slots", "titles", "owners", "first"] {
            let table = stored.as_ref().map(|stored| stored[key].clone());
            data.insert(
                key.into(),
                table.filter(Value::is_object).unwrap_or(json!({})),
            );
        }
        data
    }

    fn set(&self, table: &str, key: &str, value: Value) -> std::io::Result<()> {
        self.set_all([(table, key, value)])
    }

    fn set_all<'a>(
        &self,
        rows: impl IntoIterator<Item = (&'a str, &'a str, Value)>,
    ) -> std::io::Result<()> {
        let _guard = self.guard();
        let mut data = self.load();
        for (table, key, value) in rows {
            data[table][key] = value;
        }
        let text = serde_json::to_string_pretty(&data).unwrap_or_default() + "\n";
        write_atomic(&self.path, text.as_bytes())
    }

    /// The slot one game syncs.
    pub fn slot(&self, server: &str, rom_id: i64) -> String {
        let slot = text(&self.load()["slots"], &format!("{server}|{rom_id}"));
        if slot.is_empty() {
            SLOT.to_string()
        } else {
            slot
        }
    }

    pub fn set_slot(&self, server: &str, rom_id: i64, slot: &str) -> std::io::Result<()> {
        self.set("slots", &format!("{server}|{rom_id}"), json!(slot))
    }

    /// What this account and the machine last held in one slot; null when they
    /// never agreed.  What another account agreed says nothing about it.
    pub fn agreed(&self, server: &str, rom_id: i64, slot: &str, me: Option<&Account>) -> Value {
        let data = self.load();
        let record = &data["saves"][format!("{server}|{rom_id}|{slot}")];
        let theirs = Self::account_of(&data, server, record)
            .zip(me)
            .is_some_and(|(account, me)| !account.same(me));
        if theirs {
            Value::Null
        } else {
            record.clone()
        }
    }

    /// Records from before accounts were kept are the first account's.
    fn account_of(data: &Map<String, Value>, server: &str, record: &Value) -> Option<Account> {
        if record.is_null() {
            return None;
        }
        let named = record.get("account");
        Account::read(named.unwrap_or(&data["first"][server]))
    }

    /// The first account seen on a server since accounts are kept.
    pub fn meet(&self, server: &str, me: &Account) -> std::io::Result<()> {
        if self.load()["first"][server].is_null() {
            self.set("first", server, me.write())?;
        }
        Ok(())
    }

    /// Whose save this is, when that is known.
    pub fn owner(&self, server: &str, rom_id: i64, save: &LocalSave) -> Option<Owner> {
        let data = self.load();
        let kept = &data["owners"][save.path.to_string_lossy().as_ref()];
        if let Some(account) = Account::read(kept) {
            let synced = text(kept, "synced");
            return Some(Owner { account, synced });
        }
        let record = &data["saves"][format!("{server}|{rom_id}|{}", save.slot)];
        // Another emulator's save in the same slot is another file.
        let path = text(record, "path");
        if !path.is_empty() && Path::new(&path) != save.path {
            return None;
        }
        let account = Self::account_of(&data, server, record)?;
        let synced = text(record, "local_hash");
        Some(Owner { account, synced })
    }

    /// Whose a save is that only the first account can have left.
    pub fn first_owner(&self, server: &str, rom_id: i64, save: &LocalSave) -> Option<Owner> {
        self.owner(server, rom_id, save).or_else(|| {
            let account = Account::read(&self.load()["first"][server])?;
            let synced = String::new();
            Some(Owner { account, synced })
        })
    }

    /// This account's progress is in the save, whether or not RomM gets it.
    pub fn own(&self, save: &LocalSave, me: &Account) -> std::io::Result<()> {
        self.set("owners", &save.path.to_string_lossy(), me.write())
    }

    /// Both sides hold this save now.
    pub fn agree(
        &self,
        server: &str,
        rom_id: i64,
        save: &LocalSave,
        server_hash: &str,
        save_id: &Value,
        me: Option<&Account>,
    ) -> std::io::Result<()> {
        let mut record = json!({
            "local_hash": save.hash,
            "server_hash": server_hash,
            "save_id": save_id,
            "path": save.path,
            "synced_at": now_iso(),
            "account": null,
        });
        // An account RomM did not name leaves no owner, rather than the last one.
        let mut owner = Value::Null;
        if let Some(me) = me {
            record["account"] = me.write();
            owner = me.write();
            owner["synced"] = json!(save.hash);
        }
        let key = format!("{server}|{rom_id}|{}", save.slot);
        let path = save.path.to_string_lossy();
        self.set_all([("saves", key.as_str(), record), ("owners", &path, owner)])
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn folder(name: &str) -> PathBuf {
        let name = format!("rommarcade-saves-{name}-{}", uuid::Uuid::new_v4().simple());
        let path = std::env::temp_dir().join(name);
        fs::create_dir_all(&path).unwrap();
        path
    }

    fn rom(name: &str) -> Value {
        json!({"id": 1, "fs_name": name, "files": [{"file_name": name, "is_top_level": true}]})
    }

    /// A save as EmuLibrary lists it, with its file on disk.
    fn artifact(root: &Path, name: &str, scope: &str) -> Value {
        let path = root.join(name);
        write_atomic(&path, name.as_bytes()).unwrap();
        json!({
            "id": format!("id-{name}"), "kind": "save", "emulator": "flycast", "format": "",
            "platform_scope": scope, "path": path, "filename": name, "is_dir": false,
            "rom_key": splitext(name).0, "size_bytes": name.len(),
            "mtime": "2026-12-18T03:57:41Z",
        })
    }

    fn zipped(members: &[(&str, &str)]) -> Vec<u8> {
        let mut bundle = zip::ZipWriter::new(Cursor::new(Vec::new()));
        for (name, data) in members {
            let options = zip::write::SimpleFileOptions::default();
            bundle.start_file(*name, options).unwrap();
            bundle.write_all(data.as_bytes()).unwrap();
        }
        bundle.finish().unwrap().into_inner()
    }

    fn names(saves: &[LocalSave]) -> Vec<(&str, &str)> {
        saves
            .iter()
            .map(|save| (save.name.as_str(), save.slot.as_str()))
            .collect()
    }

    #[test]
    fn a_save_is_this_games_by_its_whole_name_and_the_battery_save_leads() {
        let root = folder("stem");
        let files = ["Game (USA).rtc", "Game (USA).srm", "Game (USA) 2.srm"];
        let inventory = Inventory {
            artifacts: files.map(|name| artifact(&root, name, "shared")).to_vec(),
            ..Default::default()
        };
        let found = context(&rom("Game (USA).sfc"), &inventory, SLOT, &Claims::default());
        assert_eq!(
            names(&found.saves),
            [
                ("Game (USA).srm", "autosave"),
                ("Game (USA).rtc", "autosave-gameusartc")
            ]
        );
        assert_eq!(found.saves[0].hash, md5_hex(b"Game (USA).srm"));
        assert_eq!(found.saves[0].modified, "2026-12-18T03:57:41+00:00");
        assert_eq!(Path::new(&found.root), root);
        // A file in a folder every system shares is never offered.
        assert!(found.bindable.is_empty());
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn a_card_needs_evidence_and_is_offered_to_no_other_game() {
        let root = folder("cards");
        let files = ["T1.bin", "T2.bin", "T3.bin", ".rommarcade/backups/T1.bin-1"];
        let artifacts = files.map(|name| artifact(&root, name, "specific"));
        let mut inventory = Inventory {
            artifacts: artifacts.to_vec(),
            offering: Some(HashSet::from(["flycast".to_string()])),
            ..Default::default()
        };
        let set = |name: &str| HashSet::from([name.to_string()]);
        let game = rom("Sonic.chd");
        let mut claims = Claims {
            elsewhere: set("id-T3.bin"),
            server_names: set("T2.bin"),
            ..Default::default()
        };
        let offered = |found: &Context| -> Vec<String> {
            found.bindable.iter().map(|row| text(row, "name")).collect()
        };
        let found = context(&game, &inventory, SLOT, &claims);
        assert_eq!(names(&found.saves), [("T2.bin", "autosave")]);
        assert_eq!(offered(&found), ["T1.bin"]);

        // A binding outranks every name.
        claims.bound = set("id-T1.bin");
        let found = context(&game, &inventory, SLOT, &claims);
        assert_eq!(names(&found.saves), [("T1.bin", "autosave")]);

        // Another platform's emulator offers nothing here.
        inventory.offering = Some(HashSet::new());
        let found = context(&game, &inventory, SLOT, &Claims::default());
        assert!(found.saves.is_empty() && found.bindable.is_empty());
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn a_folder_save_is_restored_beside_the_others_not_inside_one() {
        let root = folder("root");
        let mut held = artifact(&root, "ULUS1/PARAM.SFO", "specific");
        held["path"] = json!(root.join("ULUS1"));
        held["is_dir"] = json!(true);
        let mut inner = held.clone();
        inner["path"] = json!(root.join("ULUS1").join("sub"));
        let inventory = Inventory {
            artifacts: vec![inner, held],
            ..Default::default()
        };
        let found = context(&rom("Game.iso"), &inventory, SLOT, &Claims::default());
        assert_eq!(Path::new(&found.root), root);

        // With no save yet, the folder the emulator's own settings name wins.
        let inventory = Inventory {
            locations: vec![
                json!({"path": root, "exists": true}),
                json!({"path": root.join("cards"), "configured": true, "exists": false}),
            ],
            ..Default::default()
        };
        let found = context(&rom("Game.iso"), &inventory, SLOT, &Claims::default());
        assert_eq!(Path::new(&found.root), root.join("cards"));
        let nothing = Inventory::default();
        let found = context(&rom("Game.iso"), &nothing, SLOT, &Claims::default());
        assert!(!found.reason.is_empty());
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn a_private_android_folder_is_named_and_not_synced() {
        let path = "/storage/emulated/0/Android/data/com.flycast.emulator/files/data";
        let mut inventory = Inventory {
            locations: vec![json!({
                "path": path,
                "exists": false,
                "emulator": "flycast",
                "reason": "ANDROID_APP_PRIVATE: Android 11 and later keep another app's Android/data folder private, even with All files access",
            })],
            emulator_name: "Flycast".to_string(),
            platform_emulators: HashSet::from(["flycast".to_string(), "retroarch".to_string()]),
            ..Default::default()
        };
        let found = context(
            &rom("Crazy Taxi (USA).chd"),
            &inventory,
            SLOT,
            &Claims::default(),
        );
        assert!(found.saves.is_empty());
        assert_eq!(found.root, path);
        assert!(found.reason.contains("Flycast"));
        assert!(found.reason.contains(path));
        assert!(found.reason.contains("RetroArch"));

        // A folder that can be read still wins over the private one.
        let root = folder("android-readable");
        inventory
            .locations
            .push(json!({"path": root, "exists": true}));
        inventory
            .artifacts
            .push(artifact(&root, "Sonic.vmu", "specific"));
        let found = context(&rom("Sonic.chd"), &inventory, SLOT, &Claims::default());
        assert_eq!(Path::new(&found.root), root);
        assert!(found.reason.is_empty());
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn a_bad_archive_leaves_the_save_alone_and_a_good_one_keeps_a_backup() {
        let root = folder("restore");
        let save = root.join("ULUS1");
        write_atomic(&save.join("sub").join("DATA.BIN"), b"mine").unwrap();
        let outside = zipped(&[("ok", "1"), ("../out", "2")]);
        for bad in [b"PK\x03\x04broken".to_vec(), outside] {
            restore_folder(&bad, &save).unwrap_err();
        }
        assert_eq!(fs::read(save.join("sub/DATA.BIN")).unwrap(), b"mine");
        assert_eq!(fs::read_dir(&root).unwrap().count(), 1);

        let zip = zipped(&[("new.bin", "theirs")]);
        let first = restore_folder(&zip, &save).unwrap().unwrap();
        let second = restore_folder(&zip, &save).unwrap().unwrap();
        // Both in the same second, and neither over the other.
        assert_eq!(fs::read(first.join("sub/DATA.BIN")).unwrap(), b"mine");
        assert!(second.join("new.bin").is_file());
        assert!(!save.join("sub").exists());
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn only_the_latest_backups_of_the_same_save_are_kept() {
        let root = folder("prune");
        let backups = root.join(".rommarcade").join("backups");
        write_atomic(&backups.join("A.srm-two-20200101-000000"), b"").unwrap();
        for at in 0..12 {
            let name = format!("A.srm-20200101-0000{at:02}");
            write_atomic(&backups.join(name), b"").unwrap();
        }
        write_atomic(&root.join("A.srm"), b"now").unwrap();
        let made = back_up(&root.join("A.srm")).unwrap();
        assert!(made.is_file());
        assert_eq!(fs::read_dir(&backups).unwrap().count(), KEPT_BACKUPS + 1);
        assert!(!backups.join("A.srm-20200101-000002").exists());
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn a_folder_hashes_the_way_romm_hashes_its_zip() {
        let root = folder("hash");
        write_atomic(&root.join("b").join("x"), b"1").unwrap();
        write_atomic(&root.join("a"), b"2").unwrap();
        let lines = format!("a:{}\nb/x:{}", md5_hex(b"2"), md5_hex(b"1"));
        assert_eq!(hash_of(&root), Some(md5_hex(lines.as_bytes())));
        let zip = zip_folder(&root).unwrap();
        let copy = root.join("copy");
        restore_folder(&zip, &copy).unwrap();
        assert_eq!(hash_of(&copy), Some(md5_hex(lines.as_bytes())));
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn a_restored_name_is_the_one_the_emulator_opens() {
        let game = "Game (USA)";
        for (server, slot, wanted) in [
            ("Game (USA) [2026-11-26_12-00].srm", SLOT, "Game (USA).srm"),
            ("Mcd001 [2026-12-18_15-41-27-043].ps2", SLOT, "Mcd001.ps2"),
            ("T40301N_00.bin", SLOT, "T40301N_00.bin"),
            ("x/../evil.srm", SLOT, "evil.srm"),
            ("..", SLOT, "Game (USA).srm"),
            ("", "autosave-rtc", "Game (USA).rtc"),
        ] {
            assert_eq!(restored_name(server, game, slot), wanted);
        }
        assert_eq!(archived_name("ULUS1.ZIP"), "ULUS1");
        assert_eq!(archived_name("...zip"), "");
        assert_eq!(clean_slot(" my run/2! "), "myrun2");
    }

    #[test]
    fn times_read_back_the_way_they_are_written() {
        for (text, wanted) in [
            ("2026-12-18T03:57:41Z", "2026-12-18T03:57:41+00:00"),
            ("2026-12-18T03:57:41.5", "2026-12-18T03:57:41.500000+00:00"),
            ("2024-02-29 23:30:00-01:30", "2024-03-01T01:00:00+00:00"),
        ] {
            assert_eq!(iso(parse_iso(text).unwrap()), wanted);
        }
        assert_eq!(parse_iso("yesterday"), None);
    }

    #[test]
    fn a_card_says_which_game_it_holds() {
        let root = folder("vmu");
        let mut card = vec![0_u8; CARD];
        let entry = 253 * BLOCK;
        card[entry..entry + 4].copy_from_slice(&[0x33, 0, 10, 0]);
        card[entry + 4..entry + 16].copy_from_slice(b"SONICADV_INT");
        card[10 * BLOCK..10 * BLOCK + 32].copy_from_slice(b"MAIN FILE       SONIC ADVENTURE ");
        let path = root.join("card.bin");
        fs::write(&path, &card).unwrap();
        let held = card_contents(&path);
        assert_eq!(held["title"], "SONIC ADVENTURE");
        assert_eq!(held["files"], json!(["SONICADV_INT"]));
        fs::write(&path, vec![0_u8; CARD]).unwrap();
        assert_eq!(card_contents(&path)["title"], "");
        assert_eq!(card_contents(&root.join("gone"))["files"], json!([]));
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn the_sync_record_keeps_what_the_other_half_wrote() {
        let root = folder("record");
        let path = root.join("save-sync.json");
        fs::write(&path, r#"{"saves":{"s|2|autosave":{"save_id":9}}}"#).unwrap();
        let record = SyncRecord::new(path.clone());
        assert_eq!(record.slot("s", 1), SLOT);
        record.set_slot("s", 1, "run").unwrap();
        let save = LocalSave {
            slot: "run".into(),
            hash: "h".into(),
            ..Default::default()
        };
        record.agree("s", 1, &save, "g", &json!(4), None).unwrap();
        assert_eq!(record.slot("s", 1), "run");
        let stored: Value = serde_json::from_slice(&fs::read(&path).unwrap()).unwrap();
        assert_eq!(stored["saves"]["s|2|autosave"]["save_id"], 9);
        assert_eq!(stored["saves"]["s|1|run"]["server_hash"], "g");
        fs::remove_dir_all(root).unwrap();
    }

    fn account(id: i64, name: &str, url: &str) -> Account {
        Account::new(url, &json!({"id": id, "username": name})).unwrap()
    }

    #[test]
    fn an_account_is_the_same_on_a_servers_other_address() {
        let alice = account(1, "alice", "http://romm.lan:7676");
        assert!(alice.same(&account(1, "renamed", "http://romm.lan:7676/")));
        assert!(!alice.same(&account(2, "alice", "http://romm.lan:7676")));
        assert!(alice.same(&account(9, "Alice", "https://romm.example.com")));
        assert!(!alice.same(&account(1, "bob", "https://romm.example.com")));
        assert_eq!(Account::new("http://romm.lan", &json!({})), None);
    }

    #[test]
    fn a_save_has_the_account_that_last_synced_or_played_it() {
        let root = folder("owners");
        let record = SyncRecord::new(root.join("save-sync.json"));
        let save = |name: &str, hash: &str| LocalSave {
            path: root.join(name),
            slot: SLOT.into(),
            hash: hash.into(),
            ..Default::default()
        };
        let alice = account(1, "alice", "http://romm.lan");
        let bob = account(2, "bob", "http://romm.lan");
        let who = |save: &LocalSave| record.owner("s", 1, save).map(|owner| owner.account);
        let mario = save("Mario.srm", "a");
        assert_eq!(who(&mario), None);

        record
            .agree("s", 1, &mario, "a", &json!(4), Some(&alice))
            .unwrap();
        let owner = record.owner("s", 1, &mario).unwrap();
        assert_eq!((owner.account, owner.synced.as_str()), (alice.clone(), "a"));
        // What Alice agreed is not what Bob agreed.
        assert!(record.agreed("s", 1, SLOT, Some(&bob)).is_null());
        assert_eq!(record.agreed("s", 1, SLOT, Some(&alice))["save_id"], 4);
        // The same slot in another emulator's folder is another file.
        assert_eq!(who(&save("other/Mario.srm", "b")), None);

        // Bob played it: his at once, with nothing of it on RomM yet.
        record.own(&mario, &bob).unwrap();
        let owner = record.owner("s", 1, &mario).unwrap();
        assert_eq!((owner.account, owner.synced.as_str()), (bob, ""));

        // A login RomM does not name takes nobody's place.
        record.meet("s", &alice).unwrap();
        record.agree("s", 1, &mario, "a", &json!(5), None).unwrap();
        assert_eq!(who(&mario), None);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn a_record_from_before_accounts_is_the_first_accounts() {
        let root = folder("first");
        let path = root.join("save-sync.json");
        let old = json!({"saves": {"s|1|autosave": {"local_hash": "a", "server_hash": "a"}}});
        fs::write(&path, old.to_string()).unwrap();
        let record = SyncRecord::new(path);
        let save = LocalSave {
            path: root.join("Mario.srm"),
            slot: SLOT.into(),
            hash: "a".into(),
            ..Default::default()
        };
        let (alice, bob) = (
            account(1, "alice", "http://romm.lan"),
            account(2, "bob", "http://romm.lan"),
        );
        record.meet("s", &alice).unwrap();
        record.meet("s", &bob).unwrap();
        let owner = record.owner("s", 1, &save).unwrap();
        assert_eq!((owner.account, owner.synced.as_str()), (alice.clone(), "a"));
        assert!(record.agreed("s", 1, SLOT, Some(&bob)).is_null());
        assert_eq!(record.agreed("s", 1, SLOT, Some(&alice))["local_hash"], "a");
        fs::remove_dir_all(root).unwrap();
    }
}
